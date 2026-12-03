"""Agent spec for Codex."""

from .spec import AgentSpec, AgentStream, Record


def _error_payload(record: Record) -> object | None:
    return record.get("error") if record.get("type") == "turn.failed" else None


SPEC = AgentSpec(
    name="codex",
    model_env="CODEX_MODEL",
    effort_env="CODEX_EFFORT",
    stream=AgentStream(error_payload=_error_payload),
)
