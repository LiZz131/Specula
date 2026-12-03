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


SPEC = AgentSpec(
    name="cursor-cli",
    model_env="CURSOR_MODEL",
    effort_env="CURSOR_EFFORT",
    stream=AgentStream(error_payload=_error_payload, session_id=_session_id),
)
