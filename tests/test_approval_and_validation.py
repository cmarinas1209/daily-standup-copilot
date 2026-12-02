"""(c) Write actions are blocked until approved. Plus argument validation and the tool-call budget."""
import json

from conftest import FakeLLM, reply, tool_call

from copilot.tools.registry import READ_TOOLS, WRITE_TOOLS, ToolContext, ToolRegistry
from copilot.trace import Trace


def test_status_change_waits_for_approval(sup):
    r = sup.handle("Mark APP-106 as blocked, waiting on the Orders API team")
    assert r.route == "action"
    assert len(r.pending) == 1 and r.pending[0]["tool"] == "update_ticket_status"
    assert sup.store.tickets["APP-106"]["status"] == "in_progress"      # NOT executed yet
    assert "waiting for your approval" in r.text
    msg = sup.approve(r.pending[0]["id"])
    assert "approved and executed" in msg
    assert sup.store.tickets["APP-106"]["status"] == "blocked"
    assert sup.store.audit_path.exists()


def test_rejected_action_changes_nothing(sup):
    r = sup.handle("comment on APP-104: CI fix incoming today")
    before = len(sup.store.tickets["APP-104"]["comments"])
    sup.reject(r.pending[0]["id"])
    assert len(sup.store.tickets["APP-104"]["comments"]) == before
    assert sup.approvals.pending() == []


def test_ping_is_gated_too(sup):
    r = sup.handle("Ping jordan about reviewing PR #42")
    assert r.pending and r.pending[0]["tool"] == "ping_teammate"


def _registry(sup):
    return ToolRegistry(ToolContext(sup.store, sup.settings), sup.approvals, Trace(), max_writes_per_turn=3)


def test_argument_validation(sup):
    reg = _registry(sup)
    allowed = READ_TOOLS + WRITE_TOOLS
    assert "does not exist" in reg.call("get_ticket_details", {"ticket_id": "APP-999"}, allowed, "t")[0]["error"]
    assert "must be one of" in reg.call("update_ticket_status", {"ticket_id": "APP-104", "status": "yeeted"}, allowed, "t")[0]["error"]
    assert "unknown argument" in reg.call("get_my_tickets", {"evil": 1}, allowed, "t")[0]["error"]
    assert "unknown teammate" in reg.call("ping_teammate", {"teammate": "mallory", "message": "hi"}, allowed, "t")[0]["error"]
    assert "invalid format" in reg.call("get_dependencies", {"ticket_id": "../etc/passwd"}, allowed, "t")[0]["error"]
    assert sup.approvals.pending() == []


def test_write_cap_per_turn(sup):
    reg = _registry(sup)
    for i in range(5):
        reg.call("post_comment", {"ticket_id": "APP-104", "text": f"note {i}"}, WRITE_TOOLS, "t")
    assert len(sup.approvals.pending()) == 3


def test_tool_call_budget_is_enforced(sup):
    def script(messages, tools, json_mode):
        if json_mode:
            return reply(json.dumps({"route": "explain", "reason": "q"}))
        if tools:  # keeps asking for tools forever
            return reply(calls=[tool_call("search_docs", {"query": f"redis {i}"}, i) for i in range(4)])
        return reply("Answer without tools.")

    sup.llm = FakeLLM(script)
    r = sup.handle("How do I fix redis in CI?")
    assert r.tool_calls_used == sup.settings.max_tool_calls == 10
    assert any(e["kind"] == "budget_exhausted" for e in r.trace)
    assert r.text == "Answer without tools."
