"""Agent spec for Codex."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .spec import AgentSpec, AgentTraits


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
)
