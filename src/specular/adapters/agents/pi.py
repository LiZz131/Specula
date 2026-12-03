"""Agent spec for Pi."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import render
from .render import diagnostic_event, diagnostic_message, line_event, text_event
from .spec import AgentSpec, AgentStream, AgentTraits, AgentUsage, LogEvent, Record, StreamTracker

if TYPE_CHECKING:
    from ...resource_summary import UsageRecord
    from ..utils.usage import PiSubagentResult, UsageTotals


async def compact(state: dict[str, Any], log: Path, alias: str = "") -> dict[str, Any]:
    """Compact through ``pi --mode rpc``."""
    from specular.native_compaction import Lines, process

    argv = ["pi", "--mode", "rpc", "--session", state["session_id"]]
    if state.get("model"):
        argv += ["--model", state["model"]]
    if state.get("effort"):
        argv += ["--thinking", state["effort"]]
    async with process(argv, log) as child:
        rpc = Lines(child)
        current = await rpc.call("get_state", {}, pi=True)
        if current.get("sessionId") != state["session_id"]:
            raise RuntimeError("Pi resumed a different conversation")
        result = await rpc.call("compact", {}, pi=True)
        if not result.get("summary") or not result.get("firstKeptEntryId"):
            raise RuntimeError("Pi returned no compaction result")
        return {"status": "completed", "evidence": result, "pi_usage": result.get("usage")}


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


def stop_error(record: object) -> str | None:
    """Why a ``message_end`` stopped on an error or abort, or ``None``."""
    message = failed_message(record)
    if message is None:
        return None
    reason = message.get("stopReason")
    detail = message.get("errorMessage")
    if not isinstance(detail, str) or not detail.strip():
        detail = f"assistant stopped with stopReason {reason}"
    return render.summary(detail, None)


def terminating_tool_succeeded(record: object) -> bool:
    """Whether Pi completed a tool that explicitly ends the agent loop."""
    if not isinstance(record, dict) or record.get("type") != "tool_execution_end":
        return False
    if record.get("isError") is not False:
        return False
    result = record.get("result")
    return isinstance(result, dict) and result.get("terminate") is True


def _message_text(message: object) -> str:
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "".join(
        text
        for block in content
        if isinstance(block, dict) and block.get("type") == "text" and isinstance((text := block.get("text")), str)
    )


def _tool_result_text(result: object) -> str:
    if not isinstance(result, dict):
        return ""
    content = result.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "".join(
        text
        for block in content
        if isinstance(block, dict) and block.get("type") == "text" and isinstance((text := block.get("text")), str)
    )


def _error_payload(record: Record) -> object | None:
    message = failed_message(record)
    if message is not None:
        return message
    return record if record.get("type") == "error" else None


def _session_id(record: Record) -> object | None:
    return record.get("id") if record.get("type") == "session" else None


def _terminal_error(record: object | None, agent_ended: bool, terminating_tool_completed: bool) -> str | None:
    if not isinstance(record, dict):
        return "stream ended without a Pi assistant message_end event"
    message = record.get("message")
    reason = message.get("stopReason") if isinstance(message, dict) else None
    normalized_reason = reason.casefold() if isinstance(reason, str) else None
    if normalized_reason == "tooluse":
        if agent_ended and terminating_tool_completed:
            return None
        missing: list[str] = []
        if not terminating_tool_completed:
            missing.append("a completed terminating tool")
        if not agent_ended:
            missing.append("an agent_end event")
        return f"final Pi assistant stopReason was toolUse without {' and '.join(missing)}"
    if normalized_reason != "stop":
        detail = render.summary(str(reason), 60) if reason is not None else "missing"
        return f"final Pi assistant stopReason was {detail}; expected stop"
    return None


def _events(record: object, concise: bool) -> list[LogEvent]:
    if not isinstance(record, dict):
        return []
    record_type = record.get("type")
    if record_type == "error" or record_type == "warning":
        nested = record.get(record_type)
        diagnostic = diagnostic_message(nested) or diagnostic_message(record)
        return diagnostic_event(record_type, diagnostic, concise)
    if record_type == "message_update":
        update = record.get("assistantMessageEvent")
        if isinstance(update, dict) and update.get("type") == "text_delta":
            delta = update.get("delta")
            if not isinstance(delta, str) or concise:
                return []
            return [LogEvent(text=render.readable_fragment(delta), fragment=True)]
        return []
    if record_type == "message_end":
        message = record.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            return []
        terminal_error = stop_error(record)
        if terminal_error:
            events = diagnostic_event("error", terminal_error, concise)
            if not concise:
                events.append(LogEvent(message_end=True))
            return events
        if not concise:
            # Pi usually streams text_delta records first, but some providers
            # populate only the terminal message. The stream handler uses this
            # full text strictly as a fallback when it saw no deltas.
            text = _message_text(message)
            return [LogEvent(text=render.readable(text) if text else "", message_end=True)]
        text = _message_text(message)
        return [text_event(text, concise=True)] if text else []
    if record_type == "tool_execution_start":
        name = record.get("toolName")
        return [line_event(render.tool_summary(name, record.get("args")))] if isinstance(name, str) else []
    if terminating_tool_succeeded(record):
        text = _tool_result_text(record.get("result"))
        return [text_event(text, concise)] if text else []
    return []


def _activity_line(record: Record, raw_line: bytes) -> bytes:
    """Drop Pi's repeated cumulative message while retaining live deltas."""
    if record.get("type") != "message_update":
        return raw_line
    compact: dict[str, object] = {"type": "message_update"}
    update = record.get("assistantMessageEvent")
    if isinstance(update, dict):
        compact_update = {
            key: value
            for key in ("type", "contentIndex", "delta")
            if (value := update.get(key)) is not None and isinstance(value, (str, int, float, bool))
        }
        if compact_update:
            compact["assistantMessageEvent"] = compact_update
    newline = b"\n" if raw_line.endswith(b"\n") else b""
    return json.dumps(compact, ensure_ascii=False, separators=(",", ":")).encode() + newline


def _subagent_results(record: object) -> list[PiSubagentResult]:
    try:
        from ..utils.usage import pi_subagent_results
    except ImportError:  # Run by path: ``utils`` is a top-level package beside ``agents``.
        from utils.usage import pi_subagent_results  # type: ignore[import-not-found, no-redef]
    return pi_subagent_results(record)


class _Tracker(StreamTracker):
    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        clears = False
        if (
            isinstance(record, dict)
            and record.get("type") == "message_end"
            and isinstance(record.get("message"), dict)
            and record["message"].get("role") == "assistant"
        ):
            self.terminal_record = record
            self.agent_ended = False
            self.terminating_tool_completed = False
            self.structured_error = stop_error(record)
            reason = record["message"].get("stopReason")
            self.successful_terminal = isinstance(reason, str) and reason.casefold() == "stop"
            clears = self.successful_terminal
        elif terminating_tool_succeeded(record):
            self.terminating_tool_completed = True
        elif isinstance(record, dict) and record.get("type") == "agent_end":
            self.agent_ended = True
            if self.terminating_tool_completed:
                self.successful_terminal = True
                clears = True
        self.subagent_results.extend(_subagent_results(record))
        return clears


def _accumulate_usage(record: Record, totals: UsageTotals, token_count: Callable[[object], int]) -> None:
    if record.get("type") == "session":
        session_id = record.get("id")
        if totals.session_id is None and isinstance(session_id, str):
            totals.session_id = session_id
        return
    if record.get("type") != "message_end":
        return
    message = record.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return
    usage = message.get("usage")
    if not isinstance(usage, dict):
        return
    totals.input_tokens += token_count(usage.get("input"))
    totals.output_tokens += token_count(usage.get("output"))
    totals.cached_input_tokens += token_count(usage.get("cacheRead"))
    totals.cache_write_input_tokens += token_count(usage.get("cacheWrite"))
    cost = usage.get("cost")
    if isinstance(cost, dict):
        totals.add_cost(cost.get("total"))


def _compaction_usage(receipt: dict[str, Any]) -> UsageRecord | None:
    usage = receipt.get("pi_usage")
    if not isinstance(usage, dict):
        return None
    from specular.adapters.utils.usage import UsageTotals, accumulate_usage
    from specular.resource_summary import _normalized_usage

    totals = UsageTotals()
    accumulate_usage("pi", {"type": "message_end", "message": {"role": "assistant", "usage": usage}}, totals)
    return _normalized_usage(totals.as_payload("pi"), dict(totals.as_usage()))


def _subagent_usage(
    payload: dict[str, object],
    subagent_results: Sequence[PiSubagentResult],
    env: Mapping[str, str],
    private_tmpdir: Path | None,
) -> dict[str, object]:
    """Add inline subagent usage, falling back to the session files under the private TMPDIR."""
    try:
        from ..utils.usage import augment_pi_usage
    except ImportError:  # Run by path: ``utils`` is a top-level package beside ``agents``.
        from utils.usage import augment_pi_usage  # type: ignore[no-redef]
    return augment_pi_usage(payload, subagent_results, private_tmpdir)


SPEC = AgentSpec(
    name="pi",
    model_env="PI_MODEL",
    effort_env="PI_EFFORT",
    traits=AgentTraits(native_compaction=True),
    compact=compact,
    no_quota_reason="pi has no usage query",
    skill_ref="skill_file",
    stream=AgentStream(
        error_payload=_error_payload,
        session_id=_session_id,
        terminal_error=_terminal_error,
        parser=_events,
        activity_line=_activity_line,
        tracker=_Tracker,
        fragments_replace_message=True,
    ),
    usage=AgentUsage(
        accumulate=_accumulate_usage,
        compaction=_compaction_usage,
        private_tmpdir=True,
        subagents=_subagent_usage,
    ),
)
