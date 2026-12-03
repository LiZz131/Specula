"""The session-id hook of each agent's stream, and the shared extractor that reads it.

Each agent names the field of its own records that carries the native session
id; the shared extractor in event_stream.py keeps only a non-empty string. B1's
dispatch tests pin the extractor's results per agent; these tests pin the hook.
"""

from __future__ import annotations

import inspect

import pytest

from specular.adapters.agents import AGENTS
from specular.adapters.utils.event_stream import _session_id


@pytest.mark.parametrize(
    ("agent", "record", "value"),
    [
        ("claude-code", {"type": "system", "session_id": "claude-1"}, "claude-1"),
        ("codex", {"type": "thread.started", "thread_id": "codex-1"}, "codex-1"),
        ("codex", {"type": "turn.completed", "thread_id": "codex-2"}, None),
        ("copilot-cli", {"type": "session.start", "data": {"sessionId": "copilot-1"}}, "copilot-1"),
        ("copilot-cli", {"type": "session.start", "data": "copilot-1"}, None),
        ("copilot-cli", {"type": "result", "sessionId": "copilot-2"}, "copilot-2"),
        ("copilot-cli", {"type": "assistant.message", "sessionId": "copilot-3"}, None),
        ("opencode", {"type": "text", "sessionID": "ses-1"}, "ses-1"),
        ("pi", {"type": "session", "id": "pi-1"}, "pi-1"),
        ("pi", {"type": "message_end", "id": "pi-2"}, None),
        ("cursor-cli", {"type": "assistant", "session_id": "chat-1"}, "chat-1"),
        ("agy", {"event": "init", "conversation_id": "conv-1"}, "conv-1"),
        ("agy", {"event": "step_update", "step_update": {"conversation_id": "conv-2"}}, "conv-2"),
        # The top-level id wins over a nested one; ``result`` is read before ``step_update``.
        ("agy", {"conversation_id": "conv-3", "result": {"conversation_id": "conv-4"}}, "conv-3"),
        ("agy", {"result": {"conversation_id": "conv-5"}, "step_update": {"conversation_id": "conv-6"}}, "conv-5"),
        ("agy", {"conversation_id": "", "result": {"conversation_id": ""}}, ""),
    ],
)
def test_each_agent_reads_its_session_id_field(agent: str, record: dict[str, object], value: object) -> None:
    assert AGENTS[agent].stream.session_id(record) == value


def test_the_shared_extractor_compares_no_agent_name() -> None:
    source = inspect.getsource(_session_id)
    for name in AGENTS:
        assert f'"{name}"' not in source, name
