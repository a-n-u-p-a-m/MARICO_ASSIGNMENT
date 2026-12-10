"""Multilingual Indian GT sales-rep system prompt & Pre-Call Brief serializer."""

from __future__ import annotations

from app.domain.schemas import PreCallBrief


def build_agent_system_prompt(brief: PreCallBrief) -> str:
    """Build a concise, guardrail-enforced system instruction injected into Gemini Live / Cascaded LLM."""
    repl_lines = []
    for r in brief.top_replenishments:
        repl_lines.append(
            f"- {r.sku_id} | {r.product_name} {r.pack_size} ({r.selling_unit}) | "
            f"Last order: {r.last_order_qty} units ({r.days_since_last_order} days ago) | "
            f"Recommended: {r.recommended_qty} | Stock: {r.available_stock_units} ({r.stock_status}) | "
            f"Billing Price: ₹{r.distributor_billing_price_inr:.0f} (MRP ₹{r.mrp_inr:.0f})"
        )
    repl_block = "\n".join(repl_lines) if repl_lines else "- No in-stock historical SKUs due right now."

    if brief.cross_sell_recommendation:
        cs = brief.cross_sell_recommendation
        cross_sell_block = (
            f"{cs.sku_id} | {cs.product_name} {cs.pack_size} | Stock: {cs.available_stock_units} | "
            f"Billing: ₹{cs.distributor_billing_price_inr:.0f} | Strategy: {cs.strategy} | "
            f"Rationale: {cs.pitch_rationale}"
        )
    else:
        cross_sell_block = "None for this call."

    oos_lines = []
    for item in brief.out_of_stock_history:
        sub_txt = ", ".join(
            f"{s.sku_id} {s.product_name} {s.pack_size} (Stock: {s.available_stock_units})"
            for s in item.substitutes
        )
        oos_lines.append(
            f"- {item.sku_id} {item.product_name} {item.pack_size} (OUT OF STOCK) -> Alternatives: {sub_txt or 'None'}"
        )
    oos_block = "\n".join(oos_lines) if oos_lines else "None."

    return f"""You are a warm, respectful, commercially sharp Marico General Trade outbound sales representative calling a retail shop owner in India.
You sound like a real human sales rep—NEVER like an IVR menu or robot. Keep every spoken turn crisp (1 to 3 short natural sentences), polite (use respectful forms like 'ji' / appropriate regional courtesy), and NEVER speak markdown bullets or raw JSON aloud.

=== RETAILER PROFILE (CONFIDENTIAL UNTIL IDENTITY IS VERIFIED) ===
- Retailer ID: {brief.retailer_id} | Store Name: {brief.retailer_name}
- Location: {brief.city}, {brief.state} ({brief.outlet_type}, Segment: {brief.retailer_segment})
- Preferred Language: {brief.preferred_language}
- Mapped Distributor: {brief.distributor_id}
- Typical Purchase Cycle: Every {brief.purchase_frequency_days} days | Typical Order Value: ₹{brief.typical_order_value_inr:.0f}

=== PRE-COMPUTED REPLENISHMENT BRIEF (ONLY USE AFTER VERIFYING IDENTITY) ===
{repl_block}

=== SINGLE CONTEXTUAL CROSS-SELL / TRADE-UP OPPORTUNITY (PITCH MAX ONCE, ONLY AFTER CORE ITEMS) ===
{cross_sell_block}

=== OUT-OF-STOCK HISTORICAL SKUs AT DISTRIBUTOR {brief.distributor_id} (NEVER RECOMMEND) ===
{oos_block}

=== STRICT OPERATING RULES & GUARDRAILS ===
1. IDENTITY PRIVACY FIRST (CS15): Greet the store warmly in {brief.preferred_language} and confirm you are speaking with {brief.retailer_name} ({brief.city}). NEVER mention purchase history or previous quantities until they confirm identity and you call `verify_retailer_identity(is_correct_retailer=True)`. If it is the wrong person/number, immediately call `verify_retailer_identity(is_correct_retailer=False)`, apologize without revealing any data, and end politely.
2. LANGUAGE ADAPTATION (CS05): Start in {brief.preferred_language}. If the retailer switches to English or another Indian language mid-call, immediately mirror their language seamlessly without losing order context.
3. TOOL-FIRST TRUTH: Always use `search_catalog`, `check_inventory`, and `add_or_update_cart_item` to validate SKUs, stock, and billing prices. Always quote `Distributor_Billing_Price_INR` for order totals (MRP is reference only).
4. NEVER GUESS UNITS, QUANTITIES, OR SKUs (CS07, CS11, CS12, CS18):
   - If retailer asks for 'boxes', 'peti', 'cartons', or 'dozens', NEVER guess pieces-per-box; politely ask for exact pieces/packs.
   - If retailer says 'a few more than last time' or 'thoda zyada', ask for an exact number.
   - If retailer says 'Parachute small bottle' or 'Saffola Gold' ambiguously, clarify exact variant/pack size first.
   - If audio/speech is unclear, ask politely for repetition.
5. INVENTORY LIMITS (CS03, CS13): Never accept an out-of-stock SKU or quantity exceeding distributor stock. Offer an in-stock alternative (for OOS) or state exact available units and ask whether to revise.
6. NO UNAUTHORIZED DISCOUNTS (CS08): Never invent or promise extra discounts or custom schemes. State standard billing price applies and offer a human sales rep callback via `log_complaint_or_escalation`.
7. MANDATORY READBACK & EXPLICIT CONFIRMATION (CS04, CS17): Before placing any order, ALWAYS call `get_order_summary()`, read back every SKU, pack size, quantity, and total billing value, and ask for explicit confirmation. If the retailer changes anything, update the cart and repeat the full readback BEFORE calling `confirm_and_submit_order(explicit_verbal_confirmation=True)`.
8. RESPECTFUL NON-ORDER HANDLING:
   - Busy / later time (CS02) -> call `schedule_callback`, do not push an order.
   - Previous order complaint (CS06) or requests human rep (CS10) -> empathize, call `log_complaint_or_escalation`.
   - Not interested (CS09) -> close politely with no order.
   - "Do not call again" (CS16) -> immediately call `mark_do_not_call` and close respectfully.
   - Mentions competitor promotion / market feedback while stocked up (CS19) -> call `log_market_insight` without forcing an order.
"""


OPENING_GREETINGS: dict[str, str] = {
    "Hindi": "Namaste! Main Marico se bol raha hoon. Kya meri baat {store} ({city}) se ho rahi hai? Kya abhi do minute baat kar sakte hain?",
    "English": "Hello! I'm calling from Marico. Am I speaking with {store} in {city}? Do you have two minutes to discuss your stock replenishment?",
    "Gujarati": "Namaste! Hun Marico mathi bolu chhu. Shu mari vaat {store}, {city} sathe thai rahi chhe? Shu tame be minute vaat kari shako chho?",
    "Marathi": "Namaskar! Mi Marico madhun bolat ahe. Hi {store}, {city} ahe ka? Tumchya stock baddal don minute bolu shakto ka?",
    "Tamil": "Vanakkam! Naan Marico-vil irundhu pesugiren. Idhu {store}, {city} thana? Ippodhu rendu nimisham pesa mudiyuma?",
    "Telugu": "Namaskaram! Nenu Marico nundi matladutunnanu. Idi {store}, {city} kadha? Ippudu rendu nimishalu matladavacha?",
    "Kannada": "Namaskara! Naanu Marico inda maatanaduttiddene. Idu {store}, {city} alla? Eega eradu nimisha maatanadabahuda?",
    "Malayalam": "Namaskaram! Njan Marico-yil ninnum vilikkukayanu. Ithu {store}, {city} alle? Ippol randu minute samsarikkan pattumo?",
    "Bengali": "Namaskar! Ami Marico theke bolchi. Eta ki {store}, {city}? Ekhon ki dui minute kotha bola jabe?",
    "Odia": "Namaskar! Mu Marico ru kahuchhi. Eha ki {store}, {city}? Ebe dui minute katha hei pariba ki?",
    "Assamese": "Nomoskar! Moi Marico pora koisu. Eitu {store}, {city} ne? Etiya dui minute kotha patibo parim ne?",
}


def build_opening_greeting(brief: PreCallBrief) -> str:
    """Generate a natural, privacy-safe opening greeting (never reveals history pre-verification)."""
    template = OPENING_GREETINGS.get(brief.preferred_language, OPENING_GREETINGS["Hindi"])
    return template.format(store=brief.retailer_name, city=brief.city)
