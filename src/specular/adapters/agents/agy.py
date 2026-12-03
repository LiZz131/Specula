"""Agent spec for Antigravity CLI."""

import re

from .spec import AgentSpec, AgentStream, Record

# agy reports provider failures only in a failed result's ``error`` string,
# after its own in-process retries are exhausted, e.g.
# "API error (attempt 1): UNAVAILABLE (code 503): The service is currently unavailable."
_TRANSIENT_ERROR_RE = re.compile(
    r"\(code (?:500|502|503|504)\)|\bMODEL_CAPACITY_EXHAUSTED\b|"
    r"^API error \(attempt \d+\): request failed: .*: (?:unexpected )?EOF$|"
    r"^The stream was interrupted\. Please continue the task you were working on\.$"
)


def _error_payload(record: Record) -> object | None:
    """The CLI's own error text of a failed result, never the agent's response."""
    if record.get("event") != "result":
        return None
    res = record.get("result")
    if not isinstance(res, dict) or res.get("status") == "SUCCESS":
        return None
    error = res.get("error")
    return error if isinstance(error, str) and error.strip() else None


def _transient_text(payload: object) -> bool:
    return isinstance(payload, str) and bool(_TRANSIENT_ERROR_RE.search(payload.strip()))


def _session_id(record: Record) -> object | None:
    value = record.get("conversation_id")
    if not value:
        for key in ("result", "step_update"):
            nested = record.get(key)
            if isinstance(nested, dict) and nested.get("conversation_id"):
                return nested.get("conversation_id")
    return value


def _terminal_error(record: object | None, agent_ended: bool, terminating_tool_completed: bool) -> str | None:
    # Imported here: the registry itself imports only the standard library.
    try:
        from ..utils.text import summary
    except ImportError:  # Run by path: ``utils`` is a top-level package beside ``agents``.
        from utils.text import summary  # type: ignore[import-not-found, no-redef]
    if not isinstance(record, dict) or record.get("event") != "result":
        return "stream ended without an agy result event"
    res = record.get("result")
    status = res.get("status") if isinstance(res, dict) else None
    if status != "SUCCESS":
        detail = summary(str(res.get("error") or status), 120) if isinstance(res, dict) else "missing"
        return f"final agy status was {status!r}: {detail}"
    return None


SPEC = AgentSpec(
    name="agy",
    model_env="AGY_MODEL",
    effort_env="AGY_EFFORT",
    stream=AgentStream(
        error_payload=_error_payload,
        transient_text=_transient_text,
        session_id=_session_id,
        terminal_error=_terminal_error,
    ),
)
