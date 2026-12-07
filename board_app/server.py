"""Ticketboard: a mock Jira-style issue tracker that shares live state with the Standup Copilot.

    python board_app/server.py            # http://localhost:8502

Both apps use copilot.data_store.DataStore on the same files:
  data/runtime/board_state.json   the live board (seeded from data/board.json)
  logs/actions_audit.jsonl        activity feed (copilot-approved actions + board edits)
So an action you approve in the copilot moves the card here within a few seconds, and a card you
move here is what the copilot sees on its next turn.

The page is a React app (source in board_app/web/) whose build is committed in board_app/static/, so running
the board needs no Node. After changing the frontend: cd board_app/web && npm run build.

Standard library only. Binds to 127.0.0.1. POSTs must be application/json (no CORS headers are sent,
so other origins can't post to it from a browser).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from copilot.config import load_settings  # noqa: E402
from copilot.data_store import DataStore  # noqa: E402
from copilot.tools.read_tools import pr_row  # noqa: E402
from copilot.tools.write_tools import PRIORITIES, STATUSES, TICKET_TYPES  # noqa: E402
from copilot.utils import parse_dt  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"   # React build output (source in board_app/web/)
ASSETS = STATIC / "assets"
ASSET_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
               ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2"}
ROUTE = re.compile(r"^/api/tickets/([A-Za-z]+-\d+)/(status|comments)$")


def board_payload(store: DataStore, settings) -> dict:
    now = settings.now
    tickets = []
    for t in store.tickets.values():
        updated = parse_dt(t.get("last_updated"))
        days = round((now - updated).total_seconds() / 86400, 1) if updated else None
        deps = [{"id": d, "title": store.tickets[d]["title"], "status": store.tickets[d]["status"],
                 "assignee": store.tickets[d].get("assignee")}
                for d in t.get("depends_on") or [] if d in store.tickets]
        tickets.append({
            **t,
            "dependencies": deps,
            "blocks": [x["id"] for x in store.tickets.values() if t["id"] in (x.get("depends_on") or [])],
            "linked_prs": [pr_row(p, store, now) for p in store.prs if p.get("ticket") == t["id"]],
            "days_since_update": days,
            "stale": t["status"] in ("in_progress", "in_review") and days is not None and days >= 3,
        })
    return {"project": store.project, "key": "APP", "me": settings.me, "now": now.isoformat(),
            "team": list(store.team.values()), "statuses": STATUSES, "version": store.version,
            "tickets": tickets, "activity": store.read_audit(25)}


class BoardServer(ThreadingHTTPServer):
    def __init__(self, addr, settings):
        super().__init__(addr, Handler)
        self.settings = settings
        self.store = DataStore(settings)
        self.lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server: BoardServer

    def log_message(self, fmt, *args):  # keep the console readable: only log writes
        if self.command == "POST":
            sys.stderr.write(f"[BOARD] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}\n")

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _payload(self) -> dict:
        self.server.store.refresh_if_changed()
        return board_payload(self.server.store, self.server.settings)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path.startswith("/assets/"):
            # Only plain files directly inside static/assets/ with a known type: no "..", no subfolders.
            name = path[len("/assets/"):]
            file = ASSETS / name
            ctype = ASSET_TYPES.get(file.suffix)
            if "/" in name or "\\" in name or name.startswith(".") or not ctype or not file.is_file():
                return self._json(404, {"error": "not found"})
            return self._send(200, file.read_bytes(), ctype)
        if path == "/api/board":
            with self.server.lock:
                return self._json(200, self._payload())
        if path == "/api/version":
            with self.server.lock:
                self.server.store.refresh_if_changed()
                return self._json(200, {"version": self.server.store.version})
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return self._json(415, {"error": "Content-Type must be application/json"})
        length = int(self.headers.get("Content-Length") or 0)
        if length > 10_000:
            return self._json(413, {"error": "body too large"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "invalid JSON"})

        store, settings = self.server.store, self.server.settings
        with self.server.lock:
            store.refresh_if_changed()
            now = datetime.now().isoformat(timespec="seconds")
            if path == "/api/reset":
                store.reset_board()
                store.append_audit({"at": now, "by": settings.me, "source": "board", "tool": "reset",
                                    "ticket": None, "result": "Board reset to seed data."})
                return self._json(200, self._payload())

            if path == "/api/tickets":
                title = str(body.get("title", "")).strip()
                description = str(body.get("description", "")).strip()
                priority = body.get("priority") or "medium"
                assignee = body.get("assignee") or settings.me
                ttype = body.get("type") or "story"
                if not 3 <= len(title) <= 150:
                    return self._json(400, {"error": "title must be 3-150 characters"})
                if len(description) > 2000:
                    return self._json(400, {"error": "description must be at most 2000 characters"})
                if priority not in PRIORITIES:
                    return self._json(400, {"error": f"priority must be one of {PRIORITIES}"})
                if ttype not in TICKET_TYPES:
                    return self._json(400, {"error": f"type must be one of {TICKET_TYPES}"})
                if assignee not in store.team:
                    return self._json(400, {"error": f"unknown assignee '{assignee}'"})
                t = store.create_ticket(title, description, priority, assignee, ["bug"] if ttype == "bug" else [])
                store.append_audit({"at": now, "by": settings.me, "source": "board", "tool": "create_ticket",
                                    "ticket": t["id"], "result": f"Created {t['id']}: {title}."})
                return self._json(200, {**self._payload(), "created": t["id"]})

            m = ROUTE.match(path)
            if not m:
                return self._json(404, {"error": "not found"})
            tid, what = m.group(1).upper(), m.group(2)
            if tid not in store.tickets:
                return self._json(404, {"error": f"ticket {tid} does not exist"})

            if what == "status":
                status = body.get("status")
                if status not in STATUSES:
                    return self._json(400, {"error": f"status must be one of {STATUSES}"})
                old = store.tickets[tid]["status"]
                if old != status:
                    store.set_status(tid, status)
                    store.append_audit({"at": now, "by": settings.me, "source": "board", "tool": "update_ticket_status",
                                        "ticket": tid, "result": f"{tid} status changed {old} -> {status}."})
            else:
                text = str(body.get("text", "")).strip()
                if not 1 <= len(text) <= 1000:
                    return self._json(400, {"error": "comment must be 1-1000 characters"})
                author = body.get("author") if body.get("author") in store.team else settings.me
                store.add_comment(tid, author, text)
                store.append_audit({"at": now, "by": author, "source": "board", "tool": "post_comment",
                                    "ticket": tid, "result": f"Comment posted on {tid}."})
            return self._json(200, self._payload())


def make_server(port: int = 8502, settings=None) -> BoardServer:
    return BoardServer(("127.0.0.1", port), settings or load_settings())


def main() -> None:
    parser = argparse.ArgumentParser(description="Ticketboard (mock issue tracker)")
    parser.add_argument("--port", type=int, default=8502)
    args = parser.parse_args()
    server = make_server(args.port)
    print(f"Ticketboard on http://localhost:{args.port}  (shared state: {server.store.board_path})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
