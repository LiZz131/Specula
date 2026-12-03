"""Agent spec for Antigravity CLI."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from . import render
from .render import diagnostic_event, diagnostic_message, line_event, text_event
from .spec import AgentSpec, AgentStream, AgentTraits, AgentUsage, LogEvent, Record, StreamTracker

if TYPE_CHECKING:
    from ..utils.usage import UsageTotals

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
    if not isinstance(record, dict) or record.get("event") != "result":
        return "stream ended without an agy result event"
    res = record.get("result")
    status = res.get("status") if isinstance(res, dict) else None
    if status != "SUCCESS":
        detail = render.summary(str(res.get("error") or status), 120) if isinstance(res, dict) else "missing"
        return f"final agy status was {status!r}: {detail}"
    return None


def _events(record: object, concise: bool) -> list[LogEvent]:
    if not isinstance(record, dict):
        return []
    event_type = record.get("event")
    if event_type == "step_update":
        update = record.get("step_update")
        if not isinstance(update, dict):
            return []
        step_type = update.get("step_type")
        state = update.get("state")
        if step_type == "agent_response":
            delta = update.get("text_delta")
            if concise:
                return [text_event(delta, concise=True)] if isinstance(delta, str) and delta else []
            events: list[LogEvent] = []
            if isinstance(delta, str) and delta:
                events.append(LogEvent(text=render.readable_fragment(delta), fragment=True))
            if state == "DONE":
                events.append(LogEvent(message_end=True))
            return events
        if step_type == "tool":
            tool_name = update.get("tool_name")
            tool_info = update.get("tool_info")
            if not isinstance(tool_name, str) and isinstance(tool_info, dict):
                tool_name = tool_info.get("name")
            if state == "ACTIVE" and isinstance(tool_name, str):
                params = tool_info.get("parameters") if isinstance(tool_info, dict) else None
                return [line_event(render.tool_summary(tool_name, params))]
            if state == "DONE" and isinstance(tool_info, dict) and tool_info.get("error"):
                error = diagnostic_message(tool_info.get("error"))
                if error:
                    label = render.summary(tool_name, 60) if isinstance(tool_name, str) else "tool"
                    return diagnostic_event("tool error", f"{label}: {error}", concise)
        return []
    if event_type == "result":
        res = record.get("result")
        if not isinstance(res, dict):
            return []
        status = res.get("status")
        if status != "SUCCESS":
            message = diagnostic_message(res.get("error")) or f"agy status={status}"
            return diagnostic_event("error", message, concise)
        if concise:
            response = res.get("response")
            return [text_event(response, concise=True)] if isinstance(response, str) and response else []
    return []


def _is_tool_echo(record: Record) -> bool:
    if record.get("event") != "step_update":
        return False
    update = record.get("step_update")
    if isinstance(update, dict) and update.get("step_type") == "tool" and update.get("state") == "DONE":
        tool_info = update.get("tool_info")
        return isinstance(tool_info, dict) and not tool_info.get("error")
    return False


class _Tracker(StreamTracker):
    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        if not isinstance(record, dict) or record.get("event") != "result":
            return False
        res = record.get("result")
        if not isinstance(res, dict):
            return False
        self.terminal_record = record
        self.successful_terminal = res.get("status") == "SUCCESS"
        if not self.successful_terminal:
            detail = res.get("error") or f"agy status={res.get('status')}"
            self.structured_error = render.summary(str(detail), None)
        return self.successful_terminal


def _accumulate_usage(record: Record, totals: UsageTotals, token_count: Callable[[object], int]) -> None:
    conversation_id = record.get("conversation_id")
    if totals.session_id is None and isinstance(conversation_id, str) and conversation_id:
        totals.session_id = conversation_id
    if record.get("event") != "step_update":
        return
    update = record.get("step_update")
    if not isinstance(update, dict):
        return
    if totals.session_id is None and isinstance(update.get("conversation_id"), str) and update["conversation_id"]:
        totals.session_id = update["conversation_id"]
    if update.get("state") != "DONE":
        return
    usage = update.get("usage")
    if not isinstance(usage, dict):
        return
    totals.input_tokens += token_count(usage.get("input_tokens"))
    totals.output_tokens += token_count(usage.get("output_tokens"))
    totals.reasoning_output_tokens += token_count(usage.get("thinking_tokens"))
    totals.cached_input_tokens += token_count(usage.get("cache_read_tokens"))


SPEC = AgentSpec(
    name="agy",
    model_env="AGY_MODEL",
    effort_env="AGY_EFFORT",
    no_quota_reason="agy -p /usage reports remaining quota, not wired up yet",
    traits=AgentTraits(sandbox=True),
    skill_ref="skill_file",
    stream=AgentStream(
        error_payload=_error_payload,
        transient_text=_transient_text,
        session_id=_session_id,
        terminal_error=_terminal_error,
        parser=_events,
        is_tool_echo=_is_tool_echo,
        tracker=_Tracker,
    ),
    usage=AgentUsage(output_includes_reasoning=True, accumulate=_accumulate_usage),
)
