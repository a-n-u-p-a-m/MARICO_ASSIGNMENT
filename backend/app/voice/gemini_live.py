"""Mode 1: Gemini 2.5 Flash Native Audio Live API Adapter.

Uses the official `google-genai` async Live API over WebSockets:
- Streams 16kHz PCM audio in & 24kHz PCM audio out with sub-500ms latency
- Native barge-in / interruption handling
- Seamless mid-call multilingual & Hinglish code-switching
- Routes all 11 function calls through the deterministic ToolDispatcher
"""

from __future__ import annotations

import asyncio
import base64
import logging
from typing import Any

from app.config import get_settings
from app.domain.state_machine import OrderStateMachine
from app.domain.tools import TOOL_DECLARATIONS
from app.voice.base import EventEmitter, VoiceSessionAdapter
from app.voice.prompts import build_agent_system_prompt

logger = logging.getLogger(__name__)


class GeminiLiveVoiceAdapter(VoiceSessionAdapter):
    """Native Speech-to-Speech Voice Adapter powered by Gemini 2.5 Flash Live API."""

    mode_name = "gemini_live"

    def __init__(self, machine: OrderStateMachine, emit: EventEmitter) -> None:
        super().__init__(machine, emit)
        self.settings = get_settings()
        self._session_cm: Any = None
        self._session: Any = None
        self._recv_task: asyncio.Task[None] | None = None
        self._send_lock = asyncio.Lock()
        self._tool_in_flight = False
        self._stopped = False

    async def start(self) -> None:
        if self.machine.state.outcome == "BLOCKED_DNC":
            await self.emit(
                {
                    "type": "guardrail_alert",
                    "guardrail": "DNC_PRECALL_GATE",
                    "code": "BLOCKED_DNC",
                    "message": f"Call blocked: {self.machine.retailer.retailer_name} has Do_Not_Call_Flag=Yes.",
                }
            )
            await self.emit_state_snapshot()
            return

        if not self.settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured for gemini_live mode.")

        from google import genai  # type: ignore[import-not-found]
        from google.genai import types  # type: ignore[import-not-found]

        # google-genai 3.x defaults to api_version='v1' and a trailing slash on base_url,
        # which breaks the BidiGenerateContent Live WebSocket path with HTTP 404.
        # Explicitly target v1beta without trailing slash.
        client = genai.Client(
            api_key=self.settings.gemini_api_key,
            http_options=types.HttpOptions(
                api_version="v1beta",
                base_url="https://generativelanguage.googleapis.com",
            ),
        )
        system_prompt = build_agent_system_prompt(self.machine.brief)

        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=types.Content(parts=[types.Part(text=system_prompt)]),
            tools=[{"function_declarations": TOOL_DECLARATIONS}],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Aoede")
                )
            ),
            thinking_config=types.ThinkingConfig(thinking_budget=0),
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                    prefix_padding_ms=200,
                    silence_duration_ms=800,
                )
            ),
            input_audio_transcription={},
            output_audio_transcription={},
        )

        # Upgrade deprecated -09-2025 tag automatically if still present in .env
        configured_model = self.settings.gemini_live_model.strip()
        if configured_model == "gemini-2.5-flash-native-audio-preview-09-2025":
            configured_model = "gemini-2.5-flash-native-audio-preview-12-2025"

        candidate_models = list(
            dict.fromkeys(
                [
                    configured_model,
                    "gemini-2.5-flash-native-audio-preview-12-2025",
                    "gemini-2.5-flash-native-audio-latest",
                ]
            )
        )

        last_err: Exception | None = None
        for model_name in candidate_models:
            try:
                cm = client.aio.live.connect(model=model_name, config=config)
                self._session = await cm.__aenter__()
                self._session_cm = cm
                logger.info("Connected to Gemini Live API using model '%s'", model_name)
                last_err = None
                break
            except Exception as exc:
                logger.warning("Gemini Live connect failed for model '%s': %s", model_name, exc)
                last_err = exc

        if last_err is not None or self._session is None:
            raise RuntimeError(f"Could not connect to Gemini Live API: {last_err}")

        self.active = True
        self._recv_task = asyncio.create_task(self._receive_loop())
        await self.emit_state_snapshot()

        # Trigger outbound opening greeting
        async with self._send_lock:
            await self._session.send_client_content(
                turns=types.Content(
                    role="user",
                    parts=[
                        types.Part(
                            text=(
                                f"The outbound call has just connected. Greet {self.machine.brief.retailer_name} "
                                f"warmly in {self.machine.brief.preferred_language} and verify store identity "
                                "before mentioning any purchase history."
                            )
                        )
                    ],
                ),
                turn_complete=True,
            )

    async def _receive_loop(self) -> None:
        from google.genai import types  # type: ignore[import-not-found]

        agent_text_buf: list[str] = []
        user_text_buf: list[str] = []

        async def _flush_user_text() -> None:
            if user_text_buf:
                full_u = "".join(user_text_buf).strip()
                user_text_buf.clear()
                if full_u:
                    turn = self.machine.add_transcript_turn("retailer", full_u)
                    await self.emit({"type": "transcript", **turn})

        async def _flush_agent_text() -> None:
            if agent_text_buf:
                full_a = "".join(agent_text_buf).strip()
                agent_text_buf.clear()
                if full_a:
                    turn = self.machine.add_transcript_turn("agent", full_a)
                    await self.emit({"type": "transcript", **turn})

        try:
            # IMPORTANT: google-genai's AsyncSession.receive() breaks after each turn_complete.
            # Loop while self.active so subsequent user turns and tool calls keep streaming.
            while self.active and self._session is not None:
                got_message = False
                async for response in self._session.receive():
                    got_message = True

                    # 1. Server content (audio + transcriptions + interruptions)
                    server_content = getattr(response, "server_content", None)
                    if server_content is not None:
                        if getattr(server_content, "interrupted", False):
                            await _flush_agent_text()
                            await self.emit({"type": "playback_stop"})

                        in_tx = getattr(server_content, "input_transcription", None)
                        if in_tx and getattr(in_tx, "text", None):
                            user_text_buf.append(in_tx.text)

                        out_tx = getattr(server_content, "output_transcription", None)
                        if out_tx and getattr(out_tx, "text", None):
                            await _flush_user_text()
                            agent_text_buf.append(out_tx.text)

                        model_turn = getattr(server_content, "model_turn", None)
                        if model_turn and getattr(model_turn, "parts", None):
                            await _flush_user_text()
                            for part in model_turn.parts:
                                inline = getattr(part, "inline_data", None)
                                if inline and getattr(inline, "data", None):
                                    raw_bytes = inline.data
                                    b64 = (
                                        base64.b64encode(raw_bytes).decode("ascii")
                                        if isinstance(raw_bytes, (bytes, bytearray))
                                        else str(raw_bytes)
                                    )
                                    await self.emit(
                                        {
                                            "type": "audio_out",
                                            "audio_base64": b64,
                                            "mime_type": getattr(
                                                inline, "mime_type", "audio/pcm;rate=24000"
                                            ),
                                        }
                                    )

                        if getattr(server_content, "turn_complete", False):
                            await _flush_user_text()
                            await _flush_agent_text()

                    # 2. Deterministic Function Calling
                    tool_call = getattr(response, "tool_call", None)
                    if tool_call and getattr(tool_call, "function_calls", None):
                        await _flush_user_text()
                        self._tool_in_flight = True
                        try:
                            fn_responses = []
                            for fc in tool_call.function_calls:
                                result_dict = await self.run_tool_and_emit(
                                    fc.name, dict(fc.args or {})
                                )
                                fn_responses.append(
                                    types.FunctionResponse(
                                        id=fc.id,
                                        name=fc.name,
                                        response=result_dict,
                                    )
                                )
                            async with self._send_lock:
                                await self._session.send_tool_response(
                                    function_responses=fn_responses
                                )
                        finally:
                            self._tool_in_flight = False

                if not got_message:
                    break

        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.exception("Gemini Live receive loop error")
            await self.emit({"type": "error", "message": f"Gemini Live stream error: {exc}"})

    async def handle_user_text(
        self,
        text: str,
        language: str | None = None,
        asr_confidence: float | None = None,
    ) -> None:
        if not self._session:
            return
        from google.genai import types  # type: ignore[import-not-found]

        turn = self.machine.add_transcript_turn("retailer", text, language=language, asr_confidence=asr_confidence)
        await self.emit({"type": "transcript", **turn})

        prompt_text = text
        if asr_confidence is not None and asr_confidence < 0.65:
            prompt_text = (
                f"[LOW ASR CONFIDENCE={asr_confidence:.2f}] Retailer audio was unclear: '{text}'. "
                "Do NOT guess SKU or quantity; politely ask them to repeat clearly."
            )

        async with self._send_lock:
            await self._session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=prompt_text)]),
                turn_complete=True,
            )

    async def handle_audio_chunk(self, pcm_base64: str, mime_type: str = "audio/pcm;rate=16000") -> None:
        if not self._session or self._tool_in_flight:
            return
        from google.genai import types  # type: ignore[import-not-found]

        pcm_bytes = base64.b64decode(pcm_base64)
        async with self._send_lock:
            await self._session.send_realtime_input(
                audio=types.Blob(data=pcm_bytes, mime_type=mime_type)
            )

    async def handle_audio_commit(self) -> None:
        if not self._session:
            return
        async with self._send_lock:
            await self._session.send_realtime_input(audio_stream_end=True)

    async def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        self.active = False
        if self._recv_task:
            self._recv_task.cancel()
            try:
                await self._recv_task
            except asyncio.CancelledError:
                pass
            self._recv_task = None
        if self._session_cm:
            try:
                await self._session_cm.__aexit__(None, None, None)
            except Exception:
                pass
            self._session_cm = None
            self._session = None
        summary = self.machine.close_call()
        await self.emit({"type": "session_ended", **summary})
