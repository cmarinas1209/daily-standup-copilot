"""Creating tickets: approval-gated in the copilot, and available directly on the Ticketboard."""
import threading

from test_board_sync import _request

from board_app.server import make_server
from copilot.agents.supervisor import keyword_route
from copilot.data_store import DataStore
from copilot.tools.registry import WRITE_TOOLS, ToolContext, ToolRegistry
from copilot.trace import Trace


def test_create_routes_to_action_but_questions_do_not():
    assert keyword_route("Create a ticket to add Apple Pay to checkout") == "action"
    assert keyword_route("file a bug: cart badge shows wrong count") == "action"
    assert keyword_route("open a new high-priority bug for the 500 on /cart") == "action"
    assert keyword_route("what are my open issues?") != "action"
    assert keyword_route("Explain the bug in APP-104") != "action"


def test_create_ticket_waits_for_approval(sup):
    r = sup.handle("Create a high priority bug for the checkout timeout on Safari, assign it to sam")
    assert r.route == "action"
    assert len(r.pending) == 1 and r.pending[0]["tool"] == "create_ticket"
    args = r.pending[0]["args"]
    assert args == {"type": "bug", "priority": "high", "assignee": "sam", "title": "The checkout timeout on Safari"}
    assert "APP-116" not in sup.store.tickets                       # NOT created yet
    assert "waiting for your approval" in r.text

    msg = sup.approve(r.pending[0]["id"])
    assert "Created APP-116" in msg
    t = DataStore(sup.settings).tickets["APP-116"]                  # what the Ticketboard would load
    assert (t["status"], t["assignee"], t["priority"], t["labels"]) == ("todo", "sam", "high", ["bug"])
    assert sup.store.read_audit()[0]["ticket"] == "APP-116"


def test_create_defaults_and_rejection(sup):
    r = sup.handle("create a ticket to add Apple Pay to checkout")
    assert r.pending[0]["args"] == {"title": "Add Apple Pay to checkout"}
    sup.reject(r.pending[0]["id"])
    assert len(sup.store.tickets) == 15


def test_create_ticket_validation(sup):
    reg = ToolRegistry(ToolContext(sup.store, sup.settings), sup.approvals, Trace())
    assert "unknown assignee" in reg.call("create_ticket", {"title": "Do it", "assignee": "mallory"}, WRITE_TOOLS, "t")[0]["error"]
    assert "must be one of" in reg.call("create_ticket", {"title": "Do it", "priority": "urgent"}, WRITE_TOOLS, "t")[0]["error"]
    assert "missing required" in reg.call("create_ticket", {}, WRITE_TOOLS, "t")[0]["error"]
    assert sup.approvals.pending() == []


def test_board_create_endpoint(sup):
    server = make_server(0, sup.settings)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert _request(port, "POST", "/api/tickets", {"title": "x"})[0] == 400
        assert _request(port, "POST", "/api/tickets", {"title": "Fine title", "assignee": "mallory"})[0] == 400
        status, board = _request(port, "POST", "/api/tickets", {"title": "Add Apple Pay", "type": "bug", "assignee": "jordan"})
        assert status == 200 and board["created"] == "APP-116"
        t = next(t for t in board["tickets"] if t["id"] == "APP-116")
        assert (t["assignee"], t["labels"], t["status"]) == ("jordan", ["bug"], "todo")
        sup.handle("explain APP-116")                                 # copilot picks it up on its next turn
        assert "APP-116" in sup.store.tickets
    finally:
        server.shutdown()
