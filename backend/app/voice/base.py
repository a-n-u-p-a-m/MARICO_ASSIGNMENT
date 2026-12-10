"""Abstract VoiceSessionAdapter interface & normalized WebSocket event protocol."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any

from app.domain.state_machine import OrderStateMachine
from app.domain.tools import ToolDispatcher

EventEmitter = Callable[[dict[str, Any]], Awaitable[None]]

# BCP-47 language codes for all 10 regional languages in Marico_Synthetic_Data.xlsx + English
LANGUAGE_BCP47_MAP: dict[str, str] = {
    "Hindi": "hi-IN",
    "English": "en-IN",
    "Gujarati": "gu-IN",
    "Marathi": "mr-IN",
    "Tamil": "ta-IN",
    "Telugu": "te-IN",
    "Kannada": "kn-IN",
    "Malayalam": "ml-IN",
    "Bengali": "bn-IN",
    "Odia": "od-IN",
    "Assamese": "as-IN",
}


class VoiceSessionAdapter(ABC):
    """Unified interface implemented by Gemini Live, Cascaded (Sarvam+Gemini), and Simulator modes."""

    mode_name: str = "base"

    def __init__(self, machine: OrderStateMachine, emit: EventEmitter) -> None:
        self.machine = machine
        self.tools = ToolDispatcher(machine)
        self.emit = emit
        self.active = False

    async def emit_state_snapshot(self) -> None:
        """Push latest deterministic cart, brief, and outcome state to the Live Inspector."""
        await self.emit(
            {
                "type": "state_update",
                "session_id": self.machine.state.session_id,
                "voice_mode": self.mode_name,
                "identity_status": self.machine.state.identity_status,
                "active_language": self.machine.state.active_language,
                "language_history": self.machine.state.language_history,
                "outcome": self.machine.state.outcome,
                "cart": self.machine.state.cart_summary().model_dump(),
                "oms_order": self.machine.state.confirmed_oms_payload,
                "callbacks_created": self.machine.state.callbacks_created,
                "escalations_created": self.machine.state.escalations_created,
                "insights_created": self.machine.state.insights_created,
            }
        )

    async def run_tool_and_emit(
        self, tool_name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Execute a deterministic tool, emit real-time audit events, and return serialized result."""
        result = self.tools.execute(tool_name, arguments)
        await self.emit(
            {
                "type": "tool_call",
                "tool": result.tool_name,
                "args": arguments or {},
                "ok": result.ok,
                "code": result.code,
                "message": result.message,
                "guardrail": result.guardrail_triggered,
                "data": result.data,
            }
        )
        if result.guardrail_triggered:
            await self.emit(
                {
                    "type": "guardrail_alert",
                    "guardrail": result.guardrail_triggered,
                    "code": result.code,
                    "message": result.message,
                }
            )
        await self.emit_state_snapshot()
        return result.model_dump()

    @abstractmethod
    async def start(self) -> None:
        """Initialize the voice session and deliver the outbound opening greeting."""

    @abstractmethod
    async def handle_user_text(
        self,
        text: str,
        language: str | None = None,
        asr_confidence: float | None = None,
    ) -> None:
        """Process a text utterance (or Web Speech transcript) from the retailer."""

    @abstractmethod
    async def handle_audio_chunk(self, pcm_base64: str, mime_type: str = "audio/pcm;rate=16000") -> None:
        """Stream an incoming microphone audio chunk from the browser."""

    async def handle_audio_commit(self) -> None:
        """Signal end of retailer utterance (used by cascaded turn-based STT)."""

    async def handle_barge_in(self) -> None:
        """Cancel in-flight TTS playback when the retailer interrupts."""
        await self.emit({"type": "playback_stop"})

    @abstractmethod
    async def stop(self) -> None:
        """Cleanly shut down upstream streams and finalize call logging."""
