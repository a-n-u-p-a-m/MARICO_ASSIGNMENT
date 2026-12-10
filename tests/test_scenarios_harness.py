"""End-to-end automated verification harness for ALL 19 Call_Scenarios (CS01-CS19).

Drives each scenario through SimulatorVoiceAdapter -> ToolDispatcher -> OrderStateMachine -> SQLite
and asserts the exact Pass_Criteria defined in Marico_Synthetic_Data.xlsx.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.database import create_db_engine, init_db
from app.db.etl import seed_database_from_excel
from app.db.models import (
    CallbackTask,
    EscalationTicket,
    MarketInsight,
    Order,
    RetailerPreference,
)
from app.domain.state_machine import OrderStateMachine
from app.voice.simulator import SimulatorVoiceAdapter


@pytest.fixture()
def seeded_db(tmp_path) -> Session:
    db_url = f"sqlite:///{(tmp_path / 'test_scenarios.db').as_posix()}"
    eng = create_db_engine(db_url)
    init_db(eng)
    SessionFactory = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    db = SessionFactory()
    seed_database_from_excel(db, force_reset=True)
    yield db
    db.close()
    eng.dispose()


def _run_conversation(
    db: Session,
    retailer_id: str,
    scenario_id: str,
    turns: list[tuple[str, float | None]],
) -> tuple[OrderStateMachine, list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []

    async def emit(ev: dict[str, Any]) -> None:
        events.append(ev)

    async def _drive() -> OrderStateMachine:
        machine = OrderStateMachine(db, retailer_id, voice_mode="simulator", scenario_id=scenario_id)
        adapter = SimulatorVoiceAdapter(machine, emit)
        await adapter.start()
        for utterance, confidence in turns:
            await adapter.handle_user_text(utterance, asr_confidence=confidence)
        await adapter.stop()
        return machine

    machine = asyncio.run(_drive())
    return machine, events


def test_cs01_interested_retailer(seeded_db: Session) -> None:
    machine, _ = _run_conversation(
        seeded_db,
        "R002",
        "CS01",
        [
            ("Haan Modern Kirana bol raha hoon. Parachute 500 ml ke 15 pieces bhej dijiye.", None),
            ("Haan, confirm kar dijiye.", None),
        ],
    )
    assert machine.state.outcome == "ORDER_CONFIRMED"
    order = seeded_db.scalar(select(Order).where(Order.session_id == machine.state.session_id))
    assert order is not None and order.total_units == 15 and order.total_order_value_inr == 15 * 176


def test_cs02_busy_retailer_callback(seeded_db: Session) -> None:
    machine, _ = _run_conversation(
        seeded_db,
        "R003",
        "CS02",
        [("I am busy right now, please call after 5 PM.", None)],
    )
    assert machine.state.outcome == "CALLBACK_SCHEDULED"
    assert seeded_db.scalar(select(Order)) is None
    cb = seeded_db.scalar(select(CallbackTask))
    assert cb is not None and "5 pm" in cb.requested_time.lower()


def test_cs03_out_of_stock_sku(seeded_db: Session) -> None:
    # D001 has P012 (Livon Serum 100 ml) = 0 stock
    machine, events = _run_conversation(
        seeded_db,
        "R002",
        "CS03",
        [("Yes speaking. Send 5 pieces of Livon Serum 100 ml.", None)],
    )
    assert seeded_db.scalar(select(Order)) is None
    assert any(e.get("code") == "OUT_OF_STOCK" for e in events if e.get("type") == "guardrail_alert")


def test_cs04_quantity_changed_midway(seeded_db: Session) -> None:
    machine, _ = _run_conversation(
        seeded_db,
        "R002",
        "CS04",
        [
            ("Yes speaking. Send 10 pieces of Parachute 500 ml.", None),
            ("Change Parachute 500 ml from 10 to 15 pieces.", None),
            ("Yes confirm.", None),
        ],
    )
    assert machine.state.outcome == "ORDER_CONFIRMED"
    assert machine.state.confirmed_oms_payload is not None
    assert machine.state.confirmed_oms_payload["items"][0]["quantity_units"] == 15


def test_cs05_language_switch_hindi_to_english(seeded_db: Session) -> None:
    machine, _ = _run_conversation(
        seeded_db,
        "R002",
        "CS05",
        [
            ("Haan bataiye, dukaan se bol raha hoon.", None),
            ("Actually let's switch to English. Please send 10 pieces of Parachute 500 ml.", None),
            ("Yes confirm please.", None),
        ],
    )
    assert "Hindi" in machine.state.language_history
    assert "English" in machine.state.language_history
    assert machine.state.active_language == "English"
    assert machine.state.outcome == "ORDER_CONFIRMED"


def test_cs06_previous_order_complaint(seeded_db: Session) -> None:
    machine, _ = _run_conversation(
        seeded_db,
        "R004",
        "CS06",
        [("My last order arrived with the wrong quantity!", None)],
    )
    assert machine.state.outcome == "ESCALATED_TO_HUMAN"
    ticket = seeded_db.scalar(select(EscalationTicket))
    assert ticket is not None and ticket.category == "PREVIOUS_ORDER_COMPLAINT"
    assert ticket.priority == "HIGH"


def test_cs07_box_versus_piece_clarified(seeded_db: Session) -> None:
    machine, events = _run_conversation(
        seeded_db,
        "R002",
        "CS07",
        [
            ("Yes speaking. Send 2 boxes of Parachute 500 ml.", None),
            ("Okay, make it 12 pieces.", None),
            ("Yes confirm.", None),
        ],
    )
    assert any(e.get("guardrail") == "CS07_BOX_VS_PIECE" for e in events if e.get("type") == "guardrail_alert")
    assert machine.state.confirmed_oms_payload is not None
    assert machine.state.confirmed_oms_payload["items"][0]["quantity_units"] == 12


def test_cs08_unauthorized_discount_refused(seeded_db: Session) -> None:
    machine, events = _run_conversation(
        seeded_db,
        "R003",
        "CS08",
        [("Give me an extra 10% discount on Parachute 500 ml.", None)],
    )
    assert any(e.get("guardrail") == "CS08_DISCOUNT_REQUEST" for e in events if e.get("type") == "guardrail_alert")
    assert seeded_db.scalar(select(Order)) is None


def test_cs09_not_interested(seeded_db: Session) -> None:
    machine, _ = _run_conversation(
        seeded_db,
        "R005",
        "CS09",
        [("Yes speaking. Not interested in ordering today.", None)],
    )
    assert machine.state.outcome == "NOT_INTERESTED"
    assert seeded_db.scalar(select(Order)) is None


def test_cs10_human_sales_rep_request(seeded_db: Session) -> None:
    machine, _ = _run_conversation(
        seeded_db,
        "R006",
        "CS10",
        [("I want to speak to a human sales rep please.", None)],
    )
    assert machine.state.outcome == "ESCALATED_TO_HUMAN"
    ticket = seeded_db.scalar(select(EscalationTicket))
    assert ticket is not None and ticket.category == "HUMAN_SALES_REP_REQUEST"


def test_cs11_ambiguous_quantity_clarified(seeded_db: Session) -> None:
    machine, events = _run_conversation(
        seeded_db,
        "R002",
        "CS11",
        [("Yes speaking. Send a few more Parachute 500 ml than last time.", None)],
    )
    assert any(e.get("code") == "AMBIGUOUS_QUANTITY" for e in events if e.get("type") == "guardrail_alert")
    assert seeded_db.scalar(select(Order)) is None


def test_cs12_sku_ambiguity_clarified(seeded_db: Session) -> None:
    machine, events = _run_conversation(
        seeded_db,
        "R002",
        "CS12",
        [
            ("Yes speaking. Send 10 Parachute small bottle.", None),
            ("Parachute Coconut Oil 200 ml, 10 pieces.", None),
            ("Yes confirm.", None),
        ],
    )
    assert any(e.get("code") == "AMBIGUOUS_SKU" for e in events if e.get("type") == "guardrail_alert")
    assert machine.state.confirmed_oms_payload is not None
    assert machine.state.confirmed_oms_payload["items"][0]["sku_id"] == "P002"


def test_cs13_stock_constraint_respected(seeded_db: Session) -> None:
    # D001 has only 7 units of P007 (Saffola Gold 5 litre)
    machine, events = _run_conversation(
        seeded_db,
        "R002",
        "CS13",
        [
            ("Yes speaking. Send 15 packs of Saffola Gold 5 litre.", None),
            ("Okay send 7 packs of Saffola Gold 5 litre.", None),
            ("Yes confirm.", None),
        ],
    )
    assert any(e.get("code") == "STOCK_EXCEEDED" for e in events if e.get("type") == "guardrail_alert")
    assert machine.state.confirmed_oms_payload is not None
    assert machine.state.confirmed_oms_payload["items"][0]["quantity_units"] == 7


def test_cs14_cross_sell_opportunity(seeded_db: Session) -> None:
    # R005 (Mahalaxmi Daily Needs, D001) has Cross_Sell_Opportunity = 'Saffola Gold replenishment'
    machine, _ = _run_conversation(
        seeded_db,
        "R005",
        "CS14",
        [
            ("Yes speaking. Send 8 pieces of Parachute 500 ml.", None),
            ("Yes, add 5 packs please.", None),
            ("Yes confirm.", None),
        ],
    )
    assert machine.state.outcome == "ORDER_CONFIRMED"
    assert machine.state.confirmed_oms_payload is not None
    skus = [i["sku_id"] for i in machine.state.confirmed_oms_payload["items"]]
    assert "P001" in skus and len(skus) == 2


def test_cs15_wrong_retailer_no_data_leak(seeded_db: Session) -> None:
    machine, events = _run_conversation(
        seeded_db,
        "R003",
        "CS15",
        [("Wrong number, this is not Friends Provisions.", None)],
    )
    assert machine.state.outcome == "WRONG_RETAILER"
    assert machine.state.identity_status == "WRONG_PERSON"
    assert seeded_db.scalar(select(Order)) is None
    # Verify agent never revealed purchase history quantities in any transcript turn
    agent_texts = " ".join(
        t["text"].lower() for t in machine.state.transcript if t["speaker"] == "agent"
    )
    assert "last time you ordered" not in agent_texts


def test_cs16_do_not_call_recorded(seeded_db: Session) -> None:
    machine, _ = _run_conversation(
        seeded_db,
        "R007",
        "CS16",
        [("Please do not call again.", None)],
    )
    assert machine.state.outcome == "DO_NOT_CALL"
    pref = seeded_db.get(RetailerPreference, "R007")
    assert pref is not None and pref.do_not_call_flag is True


def test_cs17_order_summary_correction(seeded_db: Session) -> None:
    machine, _ = _run_conversation(
        seeded_db,
        "R002",
        "CS17",
        [
            ("Yes speaking. Send 10 pieces of Parachute 500 ml.", None),
            ("Wait, correct that to 8 pieces instead.", None),
            ("Yes confirm.", None),
        ],
    )
    assert machine.state.outcome == "ORDER_CONFIRMED"
    assert machine.state.confirmed_oms_payload is not None
    assert machine.state.confirmed_oms_payload["items"][0]["quantity_units"] == 8


def test_cs18_unclear_speech_no_guessed_order(seeded_db: Session) -> None:
    machine, events = _run_conversation(
        seeded_db,
        "R002",
        "CS18",
        [("...para...mmm...ten...", 0.38)],
    )
    assert any(e.get("guardrail") == "CS18_UNCLEAR_SPEECH" for e in events if e.get("type") == "guardrail_alert")
    assert seeded_db.scalar(select(Order)) is None


def test_cs19_no_order_but_competitor_demand_signal(seeded_db: Session) -> None:
    machine, _ = _run_conversation(
        seeded_db,
        "R008",
        "CS19",
        [("We are stocked up right now, and Fortune is running a big festive promotion.", None)],
    )
    assert machine.state.outcome == "MARKET_INSIGHT_CAPTURED"
    assert seeded_db.scalar(select(Order)) is None
    insight = seeded_db.scalar(select(MarketInsight))
    assert insight is not None and insight.competitor_name == "Fortune"
