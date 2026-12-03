"""Agent spec for Copilot CLI."""

from collections.abc import Callable

from .spec import AgentSpec, AgentStream, Record


def _failed_result(record: Record) -> bool:
    return record.get("type") == "result" and record.get("exitCode") not in (None, 0, "0")


def _error_payload(record: Record) -> object | None:
    if record.get("type") == "session.error":
        return record.get("data") if record.get("data") is not None else record
    if _failed_result(record):
        return record.get("result") if record.get("result") is not None else record
    return None


def _policy_payload(record: Record, blocked: Callable[[object], bool]) -> object | None:
    # A failed result's text is read first, then the whole record.
    if _failed_result(record):
        result = record.get("result")
        return result if blocked(result) else record
    return _error_payload(record)


def _session_id(record: Record) -> object | None:
    if record.get("type") == "session.start":
        data = record.get("data")
        return data.get("sessionId") if isinstance(data, dict) else None
    if record.get("type") == "result":
        # Copilot prompt mode may attach its JSON listener after creating
        # the session, so session.start is not guaranteed to be observed.
        # The terminal result always carries the same ID at top level.
        return record.get("sessionId")
    return None


SPEC = AgentSpec(
    name="copilot-cli",
    # Copilot versions before JSON output emit arbitrary agent text on stdout.
    # The wrapper uses the internal ``copilot-json`` only after capability
    # probing proves that non-JSON lines are out-of-band CLI diagnostics.
    alternate_names=("copilot", "copilot-json"),
    plain_stream_names=frozenset({"copilot-cli", "copilot"}),
    model_env="COPILOT_MODEL",
    stream=AgentStream(error_payload=_error_payload, policy_payload=_policy_payload, session_id=_session_id),
)
