"""The tool-calling loop shared by LLM-driven workers, with a hard per-turn tool-call budget."""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from ..tools.registry import groq_schemas


class TurnBudget:
    """Max tool calls the LLM may make in one user turn (across all workers)."""

    def __init__(self, max_calls: int):
        self.max = max_calls
        self.used = 0

    @property
    def remaining(self) -> int:
        return self.max - self.used

    def take(self) -> bool:
        if self.used >= self.max:
            return False
        self.used += 1
        return True


@dataclass
class LoopResult:
    text: str
    calls: list[tuple[str, dict]] = field(default_factory=list)
    stopped: str = "done"


def _echo_tool_call(tc) -> dict:
    """Assistant tool call to send back to the model on the next round.

    Gemini 3 attaches a "thought signature" (extra_content) to each tool call and rejects the follow-up
    request with HTTP 400 unless it is echoed back unchanged.
    """
    call = {"id": tc.id, "type": "function",
            "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}}
    extra = getattr(tc, "model_extra", None) or {}
    if extra.get("extra_content"):
        call["extra_content"] = extra["extra_content"]
    return call


def run_tool_loop(*, llm, registry, trace, agent: str, system: str, user: str, allowed: list[str],
                  budget: TurnBudget, max_rounds: int = 6) -> LoopResult:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    schemas = groq_schemas(allowed)
    calls: list[tuple[str, dict]] = []
    trace.add(agent, "llm_start", f"tool loop with {len(allowed)} allowed tools, budget {budget.remaining} calls")

    for _ in range(max_rounds):
        msg = llm.chat(messages, tools=schemas if budget.remaining > 0 else None)
        tool_calls = msg.tool_calls or []
        if not tool_calls:
            return LoopResult(msg.content or "", calls, "done")
        messages.append({"role": "assistant", "content": msg.content or "",
                         "tool_calls": [_echo_tool_call(tc) for tc in tool_calls]})
        for tc in tool_calls:
            if budget.take():
                obj, content = registry.call(tc.function.name, tc.function.arguments, allowed, agent)
                calls.append((tc.function.name, obj))
            else:
                trace.add("safeguard", "budget_exhausted",
                          f"max {budget.max} tool calls per turn reached; {tc.function.name} not executed")
                content = json.dumps({"error": "Tool-call budget for this turn is exhausted. Answer with what you have."})
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": content})

    trace.add(agent, "stop", f"{max_rounds} rounds reached; forcing a final answer without tools")
    messages.append({"role": "user", "content": "Stop calling tools and answer now with the data you have."})
    msg = llm.chat(messages, tools=None)
    return LoopResult(msg.content or "", calls, "max_rounds")
