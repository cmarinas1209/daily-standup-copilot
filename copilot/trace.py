"""Per-turn trace of what every agent did. Each event is also written to logs/copilot.log
so supervisor routing and every tool call are visible outside the UI."""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime
from pathlib import Path

from .safeguards import redact

logger = logging.getLogger("copilot")
_configured = False


def setup_logging(log_dir: Path, console: bool = True, level: int = logging.INFO) -> None:
    global _configured
    if _configured:
        return
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S")
    fh = logging.FileHandler(log_dir / "copilot.log", encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    if console:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        logger.addHandler(sh)
    logger.setLevel(level)
    logger.propagate = False
    _configured = True


class Trace:
    def __init__(self) -> None:
        self.events: list[dict] = []

    def add(self, agent: str, kind: str, message: str, **data) -> dict:
        message, _ = redact(message)
        data_json = ""
        if data:
            data_json, _ = redact(json.dumps(data, default=str, ensure_ascii=False))
        event = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "agent": agent,
            "kind": kind,
            "message": message,
            "data": json.loads(data_json) if data_json else {},
        }
        self.events.append(event)
        line = f"[{agent.upper()}] {kind}: {message}"
        if data_json:
            line += f"  {data_json[:300]}"
        logger.info(line)
        return event

    def lines(self) -> list[str]:
        return [f"[{e['agent'].upper()}] {e['kind']}: {e['message']}" for e in self.events]
