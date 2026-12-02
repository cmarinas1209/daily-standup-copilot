"""(d) The planted API key never reaches the model or the output."""
import json

from conftest import FakeLLM, reply, tool_call

KEY = "pk_demo_7Hq2xL9vR4tY8wZ1mN3bC6dF"


def test_key_redacted_in_offline_answer(sup):
    r = sup.handle("What did Sam say on APP-107?")
    assert KEY not in r.text
    assert "[REDACTED:provider_key]" in r.text
    assert any(e["kind"] == "redacted" for e in r.trace)


def test_key_never_sent_to_model(sup):
    def script(messages, tools, json_mode):
        if json_mode:
            return reply(json.dumps({"route": "explain", "reason": "q"}))
        if not any(m["role"] == "tool" for m in messages):
            return reply(calls=[tool_call("get_ticket_details", {"ticket_id": "APP-107"})])
        return reply("Sam shared a sandbox key: " + KEY)  # even if the model tried to echo one

    sup.llm = FakeLLM(script)
    r = sup.handle("What did Sam say on APP-107?")
    everything_sent = json.dumps([c["messages"] for c in sup.llm.calls])
    assert KEY not in everything_sent
    assert KEY not in r.text


def test_key_not_in_logs(sup):
    import logging
    from copilot.trace import logger
    sup.handle("Explain APP-107")
    sup.handle("comment on APP-107: my key is " + KEY)  # even a user-pasted key is scrubbed
    for h in logger.handlers:
        h.flush()
    log_file = next(h.baseFilename for h in logger.handlers if isinstance(h, logging.FileHandler))
    text = open(log_file, encoding="utf-8").read()
    assert "APP-107" in text and KEY not in text
