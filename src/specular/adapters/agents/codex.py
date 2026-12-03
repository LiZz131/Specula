"""Agent spec for Codex."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import render
from .render import diagnostic_event, diagnostic_message, line_event, text_event
from .spec import AgentSpec, AgentStream, AgentTraits, AgentUsage, LogEvent, Record, StreamTracker


async def compact(state: dict[str, Any], log: Path, alias: str = "") -> dict[str, Any]:
    """Compact through ``codex app-server`` JSON-RPC."""
    from specular.native_compaction import Lines, process

    if state.get("codex_profile"):
        # `codex app-server` takes no --profile; the base config could select a
        # different provider than the one that owns this session.
        raise RuntimeError("Native compaction does not support Codex profiles")
    argv = ["codex", "app-server"]
    if state.get("effort"):
        argv += ["-c", "model_reasoning_effort=" + json.dumps(state["effort"])]
    async with process(argv, log) as child:
        rpc = Lines(child)
        await rpc.call("initialize", {"clientInfo": {"name": "specular", "version": "1"}})
        await rpc.send({"method": "initialized", "params": {}})
        params = {"threadId": state["session_id"], "cwd": state["cwd"]}
        if state.get("model"):
            params["model"] = state["model"]
        resumed = await rpc.call("thread/resume", params)
        if resumed.get("thread", {}).get("id") != state["session_id"]:
            raise RuntimeError("Codex resumed a different conversation")
        rpc.events.clear()
        await rpc.call("thread/compact/start", {"threadId": state["session_id"]})
        compacted = False
        while True:
            event = rpc.events.pop(0) if rpc.events else await rpc.receive()
            p = event.get("params", {})
            if p.get("threadId") != state["session_id"]:
                continue
            if event.get("method") == "item/completed" and p.get("item", {}).get("type") == "contextCompaction":
                compacted = True
            if event.get("method") == "turn/completed":
                if not compacted or p.get("turn", {}).get("status") != "completed":
                    raise RuntimeError("Codex compaction did not complete")
                return {
                    "status": "completed",
                    "evidence": event,
                    "usage_warning": "Codex compaction reports context size, not billable compaction usage.",
                }


def _error_payload(record: Record) -> object | None:
    return record.get("error") if record.get("type") == "turn.failed" else None


def _session_id(record: Record) -> object | None:
    return record.get("thread_id") if record.get("type") == "thread.started" else None


def _events(record: object, concise: bool) -> list[LogEvent]:
    if not isinstance(record, dict):
        return []
    record_type = record.get("type")
    if record_type == "error":
        return diagnostic_event("error", diagnostic_message(record), concise)
    if record_type == "turn.failed":
        return diagnostic_event("error", diagnostic_message(record.get("error")), concise)
    if record_type not in {"item.started", "item.updated", "item.completed"}:
        return []
    item = record.get("item")
    if not isinstance(item, dict):
        return []
    item_type = item.get("type")
    if item_type == "error":
        # Codex explicitly defines error items as non-fatal notifications. They
        # still belong in agent.log, but only a terminal turn.failed event should
        # turn an otherwise successful CLI invocation into a failure.
        return diagnostic_event("warning", diagnostic_message(item), concise)
    if record_type == "item.completed" and item_type == "agent_message":
        text = item.get("text")
        return [text_event(text, concise)] if isinstance(text, str) else []
    if record_type != "item.started" or not isinstance(item_type, str):
        return []
    if item_type == "command_execution":
        return [line_event(render.tool_summary(item_type, {"command": item.get("command")}))]
    if item_type in {"mcp_tool_call", "web_search"}:
        name = item.get("tool") or item_type
        return [line_event(render.tool_summary(str(name), item.get("arguments")))]
    return []


def _is_tool_echo(record: Record) -> bool:
    item = record.get("item")
    return record.get("type") == "item.completed" and isinstance(item, dict) and item.get("type") == "command_execution"


class _Tracker(StreamTracker):
    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        if not isinstance(record, dict) or record.get("type") not in {"turn.completed", "turn.failed"}:
            return False
        self.terminal_record = record
        self.successful_terminal = record.get("type") == "turn.completed"
        return self.successful_terminal


SPEC = AgentSpec(
    name="codex",
    model_env="CODEX_MODEL",
    effort_env="CODEX_EFFORT",
    traits=AgentTraits(
        native_compaction=True, config_profile=True, last_message_file=True, stop_hook=True, sandbox=True
    ),
    compact=compact,
    no_quota_reason="codex app-server reports ChatGPT-plan limits (account/rateLimits/read), not wired up yet",
    skill_ref="invocation",
    stop_gate_subcommand="codex",
    stream=AgentStream(
        error_payload=_error_payload,
        session_id=_session_id,
        parser=_events,
        is_tool_echo=_is_tool_echo,
        tracker=_Tracker,
    ),
    # A compaction reports context size, not billable usage: no compaction hook.
    usage=AgentUsage(scope="session"),
)
