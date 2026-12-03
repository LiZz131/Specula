"""Direct tests of the per-agent dispatch functions in event_stream.py.

Each function branches on the agent name. These tests pin, for every agent a
function handles, what it returns for one hand-written record of that agent,
and what an agent the function does not handle gets. The functions receive the
agent name after `stream_events` has resolved alternate names, so the cases use
the resolved names.
"""

from __future__ import annotations

import pytest

from specular.adapters.utils.event_stream import (
    _is_tool_echo,
    _session_id,
    _structured_policy_block_error,
    _structured_rate_limit_error,
    _structured_transient_error,
    _terminal_error,
)

POLICY_TEXT = "API Error: 400 This content was flagged for possible cybersecurity risk."
RATE_LIMIT_TEXT = "API Error: 429 Too many requests"
TRANSIENT_TEXT = "API Error: 503 Selected model is at capacity. Please try again."


def _failure_record(agent: str, text: str) -> dict[str, object]:
    """One failed provider envelope of `agent` whose CLI error text is `text`."""
    if agent == "claude-code":
        # Claude keeps the provider's error object only under `error`; its
        # `result` string is read for policy blocks alone (see below).
        return {
            "type": "result",
            "subtype": "error_during_execution",
            "is_error": True,
            "session_id": "claude-1",
            "error": {"message": text},
        }
    if agent == "codex":
        return {"type": "turn.failed", "error": {"message": text}}
    if agent == "copilot-cli":
        return {"type": "session.error", "data": {"message": text}}
    if agent == "opencode":
        return {"type": "error", "sessionID": "ses-1", "error": {"name": "APIError", "data": {"message": text}}}
    if agent == "pi":
        return {"type": "message_end", "message": {"role": "assistant", "stopReason": "error", "errorMessage": text}}
    if agent == "agy":
        return {"event": "result", "result": {"status": "ERROR", "response": "", "error": text}}
    if agent == "cursor-cli":
        return {"type": "result", "subtype": "error", "is_error": True, "result": text}
    raise AssertionError(agent)


AGENTS = ("claude-code", "codex", "copilot-cli", "opencode", "pi", "agy", "cursor-cli")


# ── Error payload: policy block, rate limit, transient failure ──────────────


@pytest.mark.parametrize("agent", AGENTS)
def test_policy_block_is_read_from_each_agents_error_envelope(agent: str) -> None:
    record = _failure_record(agent, POLICY_TEXT)
    assert _structured_policy_block_error(agent, record) == POLICY_TEXT
    assert _structured_rate_limit_error(agent, record) is None
    assert _structured_transient_error(agent, record) is None


@pytest.mark.parametrize("agent", AGENTS)
def test_rate_limit_is_read_from_each_agents_error_envelope(agent: str) -> None:
    record = _failure_record(agent, RATE_LIMIT_TEXT)
    assert _structured_rate_limit_error(agent, record) == RATE_LIMIT_TEXT
    assert _structured_policy_block_error(agent, record) is None
    assert _structured_transient_error(agent, record) is None


@pytest.mark.parametrize("agent", AGENTS)
def test_transient_failure_is_read_from_each_agents_error_envelope(agent: str) -> None:
    record = _failure_record(agent, TRANSIENT_TEXT)
    assert _structured_transient_error(agent, record) == TRANSIENT_TEXT
    assert _structured_policy_block_error(agent, record) is None
    assert _structured_rate_limit_error(agent, record) is None


def test_claude_code_result_text_is_read_for_policy_blocks_only() -> None:
    # Claude Code's own adapter classifies a failed result's status and text as
    # a rate limit or transient failure; the shared classifiers do not.
    base = {"type": "result", "subtype": "success", "is_error": True, "terminal_reason": "api_error"}
    policy = {**base, "api_error_status": 400, "result": POLICY_TEXT}
    rate_limit = {**base, "api_error_status": 429, "result": "You've hit your session limit · resets 7:50am (UTC)"}
    overloaded = {**base, "api_error_status": 529, "result": "API Error: 529 Overloaded"}
    assert _structured_policy_block_error("claude-code", policy) == POLICY_TEXT
    assert _structured_rate_limit_error("claude-code", rate_limit) is None
    assert _structured_transient_error("claude-code", overloaded) is None


def test_claude_code_successful_result_is_never_an_error_payload() -> None:
    record = {"type": "result", "subtype": "success", "is_error": False, "result": POLICY_TEXT}
    assert _structured_policy_block_error("claude-code", record) is None


def test_agy_transient_failure_also_matches_its_own_error_texts() -> None:
    # agy's retried-transport texts name no status the shared classifier knows.
    text = "The stream was interrupted. Please continue the task you were working on."
    assert _structured_transient_error("agy", _failure_record("agy", text)) == text
    assert _structured_transient_error("codex", _failure_record("codex", text)) is None


@pytest.mark.parametrize(
    ("agent", "record"),
    [
        ("codex", {"type": "item.completed", "item": {"type": "agent_message", "text": RATE_LIMIT_TEXT}}),
        ("copilot-cli", {"type": "result", "exitCode": 0, "result": RATE_LIMIT_TEXT}),
        ("opencode", {"type": "text", "part": {"type": "text", "text": RATE_LIMIT_TEXT}}),
        (
            "pi",
            {
                "type": "message_end",
                "message": {"role": "assistant", "stopReason": "stop", "errorMessage": RATE_LIMIT_TEXT},
            },
        ),
        ("agy", {"event": "result", "result": {"status": "SUCCESS", "error": RATE_LIMIT_TEXT}}),
        ("cursor-cli", {"type": "result", "subtype": "success", "is_error": False, "result": RATE_LIMIT_TEXT}),
    ],
)
def test_agent_text_outside_an_error_envelope_is_not_classified(agent: str, record: dict[str, object]) -> None:
    assert _structured_rate_limit_error(agent, record) is None


def test_unhandled_agent_gets_no_error_payload() -> None:
    for text, classify in (
        (POLICY_TEXT, _structured_policy_block_error),
        (RATE_LIMIT_TEXT, _structured_rate_limit_error),
        (TRANSIENT_TEXT, _structured_transient_error),
    ):
        # A Codex-shaped failure under a name the function has no branch for,
        # including an alternate name that `stream_events` would have resolved.
        for name in ("unknown-agent", "claude"):
            assert classify(name, _failure_record("codex", text)) is None
        assert classify("codex", "not a record") is None


# ── Session id ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("agent", "record", "expected"),
    [
        ("claude-code", {"type": "system", "subtype": "init", "session_id": "claude-1"}, "claude-1"),
        ("codex", {"type": "thread.started", "thread_id": "codex-1"}, "codex-1"),
        ("codex", {"type": "turn.completed", "thread_id": "codex-2"}, None),
        ("copilot-cli", {"type": "session.start", "data": {"sessionId": "copilot-1"}}, "copilot-1"),
        ("copilot-cli", {"type": "result", "sessionId": "copilot-2", "exitCode": 0}, "copilot-2"),
        ("copilot-cli", {"type": "assistant.message", "sessionId": "copilot-3"}, None),
        ("opencode", {"type": "text", "sessionID": "ses-1"}, "ses-1"),
        ("pi", {"type": "session", "id": "pi-1"}, "pi-1"),
        ("pi", {"type": "message_end", "id": "pi-2"}, None),
        ("cursor-cli", {"type": "assistant", "session_id": "chat-1"}, "chat-1"),
        ("agy", {"event": "init", "conversation_id": "conv-1"}, "conv-1"),
        ("agy", {"event": "step_update", "step_update": {"conversation_id": "conv-2"}}, "conv-2"),
        ("agy", {"event": "result", "result": {"conversation_id": "conv-3"}}, "conv-3"),
        ("claude-code", {"type": "system", "session_id": ""}, None),
        ("claude-code", {"type": "system", "session_id": 7}, None),
    ],
)
def test_session_id_is_read_from_each_agents_documented_field(
    agent: str, record: dict[str, object], expected: str | None
) -> None:
    assert _session_id(agent, record) == expected


def test_unhandled_agent_gets_no_session_id() -> None:
    assert _session_id("unknown-agent", {"type": "system", "session_id": "claude-1"}) is None
    assert _session_id("claude-code", None) is None


# ── Terminal error ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("agent", "record", "expected"),
    [
        ("opencode", {"type": "step_finish", "part": {"reason": "stop"}}, None),
        ("opencode", {"type": "step_finish", "part": {"reason": "STOP"}}, None),
        (
            "opencode",
            {"type": "step_finish", "part": {"reason": "tool-calls"}},
            "final OpenCode step_finish reason was tool-calls; expected stop",
        ),
        (
            "opencode",
            {"type": "step_finish", "part": {}},
            "final OpenCode step_finish reason was missing; expected stop",
        ),
        ("opencode", None, "stream ended without an OpenCode step_finish event"),
        ("pi", {"type": "message_end", "message": {"role": "assistant", "stopReason": "stop"}}, None),
        (
            "pi",
            {"type": "message_end", "message": {"role": "assistant", "stopReason": "length"}},
            "final Pi assistant stopReason was length; expected stop",
        ),
        (
            "pi",
            {"type": "message_end", "message": {"role": "assistant", "stopReason": "toolUse"}},
            "final Pi assistant stopReason was toolUse without a completed terminating tool and an agent_end event",
        ),
        ("pi", None, "stream ended without a Pi assistant message_end event"),
        ("cursor-cli", {"type": "result", "subtype": "success", "is_error": False}, None),
        (
            "cursor-cli",
            {"type": "result", "subtype": "error", "is_error": True, "result": "boom"},
            "final Cursor result was 'error' (is_error=True): boom",
        ),
        ("cursor-cli", {"type": "assistant"}, "stream ended without a Cursor result event"),
        ("cursor-cli", None, "stream ended without a Cursor result event"),
        ("agy", {"event": "result", "result": {"status": "SUCCESS"}}, None),
        (
            "agy",
            {"event": "result", "result": {"status": "CANCELED", "error": ""}},
            "final agy status was 'CANCELED': CANCELED",
        ),
        (
            "agy",
            {"event": "result", "result": {"status": "ERROR", "error": "boom"}},
            "final agy status was 'ERROR': boom",
        ),
        ("agy", {"event": "result"}, "final agy status was None: missing"),
        ("agy", None, "stream ended without an agy result event"),
    ],
)
def test_terminal_error_judges_each_agents_last_terminal_record(
    agent: str, record: dict[str, object] | None, expected: str | None
) -> None:
    assert _terminal_error(agent, record) == expected


def test_pi_tool_use_stop_completes_after_terminating_tool_and_agent_end() -> None:
    record = {"type": "message_end", "message": {"role": "assistant", "stopReason": "toolUse"}}
    assert _terminal_error("pi", record, pi_agent_ended=True, pi_terminating_tool_completed=True) is None
    assert (
        _terminal_error("pi", record, pi_agent_ended=True, pi_terminating_tool_completed=False)
        == "final Pi assistant stopReason was toolUse without a completed terminating tool"
    )
    assert (
        _terminal_error("pi", record, pi_agent_ended=False, pi_terminating_tool_completed=True)
        == "final Pi assistant stopReason was toolUse without an agent_end event"
    )


@pytest.mark.parametrize("agent", ("claude-code", "codex", "copilot-cli", "unknown-agent"))
def test_agent_without_a_completion_check_gets_no_terminal_error(agent: str) -> None:
    # Even a stream with no terminal record at all passes.
    assert _terminal_error(agent, None) is None
    assert _terminal_error(agent, {"type": "turn.failed"}) is None


# ── Tool echo ────────────────────────────────────────────────────────────────


def _cursor_tool(result: dict[str, object]) -> dict[str, object]:
    return {
        "type": "tool_call",
        "subtype": "completed",
        "tool_call": {"readToolCall": {"args": {"path": "a.py"}, "result": result}},
    }


def _agy_tool(tool_info: dict[str, object]) -> dict[str, object]:
    return {"event": "step_update", "step_update": {"step_type": "tool", "state": "DONE", "tool_info": tool_info}}


@pytest.mark.parametrize(
    ("agent", "record", "expected"),
    [
        ("claude-code", {"type": "user", "message": {"content": [{"type": "tool_result"}]}}, True),
        ("claude-code", {"type": "assistant"}, False),
        ("codex", {"type": "item.completed", "item": {"type": "command_execution", "aggregated_output": "x"}}, True),
        ("codex", {"type": "item.started", "item": {"type": "command_execution"}}, False),
        ("codex", {"type": "item.completed", "item": {"type": "agent_message"}}, False),
        ("cursor-cli", _cursor_tool({"success": {"content": "file text"}}), True),
        ("cursor-cli", _cursor_tool({"rejected": {"reason": "denied"}}), False),
        ("cursor-cli", _cursor_tool({"error": {"message": "no such file"}}), False),
        ("cursor-cli", {**_cursor_tool({"success": {}}), "subtype": "started"}, False),
        ("cursor-cli", {"type": "tool_call", "subtype": "completed", "tool_call": {}}, False),
        ("agy", _agy_tool({"name": "read_file"}), True),
        ("agy", _agy_tool({"name": "read_file", "error": "denied"}), False),
        (
            "agy",
            {"event": "step_update", "step_update": {"step_type": "tool", "state": "RUNNING", "tool_info": {}}},
            False,
        ),
    ],
)
def test_tool_echo_is_recognized_in_each_agents_stream(agent: str, record: dict[str, object], expected: bool) -> None:
    assert _is_tool_echo(agent, record) is expected


@pytest.mark.parametrize(
    ("agent", "record"),
    [
        ("copilot-cli", {"type": "tool.execution_complete", "data": {"result": {"content": "file text"}}}),
        ("opencode", {"type": "tool_use", "part": {"tool": "read", "state": {"output": "file text"}}}),
        ("pi", {"type": "tool_execution_end", "toolName": "read", "result": {"content": "file text"}}),
        ("unknown-agent", {"type": "user"}),
    ],
)
def test_agent_without_tool_echo_filtering_keeps_every_record(agent: str, record: dict[str, object]) -> None:
    assert _is_tool_echo(agent, record) is False
