"""Every agent runs an agent command the way a user starts it.

`./specular analyze --agent=<agent>` runs from a copy of the checkout, with the
TLC task tools present as `specular setup` leaves them, through the real launch
scripts and the agent's real adapter. Only the agent's own CLI is fake
(`fixtures/fake_agent_cli.py`; a new agent needs its events there). Every agent
must pass the same checks: the command succeeds, the phase accepts the
deliverables, the CLI was given the phase's task once, and nothing reports an
error. Warnings may differ by agent.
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
FAKE_CLI = Path(__file__).parent / "fixtures/fake_agent_cli.py"
ADAPTERS = sorted((REPO / "scripts/launch/adapters").glob("*.sh"))
assert ADAPTERS, "no adapters found"
CLI_NAMES = {"claude-code": "claude", "copilot-cli": "copilot", "cursor-cli": "cursor-agent"}
SESSION = "019f0000-0000-7000-8000-000000000000"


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


def prepare(tmp_path: Path, agent: str, **fake: str) -> tuple[Path, dict[str, str], Path]:
    """A checkout copy after setup, and the environment that puts the agent's fake CLI on PATH.

    ``fake`` sets the fake CLI's switches, e.g. ``interrupt="hang"`` for FAKE_CLI_INTERRUPT.
    """
    checkout = tmp_path / "checkout"
    _copy_checkout(checkout)
    python = shlex.quote(sys.executable)
    _write_executable(checkout / "tools/tlc_tools/.venv/bin/python", f'#!/bin/sh\nexec {python} "$@"\n')
    bin_dir = tmp_path / "bin"
    _write_executable(bin_dir / "python3", f'#!/bin/sh\nexec {python} "$@"\n')
    # A copy under tmp_path, so every process of the run has tmp_path in its command line.
    fake_cli = shutil.copy(FAKE_CLI, bin_dir / FAKE_CLI.name)
    cli = f'#!/bin/sh\nexec {python} {shlex.quote(str(fake_cli))} "$@"\n'
    _write_executable(bin_dir / CLI_NAMES.get(agent, agent), cli)
    calls = tmp_path / "calls.jsonl"
    env = {
        "HOME": str(tmp_path),
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "FAKE_CLI_AGENT": agent,
        "FAKE_CLI_SESSION": SESSION,
        "FAKE_CLI_CALLS": str(calls),
        **{f"FAKE_CLI_{key.upper()}": value for key, value in fake.items()},
    }
    return checkout, env, calls


def task_runs(calls: Path) -> list[dict[str, str]]:
    """Each run of a task by the fake CLI: its phase, and its arguments and input as one text."""
    if not calls.is_file():
        return []
    return [json.loads(line) for line in calls.read_text().splitlines()]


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
    assert len(runs) == 1 and "# Code Analysis Task" in runs[0]["task"], (runs, result)
    assert not errors(result.stderr), result
