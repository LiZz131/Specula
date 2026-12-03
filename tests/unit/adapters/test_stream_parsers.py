"""The parser and line hooks of each agent's stream, and the shared code that reads them.

Each agent renders its own records in its own parser, says which records only
echo a tool's output, and may shorten the line kept in the activity sidecar.
The parse tests in ``tests/unit/test_progress.py`` and B1's dispatch tests pin
the rendered results per agent; these tests pin where each hook lives.
"""

from __future__ import annotations

import inspect
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from specular.adapters.agents import AGENTS, LogEvent
from specular.adapters.utils import event_stream

ADAPTERS_DIR = Path(__file__).resolve().parents[3] / "src" / "specular" / "adapters"


@pytest.mark.parametrize(
    ("agent", "record", "expected"),
    [
        ("claude-code", {"type": "result", "result": "done"}, "done"),
        ("codex", {"type": "item.completed", "item": {"type": "agent_message", "text": "done"}}, "done"),
        ("copilot-cli", {"type": "assistant.message", "data": {"content": "done"}}, "done"),
        ("opencode", {"type": "text", "part": {"type": "text", "text": "done"}}, "done"),
        ("pi", {"type": "tool_execution_start", "toolName": "read", "args": {"path": "a.py"}}, "reading a.py"),
        ("agy", {"event": "result", "result": {"status": "SUCCESS", "response": "done"}}, "done"),
        ("cursor-cli", {"type": "result", "subtype": "error", "result": "boom"}, "adapter error: boom"),
    ],
)
def test_each_agent_renders_its_records_in_its_own_parser(agent: str, record: object, expected: str) -> None:
    assert AGENTS[agent].stream.parser(record, True) == [LogEvent(text=expected)]


def test_pi_keeps_only_the_live_delta_of_a_message_update() -> None:
    record: dict[str, object] = {
        "type": "message_update",
        "message": {"role": "assistant", "content": [{"type": "text", "text": "the whole message so far"}]},
        "assistantMessageEvent": {"type": "text_delta", "contentIndex": 0, "delta": "far", "partial": {"x": 1}},
    }
    line = AGENTS["pi"].stream.activity_line(record, json.dumps(record).encode() + b"\n")
    assert (
        line
        == b'{"type":"message_update","assistantMessageEvent":{"type":"text_delta","contentIndex":0,"delta":"far"}}\n'
    )


@pytest.mark.parametrize("agent", sorted(set(AGENTS) - {"pi"}))
def test_other_agents_keep_the_activity_line_as_is(agent: str) -> None:
    record: dict[str, object] = {
        "type": "message_update",
        "assistantMessageEvent": {"type": "text_delta", "delta": "x"},
    }
    raw = json.dumps(record).encode() + b"\n"
    assert AGENTS[agent].stream.activity_line(record, raw) == raw


def test_only_copilot_shows_a_non_json_line_as_agent_text() -> None:
    shown = {name for name, spec in AGENTS.items() if spec.stream.plain_lines_are_agent_text}
    assert shown == {"copilot-cli"}
    assert event_stream.parse_events("copilot-cli", ["Tests failed before; fixed now."]) == [
        "Tests failed before; fixed now."
    ]
    assert event_stream.parse_events("codex", ["Tests failed before; fixed now."]) == [
        "adapter error: Tests failed before; fixed now."
    ]


@pytest.mark.parametrize(
    "function",
    [
        event_stream._is_tool_echo,
        event_stream._read_line,
        event_stream.parse_events,
    ],
)
def test_the_shared_line_handling_compares_no_agent_name(function: Callable[..., object]) -> None:
    source = inspect.getsource(function)
    for name in AGENTS:
        assert f'"{name}"' not in source, name


def test_event_stream_keeps_no_parser_table() -> None:
    assert not hasattr(event_stream, "_PARSERS")
    assert not hasattr(event_stream, "_compact_activity_line")


def test_parsers_render_text_when_an_adapter_runs_by_path() -> None:
    # The registry loads ``utils.text`` on the first rendered event, as the
    # top-level package ``utils`` when the adapter directory is on sys.path.
    script = (
        "import sys; sys.path.insert(0, sys.argv[1])\n"
        "import agents\n"
        "assert 'utils' not in sys.modules\n"
        "record = {'type': 'tool_execution_start', 'toolName': 'read', 'args': {'path': 'a.py'}}\n"
        "print(agents.AGENTS['pi'].stream.parser(record, True)[0].text)\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", script, str(ADAPTERS_DIR)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "reading a.py\n"
