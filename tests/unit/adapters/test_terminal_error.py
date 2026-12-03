"""The terminal-error hook of each agent's stream, and the shared check that reads it.

An agent that checks how its stream ends judges its last terminal record in its
own hook; an agent without the check has no hook. B1's dispatch tests pin the
shared check's results per agent; these tests pin which agents have the hook.
"""

from __future__ import annotations

import inspect

import pytest

from specular.adapters.agents import AGENTS
from specular.adapters.utils.event_stream import _terminal_error


@pytest.mark.parametrize(
    ("agent", "record", "expected"),
    [
        ("opencode", {"type": "step_finish", "part": {"reason": "stop"}}, None),
        ("opencode", None, "stream ended without an OpenCode step_finish event"),
        ("pi", {"type": "message_end", "message": {"role": "assistant", "stopReason": "stop"}}, None),
        ("pi", None, "stream ended without a Pi assistant message_end event"),
        ("cursor-cli", {"type": "result", "subtype": "success", "is_error": False}, None),
        ("cursor-cli", None, "stream ended without a Cursor result event"),
        ("agy", {"event": "result", "result": {"status": "SUCCESS"}}, None),
        ("agy", None, "stream ended without an agy result event"),
    ],
)
def test_an_agent_with_a_completion_check_judges_its_last_record(
    agent: str, record: dict[str, object] | None, expected: str | None
) -> None:
    hook = AGENTS[agent].stream.terminal_error
    assert hook is not None
    assert hook(record, False, False) == expected


def test_pi_hook_reads_the_agent_end_and_terminating_tool_state() -> None:
    hook = AGENTS["pi"].stream.terminal_error
    assert hook is not None
    record = {"type": "message_end", "message": {"role": "assistant", "stopReason": "toolUse"}}
    assert hook(record, True, True) is None
    assert hook(record, False, True) == "final Pi assistant stopReason was toolUse without an agent_end event"


@pytest.mark.parametrize("agent", ("claude-code", "codex", "copilot-cli"))
def test_an_agent_without_a_completion_check_has_no_hook(agent: str) -> None:
    assert AGENTS[agent].stream.terminal_error is None


def test_the_shared_check_compares_no_agent_name() -> None:
    source = inspect.getsource(_terminal_error)
    for name in AGENTS:
        assert f'"{name}"' not in source, name
