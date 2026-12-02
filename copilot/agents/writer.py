"""Writer worker.

Standup mode: drafts Yesterday / Today / Blockers from a COMPACT context (ticket summaries + blocker
results + commitment checks). It never sees the raw board, descriptions, or comment threads.
The draft is then verified against the deterministic blocker list, so no blocker can be dropped
and no ticket ID can be invented.

Action mode: turns an explicit user request into write-tool calls, which are queued for approval.
"""
from __future__ import annotations

import json
import re

from ..llm import LLMUnavailable
from ..safeguards import redact, wrap_untrusted
from ..tools.registry import WRITE_TOOLS
from ..utils import find_ticket_ids, parse_dt, start_of_day
from . import prompts
from .base import TurnBudget, run_tool_loop

ACTION_READ_TOOLS = ["get_ticket_details", "get_my_tickets", "get_pr_status", "get_dependencies"]
STATUS_WORDS = {"todo": "todo", "to do": "todo", "in progress": "in_progress", "in_progress": "in_progress",
                "in review": "in_review", "in_review": "in_review", "blocked": "blocked",
                "done": "done", "closed": "done", "complete": "done"}
CREATE_RE = re.compile(r"\b(?:create|file|raise|open|add|make|log)\s+(?:(?:a|an|another)\s+)?(?:new\s+)?"
                       r"(?P<pre>(?:[\w-]+\s+){0,2}?)(?P<kind>ticket|issue|bug|task|story)\b(?P<rest>.*)", re.I | re.S)
PRIORITY_RE = re.compile(r"[,;]?\s*\b(?:(high|medium|low)[\s-]?priority|priority\s*[:=]?\s*(high|medium|low))\b", re.I)
ASSIGN_RE = re.compile(r"[,;]?\s*(?:\band\s+)?(?:\bassign(?:ed)?\s+(?:it\s+)?to\s+@?(\w+)|\bfor\s+@(\w+))", re.I)


class Writer:
    name = "writer"

    def __init__(self, llm, registry, settings, store, trace):
        self.llm, self.registry, self.settings, self.store, self.trace = llm, registry, settings, store, trace

    def _fmt(self, template: str) -> str:
        return template.format(me=self.settings.me, today=self.settings.now.strftime("%A %Y-%m-%d"),
                               security=prompts.SECURITY_RULES)

    # ============================== standup mode ==============================================
    def build_context(self, scan: dict, blockers: list[dict], commitments: list[dict]) -> dict:
        me, now = self.settings.me, self.settings.now
        y_start = start_of_day(now, 1)
        commits = [c for c in scan["get_recent_commits"].get("commits", [])
                   if c["author"] == me and parse_dt(c["date"]) >= y_start]
        commits.sort(key=lambda c: c["date"])
        tickets = scan["get_my_tickets"].get("tickets", [])
        pr_events = []
        for p in scan["get_pr_status"].get("pull_requests", []):
            if p["author"] != me:
                continue
            if p.get("merged_at") and parse_dt(p["merged_at"]) >= y_start:
                pr_events.append({"pr": p["number"], "ticket": p["ticket"], "event": "merged"})
            elif p["state"] == "open" and parse_dt(p["created_at"]) >= y_start:
                pr_events.append({"pr": p["number"], "ticket": p["ticket"], "event": "opened",
                                  "reviewers": p["reviewers"], "ci_status": p["ci_status"]})
        awaiting = [{"pr": p["number"], "ticket": p["ticket"], "author": p["author"], "title": p["title"]}
                    for p in scan["get_pr_status"].get("awaiting_my_review", [])]
        return {
            "date": now.date().isoformat(),
            "me": me,
            "yesterday_activity": {
                "commits": [{"ticket": c["ticket"], "message": c["message"], "sha": c["sha"]} for c in commits],
                "pull_requests": pr_events,
                "tickets_completed": [{"id": t["id"], "title": t["title"]} for t in tickets if t["status"] == "done"],
            },
            "open_tickets": [{"id": t["id"], "title": t["title"], "status": t["status"],
                              "days_since_update": t["days_since_update"]} for t in tickets if t["status"] != "done"],
            "blockers": [{"rule": b["rule"], "ticket": b["ticket"], "detail": b["detail"], "unblock": b["unblock"]}
                         for b in blockers],
            "commitment_checks": [{"ticket": c["ticket"], "said": c["said"], "status": c["status"], "kept": c["kept"]}
                                  for c in commitments],
            "reviews_requested_from_me": awaiting,
            "suggested_focus": self._suggested_focus(tickets, blockers, commitments, awaiting),
        }

    def _suggested_focus(self, tickets, blockers, commitments, awaiting) -> list[dict]:
        focus: list[dict] = []
        seen: set[str] = set()

        def add(ticket, why):
            if ticket and ticket not in seen:
                seen.add(ticket)
                focus.append({"ticket": ticket, "why": why})

        ci_failing = {b["ticket"] for b in blockers if b["rule"] == "CI_FAILING"}
        dep_blocked = {b["ticket"] for b in blockers if b["rule"] == "UNFINISHED_DEPENDENCY"}
        for c in commitments:
            if not c["kept"]:
                add(c["ticket"], "carried over from yesterday" + ("; CI failing" if c["ticket"] in ci_failing else ""))
        for t in ci_failing:
            add(t, "fix failing CI")
        for a in awaiting:
            dep_done = self.store.tickets.get(a["ticket"], {}).get("status") == "done"
            unblocks = [] if dep_done else [t["id"] for t in tickets if a["ticket"] in t["depends_on"]]
            add(a["ticket"], f"review PR #{a['pr']} ({a['ticket']}) for @{a['author']}" + (f", which unblocks {', '.join(unblocks)}" if unblocks else ""))
        for t in tickets:
            if t["status"] == "in_progress":
                add(t["id"], "in progress" + (" (stale, post an update)" if (t["days_since_update"] or 0) >= 3 else ""))
        for t in tickets:
            if t["status"] == "todo" and t["id"] not in dep_blocked and not any(
                    self.store.tickets.get(d, {}).get("status") != "done" for d in t["depends_on"]):
                add(t["id"], "ready to start")
        return focus[:5]

    def write_standup(self, scan: dict, blockers: list[dict], commitments: list[dict]) -> tuple[dict, str]:
        ctx = self.build_context(scan, blockers, commitments)
        ctx_json = json.dumps(ctx, ensure_ascii=False)
        self.trace.add(self.name, "context",
                       f"writer receives {len(ctx['open_tickets'])} ticket summaries, {len(ctx['blockers'])} blockers, "
                       f"{len(ctx['commitment_checks'])} commitment checks ({len(ctx_json)} chars). "
                       "No raw board, descriptions or comment threads")
        method = "template"
        if self.llm.enabled:
            try:
                msg = self.llm.chat([{"role": "system", "content": self._fmt(prompts.WRITER_STANDUP)},
                                     {"role": "user", "content": "Write today's standup from this context:\n"
                                      + wrap_untrusted("standup_context", ctx_json)}],
                                    json_mode=True, temperature=0.3, max_tokens=800)
                draft = self._parse_draft(msg.content)
                method = f"llm:{self.settings.llm_model}"
            except (LLMUnavailable, ValueError, json.JSONDecodeError) as exc:
                self.trace.add(self.name, "fallback", f"LLM draft unusable ({str(exc)[:120]}); using template writer")
                draft = self._template_draft(ctx)
        else:
            draft = self._template_draft(ctx)
        draft = self._verify(draft, ctx)
        entry = {"date": ctx["date"], "user": ctx["me"], **draft,
                 "commitment_checks": ctx["commitment_checks"], "method": method,
                 "generated_at": self.settings.now.isoformat()}
        self.trace.add(self.name, "draft_ready", f"standup drafted via {method}")
        return entry, self.render(entry, commitments)

    @staticmethod
    def _parse_draft(content: str | None) -> dict:
        data = json.loads(content or "")
        if not isinstance(data, dict):
            raise ValueError("draft is not a JSON object")
        today = []
        for item in data.get("today", []):
            if isinstance(item, str):
                item = {"text": item, "tickets": find_ticket_ids(item)}
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                today.append({"text": item["text"], "tickets": [str(t).upper() for t in item.get("tickets") or []]})
        y = [s for s in data.get("yesterday", []) if isinstance(s, str)]
        b = [s for s in data.get("blockers", []) if isinstance(s, str)]
        if not (y or today):
            raise ValueError("draft has empty yesterday and today sections")
        return {"yesterday": y, "today": today, "blockers": b}

    def _template_draft(self, ctx: dict) -> dict:
        ya = ctx["yesterday_activity"]
        by_ticket: dict[str, list[str]] = {}
        for c in ya["commits"]:
            by_ticket.setdefault(c["ticket"], []).append(re.sub(r"^[A-Z]+-\d+:\s*", "", c["message"]))
        yesterday = []
        for tid, msgs in by_ticket.items():
            line = f"{tid}: {msgs[0]}" + (f" (+{len(msgs) - 1} more commit{'s' if len(msgs) > 2 else ''})" if len(msgs) > 1 else "")
            for e in ya["pull_requests"]:
                if e["ticket"] == tid:
                    line += f"; {e['event']} PR #{e['pr']}" + (f", CI {e['ci_status']}" if e.get("ci_status") == "failed" else "")
            yesterday.append(line)
        for t in ya["tickets_completed"]:
            if t["id"] not in by_ticket:
                yesterday.append(f"Completed {t['id']}: {t['title']}")

        titles = {t["id"]: t["title"] for t in ctx["open_tickets"]}
        today = []
        for f in ctx["suggested_focus"][:4]:
            tid, why = f["ticket"], f["why"]
            title = titles.get(tid, "")
            if why.startswith("carried over"):
                text = f"Finish {tid}: {title} ({why})"
            elif why.startswith("fix failing CI"):
                text = f"Fix failing CI for {tid}: {title}"
            elif why.startswith("review PR"):
                text = why[0].upper() + why[1:]
            elif "stale" in why:
                text = f"Post an update on {tid}: {title}, and decide the next step"
            elif why == "ready to start":
                text = f"Start {tid}: {title}"
            else:
                text = f"Continue {tid}: {title}"
            today.append({"text": re.sub(r"\s+", " ", text).strip(), "tickets": [tid]})

        blockers = [f"{b['detail']}. Next: {b['unblock']}." for b in ctx["blockers"]]
        return {"yesterday": yesterday or ["No commits or ticket changes since yesterday's standup."],
                "today": today, "blockers": blockers}

    def _verify(self, draft: dict, ctx: dict) -> dict:
        known = set(self.store.tickets)

        def ok(text: str) -> bool:
            unknown = [i for i in find_ticket_ids(text) if i not in known]
            if unknown:
                self.trace.add(self.name, "verify", f"dropped a line citing unknown ticket(s) {unknown}")
            return not unknown

        draft["yesterday"] = [redact(s)[0] for s in draft["yesterday"] if ok(s)]
        today = []
        for item in draft["today"]:
            if ok(item["text"]):
                ids = [t for t in dict.fromkeys(item["tickets"] + find_ticket_ids(item["text"])) if t in known]
                today.append({"text": redact(item["text"])[0], "tickets": ids})
        draft["today"] = today

        detected = {b["ticket"] for b in ctx["blockers"]}
        kept = [s for s in draft["blockers"] if ok(s) and set(find_ticket_ids(s)) & detected]
        if len(kept) < len(draft["blockers"]):
            self.trace.add(self.name, "verify", f"dropped {len(draft['blockers']) - len(kept)} blocker line(s) "
                                                "not backed by the deterministic detector")
        mentioned = {i for s in kept for i in find_ticket_ids(s)}
        for b in ctx["blockers"]:
            if b["ticket"] not in mentioned:
                kept.append(f"{b['detail']}. Next: {b['unblock']}.")
                mentioned.add(b["ticket"])
                self.trace.add(self.name, "verify", f"added missing blocker for {b['ticket']} from detector output")
        draft["blockers"] = [redact(s)[0] for s in kept]
        return draft

    def render(self, entry: dict, commitments: list[dict]) -> str:
        day = self.settings.now.strftime("%A, %b %d %Y").replace(" 0", " ")
        out = [f"### Standup for {day} · @{entry['user']}", "", "**Yesterday**"]
        out += [f"- {s}" for s in entry["yesterday"]] or ["- (nothing recorded)"]
        out += ["", "**Today**"] + ([f"- {t['text']}" for t in entry["today"]] or ["- (nothing planned)"])
        out += ["", "**Blockers**"] + ([f"- 🚧 {s}" for s in entry["blockers"]] or ["- None 🎉"])
        if commitments:
            out += ["", "**Checking yesterday's plan**"]
            out += [f"- {'✅' if c['kept'] else '⚠️'} {c['note']}" for c in commitments]
        out += ["", f"_Drafted via {entry['method']}. Blockers come from deterministic rules. "
                    f"Saved to standup_history.json._"]
        return "\n".join(out)

    # ============================== action mode ===============================================
    def handle_action(self, message: str, budget: TurnBudget) -> str:
        allowed = ACTION_READ_TOOLS + WRITE_TOOLS
        if self.llm.enabled:
            try:
                res = run_tool_loop(llm=self.llm, registry=self.registry, trace=self.trace, agent=self.name,
                                    system=self._fmt(prompts.WRITER_ACTION), user=message,
                                    allowed=allowed, budget=budget)
                return res.text
            except LLMUnavailable as exc:
                self.trace.add(self.name, "fallback", f"LLM unavailable ({exc}); using the rule-based action parser")
        return self._offline_action(message, allowed)

    def _offline_create(self, message: str) -> dict | None:
        """'create a high priority bug for the checkout timeout, assign to sam' -> create_ticket args."""
        m = CREATE_RE.search(message)
        if not m:
            return None
        args: dict = {}
        if m.group("kind").lower() == "bug" or re.search(r"\bbug\b", m.group("pre"), re.I):
            args["type"] = "bug"
        p = PRIORITY_RE.search(message)
        if p:
            args["priority"] = (p.group(1) or p.group(2)).lower()
        a = ASSIGN_RE.search(message)
        if a:
            args["assignee"] = a.group(1) or a.group(2)
        title = ASSIGN_RE.sub("", PRIORITY_RE.sub("", m.group("rest")))
        title = re.sub(r"^[\s,.:;\-–—]*(?:(?:for|to|about|called|titled|named|saying)\b)?[\s:\-–—]*", "", title, flags=re.I)
        title = re.sub(r"\s+", " ", title).strip().strip("\"'“”").rstrip(" ,.;:!")
        if title:
            args["title"] = (title[0].upper() + title[1:])[:150]
        return args

    def _offline_action(self, message: str, allowed: list[str]) -> str:
        results = []
        create = self._offline_create(message)
        if create is not None:
            if "title" not in create:
                return "What should the new ticket be called? Try e.g. *create a ticket to add Apple Pay to checkout*."
            results.append(self.registry.call("create_ticket", create, allowed, self.name)[0])
            return self._format_results(results)
        m = re.search(r"\b(?:mark|move|set|change|update)\s+([A-Za-z]+-\d+)\b.*?\b(?:as|to)\s+"
                      r"(to ?do|in[ _]progress|in[ _]review|blocked|done|closed|complete)\b(.*)", message, re.I | re.S)
        if m:
            reason = re.sub(r"^[\s,.:;\-–—]*(because|since)?\s*", "", m.group(3), flags=re.I).strip()
            args = {"ticket_id": m.group(1), "status": STATUS_WORDS[m.group(2).lower().replace("_", " ").replace("todo", "to do")]}
            if reason:
                args["reason"] = reason[:300]
            results.append(self.registry.call("update_ticket_status", args, allowed, self.name)[0])
        m = re.search(r"\bcomment\s+on\s+([A-Za-z]+-\d+)\s*[:,\-–—]?\s*(?:saying\s+)?(.+)", message, re.I | re.S)
        if m:
            text = m.group(2).strip().strip("\"'“”")
            results.append(self.registry.call("post_comment", {"ticket_id": m.group(1), "text": text}, allowed, self.name)[0])
        m = re.search(r"\b(?:ping|message|nudge|remind|dm)\s+@?(\w+)\s*(.*)", message, re.I | re.S)
        if m:
            rest = re.sub(r"^(about|to|that|re:?)\s+", "", m.group(2).strip(), flags=re.I).strip()
            args = {"teammate": m.group(1), "message": f"Hi @{m.group(1).lower()}, quick nudge: {rest or 'can we sync today?'}"}
            ids = find_ticket_ids(message)
            if ids:
                args["ticket_id"] = ids[0]
            results.append(self.registry.call("ping_teammate", args, allowed, self.name)[0])

        if not results:
            return ("I couldn't tell which change you want. Try e.g. *mark APP-106 as blocked*, "
                    "*comment on APP-104: CI fix incoming*, *ping jordan about PR #42*, "
                    "or *create a ticket to add Apple Pay to checkout*.")
        return self._format_results(results)

    @staticmethod
    def _format_results(results: list[dict]) -> str:
        lines = []
        for r in results:
            if r.get("status") == "PENDING_APPROVAL":
                lines.append(f"⏸ **{r['action_id']} is waiting for your approval.** Nothing has been executed yet.\n\n> "
                             + r["preview"].replace("\n", "  \n> "))
            else:
                lines.append(f"❌ Not queued: {r.get('error')}")
        return "\n\n".join(lines)
