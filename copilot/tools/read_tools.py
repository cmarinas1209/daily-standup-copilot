"""Read-only tools. Each returns a compact JSON-serialisable dict.

Context management happens here: tickets are summarised into a few fields, descriptions are
truncated, only the last 3 comments are kept (never full threads), and logs are excerpted.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta

from ..utils import parse_dt, start_of_day, trunc

STATUS_ORDER = {"in_progress": 0, "in_review": 1, "blocked": 2, "todo": 3, "done": 4}
_STOP = {"the", "and", "for", "with", "what", "how", "does", "this", "that", "are", "our", "from", "into",
         "when", "should", "about", "can", "you", "your", "there", "have", "has", "why", "who", "which"}


def _days_since(now, value) -> float | None:
    dt = parse_dt(value)
    return round((now - dt).total_seconds() / 86400, 1) if dt else None


def _brief(t: dict) -> dict:
    return {"id": t["id"], "title": t["title"], "status": t["status"], "assignee": t.get("assignee")}


def summarize_ticket(t: dict, now) -> dict:
    """The compact form the model sees for board-wide views (no description, one comment snippet)."""
    comments = t.get("comments") or []
    last = comments[-1] if comments else None
    return {
        "id": t["id"],
        "title": t["title"],
        "status": t["status"],
        "priority": t.get("priority", "medium"),
        "assignee": t.get("assignee"),
        "depends_on": list(t.get("depends_on") or []),
        "days_since_update": _days_since(now, t.get("last_updated")),
        "comment_count": len(comments),
        "last_comment": ({"author": last["author"], "date": last["date"][:10], "text": trunc(last["text"], 160)}
                         if last else None),
    }


def pr_row(pr: dict, store, now) -> dict:
    hours_waiting = None
    if pr["state"] == "open" and not pr.get("approvals") and pr.get("review_requested_at"):
        hours_waiting = round((now - parse_dt(pr["review_requested_at"])).total_seconds() / 3600, 1)
    ci = store.latest_ci(pr.get("branch")) if pr.get("branch") else None
    return {
        "number": pr["number"], "title": pr["title"], "ticket": pr.get("ticket"), "author": pr["author"],
        "state": pr["state"], "branch": pr.get("branch"), "created_at": pr.get("created_at"),
        "merged_at": pr.get("merged_at"), "reviewers": pr.get("reviewers", []), "approvals": pr.get("approvals", []),
        "hours_waiting_for_review": hours_waiting, "ci_status": (ci or {}).get("status", "unknown"),
    }


def likely_files(store, t: dict) -> list[dict]:
    counts = Counter()
    for c in store.commits:
        if c.get("ticket") == t["id"]:
            counts.update(c.get("files") or [])
    out = [{"path": p, "why": f"changed in {n} commit(s) for {t['id']}"} for p, n in counts.most_common(6)]
    for p in t.get("code_areas") or []:
        if p not in counts:
            out.append({"path": p, "why": "listed in the ticket's code areas"})
    return out[:8]


# ---------------------------------------------------------------------------------------------

def get_my_tickets(ctx) -> dict:
    me, now = ctx.settings.me, ctx.settings.now
    out = []
    for t in ctx.store.tickets.values():
        if t.get("assignee") != me:
            continue
        if t["status"] == "done" and (now - parse_dt(t["last_updated"])) > timedelta(days=2):
            continue  # keep only recently finished work (relevant for "Yesterday")
        out.append(summarize_ticket(t, now))
    out.sort(key=lambda x: (STATUS_ORDER.get(x["status"], 9), x["id"]))
    return {"user": me, "count": len(out), "tickets": out}


def get_ticket_details(ctx, ticket_id: str) -> dict:
    store, now = ctx.store, ctx.settings.now
    t = store.tickets[ticket_id]
    comments = t.get("comments") or []
    deps = [_brief(store.tickets[d]) for d in t.get("depends_on") or [] if d in store.tickets]
    blocks = [_brief(x) for x in store.tickets.values() if ticket_id in (x.get("depends_on") or [])]
    seen = {ticket_id, *(d["id"] for d in deps), *(b["id"] for b in blocks)}
    labels = set(t.get("labels") or [])
    similar = [{**_brief(x), "shared_labels": sorted(labels & set(x.get("labels") or []))}
               for x in store.tickets.values()
               if x["id"] not in seen and labels & set(x.get("labels") or [])][:3]
    summary = summarize_ticket(t, now)
    summary.pop("last_comment")
    return {
        **summary,
        "labels": sorted(labels),
        "description": trunc(t.get("description"), 1200),
        "acceptance_criteria": t.get("acceptance_criteria", []),
        "related_tickets": {"depends_on": deps, "blocks": blocks, "similar": similar},
        "recent_comments": [{"author": c["author"], "date": c["date"][:10], "text": trunc(c["text"], 240)}
                            for c in comments[-3:]],
        "older_comments_omitted": max(0, len(comments) - 3),
        "linked_prs": [{"number": p["number"], "state": p["state"],
                        "ci_status": (store.latest_ci(p.get("branch")) or {}).get("status", "unknown")}
                       for p in store.prs if p.get("ticket") == ticket_id],
        "likely_files": likely_files(store, t),
    }


def get_dependencies(ctx, ticket_id: str) -> dict:
    store = ctx.store
    t = store.tickets[ticket_id]
    deps = [{**_brief(store.tickets[d]), "done": store.tickets[d]["status"] == "done"}
            for d in t.get("depends_on") or [] if d in store.tickets]
    return {
        "ticket_id": ticket_id,
        "depends_on": deps,
        "unfinished_dependencies": [d["id"] for d in deps if not d["done"]],
        "blocks": [_brief(x) for x in store.tickets.values() if ticket_id in (x.get("depends_on") or [])],
    }


def get_recent_commits(ctx, author: str | None = None, since_days: int = 1, ticket_id: str | None = None) -> dict:
    me, now = ctx.settings.me, ctx.settings.now
    author = author or me
    since = start_of_day(now, since_days)
    rows = []
    for c in ctx.store.commits:
        if author != "all" and c["author"] != author:
            continue
        if ticket_id and c.get("ticket") != ticket_id:
            continue
        if parse_dt(c["date"]) < since:
            continue
        rows.append({"sha": c["sha"][:7], "author": c["author"], "date": c["date"], "ticket": c.get("ticket"),
                     "message": trunc(c["message"], 120), "branch": c.get("branch"), "files": (c.get("files") or [])[:6]})
    rows.sort(key=lambda r: r["date"], reverse=True)
    return {"author": author, "since": since.isoformat(), "count": len(rows), "commits": rows[:15]}


def get_pr_status(ctx, author: str | None = None, ticket_id: str | None = None) -> dict:
    store, me, now = ctx.store, ctx.settings.me, ctx.settings.now
    author = author or ("all" if ticket_id else me)
    prs, awaiting_me = [], []
    for pr in store.prs:
        if ticket_id and pr.get("ticket") != ticket_id:
            continue
        row = pr_row(pr, store, now)
        if author == "all" or pr["author"] == author:
            prs.append(row)
        if pr["state"] == "open" and me in pr.get("reviewers", []) and pr["author"] != me:
            awaiting_me.append(row)
    return {"author": author, "pull_requests": prs, "awaiting_my_review": awaiting_me}


def get_ci_status(ctx, branch: str | None = None) -> dict:
    store, me = ctx.store, ctx.settings.me
    if branch:
        branches = [branch]
    else:
        branches = sorted({pr["branch"] for pr in store.prs if pr["author"] == me and pr["state"] == "open"})
    runs = []
    for b in branches:
        r = store.latest_ci(b)
        if r:
            runs.append({"run_id": r["run_id"], "branch": b, "pr": r.get("pr"), "ticket": r.get("ticket"),
                         "status": r["status"], "finished_at": r.get("finished_at"),
                         "failed_jobs": r.get("failed_jobs", []), "log_excerpt": trunc(r.get("log_excerpt"), 600)})
    return {"runs": runs, "branches_checked": branches}


def search_docs(ctx, query: str, top_k: int = 3) -> dict:
    terms = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2 and w not in _STOP]
    scored = []
    for ch in ctx.store.doc_chunks:
        body, head = ch["text"].lower(), (ch["section"] + " " + ch["doc"]).lower()
        score = sum(body.count(w) + 3 * head.count(w) for w in terms)
        if score:
            scored.append((score, ch))
    scored.sort(key=lambda x: -x[0])
    return {"query": query, "results": [{"doc": c["doc"], "file": c["file"], "section": c["section"],
                                         "score": s, "snippet": trunc(c["text"], 500)} for s, c in scored[:top_k]]}


def get_yesterday_standup(ctx) -> dict:
    me, today = ctx.settings.me, ctx.settings.now.date().isoformat()
    previous = [h for h in ctx.store.load_history() if h.get("user") == me and h.get("date", "") < today]
    if not previous:
        return {"found": False}
    h = max(previous, key=lambda x: x["date"])
    return {"found": True, "date": h["date"], "yesterday": h.get("yesterday", []),
            "today": h.get("today", []), "blockers": h.get("blockers", [])}
