"""VoiceAdapterFactory: creates the requested voice adapter with safe fallback when API keys are absent."""

from __future__ import annotations

from app.config import VoiceMode, get_settings
from app.domain.state_machine import OrderStateMachine
from app.voice.base import EventEmitter, VoiceSessionAdapter
from app.voice.cascaded import CascadedIndicVoiceAdapter
from app.voice.gemini_live import GeminiLiveVoiceAdapter
from app.voice.simulator import SimulatorVoiceAdapter


def create_voice_adapter(
    requested_mode: VoiceMode | str,
    machine: OrderStateMachine,
    emit: EventEmitter,
) -> tuple[VoiceSessionAdapter, str | None]:
    """Instantiate the requested VoiceSessionAdapter.

    Returns `(adapter, fallback_notice)` where `fallback_notice` explains if a mode fell back
    to `simulator` due to missing credentials in `.env`.
    """
    settings = get_settings()
    mode = (requested_mode or settings.default_voice_mode).strip().lower()

    if mode == "gemini_live":
        if settings.gemini_api_key:
            return GeminiLiveVoiceAdapter(machine, emit), None
        return (
            SimulatorVoiceAdapter(machine, emit),
            "GEMINI_API_KEY not set in .env — running in Zero-Key Simulator mode.",
        )

    if mode == "cascaded":
        if settings.gemini_api_key:
            notice = (
                None
                if settings.sarvam_api_key
                else "SARVAM_API_KEY not set — Cascaded mode active with Gemini LLM (text/browser audio)."
            )
            return CascadedIndicVoiceAdapter(machine, emit), notice
        return (
            SimulatorVoiceAdapter(machine, emit),
            "GEMINI_API_KEY & SARVAM_API_KEY not set in .env — running in Zero-Key Simulator mode.",
        )

    return SimulatorVoiceAdapter(machine, emit), None
