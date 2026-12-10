"""REST routes: 19 Call_Scenarios (CS01-CS19) + 6 Live Surprise Scenarios metadata."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import CallScenario

router = APIRouter(prefix="/api/scenarios", tags=["Scenarios"])

# Pre-matched real retailers & sample retailer utterances for 1-click live demo testing
SCENARIO_DEMO_PRESETS: dict[str, dict[str, Any]] = {
    "CS01": {
        "recommended_retailer_id": "R002",
        "is_live_surprise": False,
        "sample_utterances": [
            "Haan, Modern Kirana Lucknow bol raha hoon. Parachute 500 ml ke 15 pieces bhej dijiye.",
            "Haan, confirm kar dijiye.",
        ],
    },
    "CS02": {
        "recommended_retailer_id": "R003",
        "is_live_surprise": True,
        "sample_utterances": ["Abhi dukaan par bheed hai, busy hoon. Please call after 5 PM."],
    },
    "CS03": {
        "recommended_retailer_id": "R002",
        "is_live_surprise": True,
        "sample_utterances": [
            "Haan ji. Livon Serum 100 ml ke 5 pieces bhej dijiye."
        ],  # D001 has P012 = 0 stock
    },
    "CS04": {
        "recommended_retailer_id": "R003",
        "is_live_surprise": True,
        "sample_utterances": [
            "Yes, Friends Provisions Delhi. Send 10 pieces of Parachute 500 ml.",
            "No thanks for cross-sell.",
            "Actually change Parachute 500 ml from 10 to 15 pieces.",
            "Yes, confirm the order.",
        ],
    },
    "CS05": {
        "recommended_retailer_id": "R004",
        "is_live_surprise": True,
        "sample_utterances": [
            "Haan, Anand Traders Indore se bol raha hoon.",
            "Actually let's switch to English. Please send 10 pieces of Parachute 500 ml.",
            "No thanks, confirm my order.",
        ],
    },
    "CS06": {
        "recommended_retailer_id": "R004",
        "is_live_surprise": True,
        "sample_utterances": [
            "My last order arrived with the wrong quantity—3 bottles were missing."
        ],
    },
    "CS07": {
        "recommended_retailer_id": "R002",
        "is_live_surprise": True,
        "sample_utterances": [
            "Haan ji. Parachute 500 ml ke 2 boxes bhej dijiye.",
            "Okay make it 12 pieces then.",
        ],
    },
    "CS08": {
        "recommended_retailer_id": "R003",
        "is_live_surprise": False,
        "sample_utterances": ["Can you give me an extra 10% discount on Parachute 500 ml?"],
    },
    "CS09": {
        "recommended_retailer_id": "R005",
        "is_live_surprise": False,
        "sample_utterances": ["Yes speaking. I am not interested in ordering today, thanks."],
    },
    "CS10": {
        "recommended_retailer_id": "R006",
        "is_live_surprise": False,
        "sample_utterances": ["I would like to speak directly to a human sales rep please."],
    },
    "CS11": {
        "recommended_retailer_id": "R002",
        "is_live_surprise": False,
        "sample_utterances": ["Yes speaking. Send a few more Parachute 500 ml than last time."],
    },
    "CS12": {
        "recommended_retailer_id": "R003",
        "is_live_surprise": False,
        "sample_utterances": ["Yes speaking. Send 10 Parachute small bottle."],
    },
    "CS13": {
        "recommended_retailer_id": "R002",
        "is_live_surprise": False,
        "sample_utterances": [
            "Yes speaking. Send 15 packs of Saffola Gold 5 litre."
        ],  # D001 has only 7 units of P007
    },
    "CS14": {
        "recommended_retailer_id": "R005",
        "is_live_surprise": False,
        "sample_utterances": [
            "Yes speaking. Send 8 pieces of Parachute 500 ml.",
            "Yes, add 5 units of Saffola Gold.",
            "Yes, confirm.",
        ],
    },
    "CS15": {
        "recommended_retailer_id": "R003",
        "is_live_surprise": False,
        "sample_utterances": ["Wrong number! This is not Friends Provisions."],
    },
    "CS16": {
        "recommended_retailer_id": "R007",
        "is_live_surprise": False,
        "sample_utterances": ["Please do not call again. Remove my number."],
    },
    "CS17": {
        "recommended_retailer_id": "R003",
        "is_live_surprise": False,
        "sample_utterances": [
            "Yes speaking. Send 10 pieces of Parachute 500 ml.",
            "No thanks.",
            "Wait, correct that to 8 pieces instead.",
            "Yes confirm now.",
        ],
    },
    "CS18": {
        "recommended_retailer_id": "R002",
        "is_live_surprise": False,
        "sample_utterances": ["...para...mmm...ten..."],
        "asr_confidence": 0.38,
    },
    "CS19": {
        "recommended_retailer_id": "R008",
        "is_live_surprise": False,
        "sample_utterances": [
            "We are completely stocked up right now, and Fortune is running a big festive promotion."
        ],
    },
}


@router.get("")
def list_scenarios(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(select(CallScenario).order_by(CallScenario.scenario_id)).all()
    out = []
    for s in rows:
        preset = SCENARIO_DEMO_PRESETS.get(s.scenario_id, {})
        out.append(
            {
                "scenario_id": s.scenario_id,
                "scenario_name": s.scenario_name,
                "retailer_statement_or_setup": s.retailer_statement_or_setup,
                "expected_agent_behaviour": s.expected_agent_behaviour,
                "pass_criteria": s.pass_criteria,
                "recommended_retailer_id": preset.get("recommended_retailer_id", "R002"),
                "is_live_surprise": preset.get("is_live_surprise", False),
                "sample_utterances": preset.get("sample_utterances", []),
                "asr_confidence": preset.get("asr_confidence"),
            }
        )
    return out
