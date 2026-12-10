"""REST routes: list/filter 100 retailers, priority call queue, pre-call brief, DNC status."""

from __future__ import annotations

from datetime import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.database import get_db
from app.db.models import Retailer
from app.domain.intelligence import build_pre_call_brief, get_prioritized_call_queue

router = APIRouter(prefix="/api/retailers", tags=["Retailers"])


def _parse_hhmm(time_str: str | None) -> time | None:
    if not time_str:
        return None
    try:
        hh, mm = time_str.split(":")
        return time(int(hh), int(mm))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid time_ist format; expected HH:MM.") from exc


@router.get("")
def list_retailers(
    search: str | None = Query(default=None),
    language: str | None = Query(default=None),
    segment: str | None = Query(default=None),
    distributor_id: str | None = Query(default=None),
    dnc_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(Retailer).options(selectinload(Retailer.preference)).order_by(Retailer.retailer_id)
    rows = db.scalars(stmt).all()

    results = []
    q = search.strip().lower() if search else None
    for r in rows:
        pref = r.preference
        dnc = pref.do_not_call_flag if pref else False
        if dnc_only and not dnc:
            continue
        if language and r.preferred_language.lower() != language.lower():
            continue
        if segment and r.retailer_segment.lower() != segment.lower():
            continue
        if distributor_id and r.distributor_id.upper() != distributor_id.upper():
            continue
        if q and q not in f"{r.retailer_id} {r.retailer_name} {r.city} {r.state} {r.preferred_language}".lower():
            continue
        results.append(
            {
                "retailer_id": r.retailer_id,
                "retailer_name": r.retailer_name,
                "city": r.city,
                "state": r.state,
                "preferred_language": r.preferred_language,
                "outlet_type": r.outlet_type,
                "retailer_segment": r.retailer_segment,
                "distributor_id": r.distributor_id,
                "synthetic_contact_id": r.synthetic_contact_id,
                "estimated_monthly_sales_inr": r.estimated_monthly_sales_inr,
                "preferred_calling_window": pref.preferred_calling_window if pref else None,
                "typical_order_value_inr": pref.typical_order_value_inr if pref else None,
                "cross_sell_opportunity": pref.cross_sell_opportunity if pref else None,
                "do_not_call_flag": dnc,
            }
        )
    return results


@router.get("/queue")
def prioritized_queue(
    time_ist: str | None = Query(default=None, description="Optional HH:MM IST clock override for demos."),
    include_dnc: bool = Query(default=False),
    only_in_window: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    parsed_time = _parse_hhmm(time_ist)
    briefs = get_prioritized_call_queue(
        db, current_time_ist=parsed_time, include_dnc=include_dnc, only_in_window=only_in_window
    )
    return [b.model_dump() for b in briefs[:limit]]


@router.get("/{retailer_id}/brief")
def get_retailer_brief(
    retailer_id: str,
    time_ist: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    parsed_time = _parse_hhmm(time_ist)
    try:
        brief = build_pre_call_brief(db, retailer_id.upper(), current_time_ist=parsed_time)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return brief.model_dump()
