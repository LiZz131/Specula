"""Agent spec for OpenCode."""

from .spec import AgentSpec, AgentStream, Record


def _error_payload(record: Record) -> object | None:
    if record.get("type") != "error":
        return None
    return record.get("error") if record.get("error") is not None else record


def _session_id(record: Record) -> object | None:
    return record.get("sessionID")


SPEC = AgentSpec(
    name="opencode",
    model_env="OPENCODE_MODEL",
    effort_env="OPENCODE_EFFORT",
    stream=AgentStream(error_payload=_error_payload, session_id=_session_id),
)
