"""Agent spec for Claude Code."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import render
from .render import line_event, text_event
from .spec import AgentQuota, AgentSpec, AgentStream, AgentTraits, AgentUsage, LogEvent, Record, StreamTracker

if TYPE_CHECKING:
    from ...resource_summary import UsageRecord


async def compact(state: dict[str, Any], log: Path, alias: str) -> dict[str, Any]:
    """Compact by sending ``/compact`` to ``claude --resume``."""
    from specular.adapters.utils.claude_usage import restored_totals
    from specular.native_compaction import Lines, process

    env = os.environ.copy()
    for key in ("CLAUDECODE", "CLAUDE_CODE_SSE_PORT", "CLAUDE_CODE_ENTRYPOINT"):
        env.pop(key, None)
    env["CLAUDE_CONFIG_DIR"] = str(Path.home() / f".{alias or 'claude'}")
    # The resumed CLI reports session running totals; keep what it restores so
    # the receipt can be reduced to the compaction's own usage.
    restored = None
    with contextlib.suppress(Exception):
        restored = restored_totals(env["CLAUDE_CONFIG_DIR"], state["session_id"])
    argv = ["claude", "--print", "--resume", state["session_id"], "--output-format", "stream-json", "--verbose"]
    if state.get("model"):
        argv += ["--model", state["model"]]
    if state.get("effort"):
        argv += ["--effort", state["effort"]]
    async with process(argv, log, env) as child:
        child.stdin.write(b"/compact\n")
        await child.stdin.drain()
        child.stdin.close()
        rpc = Lines(child)
        boundary = None
        while True:
            event = await rpc.receive()
            if event.get("session_id") not in (None, state["session_id"]):
                raise RuntimeError("Claude compaction changed session identity")
            if event.get("type") == "system" and event.get("subtype") == "compact_boundary":
                boundary = event
            if event.get("type") == "result":
                if event.get("is_error") or event.get("subtype") != "success":
                    raise RuntimeError("Claude compaction failed: " + str(event.get("result", event.get("errors", ""))))
                return {
                    "status": "completed" if boundary else "skipped",
                    "evidence": boundary or event,
                    "usage_payload": event,
                    "restored_usage": restored,
                }


def quota_check(query: Any) -> Any:
    """Subscription windows, read through usage.sh."""
    from specular import quota

    return quota.claude_quota(query)


def result_failed(record: Record) -> bool:
    """Whether a ``result`` record ends the run with a failure."""
    if record.get("type") != "result":
        return False
    subtype = record.get("subtype")
    api_status = record.get("api_error_status")
    return (
        record.get("is_error") is True
        or (isinstance(subtype, str) and subtype.casefold().startswith("error"))
        or record.get("terminal_reason") == "api_error"
        or api_status not in (None, "", 0, "0")
    )


def _error_payload(record: Record) -> object | None:
    # The failed result as a whole. Its ``result`` string is not read here:
    # Claude Code's adapter classifies a failed result's status and text as a
    # rate limit or transient failure itself.
    return record if result_failed(record) else None


def _policy_payload(record: Record, blocked: Callable[[object], bool]) -> object | None:
    # Claude commonly stores the provider diagnostic in the terminal result
    # string, which is deliberately not a generic recursive field of the shared
    # policy test: successful reports may quote an old error.
    if not result_failed(record):
        return None
    return record if blocked(record) else record.get("result")


def _refusal(record: Record) -> object | None:
    if not result_failed(record):
        return None
    # Imported here: the registry itself imports only the standard library.
    try:
        from ..utils.policy import looks_claude_safeguard_block, refusal_policy_block
    except ImportError:  # Run by path: ``utils`` is a top-level package beside ``agents``.
        from utils.policy import (  # type: ignore[import-not-found, no-redef]
            looks_claude_safeguard_block,
            refusal_policy_block,
        )
    result = record.get("result")
    # Real-time safeguard blocks: a failed envelope's refusal stop (without an
    # API status) is authoritative even when the wording is not recognized.
    if refusal_policy_block(record) or looks_claude_safeguard_block(result):
        return result or ""
    return None


def _session_id(record: Record) -> object | None:
    return record.get("session_id")


def _events(record: object, concise: bool) -> list[LogEvent]:
    if not isinstance(record, dict):
        return []
    if record.get("type") == "result":
        result = record.get("result")
        return [text_event(result, concise)] if isinstance(result, str) else []
    if record.get("type") != "assistant":
        return []
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    events: list[LogEvent] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        text = block.get("text")
        name = block.get("name")
        if block.get("type") == "text" and isinstance(text, str):
            events.append(text_event(text, concise))
        elif block.get("type") == "tool_use" and isinstance(name, str):
            events.append(line_event(render.tool_summary(name, block.get("input"))))
    return events


def _is_tool_echo(record: Record) -> bool:
    # Claude keeps its own complete session JSONL under
    # ``CLAUDE_CONFIG_DIR/projects/``, so dropping these costs no information.
    return record.get("type") == "user"


class _Tracker(StreamTracker):
    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        if not isinstance(record, dict) or record.get("type") != "result":
            return False
        self.terminal_record = record
        self.successful_terminal = not result_failed(record)
        return self.successful_terminal


def _compaction_usage(receipt: dict[str, Any]) -> UsageRecord | None:
    payload = receipt.get("usage_payload")
    if not isinstance(payload, dict):
        return None
    from specular.adapters.utils.claude_usage import invocation_usage
    from specular.resource_summary import _claude_usage

    # The helper resumes the session, so its result carries the session's
    # running totals; record only what the compaction itself added.
    restored = receipt.get("restored_usage")
    usage = invocation_usage([payload], resumed=True, restored=restored if isinstance(restored, dict) else None)
    return _claude_usage({"session_id": payload.get("session_id"), **usage})


SPEC = AgentSpec(
    name="claude-code",
    alternate_names=("claude",),
    model_env="CLAUDE_MODEL",
    effort_env="CLAUDE_EFFORT",
    # Phase launches pass max, so an ambient CLAUDE_EFFORT (for example one an
    # IDE injects) cannot silently downgrade a pipeline.
    default_effort="max",
    effort_reset="default",
    traits=AgentTraits(native_compaction=True, quota_query=True, stop_hook=True, sandbox=True, account_alias=True),
    compact=compact,
    # The raw usage.sh answer keeps the name it had before other agents had checks.
    quota=AgentQuota(check=quota_check, raw_output_file=".usage.json"),
    stop_gate_subcommand="claude",
    stream=AgentStream(
        error_payload=_error_payload,
        policy_payload=_policy_payload,
        refusal=_refusal,
        session_id=_session_id,
        parser=_events,
        is_tool_echo=_is_tool_echo,
        tracker=_Tracker,
        # Claude Code prints a policy diagnostic followed by Request ID lines.
        plain_policy_block_tail=True,
    ),
    usage=AgentUsage(scope="invocation", compaction=_compaction_usage),
)
