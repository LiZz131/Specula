"""Every agent runs an agent command the way a user starts it.

`./specular analyze --agent=<agent>` runs from a copy of the checkout, with the
TLC task tools present as `specular setup` leaves them, through the real launch
scripts and the agent's real adapter. Only the agent's own CLI is fake: it
answers the questions the adapter asks it (help text, plugin and feature
lists), writes the phase's deliverables, and prints the end of a successful
run in the format the adapter reads. Every agent must pass the same checks: the
command succeeds, the phase accepts the deliverables, the CLI was given the
phase's task, and nothing reports an error. Warnings may differ by agent.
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

# The end of a successful run as each CLI prints it, one JSON event per line.
FINAL_EVENTS: dict[str, list[dict[str, object]]] = {
    "agy": [{"event": "result", "result": {"conversation_id": "c", "status": "SUCCESS"}}],
    "claude-code": [
        {
            "type": "result",
            "result": "done",
            "total_cost_usd": 0,
            "num_turns": 1,
            "duration_ms": 1,
            "stop_reason": "end_turn",
            "session_id": "s",
            "usage": {},
            "modelUsage": {},
        }
    ],
    "codex": [
        {"type": "thread.started", "thread_id": "019f0000-0000-7000-8000-000000000000"},
        {"type": "turn.completed", "usage": {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1}},
    ],
    "copilot-cli": [
        {"type": "result", "sessionId": "019f0000-0000-7000-8000-000000000000", "exitCode": 0, "usage": {}}
    ],
    "cursor-cli": [{"type": "result", "subtype": "success", "result": "done", "session_id": "s"}],
    "kiro-cli": [
        {"type": "runStarted", "data": {"payloadSchema": "acp", "acpProtocolVersion": 1, "engine": "v3"}},
        {"type": "runFinished", "data": {"sessionId": "s", "status": "success", "stopReason": "end_turn"}},
    ],
    "opencode": [{"type": "step_finish", "part": {"reason": "stop", "tokens": {}, "cost": 0}}],
    "pi": [{"type": "message_end", "message": {"role": "assistant", "content": [], "stopReason": "stop"}}],
}

FAKE_CLI = """\
import json, os, sys

args = sys.argv[1:]
if args[:1] == ["--help"]:
    print("--autopilot --additional-mcp-config --output-format --resume --session-id")
elif args[:2] == ["features", "list"]:
    print("code_mode    under development    false")
elif args[:2] == ["plugin", "list"]:
    print(json.dumps({"installed": [{"name": "specular", "installed": True, "enabled": True}]}))
else:
    task = " ".join(args) + sys.stdin.read()
    with open(os.environ["FAKE_CLI_TASK"], "w") as stream:
        stream.write(task)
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


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda path: path.stem)
def test_every_agent_runs_an_agent_command(tmp_path: Path, adapter: Path) -> None:
    agent = adapter.stem
    assert agent in FINAL_EVENTS, f"add the end of a successful {agent} run to FINAL_EVENTS"
    checkout = tmp_path / "checkout"
    _copy_checkout(checkout)
    python = shlex.quote(sys.executable)
    _write_executable(checkout / "tools/tlc_tools/.venv/bin/python", f'#!/bin/sh\nexec {python} "$@"\n')
    bin_dir = tmp_path / "bin"
    _write_executable(bin_dir / "python3", f'#!/bin/sh\nexec {python} "$@"\n')
    _write_executable(bin_dir / CLI_NAMES.get(agent, agent), f"#!{sys.executable}\n{FAKE_CLI}")
    project = tmp_path / "project"
    project.mkdir()
    task = tmp_path / "task.txt"
    env = {
        "HOME": str(tmp_path),
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "FAKE_CLI_TASK": str(task),
        "FAKE_CLI_EVENTS": "\n".join(json.dumps(event) for event in FINAL_EVENTS[agent]),
    }
    result = subprocess.run(
        [str(checkout / "specular"), "analyze", f"--agent={agent}", "footest"],
        cwd=project,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result
    assert "OK  footest -> modeling-brief.md" in result.stdout, result
    assert "# Code Analysis Task" in task.read_text(), result
    assert not re.search(r"error|traceback", result.stderr, re.IGNORECASE), result
