"""Agent spec for Cursor CLI."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from . import render
from .render import diagnostic_event, diagnostic_message, line_event, text_event
from .spec import AgentQuota, AgentSpec, AgentStream, AgentTraits, AgentUsage, LogEvent, Record, StreamTracker

if TYPE_CHECKING:
    from ..utils.usage import UsageTotals


def quota_check(query: Any) -> Any:
    """Plan usage for the account `cursor-agent` is logged into."""
    from specular import quota

    return quota.cursor_quota(query)


def result_failed(record: Record) -> bool:
    """Whether a ``result`` record reports a failure."""
    return record.get("is_error") is True or record.get("subtype") not in (None, "success")


def _error_payload(record: Record) -> object | None:
    """The CLI's own error text of a failed result, never the agent's response.

    Cursor reports provider/CLI failures on stderr and exits non-zero without an
    error event, so a failed ``result`` record is rare; when one is present its
    ``result`` string is the CLI's text.
    """
    if record.get("type") != "result" or not result_failed(record):
        return None
    text = record.get("result")
    return text if isinstance(text, str) and text.strip() else None


def _session_id(record: Record) -> object | None:
    # Every Cursor event carries the chat ID, and `init` is first.
    return record.get("session_id")


def _terminal_error(record: object | None, agent_ended: bool, terminating_tool_completed: bool) -> str | None:
    if not isinstance(record, dict) or record.get("type") != "result":
        return "stream ended without a Cursor result event"
    if result_failed(record):
        detail = render.summary(str(record.get("result") or record.get("subtype")), 120)
        return f"final Cursor result was {record.get('subtype')!r} (is_error={record.get('is_error')!r}): {detail}"
    return None


def _tool(record: Record) -> tuple[str, dict[str, object]] | None:
    """Return Cursor's ``(tool, call body)``; the call's key is ``<tool>ToolCall``."""
    call = record.get("tool_call")
    if not isinstance(call, dict):
        return None
    for key, body in call.items():
        if key.endswith("ToolCall") and len(key) > len("ToolCall") and isinstance(body, dict):
            return key[: -len("ToolCall")], body
    return None


def _tool_failure(body: dict[str, object]) -> str | None:
    """Why a completed Cursor tool call failed, from the CLI's own result.

    ``rejected``: Cursor's permissions refused it; ``error``: the tool failed;
    ``failure``: it ran unsuccessfully (a shell command's non-zero exit).
    """
    result = body.get("result")
    if not isinstance(result, dict):
        return None
    for key in ("rejected", "error", "failure"):
        detail = result.get(key)
        if detail is None:
            continue
        if isinstance(detail, dict):
            if key == "failure" and isinstance(detail.get("exitCode"), int):
                return f"exit code {detail['exitCode']}"
            reason = detail.get("reason") or detail.get("message") or detail.get("error")
        else:
            reason = detail
        if key == "rejected":
            return f"{key} by Cursor permissions" + (f": {reason}" if isinstance(reason, str) and reason else "")
        return f"{key}: {reason}" if isinstance(reason, str) and reason else key
    return None


def _tool_line(name: str, args: object) -> str | None:
    """One log line for a started Cursor tool call, in the shared tool_summary style."""
    args = args if isinstance(args, dict) else {}
    if name == "getMcpTools":
        return None  # Cursor's own tool-schema lookup before a deferred tool; not agent work
    if name == "mcp":
        server, tool_name = args.get("providerIdentifier"), args.get("toolName")
        if isinstance(server, str) and isinstance(tool_name, str):
            return render.tool_summary(f"{server}.{tool_name}", args)
    if name == "glob":
        return render.tool_summary("glob", {"pattern": args.get("globPattern")})
    if name == "delete" and isinstance(args.get("path"), str):
        return f"deleting {render.summary(args['path'])}"
    if name == "await":
        return "waiting for a background shell command"
    if name == "webFetch":
        return render.tool_summary(name, {"description": args.get("url")})
    return render.tool_summary(name, args)


def _events(record: object, concise: bool) -> list[LogEvent]:
    if not isinstance(record, dict):
        return []
    event_type = record.get("type")
    if event_type == "assistant":
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            return []
        text = "".join(
            block["text"]
            for block in content
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
        )
        # With --stream-partial-output, a streamed delta carries timestamp_ms but no
        # model_call_id; every other assistant event repeats a whole message.
        if "timestamp_ms" in record and "model_call_id" not in record:
            return [] if concise or not text else [LogEvent(text=render.readable_fragment(text), fragment=True)]
        if concise:
            return [text_event(text, concise=True)] if text else []
        # The full text is only a fallback for a message that streamed no deltas.
        return [LogEvent(text=render.readable(text) if text else "", message_end=True)]
    if event_type == "system" and record.get("subtype") == "task_notification":
        # A background command finished. Cursor resumes the agent and appends
        # to the same message without a separator, so end the line here: a
        # final "VERDICT: ..." must stay on its own line. Cursor repeats that
        # message afterwards, so this only breaks the line (a newline fragment)
        # and does not end the message whose repeat must stay suppressed.
        return [] if concise else [LogEvent(text="\n", fragment=True)]
    if event_type == "tool_call":
        tool = _tool(record)
        if tool is None:
            return []
        name, body = tool
        if record.get("subtype") == "started":
            line = _tool_line(name, body.get("args"))
            return [line_event(line)] if line else []
        if record.get("subtype") == "completed":
            failure = _tool_failure(body)
            if failure:
                return diagnostic_event("tool error", f"{name}: {failure}", concise)
        return []
    if event_type == "result" and result_failed(record):
        message = diagnostic_message(record.get("result")) or f"cursor-cli result {record.get('subtype')}"
        return diagnostic_event("error", message, concise)
    return []


def _is_tool_echo(record: Record) -> bool:
    if record.get("type") != "tool_call" or record.get("subtype") != "completed":
        return False
    # Completed calls replay whole files and command output; keep only the
    # ones that did not run (rejected/error), which the log reports.
    tool = _tool(record)
    return tool is not None and _tool_failure(tool[1]) is None


class _Tracker(StreamTracker):
    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        if not isinstance(record, dict) or record.get("type") != "result":
            return False
        self.terminal_record = record
        self.successful_terminal = not result_failed(record)
        if not self.successful_terminal:
            self.structured_error = render.summary(str(record.get("result") or record.get("subtype")), None)
        return self.successful_terminal


def _accumulate_usage(record: Record, totals: UsageTotals, token_count: Callable[[object], int]) -> None:
    # Cursor reports no cost, so total_cost_usd stays None (incomplete).
    session_id = record.get("session_id")
    if totals.session_id is None and isinstance(session_id, str) and session_id:
        totals.session_id = session_id
    if record.get("type") != "result":
        return
    usage = record.get("usage")
    if not isinstance(usage, dict):
        return
    totals.input_tokens += token_count(usage.get("inputTokens"))
    totals.output_tokens += token_count(usage.get("outputTokens"))
    totals.reasoning_output_tokens += token_count(usage.get("reasoningTokens"))
    totals.cached_input_tokens += token_count(usage.get("cacheReadTokens"))
    totals.cache_write_input_tokens += token_count(usage.get("cacheWriteTokens"))


SPEC = AgentSpec(
    name="cursor-cli",
    model_env="CURSOR_MODEL",
    effort_env="CURSOR_EFFORT",
    traits=AgentTraits(quota_query=True, sandbox=True),
    quota=AgentQuota(
        check=quota_check,
        raw_output_file=".usage-cursor-cli.json",
        # The check reads an undocumented endpoint.
        opt_in_env="SPECULAR_CURSOR_QUOTA",
        # Auto-pool and API-pool models draw from different usage.
        model_dependent=True,
    ),
    skill_ref="skill_file",
    stream=AgentStream(
        error_payload=_error_payload,
        session_id=_session_id,
        terminal_error=_terminal_error,
        parser=_events,
        is_tool_echo=_is_tool_echo,
        tracker=_Tracker,
        fragments_replace_message=True,
        # Cursor reports a rate/usage limit only as the CLI's own stderr text
        # (no error event), which the stream sees as the final non-JSON line.
        plain_rate_limit=True,
    ),
    usage=AgentUsage(output_includes_reasoning=True, accumulate=_accumulate_usage),
)
