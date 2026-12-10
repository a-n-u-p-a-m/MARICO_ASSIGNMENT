"""Application configuration loaded from environment variables and optional .env file.

Supports three swappable voice execution modes:
- simulator: Zero-key deterministic engine + browser Web Speech fallback
- gemini_live: Mode 1 — Gemini 2.5 Flash Native Speech-to-Speech Live API
- cascaded: Mode 2 — Sarvam AI Indic STT/TTS + Gemini 2.5 Flash LLM
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv_file(env_path: Path) -> None:
    """Lightweight .env loader (no hard dependency on python-dotenv)."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv_file(PROJECT_ROOT / ".env")


VoiceMode = Literal["simulator", "gemini_live", "cascaded"]


def _resolve_project_path(raw_path: str) -> Path:
    p = Path(raw_path)
    return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()


def _resolve_database_url(raw_url: str) -> str:
    prefix = "sqlite:///"
    if raw_url.startswith(prefix) and raw_url != "sqlite:///:memory:":
        db_part = raw_url[len(prefix) :]
        p = Path(db_part)
        if not p.is_absolute():
            p = (PROJECT_ROOT / p).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return f"{prefix}{p.as_posix()}"
    return raw_url


class Settings(BaseModel):
    """Runtime settings for the Marico AI Telecalling Backend."""

    default_voice_mode: VoiceMode = Field(
        default_factory=lambda: os.getenv("DEFAULT_VOICE_MODE", "simulator")  # type: ignore[arg-type]
    )
    data_excel_path: Path = Field(
        default_factory=lambda: _resolve_project_path(
            os.getenv("DATA_EXCEL_PATH", str(PROJECT_ROOT / "Marico_Synthetic_Data.xlsx"))
        )
    )
    database_url: str = Field(
        default_factory=lambda: _resolve_database_url(
            os.getenv(
                "DATABASE_URL", f"sqlite:///{(BACKEND_ROOT / 'marico_telecaller.db').as_posix()}"
            )
        )
    )

    # Mode 1: Gemini Live API + LLM core
    gemini_api_key: str = Field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    gemini_live_model: str = Field(
        default_factory=lambda: os.getenv(
            "GEMINI_LIVE_MODEL", "gemini-2.5-flash-native-audio-preview-12-2025"
        )
    )
    gemini_text_model: str = Field(
        default_factory=lambda: os.getenv("GEMINI_TEXT_MODEL", "gemini-3.5-flash-lite")
    )

    # Mode 2: Cascaded Indic Voice Pipeline (Sarvam AI)
    sarvam_api_key: str = Field(default_factory=lambda: os.getenv("SARVAM_API_KEY", ""))
    sarvam_stt_model: str = Field(
        default_factory=lambda: os.getenv("SARVAM_STT_MODEL", "saaras:v3")
    )
    sarvam_tts_model: str = Field(
        default_factory=lambda: os.getenv("SARVAM_TTS_MODEL", "bulbul:v3")
    )
    sarvam_tts_speaker: str = Field(
        default_factory=lambda: os.getenv("SARVAM_TTS_SPEAKER", "ritu")
    )

    # Optional alternative providers
    openai_api_key: str = Field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    deepgram_api_key: str = Field(default_factory=lambda: os.getenv("DEEPGRAM_API_KEY", ""))
    elevenlabs_api_key: str = Field(default_factory=lambda: os.getenv("ELEVENLABS_API_KEY", ""))

    # Optional PSTN telephony
    telephony_provider: str = Field(default_factory=lambda: os.getenv("TELEPHONY_PROVIDER", "none"))
    exotel_api_key: str = Field(default_factory=lambda: os.getenv("EXOTEL_API_KEY", ""))
    exotel_api_token: str = Field(default_factory=lambda: os.getenv("EXOTEL_API_TOKEN", ""))
    exotel_sid: str = Field(default_factory=lambda: os.getenv("EXOTEL_SID", ""))

    # Server
    backend_host: str = Field(default_factory=lambda: os.getenv("BACKEND_HOST", "0.0.0.0"))
    backend_port: int = Field(default_factory=lambda: int(os.getenv("BACKEND_PORT", "8000")))
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            o.strip()
            for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(
                ","
            )
            if o.strip()
        ]
    )

    def available_voice_modes(self) -> dict[str, bool]:
        """Report which voice modes have credentials configured right now."""
        return {
            "simulator": True,
            "gemini_live": bool(self.gemini_api_key),
            "cascaded": bool(self.gemini_api_key and self.sarvam_api_key),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()
