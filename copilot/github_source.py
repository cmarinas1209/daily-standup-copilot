"""Optional: real commits / PRs / CI from the GitHub REST API (DEV_ACTIVITY_SOURCE=github).

Output is normalised to the same shape as the mock JSON files, so every tool works unchanged.
Any failure is caught by DataStore, which falls back to mock data so the demo never breaks.
"""
from __future__ import annotations

from datetime import datetime

import requests

from .utils import find_ticket_ids

API = "https://api.github.com"


def _get(path: str, token: str, params: dict | None = None):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = requests.get(f"{API}{path}", headers=headers, params=params or {}, timeout=10)
    resp.raise_for_status()
    return resp.json()


def _iso(value: str | None) -> str | None:
    return value.replace("Z", "") if value else None


def fetch_activity(repo: str, token: str, since: datetime) -> tuple[list, list, list]:
    if not repo or "/" not in repo:
        raise ValueError("GITHUB_REPO must look like 'owner/name'")

    commits = []
    for c in _get(f"/repos/{repo}/commits", token, {"since": since.isoformat() + "Z", "per_page": 30}):
        msg = c["commit"]["message"].splitlines()[0]
        commits.append({
            "sha": c["sha"][:10],
            "author": (c.get("author") or {}).get("login") or c["commit"]["author"]["name"],
            "date": _iso(c["commit"]["author"]["date"]),
            "branch": None,
            "message": msg,
            "files": [],  # per-commit file lists cost one request each; skipped to stay within rate limits
        })

    prs, runs = [], []
    for p in _get(f"/repos/{repo}/pulls", token, {"state": "all", "per_page": 15, "sort": "updated", "direction": "desc"}):
        state = "merged" if p.get("merged_at") else p["state"]
        approvals = []
        if state == "open":
            approvals = sorted({r["user"]["login"] for r in _get(f"/repos/{repo}/pulls/{p['number']}/reviews", token)
                                if r.get("state") == "APPROVED"})
            checks = _get(f"/repos/{repo}/commits/{p['head']['sha']}/check-runs", token).get("check_runs", [])
            if checks:
                failed = [c["name"] for c in checks if c.get("conclusion") in {"failure", "timed_out", "cancelled"}]
                done = all(c.get("status") == "completed" for c in checks)
                runs.append({
                    "run_id": checks[0]["id"], "branch": p["head"]["ref"], "pr": p["number"],
                    "status": "failed" if failed else ("passed" if done else "running"),
                    "finished_at": _iso(max((c.get("completed_at") or "") for c in checks)) or None,
                    "failed_jobs": failed, "log_excerpt": "",
                })
        prs.append({
            "number": p["number"], "title": p["title"], "author": p["user"]["login"], "state": state,
            "branch": p["head"]["ref"], "created_at": _iso(p["created_at"]),
            "review_requested_at": _iso(p["created_at"]),  # approximation: GitHub doesn't expose this directly
            "reviewers": [r["login"] for r in p.get("requested_reviewers", [])],
            "approvals": approvals, "merged_at": _iso(p.get("merged_at")),
            "ticket": (find_ticket_ids(p["title"]) or find_ticket_ids(p["head"]["ref"]) or [None])[0],
        })
    return commits, prs, runs
