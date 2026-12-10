"""Relational ORM models mirroring Marico_Synthetic_Data.xlsx plus transactional call outcomes.

Master & Reference Tables:
- Retailer (Retailer_Master)
- Product (Product_Master)
- PurchaseHistory (Purchase_History)
- DistributorInventory (Distributor_Inventory)
- RetailerPreference (Retailer_Preferences)
- CallScenario (Call_Scenarios)

Transactional Outcome Tables:
- Order & OrderItem (OMS-ready confirmed orders)
- CallbackTask (CS02 busy / callback scheduling)
- EscalationTicket (CS06 complaints, CS08 discount escalations, CS10 human requests)
- MarketInsight (CS19 competitor promotions & field demand signals)
- CallSessionLog (Transcript, tool calls, voice mode, outcome summary)
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def compute_stock_status(units: int) -> str:
    """Compute stock status matching the synthetic dataset's exact thresholds."""
    if units <= 0:
        return "Out of stock"
    if units <= 15:
        return "Low stock"
    return "Available"


class Retailer(Base):
    __tablename__ = "retailers"

    retailer_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    retailer_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    city: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(64), nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    outlet_type: Mapped[str] = mapped_column(String(64), nullable=False)
    retailer_segment: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    distributor_id: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    synthetic_contact_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    estimated_monthly_sales_inr: Mapped[float] = mapped_column(Float, nullable=False)

    preference: Mapped[RetailerPreference | None] = relationship(
        back_populates="retailer", uselist=False, cascade="all, delete-orphan"
    )
    purchase_history: Mapped[list[PurchaseHistory]] = relationship(
        back_populates="retailer", cascade="all, delete-orphan"
    )


class Product(Base):
    __tablename__ = "products"

    sku_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    brand: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    product_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    pack_size: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    mrp_inr: Mapped[float] = mapped_column(Float, nullable=False)
    distributor_billing_price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    selling_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    moq_units: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class PurchaseHistory(Base):
    __tablename__ = "purchase_history"
    __table_args__ = (UniqueConstraint("retailer_id", "sku_id", name="uq_history_retailer_sku"),)

    transaction_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    retailer_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("retailers.retailer_id"), nullable=False, index=True
    )
    sku_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("products.sku_id"), nullable=False, index=True
    )
    order_date: Mapped[str] = mapped_column(String(16), nullable=False)
    last_order_quantity_units: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_order_quantity_units: Mapped[int] = mapped_column(Integer, nullable=False)
    average_monthly_quantity_units: Mapped[int] = mapped_column(Integer, nullable=False)
    days_since_last_order: Mapped[int] = mapped_column(Integer, nullable=False)

    retailer: Mapped[Retailer] = relationship(back_populates="purchase_history")
    product: Mapped[Product] = relationship()


class DistributorInventory(Base):
    __tablename__ = "distributor_inventory"
    __table_args__ = (UniqueConstraint("distributor_id", "sku_id", name="uq_inventory_dist_sku"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    distributor_id: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    sku_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("products.sku_id"), nullable=False, index=True
    )
    available_stock_units: Mapped[int] = mapped_column(Integer, nullable=False)
    stock_status: Mapped[str] = mapped_column(String(32), nullable=False)
    last_updated: Mapped[str] = mapped_column(String(16), nullable=False)

    product: Mapped[Product] = relationship()


class RetailerPreference(Base):
    __tablename__ = "retailer_preferences"

    retailer_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("retailers.retailer_id"), primary_key=True
    )
    preferred_calling_window: Mapped[str] = mapped_column(String(32), nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(32), nullable=False)
    preferred_brands: Mapped[str] = mapped_column(String(256), nullable=False)
    purchase_frequency_days: Mapped[int] = mapped_column(Integer, nullable=False)
    typical_order_value_inr: Mapped[float] = mapped_column(Float, nullable=False)
    cross_sell_opportunity: Mapped[str] = mapped_column(String(128), nullable=False)
    do_not_call_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    retailer: Mapped[Retailer] = relationship(back_populates="preference")


class CallScenario(Base):
    __tablename__ = "call_scenarios"

    scenario_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    scenario_name: Mapped[str] = mapped_column(String(128), nullable=False)
    retailer_statement_or_setup: Mapped[str] = mapped_column(Text, nullable=False)
    expected_agent_behaviour: Mapped[str] = mapped_column(Text, nullable=False)
    pass_criteria: Mapped[str] = mapped_column(Text, nullable=False)


# ---------------------------------------------------------------------------
# Transactional Outcome Tables (Generated by Live / Simulated Calls)
# ---------------------------------------------------------------------------


class Order(Base):
    __tablename__ = "orders"

    order_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    retailer_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("retailers.retailer_id"), nullable=False, index=True
    )
    distributor_id: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    total_units: Mapped[int] = mapped_column(Integer, nullable=False)
    total_order_value_inr: Mapped[float] = mapped_column(Float, nullable=False)
    confirmation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="CONFIRMED")
    oms_sync_status: Mapped[str] = mapped_column(String(32), nullable=False, default="DISPATCHED")
    oms_payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    items: Mapped[list[OrderItem]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("orders.order_id"), nullable=False, index=True
    )
    sku_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("products.sku_id"), nullable=False
    )
    product_name: Mapped[str] = mapped_column(String(128), nullable=False)
    pack_size: Mapped[str] = mapped_column(String(32), nullable=False)
    selling_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity_units: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_billing_price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    line_total_inr: Mapped[float] = mapped_column(Float, nullable=False)
    is_cross_sell: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    order: Mapped[Order] = relationship(back_populates="items")


class CallbackTask(Base):
    __tablename__ = "callbacks"

    callback_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    retailer_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("retailers.retailer_id"), nullable=False, index=True
    )
    requested_time: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="SCHEDULED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EscalationTicket(Base):
    __tablename__ = "escalations"

    ticket_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    retailer_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("retailers.retailer_id"), nullable=False, index=True
    )
    distributor_id: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM")
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class MarketInsight(Base):
    __tablename__ = "market_insights"

    insight_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    retailer_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("retailers.retailer_id"), nullable=False, index=True
    )
    topic: Mapped[str] = mapped_column(String(64), nullable=False)
    competitor_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CallSessionLog(Base):
    __tablename__ = "call_session_logs"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    retailer_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("retailers.retailer_id"), nullable=False, index=True
    )
    voice_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    scenario_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    active_language: Mapped[str] = mapped_column(String(32), nullable=False)
    outcome: Mapped[str] = mapped_column(String(64), nullable=False, default="IN_PROGRESS")
    transcript_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    tool_audit_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
