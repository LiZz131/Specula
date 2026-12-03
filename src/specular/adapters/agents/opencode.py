"""Agent spec for OpenCode."""

from .spec import AgentSpec, AgentStream, Record


def _error_payload(record: Record) -> object | None:
    if record.get("type") != "error":
        return None
    return record.get("error") if record.get("error") is not None else record


def _session_id(record: Record) -> object | None:
    return record.get("sessionID")


def _terminal_error(record: object | None, agent_ended: bool, terminating_tool_completed: bool) -> str | None:
    # Imported here: the registry itself imports only the standard library.
    try:
        from ..utils.text import summary
    except ImportError:  # Run by path: ``utils`` is a top-level package beside ``agents``.
        from utils.text import summary  # type: ignore[import-not-found, no-redef]
    if not isinstance(record, dict):
        return "stream ended without an OpenCode step_finish event"
    part = record.get("part")
    reason = part.get("reason") if isinstance(part, dict) else None
    if not isinstance(reason, str) or reason.casefold() != "stop":
        detail = summary(str(reason), 60) if reason is not None else "missing"
        return f"final OpenCode step_finish reason was {detail}; expected stop"
    return None


SPEC = AgentSpec(
    name="opencode",
    model_env="OPENCODE_MODEL",
    effort_env="OPENCODE_EFFORT",
    stream=AgentStream(error_payload=_error_payload, session_id=_session_id, terminal_error=_terminal_error),
)
