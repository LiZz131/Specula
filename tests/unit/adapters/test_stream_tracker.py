"""How each agent's stream tracks its own end, and the stream facts shared code reads.

Each stream creates a tracker for its agent (``AgentStream.tracker``). The
tracker sees every record, keeps the last terminal record, whether the stream
completed and the agent's own failure reason, and says when a record clears the
provider errors classified earlier. The adapter tests pin these results end to
end through ``stream_events``; these tests pin each agent's tracker directly.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from specular.adapters.agents import AGENTS
from specular.adapters.agents.spec import StreamTracker
from specular.adapters.utils import event_stream


def test_shared_stream_code_compares_no_agent_name() -> None:
    source = Path(event_stream.__file__).read_text(encoding="utf-8")
    for spec in AGENTS.values():
        for name in (spec.name, *spec.alternate_names):
            assert f'"{name}"' not in source, name


def observe(agent: str, *records: object, errors: tuple[bool, ...] = ()) -> tuple[StreamTracker, list[bool]]:
    """Feed records to a new tracker of ``agent``; ``errors[i]`` marks a provider error in record ``i``."""
    tracker = AGENTS[agent].stream.tracker()
    pending = False
    cleared = []
    for index, record in enumerate(records):
        new_error = index < len(errors) and errors[index]
        pending = pending or new_error
        clears = tracker.observe(record, new_error, pending)
        pending = pending and not clears
        cleared.append(clears)
    return tracker, cleared


@pytest.mark.parametrize(
    ("agent", "success", "failure"),
    [
        (
            "claude-code",
            {"type": "result", "subtype": "success", "is_error": False},
            {"type": "result", "is_error": True},
        ),
        ("codex", {"type": "turn.completed"}, {"type": "turn.failed"}),
        ("copilot-cli", {"type": "result", "exitCode": 0}, {"type": "result", "exitCode": 1}),
        ("cursor-cli", {"type": "result", "subtype": "success"}, {"type": "result", "subtype": "error"}),
        (
            "agy",
            {"event": "result", "result": {"status": "SUCCESS"}},
            {"event": "result", "result": {"status": "FAILED"}},
        ),
        (
            "pi",
            {"type": "message_end", "message": {"role": "assistant", "stopReason": "stop"}},
            {"type": "message_end", "message": {"role": "assistant", "stopReason": "error"}},
        ),
    ],
)
def test_a_successful_terminal_record_completes_the_stream_and_clears_earlier_errors(
    agent: str, success: dict[str, object], failure: dict[str, object]
) -> None:
    tracker, cleared = observe(agent, {"type": "error"}, success, errors=(True,))
    assert (tracker.terminal_record, tracker.successful_terminal, cleared) == (success, True, [False, True])
    tracker, cleared = observe(agent, success, failure)
    assert (tracker.terminal_record, tracker.successful_terminal, cleared) == (failure, False, [True, False])


def test_records_that_end_no_turn_leave_the_tracker_as_it_was() -> None:
    for agent in AGENTS:
        tracker, cleared = observe(agent, {"type": "assistant"}, "not an object")
        assert (tracker.terminal_record, tracker.successful_terminal, tracker.structured_error) == (None, False, None)
        assert cleared == [False, False]


@pytest.mark.parametrize(
    ("agent", "failure", "reason"),
    [
        ("cursor-cli", {"type": "result", "subtype": "error", "result": "model unavailable"}, "model unavailable"),
        ("cursor-cli", {"type": "result", "subtype": "error_max_turns"}, "error_max_turns"),
        ("agy", {"event": "result", "result": {"status": "FAILED", "error": "quota gone"}}, "quota gone"),
        ("agy", {"event": "result", "result": {"status": "CANCELLED"}}, "agy status=CANCELLED"),
        (
            "pi",
            {"type": "message_end", "message": {"role": "assistant", "stopReason": "aborted"}},
            "assistant stopped with stopReason aborted",
        ),
    ],
)
def test_a_failed_terminal_record_gives_the_agents_failure_reason(
    agent: str, failure: dict[str, object], reason: str
) -> None:
    tracker, _ = observe(agent, failure)
    assert tracker.structured_error == reason


def test_a_later_successful_result_keeps_the_earlier_failure_reason_except_for_pi() -> None:
    tracker, _ = observe("cursor-cli", {"type": "result", "subtype": "error"}, {"type": "result", "subtype": "success"})
    assert tracker.structured_error == "error"
    stop = {"type": "message_end", "message": {"role": "assistant", "stopReason": "stop"}}
    error = {"type": "message_end", "message": {"role": "assistant", "stopReason": "error", "errorMessage": "boom"}}
    tracker, _ = observe("pi", error, stop)
    assert tracker.structured_error is None


OPENCODE_STOP = {"type": "step_finish", "part": {"reason": "stop"}}


def test_opencode_stop_without_earlier_errors_completes_without_clearing() -> None:
    tracker, cleared = observe("opencode", OPENCODE_STOP)
    assert (tracker.terminal_record, tracker.successful_terminal, cleared) == (OPENCODE_STOP, True, [False])


@pytest.mark.parametrize(
    "activity",
    [
        {"type": "step_start"},
        {"type": "text", "part": {"type": "text"}},
        {"type": "tool_use", "part": {"type": "tool"}},
    ],
)
def test_opencode_clears_an_error_only_after_new_activity_and_a_stop(activity: dict[str, object]) -> None:
    error = {"type": "error"}
    _, cleared = observe("opencode", error, OPENCODE_STOP, errors=(True,))
    assert cleared == [False, False]
    _, cleared = observe("opencode", error, activity, OPENCODE_STOP, errors=(True,))
    assert cleared == [False, False, True]
    # A new error resets the evidence of recovery.
    _, cleared = observe("opencode", error, activity, error, OPENCODE_STOP, errors=(True, False, True))
    assert cleared == [False, False, False, False]
    # Activity before any error is no evidence of recovery.
    _, cleared = observe("opencode", activity, error, OPENCODE_STOP, errors=(False, True))
    assert cleared == [False, False, False]


def test_pi_tool_use_stop_completes_after_a_terminating_tool_and_agent_end() -> None:
    tool_use = {"type": "message_end", "message": {"role": "assistant", "stopReason": "toolUse"}}
    tool_end = {"type": "tool_execution_end", "isError": False, "result": {"terminate": True}}
    tracker, cleared = observe("pi", {"type": "error"}, tool_use, tool_end, {"type": "agent_end"}, errors=(True,))
    assert (tracker.terminal_record, tracker.successful_terminal) == (tool_use, True)
    assert cleared == [False, False, False, True]
    assert (tracker.agent_ended, tracker.terminating_tool_completed) == (True, True)
    tracker, cleared = observe("pi", tool_use, {"type": "agent_end"})
    assert (tracker.successful_terminal, tracker.agent_ended, tracker.terminating_tool_completed) == (
        False,
        True,
        False,
    )
    assert cleared == [False, False]
    # A new assistant message_end starts over.
    tracker, _ = observe("pi", tool_use, tool_end, {"type": "agent_end"}, tool_use)
    assert (tracker.agent_ended, tracker.terminating_tool_completed) == (False, False)


def test_pi_collects_subagent_results_from_its_records() -> None:
    record = {
        "type": "tool_execution_end",
        "toolName": "subagent",
        "result": {"details": {"results": [{"sessionId": "child", "agent": "scout"}]}},
    }
    tracker, _ = observe("pi", record, record)
    assert [(result.session_id, result.agent) for result in tracker.subagent_results] == [("child", "scout")] * 2
    tracker, _ = observe("claude-code", record)
    assert tracker.subagent_results == []


@pytest.mark.parametrize(
    ("field", "agents"),
    [
        ("fragments_replace_message", {"pi", "cursor-cli"}),
        ("raw_activity_chunks", {"copilot-cli"}),
        ("plain_policy_block_tail", {"claude-code"}),
        ("plain_rate_limit", {"cursor-cli"}),
    ],
)
def test_stream_facts_hold_for_their_agents_only(field: str, agents: set[str]) -> None:
    assert {name for name, spec in AGENTS.items() if getattr(spec.stream, field)} == agents


@pytest.mark.parametrize(
    ("adapter", "lines"),
    [
        # Copilot CLI's adapter streams under these alternate names.
        ("copilot", [b"plain answer\n"]),
        (
            "copilot-json",
            [b'{"type":"session.start","data":{"sessionId":"s1"}}\n', b'{"type":"result","exitCode":0}\n'],
        ),
        ("claude", [b'{"type":"result","subtype":"success","result":"done","session_id":"s1"}\n']),
    ],
)
def test_stream_events_reads_an_alternate_name_by_its_agents_rules(
    adapter: str, lines: list[bytes], tmp_path: Path
) -> None:
    # The per-agent lookups in shared stream code accept agent names only, so
    # stream_events must resolve an alternate name before it reads a line.
    status = event_stream.stream_events(adapter, tmp_path / "activity.jsonl", tmp_path / "agent.log", iter(lines))
    assert status.log_ok and status.activity_ok
    if adapter == "copilot":
        assert "plain answer" in (tmp_path / "agent.log").read_text(encoding="utf-8")
    else:
        assert status.successful_terminal
        assert status.session_id == "s1"
