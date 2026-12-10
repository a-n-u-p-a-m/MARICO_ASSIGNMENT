"""FastAPI application entrypoint for Marico AI General Trade Telecalling Agent."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import routes_catalog, routes_oms, routes_retailers, routes_scenarios, ws_call
from app.config import get_settings
from app.db.database import SessionLocal, init_db
from app.db.etl import EtlReport, seed_database_from_excel

_etl_report: EtlReport | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    global _etl_report
    init_db()
    db = SessionLocal()
    try:
        _etl_report = seed_database_from_excel(db, force_reset=False)
    finally:
        db.close()
    yield


settings = get_settings()

app = FastAPI(
    title="Marico AI General Trade Telecalling API",
    description=(
        "Dual-mode (Gemini Live + Cascaded Indic STT/TTS + Zero-Key Simulator) outbound voice "
        "telecalling agent backed by a deterministic order state machine and Distributor OMS."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(routes_retailers.router)
app.include_router(routes_catalog.router)
app.include_router(routes_oms.router)
app.include_router(routes_scenarios.router)
app.include_router(ws_call.router)


@app.get("/", tags=["System"])
def root() -> dict[str, str]:
    return {
        "service": "Marico AI General Trade Telecalling API",
        "status": "running",
        "swagger_docs": "/docs",
        "health": "/api/health",
        "frontend_console": "http://localhost:5173",
    }


@app.get("/api/health", tags=["System"])
def health_check() -> dict[str, Any]:
    cfg = get_settings()
    return {
        "status": "ok",
        "default_voice_mode": cfg.default_voice_mode,
        "available_voice_modes": cfg.available_voice_modes(),
        "etl": {
            "retailers_loaded": _etl_report.retailers_loaded if _etl_report else 0,
            "products_loaded": _etl_report.products_loaded if _etl_report else 0,
            "purchase_history_loaded": _etl_report.purchase_history_loaded if _etl_report else 0,
            "inventory_loaded": _etl_report.inventory_loaded if _etl_report else 0,
            "scenarios_loaded": _etl_report.scenarios_loaded if _etl_report else 0,
            "dnc_retailer_ids": _etl_report.dnc_retailer_ids if _etl_report else [],
            "audit_notes": _etl_report.audit_notes if _etl_report else [],
        },
    }
