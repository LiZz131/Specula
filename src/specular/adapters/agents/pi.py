"""Agent spec for Pi."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .spec import AgentSpec, AgentTraits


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


SPEC = AgentSpec(
    name="pi",
    model_env="PI_MODEL",
    effort_env="PI_EFFORT",
    traits=AgentTraits(native_compaction=True),
    compact=compact,
    no_quota_reason="pi has no usage query",
    skill_ref="skill_file",
)
