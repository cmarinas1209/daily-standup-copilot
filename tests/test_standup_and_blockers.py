"""(a) Morning standup: tool calls, deterministic blockers, persistence, yesterday comparison."""
import json

from conftest import FakeLLM, reply, tool_call


def test_offline_standup_detects_all_planted_blockers(sup):
    r = sup.handle("Run my morning standup")
    assert r.route == "standup"
    detected = [e["message"] for e in r.trace if e["kind"] == "blocker"]
    assert any("[UNFINISHED_DEPENDENCY] APP-105" in m for m in detected)
    assert any("[PR_REVIEW_STALE] PR #42" in m for m in detected)
    assert any("[CI_FAILING] CI failing on PR #45" in m for m in detected)
    assert any("[TICKET_STALE] APP-106" in m for m in detected)
    assert len(detected) == 4  # APP-112 -> own APP-104 is skipped, PR #45 (18h) is under the SLA
    called = [e["message"].split("(")[0] for e in r.trace if e["kind"] == "tool_call"]
    for t in ["get_my_tickets", "get_recent_commits", "get_pr_status", "get_ci_status", "get_yesterday_standup"]:
        assert t in called


def test_yesterday_commitment_comparison(sup):
    r = sup.handle("standup please")
    assert 'you said: "Finish APP-104' in r.text
    checks = {c["ticket"]: c["kept"] for c in r.standup["commitment_checks"]}
    assert checks == {"APP-104": False, "APP-115": True, "APP-107": True}


def test_standup_is_persisted_and_idempotent(sup):
    sup.handle("Run my morning standup")
    sup.handle("Run my morning standup")
    history = json.loads(sup.store.history_path.read_text())["standups"]
    today = [h for h in history if h["date"] == "2026-12-09"]
    assert len(today) == 1 and today[0]["user"] == "alex"


def test_writer_gets_compact_context_only(sup):
    r = sup.handle("Run my morning standup")
    ctx_event = next(e for e in r.trace if e["agent"] == "writer" and e["kind"] == "context")
    assert "No raw board" in ctx_event["message"]


def test_llm_writer_is_verified_against_detector(sup):
    """The model forgets two blockers and invents APP-999: verification fixes both."""
    def script(messages, tools, json_mode):
        system = messages[0]["content"]
        if "Route the user's message" in system:
            return reply(json.dumps({"route": "standup", "reason": "standup"}))
        if "Board Scanner" in system:
            if any(m["role"] == "tool" for m in messages):
                return reply("DONE")
            return reply(calls=[tool_call("get_my_tickets", {}), tool_call("get_pr_status", {})])  # forgets 3
        return reply(json.dumps({
            "yesterday": ["Merged PR #40 for APP-115", "Did secret work on APP-999"],
            "today": [{"text": "Finish APP-104 (carried over)", "tickets": ["APP-104"]}],
            "blockers": ["APP-105 waits on APP-101 from @priya", "Coffee machine broken"],
        }))

    sup.llm = FakeLLM(script)
    r = sup.handle("Run my morning standup")
    kinds = [(e["agent"], e["kind"]) for e in r.trace]
    assert kinds.count(("board_scanner", "gap_fill")) == 3
    assert "APP-999" not in r.text and "Coffee" not in r.text
    for t in ["APP-105", "APP-103", "APP-104", "APP-106"]:
        assert any(t in b for b in r.standup["blockers"])
    assert r.standup["method"].startswith("llm:")
