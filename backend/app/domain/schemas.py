"""Pydantic DTOs for Pre-Call Brief, Active Cart, Tool Results, OMS JSON, and WS Events."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class SubstituteSuggestion(BaseModel):
    sku_id: str
    brand: str
    product_name: str
    pack_size: str
    selling_unit: str
    distributor_billing_price_inr: float
    mrp_inr: float
    available_stock_units: int
    stock_status: str
    reason: str


class ReplenishmentRecommendation(BaseModel):
    sku_id: str
    brand: str
    product_name: str
    pack_size: str
    category: str
    selling_unit: str
    mrp_inr: float
    distributor_billing_price_inr: float
    last_order_qty: int
    previous_order_qty: int
    avg_monthly_qty: int
    days_since_last_order: int
    overdue_ratio: float
    recommended_qty: int
    available_stock_units: int
    stock_status: str
    estimated_line_value_inr: float


class CrossSellRecommendation(BaseModel):
    sku_id: str
    brand: str
    product_name: str
    pack_size: str
    selling_unit: str
    distributor_billing_price_inr: float
    mrp_inr: float
    available_stock_units: int
    stock_status: str
    recommended_qty: int
    strategy: str  # e.g., "Cross_Sell_Opportunity" or "Dormant_Preferred_Brand"
    pitch_rationale: str


class OutOfStockHistoryItem(BaseModel):
    sku_id: str
    product_name: str
    pack_size: str
    last_order_qty: int
    days_since_last_order: int
    substitutes: list[SubstituteSuggestion] = Field(default_factory=list)


class CallEligibility(BaseModel):
    eligible_to_call: bool
    dnc_blocked: bool
    within_preferred_window: bool
    preferred_calling_window: str
    priority_score: float
    urgency_score: float
    value_score: float
    assortment_gap_score: float
    reason: str


class PreCallBrief(BaseModel):
    """Compact, deterministic intelligence pack injected into the voice agent before dialing."""

    retailer_id: str
    retailer_name: str
    city: str
    state: str
    preferred_language: str
    outlet_type: str
    retailer_segment: str
    distributor_id: str
    synthetic_contact_id: str
    estimated_monthly_sales_inr: float
    purchase_frequency_days: int
    typical_order_value_inr: float
    preferred_brands: list[str]
    dormant_preferred_brands: list[str]
    cross_sell_tag: str
    do_not_call_flag: bool
    eligibility: CallEligibility
    top_replenishments: list[ReplenishmentRecommendation]
    cross_sell_recommendation: CrossSellRecommendation | None = None
    out_of_stock_history: list[OutOfStockHistoryItem] = Field(default_factory=list)
    escalation_triggers: list[str] = Field(default_factory=list)


class CartItem(BaseModel):
    sku_id: str
    brand: str
    product_name: str
    pack_size: str
    selling_unit: str
    quantity_units: int
    unit_billing_price_inr: float
    mrp_inr: float
    line_total_inr: float
    available_stock_units: int
    is_cross_sell: bool = False


class CartSummary(BaseModel):
    retailer_id: str
    distributor_id: str
    items: list[CartItem] = Field(default_factory=list)
    total_units: int = 0
    total_order_value_inr: float = 0.0
    readback_completed: bool = False
    confirmed: bool = False
    order_id: str | None = None


class OmsOrderItemPayload(BaseModel):
    sku_id: str
    product_name: str
    pack_size: str
    selling_unit: str
    quantity_units: int
    unit_billing_price_inr: float
    line_total_inr: float
    is_cross_sell: bool = False


class OmsOrderPayload(BaseModel):
    """Structured order payload ready for Marico Distributor OMS / DMS integration."""

    order_id: str
    session_id: str
    retailer_id: str
    retailer_name: str
    distributor_id: str
    city: str
    state: str
    currency: str = "INR"
    pricing_basis: str = "Distributor_Billing_Price_INR"
    items: list[OmsOrderItemPayload]
    total_units: int
    total_order_value_inr: float
    confirmation_status: Literal["CONFIRMED"] = "CONFIRMED"
    explicit_verbal_confirmation: bool = True
    created_at: datetime


class ToolExecutionResult(BaseModel):
    """Uniform response returned by every deterministic tool back to the LLM and Inspector."""

    tool_name: str
    ok: bool
    code: str  # e.g., OK, BLOCKED_PRIVACY, OOS, STOCK_EXCEEDED, AMBIGUOUS_UNIT, NEEDS_READBACK
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
    guardrail_triggered: str | None = None
