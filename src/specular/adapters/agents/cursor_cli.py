"""Agent spec for Cursor CLI."""

from .spec import AgentSpec, AgentStream, Record


def result_failed(record: Record) -> bool:
    """Whether a ``result`` record reports a failure."""
    return record.get("is_error") is True or record.get("subtype") not in (None, "success")


def _error_payload(record: Record) -> object | None:
    """The CLI's own error text of a failed result, never the agent's response.

    Cursor reports provider/CLI failures on stderr and exits non-zero without an
    error event, so a failed ``result`` record is rare; when one is present its
    ``result`` string is the CLI's text.
    """
    if record.get("type") != "result" or not result_failed(record):
        return None
    text = record.get("result")
    return text if isinstance(text, str) and text.strip() else None


def _session_id(record: Record) -> object | None:
    # Every Cursor event carries the chat ID, and `init` is first.
    return record.get("session_id")


def _terminal_error(record: object | None, agent_ended: bool, terminating_tool_completed: bool) -> str | None:
    # Imported here: the registry itself imports only the standard library.
    try:
        from ..utils.text import summary
    except ImportError:  # Run by path: ``utils`` is a top-level package beside ``agents``.
        from utils.text import summary  # type: ignore[import-not-found, no-redef]
    if not isinstance(record, dict) or record.get("type") != "result":
        return "stream ended without a Cursor result event"
    if result_failed(record):
        detail = summary(str(record.get("result") or record.get("subtype")), 120)
        return f"final Cursor result was {record.get('subtype')!r} (is_error={record.get('is_error')!r}): {detail}"
    return None


SPEC = AgentSpec(
    name="cursor-cli",
    model_env="CURSOR_MODEL",
    effort_env="CURSOR_EFFORT",
    stream=AgentStream(error_payload=_error_payload, session_id=_session_id, terminal_error=_terminal_error),
)
