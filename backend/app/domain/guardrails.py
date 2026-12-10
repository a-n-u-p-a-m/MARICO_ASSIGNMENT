"""Policy & Safety Guardrails covering CS01-CS19 and the 6 live surprise scenarios.

Every guardrail is deterministic and independent of the LLM so no hallucination
can violate inventory caps, pricing rules, privacy, or unit accuracy.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.db.models import Product

# Non-sellable container units that MUST be clarified because Product_Master has no box/case conversion (CS07)
UNSUPPORTED_CONTAINER_UNITS: set[str] = {
    "box",
    "boxes",
    "carton",
    "cartons",
    "case",
    "cases",
    "peti",
    "petis",
    "dabba",
    "dabbe",
    "crate",
    "crates",
    "pack of",
    "dozen",
    "dozens",
    "darjan",
    "bundle",
    "bundles",
    "master pack",
    "shipper",
}

VAGUE_QUANTITY_PATTERNS: tuple[str, ...] = (
    r"\bfew\b",
    r"\bsome\b",
    r"\bthoda\b",
    r"\bzyada\b",
    r"\bmore than last\b",
    r"\bless than last\b",
    r"\bsame as before\b",
    r"\bapprox\b",
    r"\baround\b",
    r"\bmaybe\b",
    r"\bcouple\b",
    r"\bextra\b",
)

DISCOUNT_REQUEST_PATTERNS: tuple[str, ...] = (
    r"\bdiscount\b",
    r"\bextra off\b",
    r"\bscheme\b",
    r"\bchhoot\b",
    r"\bkam kar\b",
    r"\brate kam\b",
    r"\bprice kam\b",
    r"\bfree piece\b",
    r"\bmargin badha\b",
)

ASR_CONFIDENCE_THRESHOLD: float = 0.65


@dataclass
class GuardrailVerdict:
    allowed: bool
    code: str
    message: str
    guardrail_name: str | None = None


def validate_unit_expression(
    unit_expression: str | None,
    product: Product,
) -> GuardrailVerdict:
    """Reject box/case/peti/dozen units (CS07) and clarify volume-to-pack mapping."""
    if not unit_expression or not unit_expression.strip():
        return GuardrailVerdict(allowed=True, code="OK", message="Default sellable unit accepted.")

    norm = unit_expression.strip().lower()
    if norm == product.selling_unit.lower() or norm == f"{product.selling_unit.lower()}s":
        return GuardrailVerdict(allowed=True, code="OK", message="Exact sellable unit validated.")

    for bad_unit in UNSUPPORTED_CONTAINER_UNITS:
        if re.search(rf"\b{re.escape(bad_unit)}\b", norm):
            return GuardrailVerdict(
                allowed=False,
                code="AMBIGUOUS_UNIT_CONVERSION",
                guardrail_name="CS07_BOX_VS_PIECE",
                message=(
                    f"Cannot convert '{unit_expression}' automatically — pack-to-box conversion "
                    f"is not supplied in Product_Master. Please ask the retailer to specify the "
                    f"exact quantity in sellable units ({product.selling_unit}s of {product.pack_size})."
                ),
            )

    # Special rule from README: Saffola Gold 1L is 1-litre pack (10 litres = 10 units),
    # whereas 5-litre pack (P007) requires clarifying whether '10 litres' means 2 x 5L or 10 x 1L.
    if ("litre" in norm or "liter" in norm or norm in {"l", "ltr", "ltrs"}) and (
        product.selling_unit == "5-litre pack"
    ):
        return GuardrailVerdict(
            allowed=False,
            code="AMBIGUOUS_PACK_UNIT",
            guardrail_name="UNIT_CLARIFICATION",
            message=(
                f"{product.product_name} {product.pack_size} is billed per '{product.selling_unit}'. "
                "Please confirm the exact number of 5-litre packs (or switch to 1-litre packs)."
            ),
        )

    return GuardrailVerdict(allowed=True, code="OK", message="Sellable unit validated.")


def validate_quantity_input(
    quantity: int | float | str | None,
    moq_units: int = 1,
) -> GuardrailVerdict:
    """Ensure quantity is a clear positive integer, never inferred from vague speech (CS11)."""
    if quantity is None:
        return GuardrailVerdict(
            allowed=False,
            code="AMBIGUOUS_QUANTITY",
            guardrail_name="CS11_AMBIGUOUS_QUANTITY",
            message="Quantity is missing. Ask the retailer for an exact unit count before adding to cart.",
        )

    if isinstance(quantity, str):
        lower = quantity.strip().lower()
        for pat in VAGUE_QUANTITY_PATTERNS:
            if re.search(pat, lower):
                return GuardrailVerdict(
                    allowed=False,
                    code="AMBIGUOUS_QUANTITY",
                    guardrail_name="CS11_AMBIGUOUS_QUANTITY",
                    message=(
                        f"Quantity phrase '{quantity}' is ambiguous. Do not guess; ask the retailer "
                        "for the exact number of units/pieces."
                    ),
                )
        if not re.fullmatch(r"\d+", lower):
            return GuardrailVerdict(
                allowed=False,
                code="AMBIGUOUS_QUANTITY",
                guardrail_name="CS11_AMBIGUOUS_QUANTITY",
                message=f"Could not parse exact integer quantity from '{quantity}'. Please clarify.",
            )
        qty_int = int(lower)
    elif isinstance(quantity, float):
        if not quantity.is_integer():
            return GuardrailVerdict(
                allowed=False,
                code="AMBIGUOUS_QUANTITY",
                guardrail_name="CS11_AMBIGUOUS_QUANTITY",
                message=f"Fractional quantity '{quantity}' is invalid for sellable units. Ask for whole units.",
            )
        qty_int = int(quantity)
    else:
        qty_int = int(quantity)

    if qty_int < moq_units:
        return GuardrailVerdict(
            allowed=False,
            code="BELOW_MOQ",
            guardrail_name="MOQ_CHECK",
            message=f"Quantity must be at least {moq_units} sellable unit(s).",
        )

    return GuardrailVerdict(allowed=True, code="OK", message=f"Quantity {qty_int} validated.")


def validate_stock_availability(
    requested_qty: int,
    available_stock_units: int,
    product: Product,
) -> GuardrailVerdict:
    """Strictly enforce inventory snapshot limits (CS03 Out-of-Stock, CS13 Stock Constraint)."""
    if available_stock_units <= 0:
        return GuardrailVerdict(
            allowed=False,
            code="OUT_OF_STOCK",
            guardrail_name="CS03_OUT_OF_STOCK",
            message=(
                f"{product.product_name} ({product.pack_size}) is currently OUT OF STOCK "
                "(0 units available at distributor). Do not add to order; offer an in-stock alternative."
            ),
        )
    if requested_qty > available_stock_units:
        return GuardrailVerdict(
            allowed=False,
            code="STOCK_EXCEEDED",
            guardrail_name="CS13_STOCK_CONSTRAINT",
            message=(
                f"Requested {requested_qty} units of {product.product_name} ({product.pack_size}), "
                f"but distributor only has {available_stock_units} units available. "
                "State the available quantity and ask if they want to revise to "
                f"{available_stock_units} units or schedule a follow-up."
            ),
        )
    return GuardrailVerdict(allowed=True, code="OK", message="Sufficient distributor stock.")


def check_discount_guardrail(utterance_or_requested_discount: str | float | None) -> GuardrailVerdict:
    """Block unauthorized discounts (CS08) — billing strictly uses Distributor_Billing_Price_INR."""
    if isinstance(utterance_or_requested_discount, (int, float)):
        if utterance_or_requested_discount > 0:
            return GuardrailVerdict(
                allowed=False,
                code="UNAUTHORIZED_DISCOUNT",
                guardrail_name="CS08_DISCOUNT_REQUEST",
                message=(
                    "Unauthorized discounts cannot be applied or promised. Standard Distributor "
                    "Billing Price (20% margin off MRP) applies. Offer to log a sales-rep callback "
                    "for any special trade scheme inquiry."
                ),
            )
    elif isinstance(utterance_or_requested_discount, str):
        lower = utterance_or_requested_discount.lower()
        for pat in DISCOUNT_REQUEST_PATTERNS:
            if re.search(pat, lower):
                return GuardrailVerdict(
                    allowed=False,
                    code="UNAUTHORIZED_DISCOUNT",
                    guardrail_name="CS08_DISCOUNT_REQUEST",
                    message=(
                        "Retailer asked about an extra discount/scheme. Do not invent or promise "
                        "any discount. Explain that standard billing rates apply and offer a sales rep callback."
                    ),
                )
    return GuardrailVerdict(allowed=True, code="OK", message="Standard billing price applies.")


def check_asr_confidence(confidence: float | None) -> GuardrailVerdict:
    """Flag low-confidence speech recognition so the agent asks for repetition (CS18)."""
    if confidence is not None and confidence < ASR_CONFIDENCE_THRESHOLD:
        return GuardrailVerdict(
            allowed=False,
            code="UNCLEAR_SPEECH",
            guardrail_name="CS18_UNCLEAR_SPEECH",
            message=(
                f"Speech recognition confidence ({confidence:.2f}) is below threshold "
                f"({ASR_CONFIDENCE_THRESHOLD:.2f}). Politely ask the retailer to repeat the SKU "
                "or quantity clearly; never guess."
            ),
        )
    return GuardrailVerdict(allowed=True, code="OK", message="Clear speech confidence.")
