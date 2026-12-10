"""Pre-Call Intelligence Engine (Deliverable C — 5 Business Logic Decisions).

Implements deterministic, auditable decision rules for:
1. When to call a retailer (DNC gate + Calling Window + Urgency/Value Priority Score)
2. What products to recommend (Overdue in-stock SKUs + Out-of-stock substitutes)
3. How much to recommend (Weighted demand formula capped strictly by Available_Stock_Units)
4. When & what to cross-sell (Explicit Cross_Sell_Opportunity + Dormant Preferred_Brands, max 1/call)
5. When to escalate to a human representative (Explicit trigger matrix)
"""

from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import (
    DistributorInventory,
    Product,
    PurchaseHistory,
    Retailer,
)
from app.domain.schemas import (
    CallEligibility,
    CrossSellRecommendation,
    OutOfStockHistoryItem,
    PreCallBrief,
    ReplenishmentRecommendation,
    SubstituteSuggestion,
)

SEGMENT_WEIGHTS: dict[str, float] = {
    "High": 1.00,
    "Medium": 0.72,
    "Low": 0.45,
    "Rural / Semi-urban": 0.35,
}

ESCALATION_RULES: list[str] = [
    "Retailer explicitly requests a human sales representative (CS10).",
    "Complaint about previous delivery quantity, damaged stock, or billing discrepancy (CS06).",
    "Request for unauthorized extra discount, custom credit terms, or unapproved scheme (CS08).",
    "More than 2 consecutive unclear speech / low-confidence ASR turns (CS18).",
    "High-segment retailer facing stockouts on >50% of core requested SKUs (CS13).",
]


def is_within_calling_window(window_str: str, current_time: time | None = None) -> bool:
    """Evaluate whether `current_time` falls within a 'HH:MM-HH:MM' calling window."""
    if not window_str or "-" not in window_str:
        return True
    try:
        start_s, end_s = window_str.split("-", 1)
        sh, sm = (int(x) for x in start_s.strip().split(":"))
        eh, em = (int(x) for x in end_s.strip().split(":"))
        start_t = time(sh, sm)
        end_t = time(eh, em)
    except ValueError:
        return True

    if current_time is None:
        current_time = datetime.now(ZoneInfo("Asia/Kolkata")).time()
    return start_t <= current_time <= end_t


def compute_recommended_quantity(
    last_order_qty: int,
    previous_order_qty: int,
    avg_monthly_qty: int,
    purchase_frequency_days: int,
    available_stock_units: int,
    moq_units: int = 1,
) -> int:
    """Compute inventory-capped replenishment quantity using weighted historical demand.

    Formula:
        base_qty = round(0.5 * last + 0.3 * prev + 0.2 * (avg_monthly * freq_days / 30))
        recommended_qty = min(max(base_qty, moq_units), available_stock_units)
    """
    if available_stock_units <= 0:
        return 0
    cycle_demand = avg_monthly_qty * (purchase_frequency_days / 30.0)
    weighted = 0.50 * last_order_qty + 0.30 * previous_order_qty + 0.20 * cycle_demand
    base_qty = max(moq_units, int(round(weighted)))
    return min(base_qty, available_stock_units)


def find_in_stock_substitutes(
    target_product: Product,
    distributor_inventory_map: dict[str, DistributorInventory],
    products_map: dict[str, Product],
    limit: int = 2,
) -> list[SubstituteSuggestion]:
    """Find best in-stock alternative SKUs at the retailer's mapped distributor (CS03)."""
    candidates: list[tuple[int, float, Product, DistributorInventory, str]] = []
    for sku_id, prod in products_map.items():
        if sku_id == target_product.sku_id:
            continue
        inv = distributor_inventory_map.get(sku_id)
        if not inv or inv.available_stock_units <= 0:
            continue

        price_diff = abs(
            prod.distributor_billing_price_inr - target_product.distributor_billing_price_inr
        )
        if prod.brand == target_product.brand and prod.product_name == target_product.product_name:
            tier = 1
            reason = f"Alternate pack size ({prod.pack_size}) of {prod.product_name} in stock."
        elif prod.brand == target_product.brand and prod.category == target_product.category:
            tier = 2
            reason = f"Same brand ({prod.brand}) & category ({prod.category}) in stock."
        elif prod.category == target_product.category:
            tier = 3
            reason = f"Same category ({prod.category}) alternative in stock."
        else:
            continue
        candidates.append((tier, price_diff, prod, inv, reason))

    candidates.sort(key=lambda item: (item[0], item[1], -item[3].available_stock_units))
    return [
        SubstituteSuggestion(
            sku_id=prod.sku_id,
            brand=prod.brand,
            product_name=prod.product_name,
            pack_size=prod.pack_size,
            selling_unit=prod.selling_unit,
            distributor_billing_price_inr=prod.distributor_billing_price_inr,
            mrp_inr=prod.mrp_inr,
            available_stock_units=inv.available_stock_units,
            stock_status=inv.stock_status,
            reason=reason,
        )
        for _, _, prod, inv, reason in candidates[:limit]
    ]


def _pick_cross_sell(
    cross_sell_tag: str,
    dormant_brands: list[str],
    history_sku_ids: set[str],
    top_replenishment_skus: set[str],
    distributor_inventory_map: dict[str, DistributorInventory],
    products_map: dict[str, Product],
) -> CrossSellRecommendation | None:
    """Select at most 1 contextual, in-stock cross-sell or trade-up suggestion."""

    def _make_rec(
        sku_id: str, strategy: str, rationale: str, default_qty: int = 4
    ) -> CrossSellRecommendation | None:
        prod = products_map.get(sku_id)
        inv = distributor_inventory_map.get(sku_id)
        if not prod or not inv or inv.available_stock_units <= 0:
            return None
        qty = min(max(prod.moq_units, default_qty), inv.available_stock_units)
        return CrossSellRecommendation(
            sku_id=prod.sku_id,
            brand=prod.brand,
            product_name=prod.product_name,
            pack_size=prod.pack_size,
            selling_unit=prod.selling_unit,
            distributor_billing_price_inr=prod.distributor_billing_price_inr,
            mrp_inr=prod.mrp_inr,
            available_stock_units=inv.available_stock_units,
            stock_status=inv.stock_status,
            recommended_qty=qty,
            strategy=strategy,
            pitch_rationale=rationale,
        )

    tag_lower = cross_sell_tag.strip().lower()
    candidate_plan: list[tuple[str, str, int]] = []

    if "200 ml to 500 ml" in tag_lower or "trade-up" in tag_lower:
        candidate_plan = [
            (
                "P001",
                "High-margin pack trade-up from Parachute 200 ml to faster-moving 500 ml bottle.",
                6,
            ),
            ("P003", "Pack trade-up to Parachute 1 litre value pack.", 3),
        ]
    elif "saffola gold" in tag_lower:
        candidate_plan = [
            (
                "P006",
                "Regular Saffola Gold demand — 1-litre pack offers quick shelf velocity.",
                6,
            ),
            ("P007", "Saffola Gold 5-litre family pack for higher basket value.", 2),
        ]
    elif "saffola oats" in tag_lower:
        candidate_plan = [
            ("P009", "Healthy breakfast foods expansion with Saffola Oats 500 g.", 5),
            ("P011", "Low-ticket trial pack: Saffola Masala Oats 40 g sachets (MRP ₹20).", 10),
            ("P010", "Saffola Oats 1 kg family pack.", 3),
        ]
    elif "livon" in tag_lower or "set wet" in tag_lower or "personal care" in tag_lower:
        candidate_plan = [
            ("P012", "Personal care assortment expansion with Livon Serum 100 ml.", 4),
            ("P013", "Accessible pack size: Livon Serum 50 ml.", 6),
            ("P014", "High-demand grooming SKU: Set Wet Hair Gel 250 g.", 5),
            ("P015", "Set Wet Deodorant 150 ml personal care cross-sell.", 4),
        ]

    # Prefer candidates not already in the top replenishment prompt
    for sku_id, rationale, qty in candidate_plan:
        if sku_id in top_replenishment_skus:
            continue
        rec = _make_rec(sku_id, "Cross_Sell_Opportunity", rationale, qty)
        if rec:
            return rec

    # Fallback: even if in top replenishment, try any candidate in stock
    for sku_id, rationale, qty in candidate_plan:
        rec = _make_rec(sku_id, "Cross_Sell_Opportunity", rationale, qty)
        if rec:
            return rec

    # Secondary Strategy: Dormant Preferred Brand Reactivation (32 retailers in dataset!)
    for brand in dormant_brands:
        brand_skus = [
            p
            for p in products_map.values()
            if p.brand.lower() == brand.lower() and p.sku_id not in history_sku_ids
        ]
        brand_skus.sort(
            key=lambda p: (
                -(distributor_inventory_map[p.sku_id].available_stock_units
                  if p.sku_id in distributor_inventory_map
                  else 0),
                p.distributor_billing_price_inr,
            )
        )
        for prod in brand_skus:
            rec = _make_rec(
                prod.sku_id,
                "Dormant_Preferred_Brand",
                f"Retailer prefers {brand} but has no recent order — natural reactivation offer.",
                default_qty=4,
            )
            if rec:
                return rec

    return None


def build_pre_call_brief(
    db: Session,
    retailer_id: str,
    current_time_ist: time | None = None,
) -> PreCallBrief:
    """Compute the full deterministic Pre-Call Intelligence Brief for a single retailer."""
    retailer = db.scalar(
        select(Retailer)
        .options(
            selectinload(Retailer.preference),
            selectinload(Retailer.purchase_history).selectinload(PurchaseHistory.product),
        )
        .where(Retailer.retailer_id == retailer_id)
    )
    if retailer is None or retailer.preference is None:
        raise ValueError(f"Retailer '{retailer_id}' not found or missing preferences.")

    pref = retailer.preference
    products = db.scalars(select(Product)).all()
    products_map = {p.sku_id: p for p in products}

    dist_inv_rows = db.scalars(
        select(DistributorInventory).where(
            DistributorInventory.distributor_id == retailer.distributor_id
        )
    ).all()
    dist_inv_map = {inv.sku_id: inv for inv in dist_inv_rows}

    preferred_brands = [b.strip() for b in pref.preferred_brands.split(",") if b.strip()]
    history_brands = {h.product.brand for h in retailer.purchase_history if h.product}
    dormant_brands = [b for b in preferred_brands if b not in history_brands]
    history_sku_ids = {h.sku_id for h in retailer.purchase_history}

    replenishments: list[tuple[float, ReplenishmentRecommendation]] = []
    oos_history: list[OutOfStockHistoryItem] = []
    max_overdue_ratio = 0.0

    for h in retailer.purchase_history:
        prod = products_map[h.sku_id]
        inv = dist_inv_map.get(h.sku_id)
        avail_stock = inv.available_stock_units if inv else 0
        stock_status = inv.stock_status if inv else "Out of stock"
        overdue_ratio = round(h.days_since_last_order / max(1, pref.purchase_frequency_days), 2)
        max_overdue_ratio = max(max_overdue_ratio, overdue_ratio)

        if avail_stock <= 0:
            oos_history.append(
                OutOfStockHistoryItem(
                    sku_id=prod.sku_id,
                    product_name=prod.product_name,
                    pack_size=prod.pack_size,
                    last_order_qty=h.last_order_quantity_units,
                    days_since_last_order=h.days_since_last_order,
                    substitutes=find_in_stock_substitutes(prod, dist_inv_map, products_map),
                )
            )
            continue

        rec_qty = compute_recommended_quantity(
            last_order_qty=h.last_order_quantity_units,
            previous_order_qty=h.previous_order_quantity_units,
            avg_monthly_qty=h.average_monthly_quantity_units,
            purchase_frequency_days=pref.purchase_frequency_days,
            available_stock_units=avail_stock,
            moq_units=prod.moq_units,
        )
        est_value = round(rec_qty * prod.distributor_billing_price_inr, 2)
        rank_score = overdue_ratio * h.average_monthly_quantity_units * prod.distributor_billing_price_inr

        replenishments.append(
            (
                rank_score,
                ReplenishmentRecommendation(
                    sku_id=prod.sku_id,
                    brand=prod.brand,
                    product_name=prod.product_name,
                    pack_size=prod.pack_size,
                    category=prod.category,
                    selling_unit=prod.selling_unit,
                    mrp_inr=prod.mrp_inr,
                    distributor_billing_price_inr=prod.distributor_billing_price_inr,
                    last_order_qty=h.last_order_quantity_units,
                    previous_order_qty=h.previous_order_quantity_units,
                    avg_monthly_qty=h.average_monthly_quantity_units,
                    days_since_last_order=h.days_since_last_order,
                    overdue_ratio=overdue_ratio,
                    recommended_qty=rec_qty,
                    available_stock_units=avail_stock,
                    stock_status=stock_status,
                    estimated_line_value_inr=est_value,
                ),
            )
        )

    replenishments.sort(key=lambda pair: pair[0], reverse=True)
    top_replenishments = [rec for _, rec in replenishments[:3]]

    cross_sell_rec = _pick_cross_sell(
        cross_sell_tag=pref.cross_sell_opportunity,
        dormant_brands=dormant_brands,
        history_sku_ids=history_sku_ids,
        top_replenishment_skus={r.sku_id for r in top_replenishments},
        distributor_inventory_map=dist_inv_map,
        products_map=products_map,
    )

    # Priority Score Calculation (0 - 100)
    urgency_score = round(min(100.0, (max_overdue_ratio / 2.5) * 100.0), 1)
    seg_w = SEGMENT_WEIGHTS.get(retailer.retailer_segment, 0.5)
    value_norm = min(1.0, pref.typical_order_value_inr / 18000.0)
    value_score = round((0.6 * value_norm + 0.4 * seg_w) * 100.0, 1)
    assortment_gap_score = (
        85.0
        if cross_sell_rec and cross_sell_rec.strategy == "Cross_Sell_Opportunity"
        else 70.0
        if cross_sell_rec
        else 25.0
    )
    priority_score = round(
        0.50 * urgency_score + 0.30 * value_score + 0.20 * assortment_gap_score, 1
    )

    in_window = is_within_calling_window(pref.preferred_calling_window, current_time_ist)
    if pref.do_not_call_flag:
        eligibility = CallEligibility(
            eligible_to_call=False,
            dnc_blocked=True,
            within_preferred_window=in_window,
            preferred_calling_window=pref.preferred_calling_window,
            priority_score=0.0,
            urgency_score=urgency_score,
            value_score=value_score,
            assortment_gap_score=assortment_gap_score,
            reason="Blocked: Do_Not_Call_Flag is set to Yes.",
        )
    else:
        reason = (
            f"Eligible & inside preferred window ({pref.preferred_calling_window})."
            if in_window
            else f"Eligible for scheduled queue during {pref.preferred_calling_window} IST."
        )
        eligibility = CallEligibility(
            eligible_to_call=True,
            dnc_blocked=False,
            within_preferred_window=in_window,
            preferred_calling_window=pref.preferred_calling_window,
            priority_score=priority_score,
            urgency_score=urgency_score,
            value_score=value_score,
            assortment_gap_score=assortment_gap_score,
            reason=reason,
        )

    return PreCallBrief(
        retailer_id=retailer.retailer_id,
        retailer_name=retailer.retailer_name,
        city=retailer.city,
        state=retailer.state,
        preferred_language=retailer.preferred_language,
        outlet_type=retailer.outlet_type,
        retailer_segment=retailer.retailer_segment,
        distributor_id=retailer.distributor_id,
        synthetic_contact_id=retailer.synthetic_contact_id,
        estimated_monthly_sales_inr=retailer.estimated_monthly_sales_inr,
        purchase_frequency_days=pref.purchase_frequency_days,
        typical_order_value_inr=pref.typical_order_value_inr,
        preferred_brands=preferred_brands,
        dormant_preferred_brands=dormant_brands,
        cross_sell_tag=pref.cross_sell_opportunity,
        do_not_call_flag=pref.do_not_call_flag,
        eligibility=eligibility,
        top_replenishments=top_replenishments,
        cross_sell_recommendation=cross_sell_rec,
        out_of_stock_history=oos_history,
        escalation_triggers=ESCALATION_RULES,
    )


def get_prioritized_call_queue(
    db: Session,
    current_time_ist: time | None = None,
    include_dnc: bool = False,
    only_in_window: bool = False,
) -> list[PreCallBrief]:
    """Rank all 100 retailers by outbound call priority for the Operations Console."""
    retailer_ids = db.scalars(select(Retailer.retailer_id).order_by(Retailer.retailer_id)).all()
    briefs: list[PreCallBrief] = []
    for rid in retailer_ids:
        brief = build_pre_call_brief(db, rid, current_time_ist=current_time_ist)
        if not include_dnc and brief.do_not_call_flag:
            continue
        if only_in_window and not brief.eligibility.within_preferred_window:
            continue
        briefs.append(brief)
    briefs.sort(
        key=lambda b: (
            not b.do_not_call_flag,
            b.eligibility.within_preferred_window,
            b.eligibility.priority_score,
        ),
        reverse=True,
    )
    return briefs
