"""The error-payload hook of each agent's stream, and the shared classifiers that read it.

Each agent picks the provider-error payload out of its own records; the shared
classifiers in event_stream.py test that payload for a policy block, a rate
limit or a transient failure. B1's dispatch tests pin the classifiers' results
per agent; these tests pin the hook itself and the agent-specific additions.
"""

from __future__ import annotations

import inspect

import pytest

from specular.adapters.agents import AGENTS
from specular.adapters.utils import event_stream
from specular.adapters.utils.event_stream import (
    _structured_policy_block_error,
    _structured_rate_limit_error,
    _structured_transient_error,
)

POLICY_TEXT = "API Error: 400 This content was flagged for possible cybersecurity risk."
RATE_LIMIT_TEXT = "API Error: 429 Too many requests"
ERROR = {"message": "boom"}

CLAUDE_FAILED = {"type": "result", "subtype": "error_during_execution", "is_error": True, "error": ERROR}
PI_MESSAGE = {"role": "assistant", "stopReason": "aborted", "errorMessage": "boom"}
PI_FAILED = {"type": "message_end", "message": PI_MESSAGE}
CURSOR_FAILED = {"type": "result", "subtype": "error", "is_error": False, "result": "boom"}


@pytest.mark.parametrize(
    ("agent", "record", "payload"),
    [
        ("claude-code", CLAUDE_FAILED, CLAUDE_FAILED),
        ("claude-code", {"type": "result", "subtype": "success", "is_error": False, "result": "done"}, None),
        ("claude-code", {"type": "assistant", "is_error": True}, None),
        ("codex", {"type": "turn.failed", "error": ERROR}, ERROR),
        ("codex", {"type": "error", "error": ERROR}, None),
        ("copilot-cli", {"type": "session.error", "data": ERROR}, ERROR),
        ("copilot-cli", {"type": "session.error", "message": "boom"}, {"type": "session.error", "message": "boom"}),
        ("copilot-cli", {"type": "result", "exitCode": 1, "result": "boom"}, "boom"),
        ("copilot-cli", {"type": "result", "exitCode": 1}, {"type": "result", "exitCode": 1}),
        ("copilot-cli", {"type": "result", "exitCode": "0", "result": "boom"}, None),
        ("opencode", {"type": "error", "error": ERROR}, ERROR),
        ("opencode", {"type": "error", "message": "boom"}, {"type": "error", "message": "boom"}),
        ("opencode", {"type": "text", "error": ERROR}, None),
        ("pi", PI_FAILED, PI_MESSAGE),
        ("pi", {"type": "error", "message": "boom"}, {"type": "error", "message": "boom"}),
        ("pi", {"type": "message_end", "message": {**PI_MESSAGE, "stopReason": "stop"}}, None),
        ("agy", {"event": "result", "result": {"status": "ERROR", "error": "boom"}}, "boom"),
        ("agy", {"event": "result", "result": {"status": "ERROR", "error": "  "}}, None),
        ("agy", {"event": "result", "result": {"status": "SUCCESS", "error": "boom"}}, None),
        ("cursor-cli", CURSOR_FAILED, "boom"),
        ("cursor-cli", {"type": "result", "subtype": "success", "is_error": False, "result": "boom"}, None),
    ],
)
def test_each_agent_picks_the_provider_error_payload(agent: str, record: dict[str, object], payload: object) -> None:
    assert AGENTS[agent].stream.error_payload(record) == payload


def test_shared_classifiers_compare_no_agent_name() -> None:
    for classify in (_structured_policy_block_error, _structured_rate_limit_error, _structured_transient_error):
        source = inspect.getsource(classify)
        for name in AGENTS:
            assert f'"{name}"' not in source, (classify.__name__, name)
    assert "_AGY_TRANSIENT_ERROR_RE" not in vars(event_stream)


def test_copilot_policy_block_falls_back_to_the_whole_failed_result() -> None:
    # A failed result's text is read first; when it names no policy block, the
    # policy test reads the whole record, while the rate-limit test does not.
    record = {"type": "result", "exitCode": 1, "result": "failed", "error": {"code": "content_filter"}}
    assert _structured_policy_block_error("copilot-cli", record) == "failed"
    limited = {"type": "result", "exitCode": 1, "result": "failed", "error": {"message": RATE_LIMIT_TEXT}}
    assert _structured_rate_limit_error("copilot-cli", limited) is None
    assert _structured_policy_block_error("copilot-cli", {**record, "result": POLICY_TEXT}) == POLICY_TEXT


def test_claude_code_refusal_stop_is_a_policy_block_whatever_its_text() -> None:
    refusal = {**CLAUDE_FAILED, "stop_reason": "refusal"}
    assert _structured_policy_block_error("claude-code", refusal) == "provider safeguards refused the request"
    worded = {**refusal, "result": "I can't help with that."}
    assert _structured_policy_block_error("claude-code", worded) == "I can't help with that."
    # A refusal next to an API status belongs to that failure.
    assert _structured_policy_block_error("claude-code", {**refusal, "api_error_status": 429}) is None
    # A successful result is never reclassified.
    success = {"type": "result", "subtype": "success", "is_error": False, "stop_reason": "refusal"}
    assert _structured_policy_block_error("claude-code", success) is None


def test_claude_code_safeguard_text_in_a_failed_result_is_a_policy_block() -> None:
    text = "API Error: Opus's safeguards flagged this message.\nDetails: `[cyber]`"
    record = {**CLAUDE_FAILED, "result": text}
    assert (
        _structured_policy_block_error("claude-code", record)
        == "API Error: Opus's safeguards flagged this message. Details: `[cyber]`"
    )
    # The safeguard wording is Claude Code's own; other agents do not match it.
    assert _structured_policy_block_error("cursor-cli", {**CURSOR_FAILED, "result": text}) is None
