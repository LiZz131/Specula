"""Agent spec for Copilot CLI."""

from __future__ import annotations

import importlib
import shutil
from pathlib import Path
from typing import Any

from .spec import AgentSpec, AgentTraits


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
)
