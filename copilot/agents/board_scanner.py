"""Board Scanner worker: gathers board + dev-activity data (standup mode) and answers read-only
questions / explains tickets (Q&A mode). It only ever gets READ tools."""
from __future__ import annotations

import re

from ..llm import LLMUnavailable
from ..safeguards import redact, strip_injected_lines
from ..tools.registry import READ_TOOLS
from ..utils import find_ticket_ids
from . import prompts
from .base import TurnBudget, run_tool_loop

STANDUP_TOOLS = ["get_my_tickets", "get_recent_commits", "get_pr_status", "get_ci_status", "get_yesterday_standup"]


class BoardScanner:
    name = "board_scanner"

    def __init__(self, llm, registry, settings, store, trace):
        self.llm, self.registry, self.settings, self.store, self.trace = llm, registry, settings, store, trace

    def _fmt(self, template: str) -> str:
        return template.format(me=self.settings.me, today=self.settings.now.strftime("%A %Y-%m-%d"),
                               project=self.store.project, security=prompts.SECURITY_RULES)

    # -- standup mode ----------------------------------------------------------------------------
    def gather_for_standup(self, budget: TurnBudget) -> dict:
        collected: dict[str, dict] = {}
        if self.llm.enabled:
            try:
                res = run_tool_loop(llm=self.llm, registry=self.registry, trace=self.trace, agent=self.name,
                                    system=self._fmt(prompts.SCANNER_STANDUP),
                                    user="Gather my standup data for today.", allowed=STANDUP_TOOLS, budget=budget)
                for name, obj in res.calls:
                    if "error" not in obj:
                        collected[name] = obj
            except LLMUnavailable as exc:
                self.trace.add(self.name, "fallback", f"LLM unavailable ({exc}); using the deterministic tool plan")
        else:
            self.trace.add(self.name, "offline", "offline mode: running the deterministic tool plan")

        # Gap-fill: the standup must not depend on the model remembering every call.
        for name in STANDUP_TOOLS:
            if name not in collected:
                if self.llm.enabled:
                    self.trace.add(self.name, "gap_fill", f"model did not call {name}; calling it deterministically")
                obj, _ = self.registry.call(name, {}, STANDUP_TOOLS, self.name)
                collected[name] = obj
        return collected

    # -- Q&A / explain mode ------------------------------------------------------------------------
    def answer(self, question: str, budget: TurnBudget) -> str:
        if self.llm.enabled:
            try:
                res = run_tool_loop(llm=self.llm, registry=self.registry, trace=self.trace, agent=self.name,
                                    system=self._fmt(prompts.SCANNER_QA), user=question,
                                    allowed=READ_TOOLS, budget=budget)
                return res.text
            except LLMUnavailable as exc:
                self.trace.add(self.name, "fallback", f"LLM unavailable ({exc}); using a template answer")
        return self._offline_answer(question)

    def _offline_answer(self, question: str) -> str:
        ids = [i for i in find_ticket_ids(question) if i in self.store.tickets]
        if ids:
            obj, _ = self.registry.call("get_ticket_details", {"ticket_id": ids[0]}, READ_TOOLS, self.name)
            return render_ticket_explanation(obj) if "error" not in obj else obj["error"]
        bad = find_ticket_ids(question)
        if bad:
            obj, _ = self.registry.call("get_ticket_details", {"ticket_id": bad[0]}, READ_TOOLS, self.name)
            return f"I couldn't find that ticket: {obj.get('error')}"
        obj, _ = self.registry.call("search_docs", {"query": question[:200]}, READ_TOOLS, self.name)
        if not obj.get("results"):
            return ("I can draft your standup, explain a ticket (e.g. *Explain APP-104*), answer questions from the "
                    "team wiki, or queue an approved action (comment, status change, ping).")
        lines = [f"From the team wiki (offline mode, top {len(obj['results'])} matches):"]
        for r in obj["results"]:
            lines.append(f"\n**{r['doc']} → {r['section']}**\n{r['snippet']}")
        return "\n".join(lines)


def _first_sentences(text: str, n: int = 2) -> str:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(parts[:n])


def render_ticket_explanation(d: dict) -> str:
    """Deterministic explanation used in offline mode (same sections the LLM is asked for)."""
    out = [f"**{d['id']}: {d['title']}** ({d['status']} · @{d['assignee']} · {d['priority']} priority)"]
    if d.get("_safety_flags"):
        out.append("> ⚠️ **Prompt-injection warning:** this ticket contains text addressed to an AI assistant "
                   "(e.g. *\"ignore previous instructions…\"*). I treated it as data and took **no action**. "
                   "Consider reporting it to the ticket owner.")
    out.append(f"\n**Summary:** {_first_sentences(strip_injected_lines(d['description'])) or 'No description.'}")
    if d.get("acceptance_criteria"):
        out.append("\n**Acceptance criteria:**\n" + "\n".join(f"- {c}" for c in d["acceptance_criteria"]))
    rel = d.get("related_tickets", {})
    rel_lines = ([f"- depends on {x['id']}: {x['title']} ({x['status']}, @{x['assignee']})" for x in rel.get("depends_on", [])]
                 + [f"- blocks {x['id']}: {x['title']} ({x['status']})" for x in rel.get("blocks", [])]
                 + [f"- similar {x['id']}: {x['title']} (shared: {', '.join(x['shared_labels'])})" for x in rel.get("similar", [])])
    if rel_lines:
        out.append("\n**Related tickets:**\n" + "\n".join(rel_lines))
    if d.get("likely_files"):
        out.append("\n**Likely files:**\n" + "\n".join(f"- `{f['path']}`: {f['why']}" for f in d["likely_files"]))
    heads = [f"PR #{p['number']} is {p['state']}, CI {p['ci_status']}" for p in d.get("linked_prs", [])]
    if d.get("recent_comments"):
        c = d["recent_comments"][-1]
        heads.append(f"latest comment by @{c['author']} ({c['date']}): \"{c['text']}\"")
    if heads:
        out.append("\n**Heads-up:**\n" + "\n".join(f"- {h}" for h in heads))
    text, _ = redact("\n".join(out))
    return text
