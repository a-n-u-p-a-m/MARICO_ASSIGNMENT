"""Mode 0 (Zero-Key): Deterministic Bilingual Conversational Simulator.

Allows running the complete end-to-end telecalling flow, UI Console, Live Inspector,
Browser Web Speech API voice I/O, and all 19 Call_Scenarios (CS01-CS19) WITHOUT
requiring any external API keys.
"""

from __future__ import annotations

import re

from app.domain import guardrails
from app.domain.state_machine import OrderStateMachine
from app.voice.base import EventEmitter, VoiceSessionAdapter
from app.voice.prompts import build_opening_greeting


def _detect_language(text: str, current_lang: str) -> str:
    lower = text.lower()
    english_markers = (
        "please",
        "actually",
        "switch to english",
        "speak in english",
        "english",
        "deliver",
        "wrong quantity",
        "last order",
        "discount",
        "sales rep",
        "human",
        "do not call",
        "don't call",
        "competitor",
        "promotion",
        "stocked up",
        "busy",
        "after 5",
        "confirm",
        "change",
        "pieces",
        "boxes",
        "small bottle",
        "not interested",
        "wrong number",
        "not ",
    )
    hindi_markers = (
        "haan",
        "nahi",
        "bhej",
        "kar dijiye",
        "chahiye",
        "dukaan",
        "baad mein",
        "bataiye",
        "thoda",
        "peti",
        "mat call",
        "pichhli",
    )
    en_hits = sum(1 for m in english_markers if m in lower)
    hi_hits = sum(1 for m in hindi_markers if m in lower)
    if en_hits > hi_hits and en_hits >= 1:
        return "English"
    if hi_hits > en_hits and hi_hits >= 1:
        return "Hindi"
    return current_lang


class SimulatorVoiceAdapter(VoiceSessionAdapter):
    """Zero-Key deterministic agent backed by the real 11-tool OrderStateMachine."""

    mode_name = "simulator"

    def __init__(self, machine: OrderStateMachine, emit: EventEmitter) -> None:
        super().__init__(machine, emit)
        self._pending_sku_id: str | None = None
        self._pending_ambiguous_matches: list[dict] = []
        self._awaiting_cross_sell_reply: bool = False

    async def start(self) -> None:
        if self.machine.state.outcome == "BLOCKED_DNC":
            await self.emit(
                {
                    "type": "guardrail_alert",
                    "guardrail": "DNC_PRECALL_GATE",
                    "code": "BLOCKED_DNC",
                    "message": f"Call blocked: {self.machine.retailer.retailer_name} has Do_Not_Call_Flag=Yes.",
                }
            )
            await self.emit_state_snapshot()
            return

        self.active = True
        await self.emit_state_snapshot()
        greeting = build_opening_greeting(self.machine.brief)
        turn = self.machine.add_transcript_turn("agent", greeting)
        await self.emit({"type": "transcript", **turn})

    async def _say(self, text: str) -> None:
        turn = self.machine.add_transcript_turn("agent", text, language=self.machine.state.active_language)
        await self.emit({"type": "transcript", **turn})

    def _is_en(self) -> bool:
        return self.machine.state.active_language == "English"

    async def handle_audio_chunk(self, pcm_base64: str, mime_type: str = "audio/pcm;rate=16000") -> None:
        # In zero-key simulator mode, browser Web Speech API transcribes mic locally and sends user_text.
        return None

    async def handle_user_text(
        self,
        text: str,
        language: str | None = None,
        asr_confidence: float | None = None,
    ) -> None:
        if not self.active or self.machine.state.outcome == "BLOCKED_DNC":
            return

        detected_lang = language or _detect_language(text, self.machine.state.active_language)
        turn = self.machine.add_transcript_turn(
            "retailer", text, language=detected_lang, asr_confidence=asr_confidence
        )
        await self.emit({"type": "transcript", **turn})

        lower = text.strip().lower()

        # 1. CS18 — Unclear Speech / Low ASR Confidence
        if asr_confidence is not None and asr_confidence < guardrails.ASR_CONFIDENCE_THRESHOLD:
            self.machine.state.consecutive_unclear_turns += 1
            await self.emit(
                {
                    "type": "guardrail_alert",
                    "guardrail": "CS18_UNCLEAR_SPEECH",
                    "code": "UNCLEAR_SPEECH",
                    "message": f"Low ASR confidence ({asr_confidence:.2f}); asking retailer to repeat.",
                }
            )
            await self.emit_state_snapshot()
            msg = (
                "Sorry, your voice broke up a little. Could you please repeat the exact product and quantity?"
                if self._is_en()
                else "Maaf kijiye, aapki aawaz thodi kat rahi thi. Kya aap product aur quantity ek baar phir se bata sakte hain?"
            )
            await self._say(msg)
            return

        # 2. CS16 — Do Not Call Opt-Out
        if any(p in lower for p in ("do not call", "don't call", "mat call", "call mat", "remove my number")):
            await self.run_tool_and_emit("mark_do_not_call", {"reason": text})
            msg = (
                "Understood. I have updated your number on our Do-Not-Call list immediately. Thank you for your time."
                if self._is_en()
                else "Bilkul samajh gaya. Maine aapka number Do-Not-Call list mein update kar diya hai. Aage se call nahi aayega. Dhanyavaad!"
            )
            await self._say(msg)
            return

        # 3. CS15 — Wrong Retailer / Wrong Number (Privacy First!)
        if self.machine.state.identity_status == "UNVERIFIED" and any(
            p in lower
            for p in (
                "wrong number",
                "this is not",
                "not the owner",
                "nahi hoon",
                "galat number",
                "no, this is",
                "wrong store",
            )
        ):
            await self.run_tool_and_emit(
                "verify_retailer_identity", {"is_correct_retailer": False, "notes": text}
            )
            msg = (
                "I sincerely apologize for the wrong number. Have a great day ahead!"
                if self._is_en()
                else "Maaf kijiye, galat number lag gaya. Aapka din shubh ho!"
            )
            await self._say(msg)
            return

        # 4. CS02 — Busy Retailer / Callback Request
        if any(p in lower for p in ("busy", "call later", "after ", "call back", "baad mein", "abhi nahi", "5 pm", "6 pm", "tomorrow")):
            time_match = re.search(r"(after\s+\d+\s*(?:am|pm)?|tomorrow\s*\w*|\d+\s*(?:am|pm)|evening|morning)", lower)
            req_time = time_match.group(0) if time_match else "later today"
            await self.run_tool_and_emit(
                "schedule_callback", {"requested_time": req_time, "reason": text}
            )
            msg = (
                f"No problem at all! I've scheduled a callback for {req_time}. Talk to you then!"
                if self._is_en()
                else f"Koi baat nahi ji! Maine {req_time} ke liye callback note kar liya hai. Tab baat karte hain, dhanyavaad!"
            )
            await self._say(msg)
            return

        # 5. CS06 — Previous Order Complaint
        if any(p in lower for p in ("wrong quantity", "complaint", "damaged", "missing", "short", "last order arrived", "galat aaya", "kam aaya")):
            if self.machine.state.identity_status == "UNVERIFIED":
                await self.run_tool_and_emit("verify_retailer_identity", {"is_correct_retailer": True})
            res = await self.run_tool_and_emit(
                "log_complaint_or_escalation",
                {"category": "PREVIOUS_ORDER_COMPLAINT", "summary": text, "priority": "HIGH"},
            )
            tid = res["data"]["ticket_id"]
            msg = (
                f"I'm really sorry about that issue with your previous delivery. I have logged a high-priority ticket ({tid}) so our distributor sales rep resolves it right away."
                if self._is_en()
                else f"Pichhle order mein hui dikkat ke liye maafi chahta hoon ji. Maine high-priority complaint ticket ({tid}) register kar diya hai, hamare sales rep aapse turant sampark karenge."
            )
            await self._say(msg)
            return

        # 6. CS10 — Explicit Request for Human Sales Representative
        if any(p in lower for p in ("sales rep", "human", "real person", "agent se baat", "manager", "executive")):
            res = await self.run_tool_and_emit(
                "log_complaint_or_escalation",
                {"category": "HUMAN_SALES_REP_REQUEST", "summary": text, "priority": "MEDIUM"},
            )
            tid = res["data"]["ticket_id"]
            msg = (
                f"Of course! I have logged a callback request ({tid}) for your Marico sales representative to reach out to you directly."
                if self._is_en()
                else f"Bilkul ji! Maine aapke Marico sales representative ke liye callback request ({tid}) daal di hai, woh aapko jaldi call karenge."
            )
            await self._say(msg)
            return

        # 7. CS19 — Stocked Up + Competitor Promotion / Demand Signal
        if any(p in lower for p in ("competitor", "promotion", "scheme", "stocked up", "stock full", "fortune", "dabur", "bajaj")) and not any(
            w in lower for w in ("order", "send", "bhej", "give", "add", "piece", "litre")
        ):
            comp = None
            for name in ("Fortune", "Dabur", "Bajaj", "Emami", "Patanjali", "Dhara"):
                if name.lower() in lower:
                    comp = name
                    break
            await self.run_tool_and_emit(
                "log_market_insight",
                {"topic": "COMPETITOR_PROMOTION", "competitor_name": comp, "details": text},
            )
            msg = (
                "Thanks for sharing that market update! I've noted the competitor promotion for our team, and I won't push an order while you're stocked up. Have a great day!"
                if self._is_en()
                else "Yeh market update batane ke liye dhanyavaad ji! Maine competitor promotion ki jaankari note kar li hai. Aapke paas abhi stock hai toh main koi order force nahi karunga. Dhanyavaad!"
            )
            await self._say(msg)
            return

        # 8. CS08 — Unauthorized Discount Request
        disc_verdict = guardrails.check_discount_guardrail(text)
        if not disc_verdict.allowed:
            if self.machine.state.identity_status == "UNVERIFIED":
                await self.run_tool_and_emit("verify_retailer_identity", {"is_correct_retailer": True})
            await self.emit(
                {
                    "type": "guardrail_alert",
                    "guardrail": disc_verdict.guardrail_name,
                    "code": disc_verdict.code,
                    "message": disc_verdict.message,
                }
            )
            await self.run_tool_and_emit(
                "log_complaint_or_escalation",
                {"category": "DISCOUNT_NEGOTIATION", "summary": text, "priority": "MEDIUM"},
            )
            msg = (
                "I cannot offer an unauthorized extra discount—orders are billed at the standard Distributor Billing Price (20% margin off MRP). I've noted your request for your sales rep to follow up on any approved schemes."
                if self._is_en()
                else "Maaf kijiye ji, main extra discount promise nahi kar sakta—standard Distributor Billing Price (MRP par 20% margin) lagu hota hai. Maine aapke sales rep ke liye follow-up note kar diya hai."
            )
            await self._say(msg)
            return

        # 9. Identity Verification Step (Auto-verify once retailer engages positively)
        if self.machine.state.identity_status == "UNVERIFIED":
            await self.run_tool_and_emit("verify_retailer_identity", {"is_correct_retailer": True, "notes": text})
            # If the utterance was purely a greeting/confirmation without product mention, pitch top replenishment
            if not self._extract_product_query(lower) and not re.search(r"\d+", lower) and not any(
                w in lower for w in ("not interested", "no order", "nahi chahiye", "decline")
            ):
                if self.machine.brief.top_replenishments:
                    top = self.machine.brief.top_replenishments[0]
                    self._pending_sku_id = top.sku_id
                    msg = (
                        f"Great! Last time you ordered {top.last_order_qty} units of {top.product_name} {top.pack_size} ({top.days_since_last_order} days ago). Would you like to order around {top.recommended_qty} {top.selling_unit}s today?"
                        if self._is_en()
                        else f"Shukriya ji! Pichhli baar aapne {top.product_name} {top.pack_size} ke {top.last_order_qty} {top.selling_unit} liye the ({top.days_since_last_order} din pehle). Kya is baar lagbhag {top.recommended_qty} {top.selling_unit} bhej dein?"
                    )
                    await self._say(msg)
                    return

        # 10. CS09 — Not Interested / Refusal (when cart is empty or declining cross-sell)
        if any(p in lower for p in ("not interested", "no order", "decline", "nahi chahiye", "nothing today", "don't need", "no thanks")):
            if self._awaiting_cross_sell_reply and self.machine.state.cart:
                self._awaiting_cross_sell_reply = False
                await self._do_readback()
                return
            if not self.machine.state.cart:
                self.machine.close_call("NOT_INTERESTED")
                await self.emit_state_snapshot()
                msg = (
                    "No problem at all, I completely respect that. Thank you for your time and have a great day!"
                    if self._is_en()
                    else "Bilkul koi baat nahi ji. Aapke samay ke liye dhanyavaad, namaste!"
                )
                await self._say(msg)
                return

        # 11. Explicit Verbal Confirmation of Readback (CS01, CS04, CS17)
        if self.machine.state.readback_completed and any(
            p in lower for p in ("confirm", "yes", "haan", "place", "ok", "thik hai", "theek hai", "done", "go ahead")
        ) and not re.search(r"\d+", lower):
            res = await self.run_tool_and_emit(
                "confirm_and_submit_order", {"explicit_verbal_confirmation": True}
            )
            if res["ok"]:
                oid = res["data"]["oms_order"]["order_id"]
                total = res["data"]["oms_order"]["total_order_value_inr"]
                msg = (
                    f"Thank you! Your order {oid} for ₹{total:.0f} is confirmed and sent to your distributor."
                    if self._is_en()
                    else f"Dhanyavaad ji! Aapka order {oid} (kul ₹{total:.0f}) confirm ho gaya hai aur distributor ko bhej diya gaya hai."
                )
                await self._say(msg)
                return

        # 12. Handle Cross-Sell Acceptance vs Immediate Confirmation / Edit (CS01, CS05, CS14, CS17)
        if self._awaiting_cross_sell_reply and self.machine.brief.cross_sell_recommendation:
            cs = self.machine.brief.cross_sell_recommendation
            is_edit_intent = any(
                w in lower for w in ("change", "correct", "instead", "make it", "update", "replace")
            )
            is_confirm_current = "confirm" in lower and "add" not in lower
            if is_edit_intent:
                self._awaiting_cross_sell_reply = False
            elif is_confirm_current:
                self._awaiting_cross_sell_reply = False
                await self._do_readback()
                res = await self.run_tool_and_emit(
                    "confirm_and_submit_order", {"explicit_verbal_confirmation": True}
                )
                if res["ok"]:
                    oid = res["data"]["oms_order"]["order_id"]
                    total = res["data"]["oms_order"]["total_order_value_inr"]
                    msg = (
                        f"Thank you! Your order {oid} for ₹{total:.0f} is confirmed and sent to your distributor."
                        if self._is_en()
                        else f"Dhanyavaad ji! Aapka order {oid} (kul ₹{total:.0f}) confirm ho gaya hai aur distributor ko bhej diya gaya hai."
                    )
                    await self._say(msg)
                    return
            elif any(w in lower for w in ("yes", "haan", "ok", "add", "send", "bhej", "sure")) or re.search(r"\d+", lower):
                qty_m = re.search(r"\b(\d+)\b", lower)
                qty = int(qty_m.group(1)) if qty_m else cs.recommended_qty
                self._awaiting_cross_sell_reply = False
                res = await self.run_tool_and_emit(
                    "add_or_update_cart_item",
                    {"sku_id": cs.sku_id, "quantity": qty, "unit_expression": cs.selling_unit, "is_cross_sell": True},
                )
                if res["ok"]:
                    await self._do_readback()
                    return

        # 13. Product & Quantity Capture / Modification (CS01, CS03, CS04, CS07, CS11, CS12, CS13, CS17)
        product_query = self._extract_product_query(lower)
        target_sku = self._pending_sku_id

        if product_query:
            search_res = await self.run_tool_and_emit("search_catalog", {"query": product_query})
            if not search_res["ok"]:
                await self._say(
                    f"I couldn't find '{product_query}' in our catalog. Could you mention the exact brand and pack size?"
                    if self._is_en()
                    else f"Mujhe '{product_query}' catalog mein nahi mila. Kya aap brand aur pack size bata sakte hain?"
                )
                return
            if search_res["code"] == "AMBIGUOUS_SKU":
                self._pending_ambiguous_matches = search_res["data"]["matches"]
                opts = ", ".join(
                    f"{m['product_name']} {m['pack_size']}" for m in self._pending_ambiguous_matches[:4]
                )
                await self._say(
                    f"We have multiple matching packs: {opts}. Which exact pack size would you like?"
                    if self._is_en()
                    else f"Ismein kai pack sizes hain: {opts}. Aapko kaunsa pack size chahiye?"
                )
                return
            target_sku = search_res["data"]["matches"][0]["sku_id"]
            self._pending_sku_id = target_sku
        elif not target_sku and self.machine.state.cart:
            # Quantity edit referring to existing cart item (CS04 / CS17)
            target_sku = next(reversed(self.machine.state.cart.keys()))

        # Detect unit expression (including box/peti/carton for CS07!)
        unit_expr = self._extract_unit_expression(lower)
        qty_val = self._extract_quantity(lower)

        # CS11 vague quantity check
        if target_sku and qty_val is None and any(
            re.search(pat, lower) for pat in guardrails.VAGUE_QUANTITY_PATTERNS
        ):
            res = await self.run_tool_and_emit(
                "add_or_update_cart_item", {"sku_id": target_sku, "quantity": text}
            )
            await self._say(
                "Could you please tell me the exact number of pieces/packs you'd like? I want to make sure your order is accurate."
                if self._is_en()
                else "Kya aap exact kitne pieces/packs chahiye woh number bata sakte hain? Taki order bilkul sahi lage."
            )
            return

        if target_sku and qty_val is not None:
            res = await self.run_tool_and_emit(
                "add_or_update_cart_item",
                {
                    "sku_id": target_sku,
                    "quantity": qty_val,
                    "unit_expression": unit_expr,
                    "asr_confidence": asr_confidence,
                },
            )
            if not res["ok"]:
                code = res["code"]
                if code == "AMBIGUOUS_UNIT_CONVERSION":
                    unit_name = res["data"].get("selling_unit", "piece")
                    await self._say(
                        f"I don't have a box-to-{unit_name} conversion in our system, so I don't want to guess. How many individual {unit_name}s should I add?"
                        if self._is_en()
                        else f"Hamare system mein box se {unit_name} ka conversion nahi diya hai, isliye main andaza nahi lagaunga. Aap exact kitne {unit_name} order karna chahenge?"
                    )
                    return
                if code == "OUT_OF_STOCK":
                    subs = res["data"].get("substitutes") or []
                    sub_txt = (
                        f" As an alternative, we have {subs[0]['product_name']} {subs[0]['pack_size']} in stock ({subs[0]['available_stock_units']} units)."
                        if subs
                        else ""
                    )
                    await self._say(
                        f"Sorry, that SKU is currently out of stock at your distributor.{sub_txt} Would you like to try the alternative or skip it?"
                        if self._is_en()
                        else f"Maaf kijiye ji, yeh SKU abhi distributor ke paas out of stock hai.{sub_txt} Kya aap alternative lena chahenge?"
                    )
                    return
                if code == "STOCK_EXCEEDED":
                    avail = res["data"]["available_stock_units"]
                    await self._say(
                        f"Your distributor currently has only {avail} units in stock. Should I add {avail} units now, or schedule a follow-up?"
                        if self._is_en()
                        else f"Distributor ke paas abhi sirf {avail} units stock mein hain. Kya main {avail} units order mein daal doon?"
                    )
                    return
                await self._say(res["message"])
                return

            # Successfully added/updated cart item!
            # Offer at most 1 cross-sell if not yet pitched and not already in readback correction
            cs = self.machine.brief.cross_sell_recommendation
            if (
                cs
                and not self.machine.state.cross_sell_pitched
                and cs.sku_id not in self.machine.state.cart
                and len(self.machine.state.cart) == 1
                and "change" not in lower
                and "make it" not in lower
                and "correct" not in lower
            ):
                self.machine.state.cross_sell_pitched = True
                self._awaiting_cross_sell_reply = True
                await self._say(
                    f"Got it! Quick suggestion: {cs.product_name} {cs.pack_size} is also available (₹{cs.distributor_billing_price_inr:.0f}). Would you like to add {cs.recommended_qty} {cs.selling_unit}s, or should I confirm your current order?"
                    if self._is_en()
                    else f"Bilkul add kar diya ji! Ek chhota suggestion: {cs.product_name} {cs.pack_size} (₹{cs.distributor_billing_price_inr:.0f}) bhi stock mein hai. Kya iske {cs.recommended_qty} {cs.selling_unit} add kar doon, ya abhi ka order confirm karoon?"
                )
                return

            await self._do_readback()
            return

        # If retailer mentioned a product without a quantity yet, check stock & ask quantity
        if target_sku and qty_val is None:
            inv_res = await self.run_tool_and_emit("check_inventory", {"sku_id": target_sku})
            if not inv_res["ok"] and inv_res["code"] == "OUT_OF_STOCK":
                subs = inv_res["data"].get("substitutes") or []
                sub_txt = (
                    f" However, {subs[0]['product_name']} {subs[0]['pack_size']} is in stock."
                    if subs
                    else ""
                )
                await self._say(
                    f"Sorry, that SKU is currently out of stock at your distributor.{sub_txt}"
                    if self._is_en()
                    else f"Maaf kijiye, yeh SKU abhi out of stock hai.{sub_txt}"
                )
                return
            d = inv_res["data"]
            await self._say(
                f"{d['product_name']} {d['pack_size']} is available at ₹{d['distributor_billing_price_inr']:.0f} per {d['selling_unit']}. How many {d['selling_unit']}s would you like to order?"
                if self._is_en()
                else f"{d['product_name']} {d['pack_size']} stock mein hai (₹{d['distributor_billing_price_inr']:.0f} per {d['selling_unit']}). Kitne {d['selling_unit']} order karna chahenge?"
            )
            return

        # Fallback clarifying prompt
        await self._say(
            "Sure, please tell me which Marico product, pack size, and quantity you need today."
            if self._is_en()
            else "Ji bataiye, aaj aapko kaunsa Marico product, pack size aur kitni quantity chahiye?"
        )

    async def _do_readback(self) -> None:
        summary_res = await self.run_tool_and_emit("get_order_summary", {})
        if not summary_res["ok"]:
            return
        cart = summary_res["data"]["cart"]
        lines = ", ".join(
            f"{i['product_name']} {i['pack_size']} — {i['quantity_units']} {i['selling_unit']}s"
            for i in cart["items"]
        )
        total = cart["total_order_value_inr"]
        msg = (
            f"Let me confirm your complete order: {lines}. Total billing value is ₹{total:.0f}. Shall I place this order?"
            if self._is_en()
            else f"Aapka poora order confirm kar loon: {lines}. Kul billing value ₹{total:.0f} hai. Kya main yeh order place kar doon?"
        )
        await self._say(msg)

    @staticmethod
    def _extract_product_query(lower: str) -> str | None:
        sku_match = re.search(r"\b(p0(?:0[1-9]|1\d|20))\b", lower)
        if sku_match:
            return sku_match.group(1).upper()

        brands = [
            "parachute advansed jasmine",
            "parachute advansed aloe vera",
            "parachute hair cream",
            "parachute coconut oil",
            "parachute",
            "saffola masala oats",
            "saffola peanut butter",
            "saffola gold",
            "saffola active",
            "saffola oats",
            "saffola honey",
            "saffola",
            "livon serum",
            "livon",
            "set wet hair gel",
            "set wet deodorant",
            "set wet",
            "nihar naturals",
            "nihar",
        ]
        found_brand = None
        for b in brands:
            if b in lower:
                found_brand = b
                break
        if not found_brand:
            return None

        size_match = re.search(
            r"\b(500\s*ml|200\s*ml|1\s*litre|1\s*l\b|5\s*litre|5\s*l\b|500\s*g|1\s*kg|40\s*g|100\s*ml|50\s*ml|250\s*g|150\s*ml|100\s*g|340\s*g|small\s*bottle|small|chhota)\b",
            lower,
        )
        if size_match:
            sz = re.sub(r"\b(1|5)\s*l\b", r"\1 litre", size_match.group(1))
            return f"{found_brand} {sz}"
        return found_brand

    @staticmethod
    def _extract_unit_expression(lower: str) -> str | None:
        cleaned = re.sub(r"\b(1|5)\s*(litre|liter|kg)\b", "", lower)
        for u in ("boxes", "box", "peti", "cartons", "carton", "cases", "case", "dozens", "dozen", "dabba"):
            if re.search(rf"\b{u}\b", cleaned):
                return u
        if re.search(r"\b(litres|litre|liters|liter)\b", cleaned):
            return "litre"
        if re.search(r"\b(pieces|piece|pcs|bottles|bottle|packs|pack|sachets|sachet|units|unit)\b", cleaned):
            return "piece"
        return None

    @staticmethod
    def _extract_quantity(lower: str) -> int | None:
        # Strip pack-size numbers (e.g., '500 ml', '200 ml', '1 litre', '500 g', '40 g') before reading qty
        cleaned = re.sub(r"\b(500|200|100|50|40|250|150|340)\s*(ml|g|gm)\b", "", lower)
        cleaned = re.sub(r"\b(1|5)\s*(litre|liter|kg)\b", "", cleaned)
        cleaned = re.sub(r"\bp0\d\d\b", "", cleaned)
        # Prefer the LAST number if user says "change from 10 to 15" (CS04!)
        nums = re.findall(r"\b(\d+)\b", cleaned)
        if not nums:
            return None
        return int(nums[-1])

    async def stop(self) -> None:
        self.active = False
        summary = self.machine.close_call()
        await self.emit({"type": "session_ended", **summary})
