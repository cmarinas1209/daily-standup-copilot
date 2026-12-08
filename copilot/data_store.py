"""Loads the mock board / dev activity from /data (or GitHub, behind a flag) and owns all persistence."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .utils import TICKET_PREFIX, find_ticket_ids, parse_dt


def _load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _load_docs(doc_dir: Path) -> list[dict]:
    """Split each markdown doc into '## ' sections for retrieval."""
    chunks: list[dict] = []
    for md in sorted(doc_dir.glob("*.md")):
        title, section, buf = md.stem, "Overview", []
        for line in md.read_text(encoding="utf-8").splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
            elif line.startswith("## "):
                if "".join(buf).strip():
                    chunks.append({"doc": title, "file": md.name, "section": section, "text": "\n".join(buf).strip()})
                section, buf = line[3:].strip(), []
            else:
                buf.append(line)
        if "".join(buf).strip():
            chunks.append({"doc": title, "file": md.name, "section": section, "text": "\n".join(buf).strip()})
    return chunks


class DataStore:
    def __init__(self, settings):
        self.settings = settings
        d = Path(settings.data_dir)
        # board.json is the read-only seed. The live, shared board (written by approved copilot actions and
        # by the ticket-board app) lives in data/runtime/board_state.json. Delete it to reset the demo.
        self.seed_board_path = d / "board.json"
        self.board_path = d / "runtime" / "board_state.json"
        self._load_board()
        self.commits = _load_json(d / "git_log.json").get("commits", [])
        self.prs = _load_json(d / "prs.json").get("pull_requests", [])
        self.ci_runs = _load_json(d / "ci.json").get("runs", [])
        self.doc_chunks = _load_docs(d / "docs")
        # Same split for standup history: standup_history.json is the read-only seed (days before the demo);
        # saved standups go to data/runtime/standup_history.json, so running the app never edits tracked files.
        self.seed_history_path = d / "standup_history.json"
        self.history_path = d / "runtime" / "standup_history.json"
        self.audit_path = Path(settings.log_dir) / "actions_audit.jsonl"
        self.activity_source = "mock"
        self.activity_warning = ""
        if settings.activity_source == "github":
            self._load_github()
        self._normalise()

    # -- shared board state -------------------------------------------------------------------
    def _board_mtime(self) -> int | None:
        return self.board_path.stat().st_mtime_ns if self.board_path.exists() else None

    def _load_board(self) -> None:
        board = _load_json(self.board_path if self.board_path.exists() else self.seed_board_path)
        self.project = board.get("project", "")
        self.team = {m["handle"]: m for m in board.get("team", [])}
        self.tickets = {t["id"]: t for t in board["tickets"]}
        self._loaded_mtime = self._board_mtime()

    def refresh_if_changed(self) -> bool:
        """Reload if another process (the ticket board, another copilot session) changed the board."""
        if self._board_mtime() != self._loaded_mtime:
            self._load_board()
            return True
        return False

    def save_board(self) -> None:
        self.board_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.board_path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"project": self.project, "team": list(self.team.values()),
                       "tickets": list(self.tickets.values())}, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.board_path)  # atomic, so the other app never reads a half-written file
        self._loaded_mtime = self._board_mtime()

    def reset_board(self) -> None:
        """Reset the demo: drop the runtime board and saved standups, falling back to the seed files."""
        self.board_path.unlink(missing_ok=True)
        self.history_path.unlink(missing_ok=True)
        self._load_board()

    @property
    def version(self) -> str:
        audit = self.audit_path.stat().st_size if self.audit_path.exists() else 0
        return f"{self._loaded_mtime or 0}-{audit}"

    def read_audit(self, limit: int = 25) -> list[dict]:
        if not self.audit_path.exists():
            return []
        lines = self.audit_path.read_text(encoding="utf-8").splitlines()[-limit:]
        out = []
        for ln in reversed(lines):
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                continue
        return out

    # -- dev activity -------------------------------------------------------------------------
    def _load_github(self) -> None:
        from .github_source import fetch_activity
        from .utils import start_of_day
        try:
            commits, prs, runs = fetch_activity(
                self.settings.github_repo, self.settings.github_token, start_of_day(self.settings.now, 7))
            self.commits, self.prs, self.ci_runs = commits, prs, runs
            self.activity_source = f"github:{self.settings.github_repo}"
        except Exception as exc:  # demo must not crash on network/auth problems
            self.activity_warning = f"GitHub fetch failed ({type(exc).__name__}: {str(exc)[:120]}); using mock data."

    def _normalise(self) -> None:
        for c in self.commits:
            c.setdefault("ticket", (find_ticket_ids(c.get("message")) or find_ticket_ids(c.get("branch")) or [None])[0])
        for pr in self.prs:
            pr.setdefault("ticket", (find_ticket_ids(pr.get("title")) or find_ticket_ids(pr.get("branch")) or [None])[0])
        pr_by_branch = {pr.get("branch"): pr for pr in self.prs}
        for run in self.ci_runs:
            pr = pr_by_branch.get(run.get("branch"))
            run.setdefault("ticket", (pr or {}).get("ticket") or (find_ticket_ids(run.get("branch")) or [None])[0])

    def latest_ci(self, branch: str) -> dict | None:
        runs = [r for r in self.ci_runs if r.get("branch") == branch]
        return max(runs, key=lambda r: parse_dt(r.get("finished_at")) or parse_dt("1970-01-01")) if runs else None

    # -- board writes (only ever called after human approval) -------------------------------
    def add_comment(self, ticket_id: str, author: str, text: str) -> None:
        t = self.tickets[ticket_id]
        t.setdefault("comments", []).append({"author": author, "date": self.settings.now.isoformat(), "text": text})
        t["last_updated"] = self.settings.now.isoformat()
        self.save_board()

    def set_status(self, ticket_id: str, status: str) -> str:
        t = self.tickets[ticket_id]
        old, t["status"] = t["status"], status
        t["last_updated"] = self.settings.now.isoformat()
        self.save_board()
        return old

    def next_ticket_id(self) -> str:
        nums = [int(m.group(1)) for tid in self.tickets
                if (m := re.fullmatch(rf"{re.escape(TICKET_PREFIX)}-(\d+)", tid, re.IGNORECASE))]
        return f"{TICKET_PREFIX}-{max(nums, default=100) + 1}"

    def create_ticket(self, title: str, description: str = "", priority: str = "medium",
                      assignee: str | None = None, labels: list[str] | None = None) -> dict:
        now = self.settings.now.isoformat()
        ticket = {"id": self.next_ticket_id(), "title": title, "description": description,
                  "acceptance_criteria": [], "status": "todo", "priority": priority,
                  "assignee": assignee or self.settings.me, "labels": labels or [], "last_updated": now,
                  "depends_on": [], "code_areas": [], "comments": []}
        self.tickets[ticket["id"]] = ticket
        self.save_board()
        return ticket

    def append_audit(self, entry: dict) -> None:
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # -- standup history ----------------------------------------------------------------------
    def load_history(self) -> list[dict]:
        path = self.history_path if self.history_path.exists() else self.seed_history_path
        if not path.exists():
            return []
        return _load_json(path).get("standups", [])

    def save_standup(self, entry: dict) -> None:
        """Upsert by (date, user) so re-running the demo is idempotent."""
        history = [h for h in self.load_history()
                   if not (h.get("date") == entry["date"] and h.get("user") == entry["user"])]
        history.append(entry)
        history.sort(key=lambda h: (h["date"], h.get("user", "")))
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.history_path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"standups": history}, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.history_path)
