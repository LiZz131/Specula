"""Agent spec for OpenCode."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import secrets
import socket
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .spec import AgentSpec, AgentTraits


async def compact(state: dict[str, Any], log: Path, alias: str = "") -> dict[str, Any]:
    """Compact through ``opencode serve`` over HTTP."""
    from specular.native_compaction import process

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    password = secrets.token_urlsafe(24)
    env = {
        **os.environ,
        "OPENCODE_SERVER_PASSWORD": password,
        "OPENCODE_SERVER_USERNAME": "opencode",
        "OPENCODE_FAKE_VCS": "git",
    }
    auth = base64.b64encode(f"opencode:{password}".encode()).decode()
    base = f"http://127.0.0.1:{port}"

    def request(path: str, body: Any = None) -> Any:
        req = urllib.request.Request(
            base + path,
            headers={
                "Authorization": "Basic " + auth,
                "Content-Type": "application/json",
                "x-opencode-directory": state["cwd"],
            },
            data=json.dumps(body).encode() if body is not None else None,
        )
        with log.open("a") as stream:
            stream.write(f"OpenCode control: {path}\n")
        with urllib.request.urlopen(req, timeout=180 if path.endswith("/summarize") else 10) as response:
            return json.loads(response.read() or b"null")

    async with process(["opencode", "serve", "--hostname", "127.0.0.1", "--port", str(port)], log, env) as child:
        # Drain the server banner so its stdout can never fill while serving HTTP.
        drain = asyncio.create_task(child.stdout.read())
        try:
            for _ in range(100):
                try:
                    await asyncio.to_thread(request, "/global/health")
                    break
                except (OSError, urllib.error.URLError):
                    if child.returncode is not None:
                        raise RuntimeError("OpenCode server exited") from None
                    await asyncio.sleep(0.1)
            else:
                raise RuntimeError("OpenCode server did not become ready")
            prefix = "/session/" + state["session_id"]
            current = await asyncio.to_thread(request, prefix)
            if current.get("id") != state["session_id"]:
                raise RuntimeError("OpenCode resumed a different conversation")
            before = await asyncio.to_thread(request, prefix + "/message")
            model = state.get("model", "")
            if not model or "/" not in model:
                assistants = [m["info"] for m in before if m.get("info", {}).get("role") == "assistant"]
                if not assistants:
                    raise RuntimeError("OpenCode has no previous model to compact with")
                provider, model_id = assistants[-1]["providerID"], assistants[-1]["modelID"]
            else:
                provider, model_id = model.split("/", 1)
            known = {m["info"]["id"] for m in before}
            await asyncio.to_thread(request, prefix + "/summarize", {"providerID": provider, "modelID": model_id})
            after = await asyncio.to_thread(request, prefix + "/message")
            added = [m["info"] for m in after if m["info"]["id"] not in known and m["info"].get("role") == "assistant"]
            completed = [
                m for m in added if m.get("summary") and not m.get("error") and m.get("time", {}).get("completed")
            ]
            if not completed:
                raise RuntimeError("OpenCode produced no completed compaction checkpoint")
            return {"status": "completed", "evidence": completed, "opencode_usage": added}
        finally:
            drain.cancel()


SPEC = AgentSpec(
    name="opencode",
    model_env="OPENCODE_MODEL",
    effort_env="OPENCODE_EFFORT",
    traits=AgentTraits(native_compaction=True),
    compact=compact,
    no_quota_reason="usage depends on the provider OpenCode is configured with",
    skill_ref="skill_file",
)
