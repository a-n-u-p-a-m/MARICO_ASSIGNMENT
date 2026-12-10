"""Distributor OMS / DMS structured JSON payload builder & simulated webhook dispatcher."""

from __future__ import annotations

from datetime import datetime, timezone

from app.db.models import Retailer
from app.domain.schemas import CartItem, OmsOrderItemPayload, OmsOrderPayload


def build_oms_order_payload(
    order_id: str,
    session_id: str,
    retailer: Retailer,
    items: list[CartItem],
) -> OmsOrderPayload:
    """Construct the structured distributor OMS integration payload."""
    oms_items = [
        OmsOrderItemPayload(
            sku_id=item.sku_id,
            product_name=item.product_name,
            pack_size=item.pack_size,
            selling_unit=item.selling_unit,
            quantity_units=item.quantity_units,
            unit_billing_price_inr=item.unit_billing_price_inr,
            line_total_inr=item.line_total_inr,
            is_cross_sell=item.is_cross_sell,
        )
        for item in items
    ]
    total_units = sum(i.quantity_units for i in oms_items)
    total_value = round(sum(i.line_total_inr for i in oms_items), 2)

    return OmsOrderPayload(
        order_id=order_id,
        session_id=session_id,
        retailer_id=retailer.retailer_id,
        retailer_name=retailer.retailer_name,
        distributor_id=retailer.distributor_id,
        city=retailer.city,
        state=retailer.state,
        items=oms_items,
        total_units=total_units,
        total_order_value_inr=total_value,
        confirmation_status="CONFIRMED",
        explicit_verbal_confirmation=True,
        created_at=datetime.now(timezone.utc),
    )


def dispatch_to_distributor_oms(payload: OmsOrderPayload) -> dict[str, str]:
    """Simulate synchronous acknowledgement from Distributor DMS/OMS webhook.

    In production, this publishes an idempotent event to Kafka / DMS REST API keyed by `order_id`.
    """
    return {
        "oms_sync_status": "DISPATCHED",
        "oms_reference": f"DMS-{payload.distributor_id}-{payload.order_id}",
        "distributor_id": payload.distributor_id,
    }
