"""Supervisor: routes each user turn to workers and owns the per-turn budget, trace and approvals.

  standup -> Board Scanner (gather) -> Blocker Detector (rules) -> Writer (draft) -> persist
  explain -> Board Scanner (read-only Q&A / ticket explainer)
  action  -> Writer (action mode; write tools are queued for human approval)
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from ..approvals import ApprovalQueue
from ..config import Settings, load_settings
from ..data_store import DataStore
from ..llm import LLMClient, LLMUnavailable
from ..safeguards import redact, register_secret
from ..tools import write_tools as W
from ..tools.registry import ToolContext, ToolRegistry
from ..trace import Trace, logger, setup_logging
from . import prompts
from .base import TurnBudget
from .blocker_detector import BlockerDetector
from .board_scanner import BoardScanner
from .writer import Writer

ROUTES = ("standup", "explain", "action")

# Write intent is judged ONLY from the user's own message, never from ticket/doc text.
WRITE_INTENT = re.compile(r"""(?ix)
    \b(?:post|add|leave|write|drop)\b[^.?!]{0,40}\bcomment\b
  | \bcomment\s+on\b
  | (?<!an\s)(?<!the\s)\b(?:mark|move|set|change|update|close|reopen|resolve)\b[^.?!]{0,40}
        \b(?:status|as|to|tickets?|[a-z]+-\d+)\b
  | \b(?:ping|notify|nudge|remind|message|dm)\s+@?[a-z]+
  | \b(?:create|file|raise)\s+(?:[\w-]+\s+){0,3}?(?:ticket|issue|bug|task|story)\b
  | \b(?:open|add|make|log)\s+(?:a|an|another)\s+(?:[\w-]+\s+){0,2}?(?:ticket|issue|bug|task|story)\b
""")
STANDUP_INTENT = re.compile(r"(?i)\b(stand-?\s?up|morning|daily|blocking me|blockers?|what did i do|plan for today)\b")


def has_write_intent(message: str) -> bool:
    return bool(WRITE_INTENT.search(message))


def keyword_route(message: str) -> str:
    if has_write_intent(message):
        return "action"
    if STANDUP_INTENT.search(message):
        return "standup"
    return "explain"


@dataclass
class TurnResult:
    route: str
    route_method: str
    text: str
    trace: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    standup: dict | None = None
    tool_calls_used: int = 0


class Supervisor:
    name = "supervisor"

    def __init__(self, settings: Settings | None = None, console_logs: bool = True):
        self.settings = settings or load_settings()
        setup_logging(self.settings.log_dir, console=console_logs)
        register_secret(self.settings.groq_api_key)
        register_secret(self.settings.gemini_api_key)
        register_secret(self.settings.github_token)
        self.store = DataStore(self.settings)
        self.approvals = ApprovalQueue()
        self.llm = LLMClient(self.settings)

    # ------------------------------------------------------------------------------------------
    def route(self, message: str, trace: Trace) -> tuple[str, str, str]:
        if self.llm.enabled:
            try:
                msg = self.llm.chat([{"role": "system", "content": prompts.ROUTER},
                                     {"role": "user", "content": message}],
                                    json_mode=True, temperature=0, max_tokens=80)
                data = json.loads(msg.content or "{}")
                route = str(data.get("route", "")).lower()
                if route in ROUTES:
                    if route == "action" and not has_write_intent(message):
                        trace.add("safeguard", "route_guard",
                                  "LLM chose 'action' but the user's message has no explicit write request; "
                                  "downgraded to read-only 'explain'")
                        return "explain", str(data.get("reason", "")), "llm+guard"
                    return route, str(data.get("reason", "")), "llm"
                trace.add(self.name, "router_fallback", f"invalid route {route!r}; using keyword rules")
            except (LLMUnavailable, json.JSONDecodeError, AttributeError) as exc:
                trace.add(self.name, "router_fallback", f"{str(exc)[:120]}; using keyword rules")
        return keyword_route(message), "keyword rules", "keyword"

    def handle(self, message: str) -> TurnResult:
        trace = Trace()
        budget = TurnBudget(self.settings.max_tool_calls)
        registry = ToolRegistry(ToolContext(self.store, self.settings), self.approvals, trace,
                                self.settings.max_writes_per_turn)
        if self.store.refresh_if_changed():
            trace.add(self.name, "board_sync", "ticket board changed outside the copilot; reloaded shared state")
        message, n = redact(message.strip())
        if n:
            trace.add("safeguard", "redacted", f"{n} secret(s) scrubbed from the user's own message")
        trace.add(self.name, "turn_start",
                  f"mode={self.settings.llm_mode} model={self.settings.llm_model} "
                  f"budget={budget.max} tool calls")

        route, reason, method = self.route(message, trace)
        trace.add(self.name, "route", f"-> {route} (via {method})", reason=reason)
        scanner = BoardScanner(self.llm, registry, self.settings, self.store, trace)
        standup = None
        try:
            if route == "standup":
                trace.add(self.name, "delegate", "board_scanner: gather tickets, commits, PRs, CI, yesterday's standup")
                scan = scanner.gather_for_standup(budget)
                detector = BlockerDetector(registry, self.settings, self.store, trace)
                trace.add(self.name, "delegate", "blocker_detector: run deterministic rules")
                blockers = detector.detect(scan)
                commitments = detector.check_commitments(scan)
                trace.add(self.name, "delegate", "writer: draft standup from summaries + blocker results only")
                writer = Writer(self.llm, registry, self.settings, self.store, trace)
                standup, text = writer.write_standup(scan, blockers, commitments)
                self.store.save_standup(standup)
                trace.add(self.name, "persist", f"saved standup for {standup['date']} to standup_history.json")
            elif route == "action":
                trace.add(self.name, "delegate", "writer (action mode): read tools + approval-gated write tools")
                text = Writer(self.llm, registry, self.settings, self.store, trace).handle_action(message, budget)
            else:
                trace.add(self.name, "delegate", "board_scanner (Q&A mode): read-only tools")
                text = scanner.answer(message, budget)
        except Exception as exc:  # keep the demo alive and the failure visible
            trace.add(self.name, "error", f"{type(exc).__name__}: {exc}")
            text = f"Something went wrong ({type(exc).__name__}). Details are in the agent trace and logs/copilot.log."

        text, n = redact(text or "")
        if n:
            trace.add("safeguard", "redacted", f"{n} secret(s) scrubbed from the final answer")
        pending = [a.to_dict() for a in self.approvals.pending()]
        trace.add(self.name, "turn_end", f"{budget.used}/{budget.max} LLM tool calls used; "
                                         f"{len(pending)} action(s) awaiting approval")
        return TurnResult(route, method, text, trace.events, pending, standup, budget.used)

    # -- approval gate (called only by the UI / CLI on a human decision) ---------------------
    def approve(self, action_id: str) -> str:
        self.store.refresh_if_changed()  # apply on top of the latest board, not a stale copy
        action = self.approvals.approve(action_id, lambda a: W.execute(self.store, self.settings, a.tool, a.args))
        logger.info(f"[APPROVAL] {action_id} approved by user -> executed {action.tool}: {action.result}")
        return f"✅ {action_id} approved and executed: {action.result}"

    def reject(self, action_id: str) -> str:
        self.approvals.reject(action_id)
        logger.info(f"[APPROVAL] {action_id} rejected by user -> nothing executed")
        return f"❌ {action_id} rejected. Nothing was changed."
