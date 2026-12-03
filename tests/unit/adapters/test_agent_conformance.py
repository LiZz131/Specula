"""Every registered agent spec provides what shared code requires.

These tests run for each agent in the registry, so a new agent spec fails them
until it is complete: its fields are consistent with its agent traits, its
stream hooks are callable, and shared stream code reads a minimal stream of the
agent (a success, a rate limit and a failure) as expected.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from pathlib import Path
from typing import get_args

import pytest

from specular.adapters.agents import AGENTS, AgentStream, AgentTraits, find_agent
from specular.adapters.agents.spec import SkillRef, StreamTracker
from specular.adapters.utils.contract import RATE_LIMIT_RC
from specular.adapters.utils.event_stream import StreamStatus, stream_events, stream_exit_status

Record = dict[str, object]

# agent: (a stream that completes a turn in session "s1", a failed record
# carrying the given error text). Add one for each new agent.
STREAMS: dict[str, tuple[list[Record], Callable[[str], Record]]] = {
    "agy": (
        [{"event": "result", "conversation_id": "s1", "result": {"status": "SUCCESS", "response": "done"}}],
        lambda text: {"event": "result", "result": {"status": "ERROR", "response": "", "error": text}},
    ),
    "claude-code": (
        [{"type": "result", "subtype": "success", "is_error": False, "result": "done", "session_id": "s1"}],
        lambda text: {
            "type": "result",
            "subtype": "error_during_execution",
            "is_error": True,
            "error": {"message": text},
        },
    ),
    "codex": (
        [{"type": "thread.started", "thread_id": "s1"}, {"type": "turn.completed", "usage": {}}],
        lambda text: {"type": "turn.failed", "error": {"message": text}},
    ),
    "copilot-cli": (
        [{"type": "session.start", "data": {"sessionId": "s1"}}, {"type": "result", "exitCode": 0}],
        lambda text: {"type": "session.error", "data": {"message": text}},
    ),
    "cursor-cli": (
        [{"type": "result", "subtype": "success", "session_id": "s1", "result": "done"}],
        lambda text: {"type": "result", "subtype": "error", "is_error": True, "result": text},
    ),
    "opencode": (
        [{"type": "step_finish", "sessionID": "s1", "part": {"reason": "stop"}}],
        lambda text: {"type": "error", "error": {"name": "APIError", "data": {"message": text}}},
    ),
    "pi": (
        [
            {"type": "session", "id": "s1"},
            {"type": "message_end", "message": {"role": "assistant", "stopReason": "stop"}},
            {"type": "agent_end"},
        ],
        lambda text: {
            "type": "message_end",
            "message": {"role": "assistant", "stopReason": "error", "errorMessage": text},
        },
    ),
}

RATE_LIMIT_TEXT = "API Error: 429 Too many requests"
FAILURE_TEXT = "model not found: no-such-model"

agents = pytest.mark.parametrize("agent", sorted(AGENTS))


@agents
def test_every_name_finds_the_spec(agent: str) -> None:
    spec = AGENTS[agent]
    assert spec.name == agent
    for name in (spec.name, *spec.alternate_names):
        assert find_agent(name) is spec
    assert spec.plain_stream_names <= {spec.name, *spec.alternate_names}


@agents
def test_every_trait_has_a_value(agent: str) -> None:
    traits = AGENTS[agent].traits
    assert isinstance(traits, AgentTraits)
    for field in dataclasses.fields(AgentTraits):
        assert isinstance(getattr(traits, field.name), bool), field.name


@agents
def test_fields_are_set_exactly_when_their_trait_is_true(agent: str) -> None:
    spec = AGENTS[agent]
    assert (spec.compact is not None) == spec.traits.native_compaction
    assert (spec.stop_gate_subcommand is not None) == spec.traits.stop_hook
    assert (spec.quota is not None) == spec.traits.quota_query
    # Shown to users after a rate limit, so it says why there is no query.
    assert (spec.no_quota_reason is None) == spec.traits.quota_query
    if spec.compact is not None:
        assert callable(spec.compact)
    if spec.no_quota_reason is not None:
        assert spec.no_quota_reason.strip()
    if spec.quota is not None:
        assert callable(spec.quota.check)
        assert spec.quota.raw_output_file


@agents
def test_skill_reference_form_is_known(agent: str) -> None:
    assert AGENTS[agent].skill_ref in get_args(SkillRef)


@agents
def test_every_stream_hook_is_callable(agent: str) -> None:
    stream = AGENTS[agent].stream
    for field in dataclasses.fields(AgentStream):
        value = getattr(stream, field.name)
        if isinstance(field.default, bool):
            assert isinstance(value, bool), field.name
        elif field.default is None:
            assert value is None or callable(value), field.name
        else:
            assert callable(value), field.name
    assert isinstance(stream.tracker(), StreamTracker)


@agents
def test_every_usage_hook_is_callable(agent: str) -> None:
    usage = AGENTS[agent].usage
    assert usage.scope in (None, "invocation", "session")
    for hook in (usage.accumulate, usage.compaction, usage.subagents):
        assert hook is None or callable(hook)


def _stream(agent: str, records: list[Record], tmp_path: Path) -> StreamStatus:
    spec = AGENTS[agent]
    # The JSON stream: Copilot CLI's adapter reads it under an alternate name.
    name = next(name for name in (spec.name, *spec.alternate_names) if spec.structured_stream(name))
    lines = [json.dumps(record).encode() + b"\n" for record in records]
    return stream_events(name, tmp_path / "activity.jsonl", tmp_path / "agent.log", iter(lines))


def _records(agent: str) -> tuple[list[Record], Callable[[str], Record]]:
    assert agent in STREAMS, f"add a minimal stream of {agent} to STREAMS"
    return STREAMS[agent]


@agents
def test_a_completed_turn_succeeds(agent: str, tmp_path: Path) -> None:
    success, _ = _records(agent)
    status = _stream(agent, success, tmp_path)
    assert status.successful_terminal
    assert status.session_id == "s1"
    assert status.terminal_error is None
    assert stream_exit_status(status) == 0


@agents
def test_a_rate_limit_exits_with_the_rate_limit_code(agent: str, tmp_path: Path) -> None:
    _, failure = _records(agent)
    status = _stream(agent, [failure(RATE_LIMIT_TEXT)], tmp_path)
    assert status.rate_limit_error == RATE_LIMIT_TEXT
    assert not status.successful_terminal
    assert stream_exit_status(status) == RATE_LIMIT_RC


@agents
def test_a_failure_does_not_complete_the_turn(agent: str, tmp_path: Path) -> None:
    _, failure = _records(agent)
    status = _stream(agent, [failure(FAILURE_TEXT)], tmp_path)
    assert not status.successful_terminal
    assert (status.rate_limit_error, status.policy_block_error, status.transient_error) == (None, None, None)
    # Only an agent with a completion check says why the stream did not complete.
    assert (status.terminal_error is not None) == (AGENTS[agent].stream.terminal_error is not None)
