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

from . import render
from .render import diagnostic_event, diagnostic_message, line_event, text_event
from .spec import AgentSpec, AgentStream, AgentTraits, LogEvent, Record, StreamTracker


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


def _error_payload(record: Record) -> object | None:
    if record.get("type") != "error":
        return None
    return record.get("error") if record.get("error") is not None else record


def _session_id(record: Record) -> object | None:
    return record.get("sessionID")


def _terminal_error(record: object | None, agent_ended: bool, terminating_tool_completed: bool) -> str | None:
    if not isinstance(record, dict):
        return "stream ended without an OpenCode step_finish event"
    part = record.get("part")
    reason = part.get("reason") if isinstance(part, dict) else None
    if not isinstance(reason, str) or reason.casefold() != "stop":
        detail = render.summary(str(reason), 60) if reason is not None else "missing"
        return f"final OpenCode step_finish reason was {detail}; expected stop"
    return None


def _events(record: object, concise: bool) -> list[LogEvent]:
    if not isinstance(record, dict):
        return []
    if record.get("type") == "error":
        error = record.get("error")
        message = diagnostic_message(error)
        if isinstance(error, dict):
            message = diagnostic_message(error.get("data")) or message
            name = error.get("name")
            if not message and isinstance(name, str):
                message = name
        return diagnostic_event("error", message, concise)
    part = record.get("part")
    if not isinstance(part, dict):
        return []
    if part.get("type") == "text":
        text = part.get("text")
        return [text_event(text, concise)] if isinstance(text, str) else []
    if part.get("type") != "tool":
        return []
    name = part.get("tool")
    state = part.get("state")
    arguments = state.get("input") if isinstance(state, dict) else None
    events = [line_event(render.tool_summary(name, arguments))] if isinstance(name, str) else []
    if isinstance(state, dict) and state.get("status") == "error":
        error = diagnostic_message(state.get("error"))
        if error:
            tool_name = render.summary(name, 60) if isinstance(name, str) else "tool"
            events.extend(diagnostic_event("tool error", f"{tool_name}: {error}", concise))
    return events


class _Tracker(StreamTracker):
    def __init__(self) -> None:
        super().__init__()
        # Whether the stream went on after its latest provider error.
        self.recovery_activity = False

    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        if new_error:
            self.recovery_activity = False
        if not isinstance(record, dict):
            return False
        if errors_pending:
            part = record.get("part")
            # OpenCode may retry a failed provider request internally. A
            # new step is sufficient recovery evidence even when the
            # successful response is empty; text/tool activity is the
            # equivalent evidence for older stream formats.
            if record.get("type") == "step_start" or (isinstance(part, dict) and part.get("type") in {"text", "tool"}):
                self.recovery_activity = True
        if record.get("type") != "step_finish":
            return False
        self.terminal_record = record
        part = record.get("part")
        reason = part.get("reason") if isinstance(part, dict) else None
        self.successful_terminal = isinstance(reason, str) and reason.casefold() == "stop"
        return self.recovery_activity and self.successful_terminal


SPEC = AgentSpec(
    name="opencode",
    model_env="OPENCODE_MODEL",
    effort_env="OPENCODE_EFFORT",
    traits=AgentTraits(native_compaction=True),
    compact=compact,
    no_quota_reason="usage depends on the provider OpenCode is configured with",
    skill_ref="skill_file",
    stream=AgentStream(
        error_payload=_error_payload,
        session_id=_session_id,
        terminal_error=_terminal_error,
        parser=_events,
        tracker=_Tracker,
    ),
)
