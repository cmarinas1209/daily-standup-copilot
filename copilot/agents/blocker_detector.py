"""Blocker Detector worker: deterministic Python rules, no LLM.

Rules (thresholds are constants so they're easy to explain and test):
  UNFINISHED_DEPENDENCY  my open ticket depends on someone else's ticket that isn't done
  PR_REVIEW_STALE        my open PR has waited > 24h for review with no approval
  CI_FAILING             latest CI run on one of my open PR branches failed
  TICKET_STALE           my in-progress / in-review ticket has had no update for >= 3 days
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

PR_REVIEW_SLA_HOURS = 24
STALE_DAYS = 3
FINISH_WORDS = re.compile(r"\b(finish|complete|ship|merge|land|close|wrap up|deliver)\b", re.I)
START_WORDS = re.compile(r"\b(start|begin|pick up|kick off)\b", re.I)


@dataclass
class Blocker:
    rule: str
    severity: str
    ticket: str
    detail: str
    unblock: str
    evidence: dict = field(default_factory=dict)


class BlockerDetector:
    name = "blocker_detector"

    def __init__(self, registry, settings, store, trace):
        self.registry, self.settings, self.store, self.trace = registry, settings, store, trace

    def detect(self, scan: dict) -> list[dict]:
        me = self.settings.me
        tickets = scan["get_my_tickets"].get("tickets", [])
        prs = scan["get_pr_status"].get("pull_requests", [])
        runs = scan["get_ci_status"].get("runs", [])
        self.trace.add(self.name, "start", f"running 4 deterministic rules over {len(tickets)} tickets, "
                                           f"{len(prs)} PRs, {len(runs)} CI runs (no LLM)")
        found: list[Blocker] = []

        # Rule 1: unfinished dependency owned by someone else
        for t in tickets:
            if t["status"] == "done" or not t["depends_on"]:
                continue
            deps, _ = self.registry.call("get_dependencies", {"ticket_id": t["id"]}, ["get_dependencies"], self.name)
            for d in deps.get("depends_on", []):
                if d["done"]:
                    continue
                if d["assignee"] == me:
                    self.trace.add(self.name, "rule_skip", f"{t['id']} depends on your own {d['id']}; that's sequencing, not a blocker")
                    continue
                found.append(Blocker(
                    "UNFINISHED_DEPENDENCY", "high", t["id"],
                    f"{t['id']} ({t['title']}) is waiting on {d['id']} ({d['title']}), still {d['status']} with @{d['assignee']}",
                    f"Check ETA with @{d['assignee']} on {d['id']}", {"dependency": d}))

        # Rule 2: PR waiting for review longer than the SLA
        for pr in prs:
            hours = pr.get("hours_waiting_for_review")
            if pr["state"] == "open" and not pr["approvals"] and hours is not None and hours > PR_REVIEW_SLA_HOURS:
                who = ", ".join(f"@{r}" for r in pr["reviewers"]) or "no reviewer assigned"
                found.append(Blocker(
                    "PR_REVIEW_STALE", "medium", pr["ticket"],
                    f"PR #{pr['number']} ({pr['ticket']}) has waited {hours:.0f}h for review from {who} (SLA {PR_REVIEW_SLA_HOURS}h)",
                    f"Ping {who} or ask the lead to reassign", {"pr": pr["number"], "hours": hours}))

        # Rule 3: failing CI on my open PR branches
        for run in runs:
            if run["status"] == "failed":
                first_error = next((ln.strip() for ln in run.get("log_excerpt", "").splitlines() if ln.strip().startswith("E ")), "")
                found.append(Blocker(
                    "CI_FAILING", "high", run.get("ticket") or "?",
                    f"CI failing on PR #{run.get('pr')} ({run.get('ticket')}): job {', '.join(run['failed_jobs']) or '?'}"
                    + (f" ({first_error[2:].strip().split('. ')[0][:100]})" if first_error else ""),
                    "Fix the failing job before review can continue (see the CI troubleshooting doc)",
                    {"run_id": run["run_id"], "branch": run["branch"]}))

        # Rule 4: stale ticket
        for t in tickets:
            days = t.get("days_since_update")
            if t["status"] in ("in_progress", "in_review") and days is not None and days >= STALE_DAYS:
                found.append(Blocker(
                    "TICKET_STALE", "low", t["id"],
                    f"{t['id']} ({t['title']}) has had no update for {days:.0f} days (status {t['status']})",
                    "Post a status update or flag what it is waiting on", {"days_since_update": days}))

        for b in found:
            self.trace.add(self.name, "blocker", f"[{b.rule}] {b.detail}")
        if not found:
            self.trace.add(self.name, "blocker", "no blockers detected")
        return [asdict(b) for b in found]

    def check_commitments(self, scan: dict) -> list[dict]:
        """Compare what the user said yesterday they'd do today with what actually happened."""
        y = scan.get("get_yesterday_standup", {})
        if not y.get("found"):
            return []
        commits = scan["get_recent_commits"].get("commits", [])
        touched = {c.get("ticket") for c in commits}
        checks = []
        for item in y.get("today", []):
            for tid in item.get("tickets", []):
                t = self.store.tickets.get(tid)
                if not t:
                    continue
                status = t["status"]
                if FINISH_WORDS.search(item["text"]):
                    kept, expectation = status == "done", "finish"
                elif START_WORDS.search(item["text"]):
                    kept, expectation = status != "todo" or tid in touched, "start"
                else:
                    kept, expectation = tid in touched or status == "done", "progress"
                note = (f'On {y["date"]} you said: "{item["text"]}". {tid} is now {status}'
                        + ("." if kept else f", so that's not done yet. Carry it over or say why."))
                checks.append({"ticket": tid, "said": item["text"], "expected": expectation,
                               "status": status, "kept": kept, "note": note})
                self.trace.add(self.name, "commitment", f"{tid}: expected {expectation}, status {status} → "
                                                        f"{'kept' if kept else 'NOT kept'}")
        return checks
