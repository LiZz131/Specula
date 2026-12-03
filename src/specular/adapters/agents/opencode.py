"""Agent spec for OpenCode."""

from .spec import AgentSpec, AgentStream, Record


def _error_payload(record: Record) -> object | None:
    if record.get("type") != "error":
        return None
    return record.get("error") if record.get("error") is not None else record


SPEC = AgentSpec(
    name="opencode",
    model_env="OPENCODE_MODEL",
    effort_env="OPENCODE_EFFORT",
    stream=AgentStream(error_payload=_error_payload),
)
