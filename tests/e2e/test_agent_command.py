"""Every agent runs an agent command the way a user starts it.

`./specular analyze --agent=<agent>` runs from a copy of the checkout, with the
TLC task tools present as `specular setup` leaves them, through the real launch
scripts and the agent's real adapter. Only the agent's own CLI is fake: it
answers the questions Specular and the adapter ask it (version, help text,
quota, plugin and feature lists), names its session, writes the phase's
deliverables, and prints the end of a successful run in the format the adapter
reads. Every agent must pass the same checks: the command succeeds, the phase
accepts the deliverables, the CLI was given the phase's task once, and nothing
reports an error. Warnings may differ by agent.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ADAPTERS = sorted((REPO / "scripts/launch/adapters").glob("*.sh"))
assert ADAPTERS, "no adapters found"
CLI_NAMES = {"claude-code": "claude", "copilot-cli": "copilot", "cursor-cli": "cursor-agent"}
SESSION = "019f0000-0000-7000-8000-000000000000"

# The start and the end of a successful run as each CLI prints them, one JSON event per line.
SESSION_START: dict[str, list[dict[str, object]]] = {
    "agy": [{"conversation_id": SESSION}],
    "claude-code": [{"type": "system", "subtype": "init", "session_id": SESSION}],
    "codex": [{"type": "thread.started", "thread_id": SESSION}],
    "copilot-cli": [{"type": "session.start", "data": {"sessionId": SESSION}}],
    "cursor-cli": [{"type": "system", "subtype": "init", "session_id": SESSION}],
    "kiro-cli": [
        {"type": "runStarted", "data": {"payloadSchema": "acp", "acpProtocolVersion": 1, "engine": "v3"}},
        {"type": "sessionUpdate", "data": {"sessionId": SESSION, "update": {"sessionUpdate": "plan"}}},
    ],
    "opencode": [{"type": "step_start", "sessionID": SESSION}],
    "pi": [{"type": "session", "id": SESSION}],
}
FINAL_EVENTS: dict[str, list[dict[str, object]]] = {
    "agy": [{"event": "result", "result": {"conversation_id": SESSION, "status": "SUCCESS"}}],
    "claude-code": [
        {
            "type": "result",
            "result": "done",
            "total_cost_usd": 0,
            "num_turns": 1,
            "duration_ms": 1,
            "stop_reason": "end_turn",
            "session_id": SESSION,
            "usage": {},
            "modelUsage": {},
        }
    ],
    "codex": [{"type": "turn.completed", "usage": {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1}}],
    "copilot-cli": [{"type": "result", "sessionId": SESSION, "exitCode": 0, "usage": {}}],
    "cursor-cli": [{"type": "result", "subtype": "success", "result": "done", "session_id": SESSION}],
    "kiro-cli": [
        {"type": "runFinished", "data": {"sessionId": SESSION, "status": "success", "stopReason": "end_turn"}}
    ],
    "opencode": [{"type": "step_finish", "sessionID": SESSION, "part": {"reason": "stop", "tokens": {}, "cost": 0}}],
    "pi": [{"type": "message_end", "message": {"role": "assistant", "content": [], "stopReason": "stop"}}],
}

# FAKE_CLI_INTERRUPT changes the first run of a task: "transient" fails it the way a dropped
# connection does, "hang" never ends it (the test interrupts Specular meanwhile).
FAKE_CLI = """\
import json, os, sys, time

args = sys.argv[1:]
if "/usage" in args:
    sys.exit(1)  # quota unknown: Specular proceeds
elif args[:1] == ["--version"]:
    print("1.0.0")
elif args[:1] == ["--help"]:
    print("--autopilot --additional-mcp-config --output-format --resume --session-id")
elif args[:2] == ["features", "list"]:
    print("code_mode    under development    false")
elif args[:2] == ["plugin", "list"]:
    print(json.dumps({"installed": [{"name": "specular", "installed": True, "enabled": True}]}))
else:
    calls = os.environ["FAKE_CLI_CALLS"]
    with open(calls, "a") as stream:
        stream.write(json.dumps(args + [sys.stdin.read()]) + "\\n")
    print(os.environ["FAKE_CLI_START"], flush=True)
    first = sum(1 for _ in open(calls)) == 1
    interrupt = os.environ.get("FAKE_CLI_INTERRUPT")
    if first and interrupt == "transient":
        print("Error: connect ECONNRESET", file=sys.stderr)
        sys.exit(1)
    if first and interrupt == "hang":
        open(calls + ".hung", "w").close()
        time.sleep(600)
    work = os.environ["SPECULAR_WORK_DIR"]
    with open(os.path.join(work, "modeling-brief.md"), "w") as stream:
        stream.write("# Modeling brief\\n\\nOne scenario.\\n")
    with open(os.path.join(work, "analysis-report.md"), "w") as stream:
        stream.write("Report.\\n")
    print(os.environ["FAKE_CLI_EVENTS"])
"""


def _write_executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _copy_checkout(destination: Path) -> None:
    files = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    for name in filter(None, files.split("\0")):
        source = REPO / name
        if source.is_file():
            (destination / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination / name)


def prepare(tmp_path: Path, agent: str, interrupt: str = "") -> tuple[Path, dict[str, str], Path]:
    """A checkout copy after setup, and the environment that puts the agent's fake CLI on PATH."""
    assert agent in FINAL_EVENTS, f"add the start and end of a successful {agent} run to this file"
    checkout = tmp_path / "checkout"
    _copy_checkout(checkout)
    python = shlex.quote(sys.executable)
    _write_executable(checkout / "tools/tlc_tools/.venv/bin/python", f'#!/bin/sh\nexec {python} "$@"\n')
    bin_dir = tmp_path / "bin"
    _write_executable(bin_dir / "python3", f'#!/bin/sh\nexec {python} "$@"\n')
    _write_executable(bin_dir / CLI_NAMES.get(agent, agent), f"#!{sys.executable}\n{FAKE_CLI}")
    calls = tmp_path / "calls.jsonl"
    env = {
        "HOME": str(tmp_path),
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "FAKE_CLI_CALLS": str(calls),
        "FAKE_CLI_INTERRUPT": interrupt,
        "FAKE_CLI_START": "\n".join(json.dumps(event) for event in SESSION_START[agent]),
        "FAKE_CLI_EVENTS": "\n".join(json.dumps(event) for event in FINAL_EVENTS[agent]),
    }
    return checkout, env, calls


def task_runs(calls: Path) -> list[str]:
    """Each run of a task by the fake CLI: its arguments and its input, as one text."""
    if not calls.is_file():
        return []
    return [" ".join(json.loads(line)) for line in calls.read_text().splitlines()]


def errors(stderr: str) -> list[str]:
    return [line for line in stderr.splitlines() if re.search(r"error|traceback", line, re.IGNORECASE)]


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda path: path.stem)
def test_every_agent_runs_an_agent_command(tmp_path: Path, adapter: Path) -> None:
    checkout, env, calls = prepare(tmp_path, adapter.stem)
    project = tmp_path / "project"
    project.mkdir()
    result = subprocess.run(
        [str(checkout / "specular"), "analyze", f"--agent={adapter.stem}", "footest"],
        cwd=project,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result
    assert "OK  footest -> modeling-brief.md" in result.stdout, result
    runs = task_runs(calls)
    assert len(runs) == 1 and "# Code Analysis Task" in runs[0], (runs, result)
    assert not errors(result.stderr), result
