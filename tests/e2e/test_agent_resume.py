"""Every agent continues its interrupted session, through its real adapter.

Two interruptions a user meets, with the fake CLI of `test_agent_command`:

- The connection drops: the CLI's first run of the task names its session, then
  fails with a network error. `specular analyze` resumes that session by itself.
- Specular itself stops while the agent works: Ctrl-C (SIGINT to the process
  group), or a crash that kills every process at once. The user then attaches
  with `specular run --run-id=<id>`, which resumes that session.

Every agent must pass the same checks: the command succeeds, the task is run
twice, the second run names the first run's session, and nothing but the
injected network error reports an error.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import time
from pathlib import Path

import pytest
import test_agent_command as agent_command

ADAPTERS = agent_command.ADAPTERS
ANALYSIS_ONLY = [
    "--skip-specgen",
    "--skip-harness",
    "--skip-validate",
    "--skip-confirmation",
    "--skip-classification",
    "--skip-repair-loop",
]


def _check_resumed(result: subprocess.CompletedProcess[str], calls: Path, injected: str = "") -> None:
    assert result.returncode == 0, result
    runs = agent_command.task_runs(calls)
    assert len(runs) == 2, (runs, result)
    assert agent_command.SESSION not in runs[0]["task"], (runs, result)
    assert agent_command.SESSION in runs[1]["task"], (runs, result)
    assert not [line for line in agent_command.errors(result.stderr) if injected not in line], result


@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda path: path.stem)
def test_every_agent_resumes_its_session_after_a_dropped_connection(tmp_path: Path, adapter: Path) -> None:
    checkout, env, calls = agent_command.prepare(tmp_path, adapter.stem, interrupt="transient")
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
    assert "OK  footest -> modeling-brief.md" in result.stdout, result
    _check_resumed(result, calls, injected="connect ECONNRESET")


def _processes_under(directory: Path) -> list[int]:
    """Every live process that runs a program or script under the directory."""
    table = subprocess.run(["ps", "-ww", "-A", "-o", "pid=,args="], capture_output=True, text=True, check=True).stdout
    return [int(line.split(None, 1)[0]) for line in table.splitlines() if str(directory) in line]


def _crash(directory: Path) -> None:
    """Stop, then kill every process of the run at once, as a power loss does."""
    processes = _processes_under(directory)
    for how in (signal.SIGSTOP, signal.SIGKILL):
        for pid in processes:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, how)


@pytest.mark.parametrize("stop", ["ctrl-c", "crash"])
@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda path: path.stem)
def test_every_agent_resumes_its_session_when_the_user_attaches(tmp_path: Path, adapter: Path, stop: str) -> None:
    checkout, env, calls = agent_command.prepare(tmp_path, adapter.stem, interrupt="hang")
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / "main.go").write_text("package main\n")
    identity = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid"}
    identity |= {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    for git in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "init"]):
        subprocess.run(["git", *git], cwd=repository, env={**env, **identity}, check=True)
    command = [str(checkout / "specular"), "run", f"--agent={adapter.stem}", *ANALYSIS_ONLY]
    with (tmp_path / "first.log").open("w") as log:
        first = subprocess.Popen(
            [*command, f"--artifact={repository}", "footest"],
            cwd=tmp_path,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        deadline = time.monotonic() + 60
        # Interrupt once Specular has saved the session it would resume.
        while not (
            Path(f"{calls}.hung").exists() and list(checkout.glob("runs/*/footest/.specular-output/*.resume.json"))
        ):
            assert first.poll() is None and time.monotonic() < deadline, (tmp_path / "first.log").read_text()
            time.sleep(0.1)
        if stop == "ctrl-c":
            os.killpg(first.pid, signal.SIGINT)
            first.wait(timeout=60)
        else:
            _crash(tmp_path)
            try:
                first.wait(timeout=60)
            except subprocess.TimeoutExpired:
                table = subprocess.run(
                    ["ps", "-ww", "-A", "-o", "pid=,ppid=,stat=,args="], capture_output=True, text=True
                )
                raise AssertionError(f"pid {first.pid} survived the crash\n{table.stdout}") from None
    deadline = time.monotonic() + 30
    while _processes_under(tmp_path) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _processes_under(tmp_path), "the interrupted run left processes behind"
    (run,) = [path.name for path in (checkout / "runs").iterdir() if not path.is_symlink()]
    result = subprocess.run(
        [*command, f"--run-id={run}", "footest"],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert "Pipeline completed" in result.stdout, result
    _check_resumed(result, calls)
