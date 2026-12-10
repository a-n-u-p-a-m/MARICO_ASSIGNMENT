"""Mode 2: Cascaded Streaming Indic Voice Adapter.

Pipeline:
  1. Sarvam AI Saaras v4 STT (10+ Indian languages + English code-switching + ASR confidence)
  2. Gemini 3.5 Flash Lite LLM with deterministic multi-turn function calling (11 tools)
  3. Sarvam AI Bulbul v3 Neural Indic TTS (natural regional Indian voice output)

Best suited for:
- Full 10-language regional Indian accent fidelity (including Odia, Assamese, Malayalam, Gujarati)
- Explicit ASR confidence checks (CS18)
- Production 5-Lakh/day cost-optimized modular architecture
"""

from __future__ import annotations

import base64
import io
import logging
import wave
from typing import Any

import httpx

from app.config import get_settings
from app.domain.state_machine import OrderStateMachine
from app.domain.tools import TOOL_DECLARATIONS
from app.voice.base import LANGUAGE_BCP47_MAP, EventEmitter, VoiceSessionAdapter
from app.voice.prompts import build_agent_system_prompt, build_opening_greeting

logger = logging.getLogger(__name__)

SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"

BCP47_TO_LANGUAGE = {v: k for k, v in LANGUAGE_BCP47_MAP.items()}


def _pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class CascadedIndicVoiceAdapter(VoiceSessionAdapter):
    """Modular STT -> Tool-Calling LLM -> Indic TTS adapter."""

    mode_name = "cascaded"

    def __init__(self, machine: OrderStateMachine, emit: EventEmitter) -> None:
        super().__init__(machine, emit)
        self.settings = get_settings()
        self._pcm_buffer = bytearray()
        self._history: list[dict[str, Any]] = []
        self._http = httpx.AsyncClient(timeout=30.0)
        self._system_prompt = build_agent_system_prompt(self.machine.brief)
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
            raise RuntimeError("GEMINI_API_KEY is required for cascaded mode LLM orchestration.")

        self.active = True
        await self.emit_state_snapshot()

        greeting = build_opening_greeting(self.machine.brief)
        self._history.append(
            {"role": "user", "parts": [{"text": "The outbound call connected. Greet the retailer politely."}]}
        )
        self._history.append({"role": "model", "parts": [{"text": greeting}]})
        turn = self.machine.add_transcript_turn("agent", greeting)
        await self.emit({"type": "transcript", **turn})
        await self._synthesize_and_emit_tts(greeting, self.machine.state.active_language)

    async def handle_audio_chunk(self, pcm_base64: str, mime_type: str = "audio/pcm;rate=16000") -> None:
        self._pcm_buffer.extend(base64.b64decode(pcm_base64))

    async def handle_audio_commit(self) -> None:
        if not self._pcm_buffer:
            return
        pcm_bytes = bytes(self._pcm_buffer)
        self._pcm_buffer.clear()

        if not self.settings.sarvam_api_key:
            await self.emit(
                {
                    "type": "error",
                    "message": "SARVAM_API_KEY not configured; send text input or configure Sarvam for STT.",
                }
            )
            return

        # Ignore ultra-short accidental clicks (< 0.25s at 16kHz PCM16 = 8,000 bytes)
        if len(pcm_bytes) < 8000:
            return

        # Sarvam REST /speech-to-text enforces a 30s max duration per request.
        # Split longer recordings into <= 25s chunks (16000 Hz * 2 bytes * 25s = 800,000 bytes).
        max_chunk_bytes = 16000 * 2 * 25
        chunks = [
            pcm_bytes[i : i + max_chunk_bytes]
            for i in range(0, len(pcm_bytes), max_chunk_bytes)
        ]

        # Upgrade deprecated saarika:* automatically and prefer saaras:v4 first
        configured_stt = self.settings.sarvam_stt_model.strip()
        if configured_stt.startswith("saarika") or configured_stt == "saaras:v3":
            configured_stt = "saaras:v4"
        stt_candidates = list(dict.fromkeys([configured_stt, "saaras:v4", "saaras:v3"]))

        transcripts: list[str] = []
        detected_lang = self.machine.state.active_language
        confidences: list[float] = []
        last_err: str | None = None

        for idx, chunk in enumerate(chunks):
            wav_bytes = _pcm16_to_wav_bytes(chunk, sample_rate=16000)
            payload = None
            for stt_model in stt_candidates:
                try:
                    resp = await self._http.post(
                        SARVAM_STT_URL,
                        headers={"api-subscription-key": self.settings.sarvam_api_key},
                        data={
                            "model": stt_model,
                            "language_code": "unknown",  # Seamless Hindi <-> English code-switching
                            "mode": "transcribe",
                        },
                        files={"file": (f"utterance_{idx}.wav", wav_bytes, "audio/wav")},
                    )
                    if resp.status_code >= 400:
                        last_err = f"{stt_model} HTTP {resp.status_code}: {resp.text[:200]}"
                        logger.warning("Sarvam STT failed: %s", last_err)
                        continue
                    payload = resp.json()
                    break
                except Exception as exc:
                    last_err = str(exc)
                    logger.warning("Sarvam STT exception (%s): %s", stt_model, exc)

            if payload is None:
                await self.emit({"type": "error", "message": f"Sarvam STT error: {last_err}"})
                return

            part_text = str(payload.get("transcript", "")).strip()
            if part_text:
                transcripts.append(part_text)
            detected_bcp = payload.get("language_code")
            if detected_bcp in BCP47_TO_LANGUAGE:
                detected_lang = BCP47_TO_LANGUAGE[detected_bcp]
            prob = payload.get("language_probability")
            if isinstance(prob, (int, float)):
                confidences.append(float(prob))

        full_transcript = " ".join(transcripts).strip()
        avg_confidence = (sum(confidences) / len(confidences)) if confidences else None
        if full_transcript:
            await self.handle_user_text(
                full_transcript, language=detected_lang, asr_confidence=avg_confidence
            )

    async def handle_user_text(
        self,
        text: str,
        language: str | None = None,
        asr_confidence: float | None = None,
    ) -> None:
        if not self.active:
            return

        turn = self.machine.add_transcript_turn("retailer", text, language=language, asr_confidence=asr_confidence)
        await self.emit({"type": "transcript", **turn})

        user_msg = text
        if asr_confidence is not None and asr_confidence < 0.65:
            user_msg = (
                f"[LOW_ASR_CONFIDENCE={asr_confidence:.2f}] Unclear retailer speech: '{text}'. "
                "Ask politely for repetition; never guess SKU or quantity."
            )

        self._history.append({"role": "user", "parts": [{"text": user_msg}]})
        reply_text = await self._run_gemini_tool_loop()
        if reply_text:
            agent_turn = self.machine.add_transcript_turn("agent", reply_text)
            await self.emit({"type": "transcript", **agent_turn})
            await self._synthesize_and_emit_tts(reply_text, self.machine.state.active_language)

    async def _run_gemini_tool_loop(self) -> str:
        from google import genai  # type: ignore[import-not-found]
        from google.genai import types  # type: ignore[import-not-found]

        client = genai.Client(
            api_key=self.settings.gemini_api_key,
            http_options=types.HttpOptions(api_version="v1beta"),
        )
        config = types.GenerateContentConfig(
            system_instruction=self._system_prompt,
            tools=[{"function_declarations": TOOL_DECLARATIONS}],
            temperature=0.3,
        )

        # Auto-upgrade deprecated gemini-2.5-flash for new AI Studio projects
        configured_model = self.settings.gemini_text_model.strip()
        if configured_model in {"gemini-2.5-flash", "models/gemini-2.5-flash"}:
            configured_model = "gemini-3.5-flash-lite"
        model_candidates = list(
            dict.fromkeys([configured_model, "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"])
        )

        async def _call_model():
            last_exc: Exception | None = None
            for model_name in model_candidates:
                try:
                    return await client.aio.models.generate_content(
                        model=model_name,
                        contents=self._history,
                        config=config,
                    )
                except Exception as exc:
                    last_exc = exc
                    if "404" in str(exc) or "NOT_FOUND" in str(exc):
                        logger.warning("Gemini text model '%s' unavailable: %s", model_name, exc)
                        continue
                    raise
            raise RuntimeError(f"No configured Gemini text model succeeded: {last_exc}")

        # Up to 5 tool-calling hops per conversational turn
        for _ in range(5):
            response = await _call_model()
            if not getattr(response, "candidates", None):
                break
            candidate = response.candidates[0]
            content = candidate.content
            parts = (content.parts or []) if content else []

            fn_calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
            if not fn_calls:
                text_reply = "".join(p.text for p in parts if getattr(p, "text", None)).strip()
                if text_reply:
                    self._history.append({"role": "model", "parts": [{"text": text_reply}]})
                    return text_reply
                break

            # Append model's tool-call turn and execute each deterministic tool
            self._history.append(content)
            response_parts = []
            for fc in fn_calls:
                result_dict = await self.run_tool_and_emit(fc.name, dict(fc.args or {}))
                response_parts.append(
                    types.Part.from_function_response(name=fc.name, response=result_dict)
                )
            self._history.append(types.Content(role="user", parts=response_parts))

        return "Maaf kijiye, kya aap ek baar phir se bata sakte hain?"

    async def _synthesize_and_emit_tts(self, text: str, language: str) -> None:
        if not text.strip():
            return
        if not self.settings.sarvam_api_key:
            await self.emit({"type": "tts_fallback", "text": text, "language": language})
            return

        # Sarvam Bulbul supports hi-IN, en-IN, bn-IN, ta-IN, te-IN, kn-IN, ml-IN, mr-IN, gu-IN, pa-IN, od-IN
        target_lang = LANGUAGE_BCP47_MAP.get(language, "hi-IN")
        if target_lang == "as-IN":
            target_lang = "hi-IN"

        # Auto-upgrade deprecated bulbul:v2 / anushka config to bulbul:v3 / ritu
        configured_model = self.settings.sarvam_tts_model.strip()
        configured_speaker = self.settings.sarvam_tts_speaker.strip()
        if configured_model == "bulbul:v2":
            configured_model = "bulbul:v3"
        if configured_speaker.lower() == "anushka" and configured_model == "bulbul:v3":
            configured_speaker = "ritu"

        attempts = [
            (
                configured_model,
                {
                    "text": text[:1500],
                    "target_language_code": target_lang,
                    "speaker": configured_speaker or "ritu",
                    "model": configured_model,
                    "pace": 1.0,
                    "output_audio_codec": "wav",
                },
            ),
            (
                "bulbul:v3-default",
                {
                    "text": text[:1500],
                    "target_language_code": target_lang,
                    "speaker": "shubh",
                    "model": "bulbul:v3",
                    "output_audio_codec": "wav",
                },
            ),
            (
                "bulbul:v2-legacy",
                {
                    "inputs": [text[:500]],
                    "target_language_code": target_lang,
                    "speaker": "anushka",
                    "model": "bulbul:v2",
                    "enable_preprocessing": True,
                },
            ),
        ]

        last_err: str | None = None
        for label, body in attempts:
            try:
                resp = await self._http.post(
                    SARVAM_TTS_URL,
                    headers={
                        "api-subscription-key": self.settings.sarvam_api_key,
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
                if resp.status_code >= 400:
                    last_err = f"{label} HTTP {resp.status_code}: {resp.text[:220]}"
                    logger.warning("Sarvam TTS attempt failed: %s", last_err)
                    continue
                data = resp.json()
                audios = data.get("audios") or ([] if not data.get("audio") else [data["audio"]])
                if audios:
                    await self.emit(
                        {
                            "type": "audio_out",
                            "audio_base64": audios[0],
                            "mime_type": "audio/wav",
                        }
                    )
                    return
                last_err = f"{label}: empty audio payload"
            except Exception as exc:
                last_err = f"{label}: {exc}"
                logger.warning("Sarvam TTS exception: %s", last_err)

        # Surface exact error and fall back to browser voice so user still hears speech
        await self.emit({"type": "error", "message": f"Sarvam TTS failed ({last_err}); using browser voice fallback."})
        await self.emit({"type": "tts_fallback", "text": text, "language": language})

    async def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        self.active = False
        await self._http.aclose()
        summary = self.machine.close_call()
        await self.emit({"type": "session_ended", **summary})
