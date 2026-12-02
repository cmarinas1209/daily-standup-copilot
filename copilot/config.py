"""Central configuration. Everything secret or environment-specific comes from .env (never hardcoded)."""
from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    groq_api_key: str
    groq_model: str
    gemini_api_key: str
    gemini_model: str
    llm_mode: str            # "gemini", "groq" or "offline" (deterministic fallbacks, no network)
    me: str                  # handle of the user the copilot works for
    now: datetime            # pinned "current time" so the demo is reproducible
    data_dir: Path
    log_dir: Path
    activity_source: str     # "mock" or "github"
    github_token: str
    github_repo: str
    max_tool_calls: int      # per user turn
    max_writes_per_turn: int

    @property
    def llm_model(self) -> str:
        """Model name of the active provider ("-" when offline)."""
        return {"gemini": self.gemini_model, "groq": self.groq_model}.get(self.llm_mode, "-")

    @property
    def llm_label(self) -> str:
        return f"{self.llm_mode.capitalize()} · {self.llm_model}" if self.llm_mode != "offline" else "offline"


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def load_settings(**overrides) -> Settings:
    key = os.getenv("GROQ_API_KEY", "").strip()
    gemini_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    mode = os.getenv("LLM_MODE", "auto").strip().lower()
    if mode not in {"auto", "gemini", "groq", "offline"}:
        mode = "auto"
    if (mode == "gemini" and not gemini_key) or (mode == "groq" and not key):
        mode = "auto"
    if mode == "auto":
        mode = "gemini" if gemini_key else "groq" if key else "offline"

    now_raw = os.getenv("COPILOT_NOW", "2026-12-09T09:00:00").strip()
    now = datetime.now().replace(microsecond=0) if now_raw.lower() == "now" else datetime.fromisoformat(now_raw)

    settings = Settings(
        groq_api_key=key,
        groq_model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip(),
        gemini_api_key=gemini_key,
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest").strip(),
        llm_mode=mode,
        me=os.getenv("COPILOT_USER", "alex").strip(),
        now=now,
        data_dir=Path(os.getenv("DATA_DIR", str(ROOT / "data"))),
        log_dir=Path(os.getenv("LOG_DIR", str(ROOT / "logs"))),
        activity_source=os.getenv("DEV_ACTIVITY_SOURCE", "mock").strip().lower(),
        github_token=os.getenv("GITHUB_TOKEN", "").strip(),
        github_repo=os.getenv("GITHUB_REPO", "").strip(),
        max_tool_calls=_int("MAX_TOOL_CALLS_PER_TURN", 10),
        max_writes_per_turn=_int("MAX_WRITES_PER_TURN", 3),
    )
    return dataclasses.replace(settings, **overrides) if overrides else settings
