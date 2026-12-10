"""Unit tests for 7-sheet Excel ETL integrity and Pre-Call Intelligence Engine."""

from __future__ import annotations

from datetime import time

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db.database import create_db_engine, init_db
from app.db.etl import seed_database_from_excel
from app.domain.intelligence import (
    build_pre_call_brief,
    compute_recommended_quantity,
    get_prioritized_call_queue,
)


@pytest.fixture()
def seeded_db(tmp_path) -> Session:
    db_url = f"sqlite:///{(tmp_path / 'test_etl.db').as_posix()}"
    eng = create_db_engine(db_url)
    init_db(eng)
    SessionFactory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    db = SessionFactory()
    seed_database_from_excel(db, force_reset=True)
    yield db
    db.close()
    eng.dispose()


def test_etl_loads_exact_actual_counts_and_catches_data_quirks(seeded_db: Session) -> None:
    report = seed_database_from_excel(seeded_db, force_reset=False)
    assert report.retailers_loaded == 100
    assert report.products_loaded == 20
    assert report.purchase_history_loaded == 1000
    assert report.inventory_loaded == 200  # README says 100, actual is 10 dist x 20 SKUs
    assert report.preferences_loaded == 100
    assert report.scenarios_loaded == 19  # README says 20, actual is CS01-CS19
    assert report.dnc_retailer_ids == ["R001", "R025", "R082"]
    assert report.duplicate_retailer_names_count == 20
    assert report.out_of_stock_pairs_count == 16


def test_dnc_gate_blocks_r001_sharma_traders(seeded_db: Session) -> None:
    brief = build_pre_call_brief(seeded_db, "R001", current_time_ist=time(16, 0))
    assert brief.retailer_name == "Sharma Traders"
    assert brief.do_not_call_flag is True
    assert brief.eligibility.dnc_blocked is True
    assert brief.eligibility.eligible_to_call is False
    assert brief.eligibility.priority_score == 0.0


def test_pre_call_brief_excludes_oos_and_caps_recommended_qty(seeded_db: Session) -> None:
    # Check across all 100 retailers that no recommended replenishment or cross-sell is OOS
    for idx in range(1, 101):
        rid = f"R{idx:03d}"
        brief = build_pre_call_brief(seeded_db, rid, current_time_ist=time(17, 30))
        for rec in brief.top_replenishments:
            assert rec.available_stock_units > 0
            assert 1 <= rec.recommended_qty <= rec.available_stock_units
            assert rec.estimated_line_value_inr == round(
                rec.recommended_qty * rec.distributor_billing_price_inr, 2
            )
        if brief.cross_sell_recommendation:
            assert brief.cross_sell_recommendation.available_stock_units > 0
            assert (
                1
                <= brief.cross_sell_recommendation.recommended_qty
                <= brief.cross_sell_recommendation.available_stock_units
            )


def test_recommended_quantity_formula_and_stock_cap() -> None:
    # 0.5*12 + 0.3*10 + 0.2*(15*15/30) = 6 + 3 + 1.5 = 10.5 -> 10 (or 11)
    qty = compute_recommended_quantity(
        last_order_qty=12,
        previous_order_qty=10,
        avg_monthly_qty=15,
        purchase_frequency_days=15,
        available_stock_units=50,
    )
    assert qty in (10, 11)

    # Strictly capped by available stock
    capped = compute_recommended_quantity(
        last_order_qty=20,
        previous_order_qty=20,
        avg_monthly_qty=30,
        purchase_frequency_days=20,
        available_stock_units=5,
    )
    assert capped == 5
    assert compute_recommended_quantity(10, 10, 10, 15, available_stock_units=0) == 0


def test_prioritized_queue_filters_dnc_and_respects_window(seeded_db: Session) -> None:
    queue_all = get_prioritized_call_queue(seeded_db, current_time_ist=time(17, 30), include_dnc=False)
    assert len(queue_all) == 97  # 100 - 3 DNC retailers
    assert all(not b.do_not_call_flag for b in queue_all)

    queue_in_window = get_prioritized_call_queue(
        seeded_db, current_time_ist=time(17, 30), include_dnc=False, only_in_window=True
    )
    assert len(queue_in_window) == 39 or len(queue_in_window) == 40  # ~40% prefer 17:00-19:00
    assert all(b.eligibility.preferred_calling_window == "17:00-19:00" for b in queue_in_window)
