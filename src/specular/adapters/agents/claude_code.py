"""Agent spec for Claude Code."""

from collections.abc import Callable

from . import render
from .render import line_event, text_event
from .spec import AgentSpec, AgentStream, LogEvent, Record, StreamTracker


def result_failed(record: Record) -> bool:
    """Whether a ``result`` record ends the run with a failure."""
    if record.get("type") != "result":
        return False
    subtype = record.get("subtype")
    api_status = record.get("api_error_status")
    return (
        record.get("is_error") is True
        or (isinstance(subtype, str) and subtype.casefold().startswith("error"))
        or record.get("terminal_reason") == "api_error"
        or api_status not in (None, "", 0, "0")
    )


def _error_payload(record: Record) -> object | None:
    # The failed result as a whole. Its ``result`` string is not read here:
    # Claude Code's adapter classifies a failed result's status and text as a
    # rate limit or transient failure itself.
    return record if result_failed(record) else None


def _policy_payload(record: Record, blocked: Callable[[object], bool]) -> object | None:
    # Claude commonly stores the provider diagnostic in the terminal result
    # string, which is deliberately not a generic recursive field of the shared
    # policy test: successful reports may quote an old error.
    if not result_failed(record):
        return None
    return record if blocked(record) else record.get("result")


def _refusal(record: Record) -> object | None:
    if not result_failed(record):
        return None
    # Imported here: the registry itself imports only the standard library.
    try:
        from ..utils.policy import looks_claude_safeguard_block, refusal_policy_block
    except ImportError:  # Run by path: ``utils`` is a top-level package beside ``agents``.
        from utils.policy import (  # type: ignore[import-not-found, no-redef]
            looks_claude_safeguard_block,
            refusal_policy_block,
        )
    result = record.get("result")
    # Real-time safeguard blocks: a failed envelope's refusal stop (without an
    # API status) is authoritative even when the wording is not recognized.
    if refusal_policy_block(record) or looks_claude_safeguard_block(result):
        return result or ""
    return None


def _session_id(record: Record) -> object | None:
    return record.get("session_id")


def _events(record: object, concise: bool) -> list[LogEvent]:
    if not isinstance(record, dict):
        return []
    if record.get("type") == "result":
        result = record.get("result")
        return [text_event(result, concise)] if isinstance(result, str) else []
    if record.get("type") != "assistant":
        return []
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    events: list[LogEvent] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        text = block.get("text")
        name = block.get("name")
        if block.get("type") == "text" and isinstance(text, str):
            events.append(text_event(text, concise))
        elif block.get("type") == "tool_use" and isinstance(name, str):
            events.append(line_event(render.tool_summary(name, block.get("input"))))
    return events


def _is_tool_echo(record: Record) -> bool:
    # Claude keeps its own complete session JSONL under
    # ``CLAUDE_CONFIG_DIR/projects/``, so dropping these costs no information.
    return record.get("type") == "user"


class _Tracker(StreamTracker):
    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        if not isinstance(record, dict) or record.get("type") != "result":
            return False
        self.terminal_record = record
        self.successful_terminal = not result_failed(record)
        return self.successful_terminal


SPEC = AgentSpec(
    name="claude-code",
    alternate_names=("claude",),
    model_env="CLAUDE_MODEL",
    effort_env="CLAUDE_EFFORT",
    # Phase launches pass max, so an ambient CLAUDE_EFFORT (for example one an
    # IDE injects) cannot silently downgrade a pipeline.
    default_effort="max",
    effort_reset="default",
    stream=AgentStream(
        error_payload=_error_payload,
        policy_payload=_policy_payload,
        refusal=_refusal,
        session_id=_session_id,
        parser=_events,
        is_tool_echo=_is_tool_echo,
        tracker=_Tracker,
        # Claude Code prints a policy diagnostic followed by Request ID lines.
        plain_policy_block_tail=True,
    ),
)
