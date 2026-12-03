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


SPEC = AgentSpec(
    name="pi",
    model_env="PI_MODEL",
    effort_env="PI_EFFORT",
    stream=AgentStream(error_payload=_error_payload, session_id=_session_id),
)
