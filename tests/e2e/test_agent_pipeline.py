"""Every agent runs the whole pipeline the way a user starts it.

`./specular run --agent=<agent> --confirm-debate` runs every phase through the
agent's real adapter, with the fake CLI of `test_agent_command`. Validation
leaves two code-review candidates; their confirmation workers run in parallel,
each with a Challenger debate, and report the bug as reproduced in the CLI's
own reply format. Classification then rates both. Only the probe of the
installed tools and the TLA+ parser are stubbed, as in `test_cli_pipeline`.

Every agent must pass the same checks: the run completes, every phase gave its
task to the CLI, both verdicts were read from the agent's replies, and nothing
reports an error.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import test_agent_command as agent_command
import test_cli_pipeline

PHASES = [
    "code_analysis",
    "spec_generation",
    "harness_generation",
    "spec_validation",
    "bug_confirmation_turn",
    "bug_classification",
]


@pytest.mark.parametrize("adapter", agent_command.ADAPTERS, ids=lambda path: path.stem)
def test_every_agent_runs_the_whole_pipeline(tmp_path: Path, adapter: Path) -> None:
    checkout, env, calls = agent_command.prepare(tmp_path, adapter.stem, verdict="REPRODUCED")
    with (checkout / "src/specular/runtime.py").open("a") as runtime:
        runtime.write("\nRuntime.inspect = lambda self, *args, **kwargs: {}\nprerequisites = lambda required: None\n")
    env["PATH"] = f"{test_cli_pipeline.CliE2E.fake_sany(checkout)}:{env['PATH']}"
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / "main.go").write_text("package main\n")
    identity = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid"}
    identity |= {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    for git in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "init"]):
        subprocess.run(["git", *git], cwd=repository, env={**env, **identity}, check=True)
    result = subprocess.run(
        [
            str(checkout / "specular"),
            "run",
            f"--agent={adapter.stem}",
            "--confirm-debate",
            f"--artifact={repository}",
            "footest",
        ],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0 and "Pipeline completed" in result.stdout, result
    phases = [run["phase"] for run in agent_command.task_runs(calls)]
    assert sorted(set(phases), key=PHASES.index) == PHASES, (phases, result)
    bugs = checkout / "runs/latest/footest/.specular-output/confirmed-bugs.md"
    assert "Reproduced bugs: 2 = 2 NEW" in bugs.read_text(), result
    assert not agent_command.errors(result.stderr), result
