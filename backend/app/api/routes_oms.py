"""REST routes: Orders, Callbacks, Escalations, Market Insights, Call Logs, and DB reset."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from app.db.database import get_db
from app.db.etl import seed_database_from_excel
from app.db.models import (
    CallbackTask,
    CallSessionLog,
    EscalationTicket,
    MarketInsight,
    Order,
    RetailerPreference,
)

router = APIRouter(prefix="/api/oms", tags=["OMS & Outcomes"])


@router.get("/summary")
def oms_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    orders = db.scalars(select(Order).options(selectinload(Order.items))).all()
    callbacks = db.scalars(select(CallbackTask)).all()
    escalations = db.scalars(select(EscalationTicket)).all()
    insights = db.scalars(select(MarketInsight)).all()
    sessions = db.scalars(select(CallSessionLog)).all()
    dnc_count = len(
        db.scalars(
            select(RetailerPreference).where(RetailerPreference.do_not_call_flag.is_(True))
        ).all()
    )

    total_revenue = round(sum(o.total_order_value_inr for o in orders), 2)
    cross_sell_revenue = round(
        sum(i.line_total_inr for o in orders for i in o.items if i.is_cross_sell), 2
    )
    return {
        "total_orders": len(orders),
        "total_order_value_inr": total_revenue,
        "cross_sell_value_inr": cross_sell_revenue,
        "average_order_value_inr": round(total_revenue / len(orders), 2) if orders else 0.0,
        "callbacks_scheduled": len(callbacks),
        "escalations_open": len(escalations),
        "market_insights_logged": len(insights),
        "dnc_retailers_count": dnc_count,
        "total_call_sessions": len(sessions),
    }


@router.get("/orders")
def list_orders(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    orders = db.scalars(
        select(Order).options(selectinload(Order.items)).order_by(desc(Order.created_at))
    ).all()
    return [
        {
            "order_id": o.order_id,
            "session_id": o.session_id,
            "retailer_id": o.retailer_id,
            "distributor_id": o.distributor_id,
            "total_units": o.total_units,
            "total_order_value_inr": o.total_order_value_inr,
            "confirmation_status": o.confirmation_status,
            "oms_sync_status": o.oms_sync_status,
            "created_at": o.created_at.isoformat() if o.created_at else None,
            "oms_payload": json.loads(o.oms_payload_json),
            "items": [
                {
                    "sku_id": i.sku_id,
                    "product_name": i.product_name,
                    "pack_size": i.pack_size,
                    "selling_unit": i.selling_unit,
                    "quantity_units": i.quantity_units,
                    "unit_billing_price_inr": i.unit_billing_price_inr,
                    "line_total_inr": i.line_total_inr,
                    "is_cross_sell": i.is_cross_sell,
                }
                for i in o.items
            ],
        }
        for o in orders
    ]


@router.get("/callbacks")
def list_callbacks(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(select(CallbackTask).order_by(desc(CallbackTask.created_at))).all()
    return [
        {
            "callback_id": c.callback_id,
            "session_id": c.session_id,
            "retailer_id": c.retailer_id,
            "requested_time": c.requested_time,
            "reason": c.reason,
            "status": c.status,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        }
        for c in rows
    ]


@router.get("/escalations")
def list_escalations(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(select(EscalationTicket).order_by(desc(EscalationTicket.created_at))).all()
    return [
        {
            "ticket_id": e.ticket_id,
            "session_id": e.session_id,
            "retailer_id": e.retailer_id,
            "distributor_id": e.distributor_id,
            "category": e.category,
            "priority": e.priority,
            "summary": e.summary,
            "status": e.status,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in rows
    ]


@router.get("/insights")
def list_insights(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(select(MarketInsight).order_by(desc(MarketInsight.created_at))).all()
    return [
        {
            "insight_id": i.insight_id,
            "session_id": i.session_id,
            "retailer_id": i.retailer_id,
            "topic": i.topic,
            "competitor_name": i.competitor_name,
            "details": i.details,
            "created_at": i.created_at.isoformat() if i.created_at else None,
        }
        for i in rows
    ]


@router.get("/sessions")
def list_sessions(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(select(CallSessionLog).order_by(desc(CallSessionLog.started_at))).all()
    return [
        {
            "session_id": s.session_id,
            "retailer_id": s.retailer_id,
            "voice_mode": s.voice_mode,
            "scenario_id": s.scenario_id,
            "active_language": s.active_language,
            "outcome": s.outcome,
            "transcript": json.loads(s.transcript_json),
            "tool_audit": json.loads(s.tool_audit_json),
            "started_at": s.started_at.isoformat() if s.started_at else None,
            "ended_at": s.ended_at.isoformat() if s.ended_at else None,
        }
        for s in rows
    ]


@router.post("/reset")
def reset_demo_database(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Re-seed SQLite cleanly from Marico_Synthetic_Data.xlsx between judge demos."""
    report = seed_database_from_excel(db, force_reset=True)
    return {
        "status": "RESET_COMPLETE",
        "retailers_loaded": report.retailers_loaded,
        "products_loaded": report.products_loaded,
        "inventory_loaded": report.inventory_loaded,
        "scenarios_loaded": report.scenarios_loaded,
        "audit_notes": report.audit_notes,
    }
