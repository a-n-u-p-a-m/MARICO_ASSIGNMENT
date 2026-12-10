"""End-to-end integration tests for FastAPI REST endpoints and live WebSocket /ws/call/{session_id}."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def api_client() -> TestClient:
    with TestClient(app) as client:
        # Ensure clean baseline from Excel before integration tests
        reset_res = client.post("/api/oms/reset")
        assert reset_res.status_code == 200
        yield client
        # Restore clean baseline afterwards so developer DB stays pristine
        client.post("/api/oms/reset")


def test_rest_endpoints_health_retailers_catalog_scenarios(api_client: TestClient) -> None:
    root = api_client.get("/")
    assert root.status_code == 200
    assert root.json()["status"] == "running"

    health = api_client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["etl"]["retailers_loaded"] == 100
    assert health["etl"]["products_loaded"] == 20
    assert health["etl"]["scenarios_loaded"] == 19
    assert health["etl"]["dnc_retailer_ids"] == ["R001", "R025", "R082"]

    retailers = api_client.get("/api/retailers", params={"language": "Tamil"}).json()
    assert len(retailers) == 15

    queue = api_client.get(
        "/api/retailers/queue", params={"time_ist": "17:30", "only_in_window": "true"}
    ).json()
    assert len(queue) >= 35
    assert all(q["eligibility"]["preferred_calling_window"] == "17:00-19:00" for q in queue)

    inv = api_client.get("/api/catalog/inventory/D001").json()
    assert len(inv) == 20

    scenarios = api_client.get("/api/scenarios").json()
    assert len(scenarios) == 19
    assert sum(1 for s in scenarios if s["is_live_surprise"]) == 6


def test_websocket_live_call_order_and_oms_persistence(api_client: TestClient) -> None:
    with api_client.websocket_connect("/ws/call/TEST-WS-ORDER-1") as ws:
        ws.send_json(
            {
                "type": "start_session",
                "retailer_id": "R002",
                "voice_mode": "simulator",
                "scenario_id": "CS01",
            }
        )

        # Expect session_started, initial state_update, and opening greeting transcript
        ev1 = ws.receive_json()
        assert ev1["type"] == "session_started"
        assert ev1["voice_mode"] == "simulator"

        seen_greeting = False
        for _ in range(4):
            ev = ws.receive_json()
            if ev["type"] == "transcript" and ev["speaker"] == "agent":
                seen_greeting = True
                break
        assert seen_greeting

        # Send retailer order turn
        ws.send_json(
            {
                "type": "user_text",
                "text": "Haan Modern Kirana bol raha hoon. Parachute 500 ml ke 12 pieces bhej dijiye.",
            }
        )
        # Drain until agent responds
        agent_replied = False
        for _ in range(10):
            ev = ws.receive_json()
            if ev["type"] == "transcript" and ev["speaker"] == "agent":
                agent_replied = True
                break
        assert agent_replied

        # Confirm order explicitly
        ws.send_json({"type": "user_text", "text": "Haan, confirm kar dijiye."})
        order_confirmed = False
        for _ in range(12):
            ev = ws.receive_json()
            if ev["type"] == "state_update" and ev.get("outcome") == "ORDER_CONFIRMED":
                order_confirmed = True
            if ev["type"] == "transcript" and ev["speaker"] == "agent" and order_confirmed:
                break
        assert order_confirmed

        ws.send_json({"type": "end_call"})

    # Verify order persisted in OMS REST endpoint & inventory decremented
    orders = api_client.get("/api/oms/orders").json()
    assert len(orders) >= 1
    latest = orders[0]
    assert latest["retailer_id"] == "R002"
    assert latest["total_units"] == 12
    assert latest["total_order_value_inr"] == 12 * 176

    inv_d001 = {
        row["sku_id"]: row["available_stock_units"]
        for row in api_client.get("/api/catalog/inventory/D001").json()
    }
    assert inv_d001["P001"] == 134 - 12


def test_websocket_dnc_gate_blocks_r001(api_client: TestClient) -> None:
    with api_client.websocket_connect("/ws/call/TEST-WS-DNC-1") as ws:
        ws.send_json(
            {
                "type": "start_session",
                "retailer_id": "R001",
                "voice_mode": "simulator",
            }
        )
        events = [ws.receive_json(), ws.receive_json(), ws.receive_json()]
        assert any(e.get("type") == "guardrail_alert" and e.get("code") == "BLOCKED_DNC" for e in events)
        assert any(e.get("type") == "state_update" and e.get("outcome") == "BLOCKED_DNC" for e in events)
