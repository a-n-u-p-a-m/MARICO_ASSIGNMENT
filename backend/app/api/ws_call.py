"""WebSocket /ws/call/{session_id} handler bridging browser audio/text with active VoiceAdapter."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.db.database import SessionLocal
from app.domain.state_machine import OrderStateMachine
from app.voice.base import VoiceSessionAdapter
from app.voice.factory import create_voice_adapter

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Live Voice WebSocket"])


@router.websocket("/ws/call/{session_id}")
async def call_websocket(websocket: WebSocket, session_id: str) -> None:
    await websocket.accept()
    db = SessionLocal()
    adapter: VoiceSessionAdapter | None = None

    async def emit(event: dict[str, Any]) -> None:
        await websocket.send_json(event)

    try:
        while True:
            msg = await websocket.receive_json()
            msg_type = msg.get("type")

            if msg_type == "start_session":
                if adapter is not None:
                    await adapter.stop()

                retailer_id = str(msg.get("retailer_id", "R002")).upper()
                requested_mode = str(msg.get("voice_mode", "simulator"))
                scenario_id = msg.get("scenario_id")
                allow_dnc_override = bool(msg.get("allow_dnc_override", False))

                try:
                    machine = OrderStateMachine(
                        db=db,
                        retailer_id=retailer_id,
                        voice_mode=requested_mode,
                        scenario_id=scenario_id,
                        session_id=session_id,
                        allow_dnc_override=allow_dnc_override,
                    )
                except ValueError as exc:
                    await emit({"type": "error", "message": str(exc)})
                    continue

                adapter, fallback_notice = create_voice_adapter(requested_mode, machine, emit)
                # Persist the actual resolved voice mode (e.g., if keys fell back to simulator)
                if machine.state.voice_mode != adapter.mode_name:
                    machine.state.voice_mode = adapter.mode_name
                    machine._persist_session_log()

                await emit(
                    {
                        "type": "session_started",
                        "session_id": machine.state.session_id,
                        "voice_mode": adapter.mode_name,
                        "requested_mode": requested_mode,
                        "fallback_notice": fallback_notice,
                        "brief": machine.brief.model_dump(),
                    }
                )
                try:
                    await adapter.start()
                except Exception as exc:
                    logger.exception("Failed to start adapter in session %s", session_id)
                    await emit({"type": "error", "message": f"Failed to start voice session: {exc}"})
                    try:
                        await adapter.stop()
                    except Exception:
                        pass
                    adapter = None

            elif msg_type == "user_text" and adapter is not None:
                text = str(msg.get("text", "")).strip()
                if text:
                    try:
                        await adapter.handle_user_text(
                            text=text,
                            language=msg.get("language"),
                            asr_confidence=msg.get("asr_confidence"),
                        )
                    except Exception as exc:
                        logger.exception("Error handling user_text in session %s", session_id)
                        await emit({"type": "error", "message": f"Turn error: {exc}"})

            elif msg_type == "audio_chunk" and adapter is not None:
                pcm_b64 = msg.get("audio_base64")
                if pcm_b64:
                    try:
                        await adapter.handle_audio_chunk(
                            pcm_base64=str(pcm_b64),
                            mime_type=str(msg.get("mime_type", "audio/pcm;rate=16000")),
                        )
                    except Exception as exc:
                        logger.warning("Audio chunk error in session %s: %s", session_id, exc)

            elif msg_type == "audio_commit" and adapter is not None:
                try:
                    await adapter.handle_audio_commit()
                except Exception as exc:
                    logger.exception("Error handling audio_commit in session %s", session_id)
                    await emit({"type": "error", "message": f"Audio commit error: {exc}"})

            elif msg_type == "barge_in" and adapter is not None:
                await adapter.handle_barge_in()

            elif msg_type == "end_call" and adapter is not None:
                await adapter.stop()
                adapter = None

    except WebSocketDisconnect:
        if adapter is not None:
            try:
                await adapter.stop()
            except Exception:
                pass
    except Exception as exc:
        logger.exception("WebSocket session %s error", session_id)
        try:
            await emit({"type": "error", "message": str(exc)})
        except Exception:
            pass
    finally:
        if adapter is not None:
            try:
                await adapter.stop()
            except Exception:
                pass
        db.close()
