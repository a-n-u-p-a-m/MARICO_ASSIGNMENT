"""Unit tests for Deterministic Order State Machine and all safety/policy guardrails (CS01-CS19)."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.database import create_db_engine, init_db
from app.db.etl import seed_database_from_excel
from app.db.models import (
    CallbackTask,
    DistributorInventory,
    EscalationTicket,
    MarketInsight,
    Order,
    RetailerPreference,
)
from app.domain.state_machine import OrderStateMachine
from app.domain.tools import ToolDispatcher


@pytest.fixture()
def seeded_db(tmp_path) -> Session:
    db_url = f"sqlite:///{(tmp_path / 'test_fsm.db').as_posix()}"
    eng = create_db_engine(db_url)
    init_db(eng)
    SessionFactory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    db = SessionFactory()
    seed_database_from_excel(db, force_reset=True)
    yield db
    db.close()
    eng.dispose()


def test_cs01_happy_path_order_confirmation_and_stock_decrement(seeded_db: Session) -> None:
    # R002 (Modern Kirana Store, Lucknow, D001, DNC=No). D001 has P001=134, P006=13
    machine = OrderStateMachine(seeded_db, "R002", scenario_id="CS01")
    tools = ToolDispatcher(machine)

    # Blocked before identity verification (CS15 protection)
    unverified = tools.execute("add_or_update_cart_item", {"sku_id": "P001", "quantity": 10})
    assert not unverified.ok and unverified.code == "IDENTITY_UNVERIFIED"

    assert tools.execute("verify_retailer_identity", {"is_correct_retailer": True}).ok

    # Add P001 (15 pcs @ ₹176) and P006 (10 x 1L @ ₹168)
    r1 = tools.execute("add_or_update_cart_item", {"sku_id": "P001", "quantity": 15, "unit_expression": "piece"})
    r2 = tools.execute(
        "add_or_update_cart_item",
        {"sku_id": "P006", "quantity": 10, "unit_expression": "1-litre pack", "is_cross_sell": True},
    )
    assert r1.ok and r2.ok

    # Cannot confirm without readback first
    premature = tools.execute("confirm_and_submit_order", {"explicit_verbal_confirmation": True})
    assert not premature.ok and premature.code == "NEEDS_READBACK"

    # Readback then confirm
    summary = tools.execute("get_order_summary")
    assert summary.ok
    assert summary.data["cart"]["total_order_value_inr"] == 15 * 176 + 10 * 168

    confirmed = tools.execute("confirm_and_submit_order", {"explicit_verbal_confirmation": True})
    assert confirmed.ok and confirmed.code == "ORDER_CONFIRMED"
    assert machine.state.outcome == "ORDER_CONFIRMED"

    # Calling confirm_and_submit_order again in the same session must be strictly idempotent
    dup_confirm = tools.execute("confirm_and_submit_order", {"explicit_verbal_confirmation": True})
    assert dup_confirm.ok and dup_confirm.code == "ORDER_ALREADY_CONFIRMED"
    assert dup_confirm.guardrail_triggered == "IDEMPOTENT_ORDER_GUARD"

    # Verify DB persistence & atomic inventory decrement (exactly 1 order, decremented once)
    orders = seeded_db.scalars(select(Order)).all()
    assert len(orders) == 1
    assert orders[0].total_order_value_inr == 4320.0
    inv_p001 = seeded_db.scalar(
        select(DistributorInventory).where(
            DistributorInventory.distributor_id == "D001", DistributorInventory.sku_id == "P001"
        )
    )
    assert inv_p001 is not None and inv_p001.available_stock_units == 134 - 15


def test_cs03_out_of_stock_rejected_with_in_stock_substitutes(seeded_db: Session) -> None:
    # D001 has P012 (Livon Serum 100 ml) = 0 stock
    machine = OrderStateMachine(seeded_db, "R002", scenario_id="CS03")
    tools = ToolDispatcher(machine)
    tools.execute("verify_retailer_identity", {"is_correct_retailer": True})

    res = tools.execute("add_or_update_cart_item", {"sku_id": "P012", "quantity": 5})
    assert not res.ok
    assert res.code == "OUT_OF_STOCK"
    assert res.guardrail_triggered == "CS03_OUT_OF_STOCK"
    assert len(res.data["substitutes"]) >= 1
    assert all(s["available_stock_units"] > 0 for s in res.data["substitutes"])
    assert len(machine.state.cart) == 0


def test_cs04_and_cs17_quantity_edit_invalidates_readback_and_saves_latest(seeded_db: Session) -> None:
    machine = OrderStateMachine(seeded_db, "R003", scenario_id="CS04")
    tools = ToolDispatcher(machine)
    tools.execute("verify_retailer_identity", {"is_correct_retailer": True})

    assert tools.execute("add_or_update_cart_item", {"sku_id": "P001", "quantity": 10}).ok
    assert tools.execute("get_order_summary").ok
    assert machine.state.readback_completed is True

    # Retailer changes quantity from 10 to 15 before confirmation
    assert tools.execute("add_or_update_cart_item", {"sku_id": "P001", "quantity": 15}).ok
    assert machine.state.readback_completed is False  # Must re-read summary!
    assert not tools.execute("confirm_and_submit_order", {"explicit_verbal_confirmation": True}).ok

    assert tools.execute("get_order_summary").ok
    confirmed = tools.execute("confirm_and_submit_order", {"explicit_verbal_confirmation": True})
    assert confirmed.ok
    assert confirmed.data["oms_order"]["items"][0]["quantity_units"] == 15


def test_cs07_box_vs_piece_never_guessed(seeded_db: Session) -> None:
    machine = OrderStateMachine(seeded_db, "R002", scenario_id="CS07")
    tools = ToolDispatcher(machine)
    tools.execute("verify_retailer_identity", {"is_correct_retailer": True})

    for bad_unit in ("boxes", "box", "peti", "carton", "dozen"):
        res = tools.execute(
            "add_or_update_cart_item",
            {"sku_id": "P001", "quantity": 2, "unit_expression": bad_unit},
        )
        assert not res.ok
        assert res.code == "AMBIGUOUS_UNIT_CONVERSION"
        assert res.guardrail_triggered == "CS07_BOX_VS_PIECE"
    assert len(machine.state.cart) == 0


def test_cs08_unauthorized_discount_blocked(seeded_db: Session) -> None:
    machine = OrderStateMachine(seeded_db, "R002", scenario_id="CS08")
    tools = ToolDispatcher(machine)
    tools.execute("verify_retailer_identity", {"is_correct_retailer": True})

    res = tools.execute(
        "add_or_update_cart_item",
        {"sku_id": "P001", "quantity": 10, "requested_discount_pct": 5.0},
    )
    assert not res.ok
    assert res.code == "UNAUTHORIZED_DISCOUNT"
    assert res.guardrail_triggered == "CS08_DISCOUNT_REQUEST"


def test_cs11_ambiguous_qty_and_cs12_sku_ambiguity(seeded_db: Session) -> None:
    machine = OrderStateMachine(seeded_db, "R002", scenario_id="CS11")
    tools = ToolDispatcher(machine)
    tools.execute("verify_retailer_identity", {"is_correct_retailer": True})

    # CS11: vague quantity rejected
    vague = tools.execute(
        "add_or_update_cart_item",
        {"sku_id": "P001", "quantity": "a few more than last time"},
    )
    assert not vague.ok and vague.code == "AMBIGUOUS_QUANTITY"

    # CS12: 'Parachute small bottle' matches multiple 200ml / 100g SKUs -> flagged ambiguous
    amb = tools.execute("search_catalog", {"query": "Parachute small bottle"})
    assert amb.ok and amb.code == "AMBIGUOUS_SKU"
    assert amb.data["ambiguous"] is True
    assert len(amb.data["matches"]) >= 3


def test_cs13_stock_constraint_blocks_excess_quantity(seeded_db: Session) -> None:
    # D001 has P007 (Saffola Gold 5L) = 7 units
    machine = OrderStateMachine(seeded_db, "R002", scenario_id="CS13")
    tools = ToolDispatcher(machine)
    tools.execute("verify_retailer_identity", {"is_correct_retailer": True})

    excess = tools.execute("add_or_update_cart_item", {"sku_id": "P007", "quantity": 10})
    assert not excess.ok and excess.code == "STOCK_EXCEEDED"
    assert excess.data["available_stock_units"] == 7

    # Revising to available stock succeeds
    revised = tools.execute("add_or_update_cart_item", {"sku_id": "P007", "quantity": 7})
    assert revised.ok


def test_cs15_wrong_retailer_engages_privacy_lock(seeded_db: Session) -> None:
    machine = OrderStateMachine(seeded_db, "R003", scenario_id="CS15")
    tools = ToolDispatcher(machine)

    wrong = tools.execute("verify_retailer_identity", {"is_correct_retailer": False})
    assert wrong.ok and wrong.code == "WRONG_RETAILER"
    assert machine.state.outcome == "WRONG_RETAILER"

    # Subsequent order attempts permanently blocked
    blocked = tools.execute("add_or_update_cart_item", {"sku_id": "P001", "quantity": 5})
    assert not blocked.ok and blocked.code == "WRONG_RETAILER_PRIVACY_LOCK"


def test_cs16_dnc_opt_out_persists_to_database(seeded_db: Session) -> None:
    machine = OrderStateMachine(seeded_db, "R004", scenario_id="CS16")
    tools = ToolDispatcher(machine)

    res = tools.execute("mark_do_not_call", {"reason": "Retailer said do not call again"})
    assert res.ok and res.code == "DNC_RECORDED"
    assert machine.state.outcome == "DO_NOT_CALL"

    # Subsequent order attempts in the same session must be blocked
    blocked = tools.execute("add_or_update_cart_item", {"sku_id": " p001 ", "quantity": 5})
    assert not blocked.ok and blocked.code == "BLOCKED_DNC"

    pref = seeded_db.get(RetailerPreference, "R004")
    assert pref is not None and pref.do_not_call_flag is True


def test_sku_id_normalization_and_cart_removal(seeded_db: Session) -> None:
    machine = OrderStateMachine(seeded_db, "R002", scenario_id="CS01")
    tools = ToolDispatcher(machine)
    tools.execute("verify_retailer_identity", {"is_correct_retailer": True})

    assert tools.execute("check_inventory", {"sku_id": " p001 "}).ok
    assert tools.execute("add_or_update_cart_item", {"sku_id": " p001 ", "quantity": 5}).ok
    assert "P001" in machine.state.cart
    assert tools.execute("remove_cart_item", {"sku_id": " p001 "}).ok
    assert len(machine.state.cart) == 0


def test_cs02_callback_cs06_complaint_cs18_unclear_cs19_insight(seeded_db: Session) -> None:
    # CS02 Callback
    m2 = OrderStateMachine(seeded_db, "R005", scenario_id="CS02")
    cb = ToolDispatcher(m2).execute(
        "schedule_callback", {"requested_time": "after 5 PM", "reason": "Store crowded"}
    )
    assert cb.ok and seeded_db.scalar(select(CallbackTask)) is not None

    # CS06 Complaint -> HIGH priority escalation
    m6 = OrderStateMachine(seeded_db, "R006", scenario_id="CS06")
    esc = ToolDispatcher(m6).execute(
        "log_complaint_or_escalation",
        {"category": "PREVIOUS_ORDER_COMPLAINT", "summary": "Last delivery short by 3 pieces"},
    )
    assert esc.ok and esc.data["priority"] == "HIGH"
    assert seeded_db.scalar(select(EscalationTicket)) is not None

    # CS18 Low ASR confidence rejected
    m18 = OrderStateMachine(seeded_db, "R007", scenario_id="CS18")
    t18 = ToolDispatcher(m18)
    t18.execute("verify_retailer_identity", {"is_correct_retailer": True})
    unclear = t18.execute(
        "add_or_update_cart_item", {"sku_id": "P001", "quantity": 5, "asr_confidence": 0.42}
    )
    assert not unclear.ok and unclear.code == "UNCLEAR_SPEECH"

    # CS19 Market insight without fabricated order
    m19 = OrderStateMachine(seeded_db, "R008", scenario_id="CS19")
    ins = ToolDispatcher(m19).execute(
        "log_market_insight",
        {
            "topic": "COMPETITOR_PROMOTION",
            "competitor_name": "Fortune",
            "details": "Competitor offering extra 5% festive margin on 1L edible oil",
        },
    )
    assert ins.ok and m19.state.outcome == "MARKET_INSIGHT_CAPTURED"
    assert seeded_db.scalar(select(MarketInsight)) is not None
    assert seeded_db.scalar(select(Order)) is None
