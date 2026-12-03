"""Agent spec for Pi."""

from .spec import AgentSpec, AgentStream, Record


def failed_message(record: object) -> Record | None:
    """The assistant message of a ``message_end`` that stopped on an error or abort."""
    if not isinstance(record, dict) or record.get("type") != "message_end":
        return None
    message = record.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return None
    reason = message.get("stopReason")
    if not isinstance(reason, str) or reason.casefold() not in {"error", "aborted"}:
        return None
    return message


def _error_payload(record: Record) -> object | None:
    message = failed_message(record)
    if message is not None:
        return message
    return record if record.get("type") == "error" else None


def _session_id(record: Record) -> object | None:
    return record.get("id") if record.get("type") == "session" else None


def _terminal_error(record: object | None, agent_ended: bool, terminating_tool_completed: bool) -> str | None:
    # Imported here: the registry itself imports only the standard library.
    try:
        from ..utils.text import summary
    except ImportError:  # Run by path: ``utils`` is a top-level package beside ``agents``.
        from utils.text import summary  # type: ignore[import-not-found, no-redef]
    if not isinstance(record, dict):
        return "stream ended without a Pi assistant message_end event"
    message = record.get("message")
    reason = message.get("stopReason") if isinstance(message, dict) else None
    normalized_reason = reason.casefold() if isinstance(reason, str) else None
    if normalized_reason == "tooluse":
        if agent_ended and terminating_tool_completed:
            return None
        missing: list[str] = []
        if not terminating_tool_completed:
            missing.append("a completed terminating tool")
        if not agent_ended:
            missing.append("an agent_end event")
        return f"final Pi assistant stopReason was toolUse without {' and '.join(missing)}"
    if normalized_reason != "stop":
        detail = summary(str(reason), 60) if reason is not None else "missing"
        return f"final Pi assistant stopReason was {detail}; expected stop"
    return None


SPEC = AgentSpec(
    name="pi",
    model_env="PI_MODEL",
    effort_env="PI_EFFORT",
    stream=AgentStream(error_payload=_error_payload, session_id=_session_id, terminal_error=_terminal_error),
)
