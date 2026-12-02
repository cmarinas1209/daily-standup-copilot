import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from copilot.agents.supervisor import Supervisor
from copilot.config import load_settings

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture
def sup(tmp_path):
    """A Supervisor in offline mode working on a throwaway copy of /data."""
    shutil.copytree(DATA, tmp_path / "data", ignore=shutil.ignore_patterns("runtime"))
    settings = load_settings(llm_mode="offline", data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    return Supervisor(settings, console_logs=False)


def tool_call(name, args, i=0):
    return SimpleNamespace(id=f"call_{name}_{i}", function=SimpleNamespace(name=name, arguments=json.dumps(args)))


def reply(content="", calls=None):
    return SimpleNamespace(content=content, tool_calls=calls or None)


class FakeLLM:
    """Scripted stand-in for Groq. `script` is a function (messages, tools, json_mode) -> message."""

    enabled = True
    model = "fake"

    def __init__(self, script):
        self.script = script
        self.calls = []

    def chat(self, messages, tools=None, json_mode=False, **_):
        self.calls.append({"messages": messages, "tools": [t["function"]["name"] for t in tools or []],
                           "json_mode": json_mode})
        return self.script(messages, tools, json_mode)
