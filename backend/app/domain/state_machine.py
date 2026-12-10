"""Deterministic Call & Order State Machine + Cart Manager.

Owns all business state transitions for an active call session:
- Identity verification lock (CS15 privacy protection)
- Active language tracking & mid-call language switches (CS05)
- Inventory-validated cart mutations & quantity edits (CS03, CS04, CS07, CS11, CS13)
- Mandatory readback-before-confirmation lock (CS17)
- Atomic order persistence + distributor stock decrement + OMS payload generation
- First-class non-order outcomes (callbacks, complaints/escalations, DNC opt-out, market insights)
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    CallbackTask,
    CallSessionLog,
    DistributorInventory,
    EscalationTicket,
    MarketInsight,
    Order,
    OrderItem,
    Product,
    Retailer,
    RetailerPreference,
    compute_stock_status,
)
from app.domain import guardrails
from app.domain.intelligence import build_pre_call_brief, find_in_stock_substitutes
from app.domain.schemas import CartItem, CartSummary, PreCallBrief, ToolExecutionResult
from app.integrations.oms import build_oms_order_payload, dispatch_to_distributor_oms

IdentityStatus = Literal["UNVERIFIED", "VERIFIED", "WRONG_PERSON"]
CallOutcome = Literal[
    "IN_PROGRESS",
    "BLOCKED_DNC",
    "WRONG_RETAILER",
    "ORDER_CONFIRMED",
    "CALLBACK_SCHEDULED",
    "ESCALATED_TO_HUMAN",
    "DO_NOT_CALL",
    "NOT_INTERESTED",
    "MARKET_INSIGHT_CAPTURED",
]


@dataclass
class CallSessionState:
    """In-memory deterministic state for one active telecalling session."""

    session_id: str
    retailer_id: str
    distributor_id: str
    voice_mode: str
    active_language: str
    scenario_id: str | None = None
    language_history: list[str] = field(default_factory=list)
    identity_status: IdentityStatus = "UNVERIFIED"
    cart: dict[str, CartItem] = field(default_factory=dict)
    readback_completed: bool = False
    confirmed_order_id: str | None = None
    confirmed_oms_payload: dict[str, Any] | None = None
    cross_sell_pitched: bool = False
    consecutive_unclear_turns: int = 0
    outcome: CallOutcome = "IN_PROGRESS"
    transcript: list[dict[str, Any]] = field(default_factory=list)
    tool_audit: list[dict[str, Any]] = field(default_factory=list)
    callbacks_created: list[str] = field(default_factory=list)
    escalations_created: list[str] = field(default_factory=list)
    insights_created: list[str] = field(default_factory=list)

    def cart_summary(self) -> CartSummary:
        items = list(self.cart.values())
        total_units = sum(i.quantity_units for i in items)
        total_val = round(sum(i.line_total_inr for i in items), 2)
        return CartSummary(
            retailer_id=self.retailer_id,
            distributor_id=self.distributor_id,
            items=items,
            total_units=total_units,
            total_order_value_inr=total_val,
            readback_completed=self.readback_completed,
            confirmed=self.confirmed_order_id is not None,
            order_id=self.confirmed_order_id,
        )


class OrderStateMachine:
    """Transactional controller bridging CallSessionState, Policy Guardrails, and SQLite/Postgres."""

    def __init__(
        self,
        db: Session,
        retailer_id: str,
        voice_mode: str = "simulator",
        scenario_id: str | None = None,
        session_id: str | None = None,
        allow_dnc_override: bool = False,
    ) -> None:
        self.db = db
        self.brief: PreCallBrief = build_pre_call_brief(db, retailer_id)
        self.retailer: Retailer = db.get(Retailer, retailer_id)  # type: ignore[assignment]
        self.state = CallSessionState(
            session_id=session_id or f"CALL-{uuid.uuid4().hex[:10].upper()}",
            retailer_id=self.retailer.retailer_id,
            distributor_id=self.retailer.distributor_id,
            voice_mode=voice_mode,
            active_language=self.retailer.preferred_language,
            scenario_id=scenario_id,
            language_history=[self.retailer.preferred_language],
        )
        if self.brief.do_not_call_flag and not allow_dnc_override:
            self.state.outcome = "BLOCKED_DNC"

        self._persist_session_log()

    def _record_tool(self, result: ToolExecutionResult, args: dict[str, Any]) -> ToolExecutionResult:
        self.state.tool_audit.append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tool": result.tool_name,
                "args": args,
                "ok": result.ok,
                "code": result.code,
                "guardrail": result.guardrail_triggered,
                "message": result.message,
            }
        )
        self._persist_session_log()
        return result

    def add_transcript_turn(
        self,
        speaker: Literal["agent", "retailer", "system"],
        text: str,
        language: str | None = None,
        asr_confidence: float | None = None,
    ) -> dict[str, Any]:
        if language and language != self.state.active_language:
            self.state.active_language = language
            if language not in self.state.language_history:
                self.state.language_history.append(language)

        turn = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "speaker": speaker,
            "text": text,
            "language": self.state.active_language,
            "asr_confidence": asr_confidence,
        }
        self.state.transcript.append(turn)
        self._persist_session_log()
        return turn

    def _persist_session_log(self, ended: bool = False) -> None:
        log = self.db.get(CallSessionLog, self.state.session_id)
        if log is None:
            log = CallSessionLog(
                session_id=self.state.session_id,
                retailer_id=self.state.retailer_id,
                voice_mode=self.state.voice_mode,
                scenario_id=self.state.scenario_id,
                active_language=self.state.active_language,
                outcome=self.state.outcome,
                transcript_json=json.dumps(self.state.transcript),
                tool_audit_json=json.dumps(self.state.tool_audit),
            )
            self.db.add(log)
        else:
            log.active_language = self.state.active_language
            log.outcome = self.state.outcome
            log.transcript_json = json.dumps(self.state.transcript)
            log.tool_audit_json = json.dumps(self.state.tool_audit)
            if ended:
                log.ended_at = datetime.now(timezone.utc)
        self.db.commit()

    def _check_call_active_and_verified(self, tool_name: str, args: dict[str, Any]) -> ToolExecutionResult | None:
        if self.state.outcome in {"BLOCKED_DNC", "DO_NOT_CALL"}:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name=tool_name,
                    ok=False,
                    code="BLOCKED_DNC",
                    guardrail_triggered="DNC_PRECALL_GATE",
                    message=(
                        f"Retailer {self.state.retailer_id} has Do_Not_Call_Flag=Yes. "
                        "Outbound engagement is blocked."
                    ),
                ),
                args,
            )
        if self.state.identity_status == "WRONG_PERSON":
            return self._record_tool(
                ToolExecutionResult(
                    tool_name=tool_name,
                    ok=False,
                    code="WRONG_RETAILER_PRIVACY_LOCK",
                    guardrail_triggered="CS15_WRONG_RETAILER",
                    message=(
                        "Caller is NOT the named retailer. Privacy lock engaged — do NOT disclose "
                        "any purchase history, order values, or account data. Apologize and end call."
                    ),
                ),
                args,
            )
        if self.state.identity_status != "VERIFIED":
            return self._record_tool(
                ToolExecutionResult(
                    tool_name=tool_name,
                    ok=False,
                    code="IDENTITY_UNVERIFIED",
                    guardrail_triggered="CS15_PRIVACY_VERIFICATION",
                    message=(
                        f"Verify that you are speaking with '{self.retailer.retailer_name}' "
                        f"in {self.retailer.city} via verify_retailer_identity() before accessing "
                        "history or capturing an order."
                    ),
                ),
                args,
            )
        return None

    # ------------------------------------------------------------------
    # Tool 1: verify_retailer_identity (CS15 privacy protection)
    # ------------------------------------------------------------------
    def verify_retailer_identity(self, is_correct_retailer: bool, notes: str = "") -> ToolExecutionResult:
        args = {"is_correct_retailer": is_correct_retailer, "notes": notes}
        if self.state.outcome == "BLOCKED_DNC":
            return self._check_call_active_and_verified("verify_retailer_identity", args)  # type: ignore[return-value]

        if is_correct_retailer:
            self.state.identity_status = "VERIFIED"
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="verify_retailer_identity",
                    ok=True,
                    code="IDENTITY_VERIFIED",
                    message=f"Verified retailer {self.retailer.retailer_name} ({self.retailer.city}).",
                    data={
                        "retailer_id": self.retailer.retailer_id,
                        "retailer_name": self.retailer.retailer_name,
                        "city": self.retailer.city,
                        "distributor_id": self.retailer.distributor_id,
                        "top_replenishments": [
                            r.model_dump() for r in self.brief.top_replenishments
                        ],
                        "cross_sell_recommendation": (
                            self.brief.cross_sell_recommendation.model_dump()
                            if self.brief.cross_sell_recommendation
                            else None
                        ),
                    },
                ),
                args,
            )

        self.state.identity_status = "WRONG_PERSON"
        self.state.outcome = "WRONG_RETAILER"
        self.state.cart.clear()
        self._persist_session_log(ended=True)
        return self._record_tool(
            ToolExecutionResult(
                tool_name="verify_retailer_identity",
                ok=True,
                code="WRONG_RETAILER",
                guardrail_triggered="CS15_WRONG_RETAILER",
                message=(
                    "Wrong person reached. Do NOT disclose any purchase history or retailer details. "
                    "Apologize politely and end the call."
                ),
                data={"privacy_lock": True, "outcome": "WRONG_RETAILER"},
            ),
            args,
        )

    # ------------------------------------------------------------------
    # Tool 2: search_catalog (handles CS12 SKU ambiguity cleanly)
    # ------------------------------------------------------------------
    def search_catalog(self, query: str) -> ToolExecutionResult:
        args = {"query": query}
        products = self.db.scalars(select(Product)).all()
        inv_rows = self.db.scalars(
            select(DistributorInventory).where(
                DistributorInventory.distributor_id == self.state.distributor_id
            )
        ).all()
        inv_map = {i.sku_id: i for i in inv_rows}

        q = query.strip().lower()
        tokens = [t for t in q.replace("-", " ").split() if t]

        # Handle colloquial size hints like "small bottle" / "chhota" / "large" / "bada"
        size_hint_small = any(w in q for w in ("small", "chhota", "chota", "mini"))
        size_hint_large = any(w in q for w in ("large", "bada", "big", "family"))
        clean_tokens = [
            t
            for t in tokens
            if t not in {"small", "chhota", "chota", "mini", "bottle", "pack", "large", "bada", "big", "oil"}
        ]

        matches: list[dict[str, Any]] = []
        exact_matches: list[dict[str, Any]] = []
        for p in products:
            haystack = f"{p.sku_id} {p.brand} {p.product_name} {p.pack_size} {p.category}".lower()
            exact_label = f"{p.product_name} {p.pack_size}".lower()
            if q == p.sku_id.lower() or q == exact_label:
                inv = inv_map.get(p.sku_id)
                exact_matches.append(
                    {
                        "sku_id": p.sku_id,
                        "brand": p.brand,
                        "product_name": p.product_name,
                        "pack_size": p.pack_size,
                        "category": p.category,
                        "selling_unit": p.selling_unit,
                        "mrp_inr": p.mrp_inr,
                        "distributor_billing_price_inr": p.distributor_billing_price_inr,
                        "available_stock_units": inv.available_stock_units if inv else 0,
                        "stock_status": inv.stock_status if inv else "Out of stock",
                    }
                )
            if q == p.sku_id.lower() or all(tok in haystack for tok in clean_tokens):
                if size_hint_small and not any(
                    sz in p.pack_size.lower() for sz in ("200 ml", "100 g", "50 ml", "40 g")
                ):
                    continue
                if size_hint_large and not any(
                    sz in p.pack_size.lower() for sz in ("1 litre", "5 litre", "1 kg", "500 ml")
                ):
                    continue
                inv = inv_map.get(p.sku_id)
                matches.append(
                    {
                        "sku_id": p.sku_id,
                        "brand": p.brand,
                        "product_name": p.product_name,
                        "pack_size": p.pack_size,
                        "category": p.category,
                        "selling_unit": p.selling_unit,
                        "mrp_inr": p.mrp_inr,
                        "distributor_billing_price_inr": p.distributor_billing_price_inr,
                        "available_stock_units": inv.available_stock_units if inv else 0,
                        "stock_status": inv.stock_status if inv else "Out of stock",
                    }
                )

        if len(exact_matches) == 1:
            matches = exact_matches

        if not matches:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="search_catalog",
                    ok=False,
                    code="NO_SKU_MATCH",
                    message=f"No Marico SKU matched '{query}'. Ask the retailer to clarify brand/product.",
                    data={"matches": []},
                ),
                args,
            )

        if len(matches) > 1:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="search_catalog",
                    ok=True,
                    code="AMBIGUOUS_SKU",
                    guardrail_triggered="CS12_SKU_AMBIGUITY",
                    message=(
                        f"Multiple SKUs ({len(matches)}) match '{query}'. "
                        "Clarify the exact variant and pack size with the retailer before adding to cart."
                    ),
                    data={"ambiguous": True, "matches": matches},
                ),
                args,
            )

        return self._record_tool(
            ToolExecutionResult(
                tool_name="search_catalog",
                ok=True,
                code="OK",
                message=f"Matched exact SKU {matches[0]['sku_id']} ({matches[0]['product_name']} {matches[0]['pack_size']}).",
                data={"ambiguous": False, "matches": matches},
            ),
            args,
        )

    # ------------------------------------------------------------------
    # Tool 3: check_inventory (CS03 out-of-stock + automatic substitutes)
    # ------------------------------------------------------------------
    def check_inventory(self, sku_id: str) -> ToolExecutionResult:
        args = {"sku_id": sku_id}
        product = self.db.get(Product, sku_id.strip().upper())
        if product is None:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="check_inventory",
                    ok=False,
                    code="INVALID_SKU",
                    message=f"SKU '{sku_id}' does not exist in Product_Master.",
                ),
                args,
            )

        inv_rows = self.db.scalars(
            select(DistributorInventory).where(
                DistributorInventory.distributor_id == self.state.distributor_id
            )
        ).all()
        inv_map = {i.sku_id: i for i in inv_rows}
        inv = inv_map.get(product.sku_id)
        avail = inv.available_stock_units if inv else 0
        status = inv.stock_status if inv else "Out of stock"

        if avail <= 0:
            products_map = {p.sku_id: p for p in self.db.scalars(select(Product)).all()}
            subs = find_in_stock_substitutes(product, inv_map, products_map, limit=2)
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="check_inventory",
                    ok=False,
                    code="OUT_OF_STOCK",
                    guardrail_triggered="CS03_OUT_OF_STOCK",
                    message=(
                        f"{product.product_name} ({product.pack_size}) is OUT OF STOCK at "
                        f"distributor {self.state.distributor_id}. Offer an in-stock alternative politely."
                    ),
                    data={
                        "sku_id": product.sku_id,
                        "distributor_id": self.state.distributor_id,
                        "available_stock_units": 0,
                        "stock_status": "Out of stock",
                        "substitutes": [s.model_dump() for s in subs],
                    },
                ),
                args,
            )

        return self._record_tool(
            ToolExecutionResult(
                tool_name="check_inventory",
                ok=True,
                code="OK",
                message=(
                    f"{product.product_name} ({product.pack_size}) has {avail} {product.selling_unit}(s) "
                    f"({status}) at distributor {self.state.distributor_id}. "
                    f"Billing price: ₹{product.distributor_billing_price_inr:.0f} (MRP ₹{product.mrp_inr:.0f})."
                ),
                data={
                    "sku_id": product.sku_id,
                    "product_name": product.product_name,
                    "pack_size": product.pack_size,
                    "selling_unit": product.selling_unit,
                    "distributor_id": self.state.distributor_id,
                    "available_stock_units": avail,
                    "stock_status": status,
                    "distributor_billing_price_inr": product.distributor_billing_price_inr,
                    "mrp_inr": product.mrp_inr,
                },
            ),
            args,
        )

    # ------------------------------------------------------------------
    # Tool 4: add_or_update_cart_item (CS01, CS03, CS04, CS07, CS08, CS11, CS13, CS14, CS17)
    # ------------------------------------------------------------------
    def add_or_update_cart_item(
        self,
        sku_id: str,
        quantity: int | float | str | None,
        unit_expression: str | None = None,
        is_cross_sell: bool = False,
        requested_discount_pct: float = 0.0,
        asr_confidence: float | None = None,
    ) -> ToolExecutionResult:
        args = {
            "sku_id": sku_id,
            "quantity": quantity,
            "unit_expression": unit_expression,
            "is_cross_sell": is_cross_sell,
            "requested_discount_pct": requested_discount_pct,
            "asr_confidence": asr_confidence,
        }
        blocked = self._check_call_active_and_verified("add_or_update_cart_item", args)
        if blocked:
            return blocked

        if self.state.confirmed_order_id:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="add_or_update_cart_item",
                    ok=False,
                    code="ORDER_ALREADY_FINALIZED",
                    message=f"Order {self.state.confirmed_order_id} is already confirmed.",
                ),
                args,
            )

        # 1. ASR clarity guardrail (CS18)
        asr_verdict = guardrails.check_asr_confidence(asr_confidence)
        if not asr_verdict.allowed:
            self.state.consecutive_unclear_turns += 1
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="add_or_update_cart_item",
                    ok=False,
                    code=asr_verdict.code,
                    guardrail_triggered=asr_verdict.guardrail_name,
                    message=asr_verdict.message,
                    data={"consecutive_unclear_turns": self.state.consecutive_unclear_turns},
                ),
                args,
            )
        self.state.consecutive_unclear_turns = 0

        # 2. Unauthorized discount guardrail (CS08)
        disc_verdict = guardrails.check_discount_guardrail(requested_discount_pct)
        if not disc_verdict.allowed:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="add_or_update_cart_item",
                    ok=False,
                    code=disc_verdict.code,
                    guardrail_triggered=disc_verdict.guardrail_name,
                    message=disc_verdict.message,
                ),
                args,
            )

        # 3. Validate SKU existence
        product = self.db.get(Product, sku_id.strip().upper())
        if product is None:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="add_or_update_cart_item",
                    ok=False,
                    code="INVALID_SKU",
                    message=f"SKU '{sku_id}' not found. Call search_catalog() first.",
                ),
                args,
            )

        # 4. Box vs piece / unit guardrail (CS07)
        unit_verdict = guardrails.validate_unit_expression(unit_expression, product)
        if not unit_verdict.allowed:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="add_or_update_cart_item",
                    ok=False,
                    code=unit_verdict.code,
                    guardrail_triggered=unit_verdict.guardrail_name,
                    message=unit_verdict.message,
                    data={"selling_unit": product.selling_unit, "pack_size": product.pack_size},
                ),
                args,
            )

        # 5. Ambiguous quantity guardrail (CS11)
        qty_verdict = guardrails.validate_quantity_input(quantity, moq_units=product.moq_units)
        if not qty_verdict.allowed:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="add_or_update_cart_item",
                    ok=False,
                    code=qty_verdict.code,
                    guardrail_triggered=qty_verdict.guardrail_name,
                    message=qty_verdict.message,
                ),
                args,
            )
        qty_int = int(quantity)  # type: ignore[arg-type]

        # 6. Inventory check & cap guardrail (CS03 & CS13)
        inv_rows = self.db.scalars(
            select(DistributorInventory).where(
                DistributorInventory.distributor_id == self.state.distributor_id
            )
        ).all()
        inv_map = {i.sku_id: i for i in inv_rows}
        inv = inv_map.get(product.sku_id)
        avail = inv.available_stock_units if inv else 0

        stock_verdict = guardrails.validate_stock_availability(qty_int, avail, product)
        if not stock_verdict.allowed:
            extra: dict[str, Any] = {
                "sku_id": product.sku_id,
                "requested_qty": qty_int,
                "available_stock_units": avail,
            }
            if avail <= 0:
                products_map = {p.sku_id: p for p in self.db.scalars(select(Product)).all()}
                extra["substitutes"] = [
                    s.model_dump()
                    for s in find_in_stock_substitutes(product, inv_map, products_map, limit=2)
                ]
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="add_or_update_cart_item",
                    ok=False,
                    code=stock_verdict.code,
                    guardrail_triggered=stock_verdict.guardrail_name,
                    message=stock_verdict.message,
                    data=extra,
                ),
                args,
            )

        # 7. Mutate cart cleanly (replaces qty on CS04/CS17 edits) & invalidate previous readback
        prev_qty = self.state.cart[product.sku_id].quantity_units if product.sku_id in self.state.cart else None
        line_total = round(qty_int * product.distributor_billing_price_inr, 2)
        self.state.cart[product.sku_id] = CartItem(
            sku_id=product.sku_id,
            brand=product.brand,
            product_name=product.product_name,
            pack_size=product.pack_size,
            selling_unit=product.selling_unit,
            quantity_units=qty_int,
            unit_billing_price_inr=product.distributor_billing_price_inr,
            mrp_inr=product.mrp_inr,
            line_total_inr=line_total,
            available_stock_units=avail,
            is_cross_sell=is_cross_sell,
        )
        self.state.readback_completed = False  # Forces fresh readback before final confirmation (CS04/CS17)
        if is_cross_sell:
            self.state.cross_sell_pitched = True

        action_word = f"Updated ({prev_qty} -> {qty_int})" if prev_qty is not None else f"Added ({qty_int})"
        return self._record_tool(
            ToolExecutionResult(
                tool_name="add_or_update_cart_item",
                ok=True,
                code="CART_UPDATED",
                message=(
                    f"{action_word} {product.product_name} {product.pack_size} "
                    f"@ ₹{product.distributor_billing_price_inr:.0f} = ₹{line_total:.0f}."
                ),
                data={"cart": self.state.cart_summary().model_dump()},
            ),
            args,
        )

    # ------------------------------------------------------------------
    # Tool 5: remove_cart_item
    # ------------------------------------------------------------------
    def remove_cart_item(self, sku_id: str) -> ToolExecutionResult:
        args = {"sku_id": sku_id}
        blocked = self._check_call_active_and_verified("remove_cart_item", args)
        if blocked:
            return blocked

        key = sku_id.strip().upper()
        if key not in self.state.cart:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="remove_cart_item",
                    ok=False,
                    code="ITEM_NOT_IN_CART",
                    message=f"SKU '{key}' is not currently in the cart.",
                ),
                args,
            )

        removed = self.state.cart.pop(key)
        self.state.readback_completed = False
        return self._record_tool(
            ToolExecutionResult(
                tool_name="remove_cart_item",
                ok=True,
                code="CART_ITEM_REMOVED",
                message=f"Removed {removed.product_name} ({removed.pack_size}) from cart.",
                data={"cart": self.state.cart_summary().model_dump()},
            ),
            args,
        )

    # ------------------------------------------------------------------
    # Tool 6: get_order_summary (unlocks explicit confirmation after readback)
    # ------------------------------------------------------------------
    def get_order_summary(self) -> ToolExecutionResult:
        args: dict[str, Any] = {}
        blocked = self._check_call_active_and_verified("get_order_summary", args)
        if blocked:
            return blocked

        summary = self.state.cart_summary()
        if not summary.items:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="get_order_summary",
                    ok=False,
                    code="EMPTY_CART",
                    message="Cart is currently empty. Capture at least one validated SKU first.",
                ),
                args,
            )

        self.state.readback_completed = True
        summary = self.state.cart_summary()
        readback_lines = [
            f"{i.product_name} {i.pack_size}: {i.quantity_units} {i.selling_unit}(s) @ ₹{i.unit_billing_price_inr:.0f} = ₹{i.line_total_inr:.0f}"
            for i in summary.items
        ]
        return self._record_tool(
            ToolExecutionResult(
                tool_name="get_order_summary",
                ok=True,
                code="READY_FOR_CONFIRMATION",
                message=(
                    "Read back this complete summary and obtain explicit verbal confirmation before placing order: "
                    + "; ".join(readback_lines)
                    + f". Total: {summary.total_units} units, ₹{summary.total_order_value_inr:.0f} (Distributor Billing Price)."
                ),
                data={"cart": summary.model_dump(), "readback_lines": readback_lines},
            ),
            args,
        )

    # ------------------------------------------------------------------
    # Tool 7: confirm_and_submit_order (requires readback + explicit verbal confirmation)
    # ------------------------------------------------------------------
    def confirm_and_submit_order(self, explicit_verbal_confirmation: bool) -> ToolExecutionResult:
        args = {"explicit_verbal_confirmation": explicit_verbal_confirmation}
        blocked = self._check_call_active_and_verified("confirm_and_submit_order", args)
        if blocked:
            return blocked

        # Idempotency guard: prevent duplicate OMS orders if LLM invokes confirm multiple times in one call
        if self.state.confirmed_order_id:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="confirm_and_submit_order",
                    ok=True,
                    code="ORDER_ALREADY_CONFIRMED",
                    guardrail_triggered="IDEMPOTENT_ORDER_GUARD",
                    message=(
                        f"Order {self.state.confirmed_order_id} is already confirmed and dispatched "
                        "to the distributor OMS. Do not submit again; thank the retailer and close politely."
                    ),
                    data={"oms_order": self.state.confirmed_oms_payload},
                ),
                args,
            )

        existing_order = self.db.scalar(
            select(Order).where(Order.session_id == self.state.session_id)
        )
        if existing_order is not None:
            self.state.confirmed_order_id = existing_order.order_id
            self.state.confirmed_oms_payload = json.loads(existing_order.oms_payload_json)
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="confirm_and_submit_order",
                    ok=True,
                    code="ORDER_ALREADY_CONFIRMED",
                    guardrail_triggered="IDEMPOTENT_ORDER_GUARD",
                    message=f"Order {existing_order.order_id} already exists for this call session.",
                    data={"oms_order": self.state.confirmed_oms_payload},
                ),
                args,
            )

        if not self.state.cart:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="confirm_and_submit_order",
                    ok=False,
                    code="EMPTY_CART",
                    message="Cannot confirm an empty order.",
                ),
                args,
            )

        if not self.state.readback_completed:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="confirm_and_submit_order",
                    ok=False,
                    code="NEEDS_READBACK",
                    guardrail_triggered="CS17_MANDATORY_READBACK",
                    message=(
                        "Cart was modified or has not been read back yet. Call get_order_summary(), "
                        "read the complete order to the retailer, and get explicit confirmation first."
                    ),
                ),
                args,
            )

        if not explicit_verbal_confirmation:
            return self._record_tool(
                ToolExecutionResult(
                    tool_name="confirm_and_submit_order",
                    ok=False,
                    code="CONFIRMATION_REQUIRED",
                    guardrail_triggered="EXPLICIT_CONFIRMATION_GATE",
                    message="Explicit verbal confirmation from the retailer is mandatory before creating an order.",
                ),
                args,
            )

        # Re-verify live distributor inventory atomically right before commit
        items = list(self.state.cart.values())
        inv_records: dict[str, DistributorInventory] = {}
        for item in items:
            inv = self.db.scalar(
                select(DistributorInventory).where(
                    DistributorInventory.distributor_id == self.state.distributor_id,
                    DistributorInventory.sku_id == item.sku_id,
                )
            )
            if inv is None or inv.available_stock_units < item.quantity_units:
                avail = inv.available_stock_units if inv else 0
                return self._record_tool(
                    ToolExecutionResult(
                        tool_name="confirm_and_submit_order",
                        ok=False,
                        code="STOCK_CHANGED_CONCURRENTLY",
                        guardrail_triggered="CS13_ATOMIC_STOCK_CHECK",
                        message=(
                            f"Stock for {item.product_name} ({item.pack_size}) changed to {avail} units. "
                            "Cannot submit order exceeding stock."
                        ),
                    ),
                    args,
                )
            inv_records[item.sku_id] = inv

        order_id = f"ORD-{uuid.uuid4().hex[:8].upper()}"
        payload = build_oms_order_payload(order_id, self.state.session_id, self.retailer, items)
        oms_ack = dispatch_to_distributor_oms(payload)

        # Persist Order + OrderItems and decrement distributor inventory atomically
        order_row = Order(
            order_id=order_id,
            session_id=self.state.session_id,
            retailer_id=self.retailer.retailer_id,
            distributor_id=self.retailer.distributor_id,
            total_units=payload.total_units,
            total_order_value_inr=payload.total_order_value_inr,
            confirmation_status="CONFIRMED",
            oms_sync_status=oms_ack["oms_sync_status"],
            oms_payload_json=payload.model_dump_json(indent=2),
        )
        for item in items:
            order_row.items.append(
                OrderItem(
                    sku_id=item.sku_id,
                    product_name=item.product_name,
                    pack_size=item.pack_size,
                    selling_unit=item.selling_unit,
                    quantity_units=item.quantity_units,
                    unit_billing_price_inr=item.unit_billing_price_inr,
                    line_total_inr=item.line_total_inr,
                    is_cross_sell=item.is_cross_sell,
                )
            )
            inv = inv_records[item.sku_id]
            inv.available_stock_units -= item.quantity_units
            inv.stock_status = compute_stock_status(inv.available_stock_units)

        self.db.add(order_row)
        self.db.commit()

        self.state.confirmed_order_id = order_id
        self.state.confirmed_oms_payload = payload.model_dump(mode="json")
        self.state.outcome = "ORDER_CONFIRMED"
        self._persist_session_log(ended=True)

        return self._record_tool(
            ToolExecutionResult(
                tool_name="confirm_and_submit_order",
                ok=True,
                code="ORDER_CONFIRMED",
                message=(
                    f"Order {order_id} confirmed & dispatched to distributor {self.retailer.distributor_id} OMS "
                    f"({payload.total_units} units, ₹{payload.total_order_value_inr:.0f})."
                ),
                data={"oms_order": self.state.confirmed_oms_payload, "oms_ack": oms_ack},
            ),
            args,
        )

    # ------------------------------------------------------------------
    # Tool 8: schedule_callback (CS02 busy retailer / callback after refusal)
    # ------------------------------------------------------------------
    def schedule_callback(self, requested_time: str, reason: str) -> ToolExecutionResult:
        args = {"requested_time": requested_time, "reason": reason}
        cb_id = f"CB-{uuid.uuid4().hex[:8].upper()}"
        task = CallbackTask(
            callback_id=cb_id,
            session_id=self.state.session_id,
            retailer_id=self.retailer.retailer_id,
            requested_time=requested_time.strip() or self.brief.eligibility.preferred_calling_window,
            reason=reason.strip() or "Retailer requested callback",
            status="SCHEDULED",
        )
        self.db.add(task)
        self.db.commit()

        self.state.callbacks_created.append(cb_id)
        if self.state.outcome == "IN_PROGRESS":
            self.state.outcome = "CALLBACK_SCHEDULED"

        return self._record_tool(
            ToolExecutionResult(
                tool_name="schedule_callback",
                ok=True,
                code="CALLBACK_SCHEDULED",
                message=f"Callback {cb_id} scheduled for '{task.requested_time}'. Do not push an order now.",
                data={
                    "callback_id": cb_id,
                    "retailer_id": self.retailer.retailer_id,
                    "requested_time": task.requested_time,
                    "reason": task.reason,
                },
            ),
            args,
        )

    # ------------------------------------------------------------------
    # Tool 9: log_complaint_or_escalation (CS06 complaint, CS08 discount, CS10 human rep)
    # ------------------------------------------------------------------
    def log_complaint_or_escalation(
        self,
        category: str,
        summary: str,
        priority: str = "MEDIUM",
    ) -> ToolExecutionResult:
        args = {"category": category, "summary": summary, "priority": priority}
        ticket_id = f"ESC-{uuid.uuid4().hex[:8].upper()}"
        norm_priority = priority.upper() if priority.upper() in {"LOW", "MEDIUM", "HIGH"} else "MEDIUM"
        if "complaint" in category.lower() or "wrong" in summary.lower():
            norm_priority = "HIGH"

        ticket = EscalationTicket(
            ticket_id=ticket_id,
            session_id=self.state.session_id,
            retailer_id=self.retailer.retailer_id,
            distributor_id=self.retailer.distributor_id,
            category=category.strip().upper(),
            priority=norm_priority,
            summary=summary.strip(),
            status="OPEN",
        )
        self.db.add(ticket)
        self.db.commit()

        self.state.escalations_created.append(ticket_id)
        if self.state.outcome == "IN_PROGRESS":
            self.state.outcome = "ESCALATED_TO_HUMAN"

        return self._record_tool(
            ToolExecutionResult(
                tool_name="log_complaint_or_escalation",
                ok=True,
                code="ESCALATION_LOGGED",
                message=(
                    f"Escalation ticket {ticket_id} ({ticket.category}, priority={norm_priority}) "
                    f"created for distributor {self.retailer.distributor_id} human sales rep."
                ),
                data={
                    "ticket_id": ticket_id,
                    "category": ticket.category,
                    "priority": norm_priority,
                    "summary": ticket.summary,
                },
            ),
            args,
        )

    # ------------------------------------------------------------------
    # Tool 10: mark_do_not_call (CS16 consent withdrawal)
    # ------------------------------------------------------------------
    def mark_do_not_call(self, reason: str = "Retailer requested do not call") -> ToolExecutionResult:
        args = {"reason": reason}
        pref = self.db.get(RetailerPreference, self.retailer.retailer_id)
        if pref is not None:
            pref.do_not_call_flag = True
            self.db.commit()

        self.state.cart.clear()
        self.state.outcome = "DO_NOT_CALL"
        self._persist_session_log(ended=True)

        return self._record_tool(
            ToolExecutionResult(
                tool_name="mark_do_not_call",
                ok=True,
                code="DNC_RECORDED",
                guardrail_triggered="CS16_DNC_OPT_OUT",
                message=(
                    f"Do_Not_Call_Flag permanently set to Yes for {self.retailer.retailer_id}. "
                    "Acknowledge respectfully and close the call immediately."
                ),
                data={"retailer_id": self.retailer.retailer_id, "do_not_call_flag": True},
            ),
            args,
        )

    # ------------------------------------------------------------------
    # Tool 11: log_market_insight (CS19 competitor promotion / demand signal)
    # ------------------------------------------------------------------
    def log_market_insight(
        self,
        topic: str,
        details: str,
        competitor_name: str | None = None,
    ) -> ToolExecutionResult:
        args = {"topic": topic, "details": details, "competitor_name": competitor_name}
        insight_id = f"INS-{uuid.uuid4().hex[:8].upper()}"
        insight = MarketInsight(
            insight_id=insight_id,
            session_id=self.state.session_id,
            retailer_id=self.retailer.retailer_id,
            topic=topic.strip().upper(),
            competitor_name=competitor_name.strip() if competitor_name else None,
            details=details.strip(),
        )
        self.db.add(insight)
        self.db.commit()

        self.state.insights_created.append(insight_id)
        if self.state.outcome == "IN_PROGRESS":
            self.state.outcome = "MARKET_INSIGHT_CAPTURED"

        return self._record_tool(
            ToolExecutionResult(
                tool_name="log_market_insight",
                ok=True,
                code="INSIGHT_RECORDED",
                message=f"Market insight {insight_id} recorded without forcing an order.",
                data={
                    "insight_id": insight_id,
                    "topic": insight.topic,
                    "competitor_name": insight.competitor_name,
                    "details": insight.details,
                },
            ),
            args,
        )

    def close_call(self, outcome: CallOutcome | None = None) -> dict[str, Any]:
        """Finalize session log when a call disconnects politely (e.g., CS09 Not Interested)."""
        if outcome:
            self.state.outcome = outcome
        elif self.state.outcome == "IN_PROGRESS":
            self.state.outcome = "NOT_INTERESTED"
        self._persist_session_log(ended=True)
        return {
            "session_id": self.state.session_id,
            "retailer_id": self.state.retailer_id,
            "outcome": self.state.outcome,
            "order_id": self.state.confirmed_order_id,
            "callbacks": self.state.callbacks_created,
            "escalations": self.state.escalations_created,
            "insights": self.state.insights_created,
        }
