"""Agent spec for Copilot CLI."""

from __future__ import annotations

import importlib
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import render
from .render import diagnostic_event, diagnostic_message, line_event, text_event
from .spec import AgentSpec, AgentStream, AgentTraits, AgentUsage, LogEvent, Record, StreamTracker


async def compact(state: dict[str, Any], log: Path, alias: str = "") -> dict[str, Any]:
    """Compact through the Copilot Python SDK."""
    # Imported here so the registry stays stdlib-only. Installed by
    # tools/context_control/requirements.txt, not needed by other paths.
    sdk = importlib.import_module("copilot")
    client: Any = sdk.CopilotClient(
        connection=sdk.RuntimeConnection.for_stdio(path=shutil.which("copilot") or "copilot"),
        working_directory=state["cwd"],
        log_level="error",
    )
    events: list[dict[str, Any]] = []
    try:
        await client.start()
        session = await client.resume_session(
            state["session_id"],
            model=state.get("model") or None,
            reasoning_effort=state.get("effort") or None,
            working_directory=state["cwd"],
        )
        session.on(lambda event: events.append(event.to_dict()) if "compaction" in str(event.type).lower() else None)
        try:
            result = await session.rpc.history.compact()
            evidence = result.to_dict()
        except Exception as exc:
            return {"status": "failed", "error": f"{type(exc).__name__}: {exc}", "events": events}
        return {
            "status": "completed" if evidence.get("success") is True else "failed",
            "evidence": evidence,
            "events": events,
        }
    finally:
        await client.force_stop()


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


def _events(record: object, concise: bool) -> list[LogEvent]:
    if not isinstance(record, dict):
        return []
    if record.get("type") == "session.task_complete":
        data = record.get("data")
        if isinstance(data, dict) and data.get("success") is True and isinstance(data.get("summary"), str):
            return [text_event(data["summary"], concise)]
    data = record.get("data")
    if record.get("type") == "session.error":
        if not isinstance(data, dict):
            return diagnostic_event("error", diagnostic_message(record), concise)
        message = diagnostic_message(data)
        error_type = data.get("errorType")
        status_code = data.get("statusCode")
        details: list[str] = []
        if isinstance(error_type, str) and error_type:
            details.append(render.summary(error_type, 60))
        if isinstance(status_code, int):
            details.append(f"HTTP {status_code}")
        if details:
            message = f"{' / '.join(details)}: {message}" if message else " / ".join(details)
        return diagnostic_event("error", message, concise)
    if not isinstance(data, dict):
        return []
    content = data.get("content")
    tool_name = data.get("toolName")
    if record.get("type") == "assistant.message" and isinstance(content, str):
        return [text_event(content, concise)]
    if record.get("type") == "tool.execution_start" and isinstance(tool_name, str):
        if tool_name == "report_intent":
            return []
        return [line_event(render.tool_summary(tool_name, data.get("arguments")))]
    return []


class _Tracker(StreamTracker):
    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        if not isinstance(record, dict) or record.get("type") != "result":
            return False
        self.terminal_record = record
        self.successful_terminal = record.get("exitCode") in (0, "0")
        return self.successful_terminal


SPEC = AgentSpec(
    name="copilot-cli",
    # Copilot versions before JSON output emit arbitrary agent text on stdout.
    # The wrapper uses the internal ``copilot-json`` only after capability
    # probing proves that non-JSON lines are out-of-band CLI diagnostics.
    alternate_names=("copilot", "copilot-json"),
    plain_stream_names=frozenset({"copilot-cli", "copilot"}),
    model_env="COPILOT_MODEL",
    traits=AgentTraits(native_compaction=True, sandbox=True, task_complete_yield=True, tlc_tool_json=True),
    compact=compact,
    no_quota_reason="Copilot has no documented query for remaining quota",
    stream=AgentStream(
        error_payload=_error_payload,
        policy_payload=_policy_payload,
        session_id=_session_id,
        parser=_events,
        # No pinned event replays command output, so every record is kept whole.
        # Pre-JSON Copilot output is the agent's response, not a diagnostic
        # channel: wording such as "tests failed before the fix" and literal
        # "API Error:" markers are shown without guessing their meaning.
        plain_lines_are_agent_text=True,
        tracker=_Tracker,
        # Copilot has no filtered tool-echo records. Writing each chunk
        # immediately preserves liveness for pre-JSON CLIs, whose text mode
        # emits token-by-token without newlines.
        raw_activity_chunks=True,
    ),
    # The compaction receipt carries no usage (#22): no compaction hook.
    usage=AgentUsage(scope="session", session_snapshots_summed=True),
)
