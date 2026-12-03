"""Agent spec for Claude Code."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Any

from .spec import AgentQuota, AgentSpec, AgentTraits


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
)
