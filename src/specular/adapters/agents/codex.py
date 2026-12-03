"""Agent spec for Codex."""

from .spec import AgentSpec, AgentStream, Record


def _error_payload(record: Record) -> object | None:
    return record.get("error") if record.get("type") == "turn.failed" else None


def _session_id(record: Record) -> object | None:
    return record.get("thread_id") if record.get("type") == "thread.started" else None


SPEC = AgentSpec(
    name="codex",
    model_env="CODEX_MODEL",
    effort_env="CODEX_EFFORT",
    stream=AgentStream(error_payload=_error_payload, session_id=_session_id),
)
