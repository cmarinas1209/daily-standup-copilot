"""Small shared helpers."""
from __future__ import annotations

import os
import re
from datetime import datetime, time, timedelta

from . import config  # noqa: F401  (ensures .env is loaded before reading TICKET_PREFIX)

TICKET_PREFIX = os.getenv("TICKET_PREFIX", "APP")
TICKET_RE = re.compile(rf"\b{re.escape(TICKET_PREFIX)}-\d+\b", re.IGNORECASE)


def parse_dt(value) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(str(value).replace("Z", "")).replace(tzinfo=None)


def trunc(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def start_of_day(now: datetime, days_back: int = 0) -> datetime:
    return datetime.combine(now.date() - timedelta(days=days_back), time.min)


def find_ticket_ids(text: str | None) -> list[str]:
    """Ticket IDs mentioned in text, upper-cased, de-duplicated, in order."""
    return list(dict.fromkeys(m.upper() for m in TICKET_RE.findall(text or "")))
