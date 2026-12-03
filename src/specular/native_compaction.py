"""Native compaction between CLI turns; never edit or replace session history.

Each agent's client is its agent spec's ``compact``; this module holds what the
clients share and dispatches to them.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import signal
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from specular.adapters.agents import AGENTS
from specular.context_control import write_json


@contextlib.asynccontextmanager
async def process(argv: list[str], log: Path, env: dict[str, str] | None = None) -> AsyncIterator[Any]:
    with log.open("ab") as errors:
        child = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=errors,
            env=env,
            limit=64 * 1024 * 1024,
        )
        try:
            yield child
        finally:
            if child.stdin:
                child.stdin.close()
            if child.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    child.terminate()
                try:
                    await asyncio.wait_for(child.wait(), 5)
                except asyncio.TimeoutError:
                    with contextlib.suppress(ProcessLookupError):
                        child.kill()
                    await child.wait()


class Lines:
    def __init__(self, child: Any) -> None:
        self.child = child
        self.number = 0
        self.events: list[dict[str, Any]] = []

    async def send(self, value: dict[str, Any]) -> None:
        self.child.stdin.write((json.dumps(value) + "\n").encode())
        await self.child.stdin.drain()

    async def receive(self) -> dict[str, Any]:
        while line := await self.child.stdout.readline():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                return event
        raise RuntimeError("Native compaction process exited before a completion response")

    async def call(self, method: str, params: dict[str, Any], *, pi: bool = False) -> dict[str, Any]:
        self.number += 1
        key = str(self.number)
        await self.send(
            {"id": key, "type": method, **params} if pi else {"id": key, "method": method, "params": params}
        )
        while True:
            event = await self.receive()
            if event.get("id") == key and ("result" in event or "error" in event or pi):
                if event.get("error") or event.get("success") is False:
                    raise RuntimeError(str(event.get("error", "Native compaction request failed")))
                result = event.get("data", {}) if pi else event.get("result", {})
                if not isinstance(result, dict):
                    raise RuntimeError("Native control returned an invalid response")
                return result
            if "method" in event and "id" in event:
                # Compaction must not execute user tools or approve new work.
                await self.send({"id": event["id"], "error": {"code": -32601, "message": "No tools during compaction"}})
            else:
                self.events.append(event)


async def compact(state: dict[str, Any], log: Path, alias: str = "") -> dict[str, Any]:
    if not state.get("session_id") or not state.get("cwd"):
        raise ValueError("An existing native session is required")
    agent = state["adapter"]
    spec = AGENTS.get(agent)
    if spec is None or spec.compact is None:
        raise ValueError(f"Native compaction is not available for {agent}")
    return await spec.compact(state, log, alias)


async def managed_compact(state: dict[str, Any], log: Path, alias: str) -> dict[str, Any]:
    task = asyncio.current_task()
    assert task is not None
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        return await asyncio.wait_for(compact(state, log, alias), 300)
    except asyncio.CancelledError:
        return {"status": "failed", "error": "Compaction interrupted"}
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


def main() -> int:
    state_file, receipt_file, alias = sys.argv[1:4]
    receipt = Path(receipt_file)
    try:
        state = json.loads(Path(state_file).read_text())
        result = asyncio.run(managed_compact(state, receipt.with_suffix(".log"), alias))
    except Exception as exc:
        result = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
    write_json(receipt, result)
    return 0  # The caller continues the existing conversation even on failure.


if __name__ == "__main__":
    raise SystemExit(main())
