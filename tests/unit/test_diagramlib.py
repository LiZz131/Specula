"""Regression tests for optional finding diagrams. All agent and TLC runs are simulated."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

from specular import confirmlib, diagramlib, output_index, pipelinelib, prompts, quota, resource_summary, tlc_tasks

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "finding_diagrams"


@pytest.fixture
def work(tmp_path: Path) -> Path:
    root = tmp_path / "demo #1" / ".specular-output"
    spec = root / "spec"
    (spec / "output").mkdir(parents=True)
    (spec / "MC.tla").write_text("EXTENDS base, Naturals\n")
    (spec / "base.tla").write_text("INSTANCE Local\n")
    (spec / "Local.tla").write_text("Value == 1\n")
    (spec / "Unrelated.tla").write_text("Value == 2\n")
    (spec / "MC.cfg").write_text("INVARIANT Safe\n")
    findings = []
    report = ["| Entry | Finding | Status | Counts as final bug? |", "|---|---|---|---|"]
    for i, status in enumerate(("REPRODUCED", "REPRODUCED", "FALSE POSITIVE"), 1):
        trace = f"spec/output/trace {i}.out"
        findings.append(
            {
                "id": f"MC-{i}",
                "source": "model-checking",
                "invariant": "Safe",
                "summary": "First line\r\nSecond line",
                "config": "spec/MC.cfg",
                "counterexample": trace,
            }
        )
        report.append(f"| {i} | MC-{i} | {status} | {'yes' if status == 'REPRODUCED' else 'no'} |")
        if status == "REPRODUCED":
            (root / trace).write_text(f"Trace {i}\n")
    (spec / "findings.json").write_text(json.dumps({"workflow_complete": True, "findings": findings}))
    (root / "confirmed-bugs.md").write_text("\n".join(report) + "\n")
    return root


def script(path: Path, body: str) -> Path:
    path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
    path.chmod(0o700)
    return path


@pytest.fixture
def adapter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Supply Graphviz's JSON for a fixed two-node picture. Run the real faithfulness checker.
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    graph = {
        "objects": [{"_gvid": 0, "name": "A"}, {"_gvid": 1, "name": "B"}],
        "edges": [{"tail": 0, "head": 1, "label": "send"}],
    }
    script(tmp_path / "dot", f"echo '{json.dumps(graph)}'")
    (tmp_path / "picture.png").write_bytes(
        base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
    )
    monkeypatch.setenv("SPECULAR_RESOURCE_PHASE", "phase4b")
    monkeypatch.setenv("SPECULAR_TLC_BACKEND", "other")
    monkeypatch.setattr(tlc_tasks, "prepare_environment", mock.Mock())
    return script(
        tmp_path / "codex.sh",
        r"""
test -f BUG.md
test "$SPECULAR_TLC_BACKEND" = tlc
test -z "${SPECULAR_RESOURCE_PHASE:-}"
printf '%s\n' "$@" > ../args
echo transcript > ../diagram.log
echo done > ../diagram.last-message.txt
echo '{"agent":"codex","usage":{"total_tokens":42,"cached_input_tokens":12}}' > ../diagram.usage.json
echo 'EXTENDS MC' > Picture.tla
echo 'SPECIFICATION Spec' > Picture.cfg
echo '![diagram](picture.png)' > CAPTION.md
echo 'digraph { A -> B [label="send"] }' > picture.dot
cp "$(dirname "$0")/picture.png" .
echo '{"nodes":["A","B"],"edges":[{"from":"A","label":"send","to":"B"}]}' > graph.json
""",
    )


def test_preview_filters_before_checking_traces_and_leaves_no_workspace(work: Path) -> None:
    tasks = diagramlib.preview_diagrams(work, None)
    assert [task.finding_id for task in tasks] == ["MC-1", "MC-2"]
    with pytest.raises(ValueError, match="not a reproduced"):
        diagramlib.preview_diagrams(work, "MC-3")
    (work / "spec/output/trace 1.out").unlink()
    assert diagramlib.preview_diagrams(work, "MC-2") == [tasks[1]]
    assert not (work / "diagrams").exists()
    _, errors = confirmlib._expected_mc_ids(work / "spec")
    assert any("MC-1 counterexample is missing or empty" in error for error in errors)


def test_duplicate_ids_still_block_dispatch(work: Path) -> None:
    path = work / "spec/findings.json"
    doc = json.loads(path.read_text())
    doc["findings"].append(doc["findings"][0])
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="duplicate id"):
        diagramlib.preview_diagrams(work, "MC-2")


def test_workspace_has_only_required_inputs_and_cannot_be_overwritten(work: Path) -> None:
    (task,) = diagramlib.load_diagram_tasks(work, "MC-2")
    workspace = diagramlib.prepare_workspace(task)
    assert {p.relative_to(workspace).as_posix() for p in workspace.rglob("*") if p.is_file()} == {
        "MC.tla",
        "base.tla",
        "Local.tla",
        "MC.cfg",
        "output/trace 2.out",
        "BUG.md",
    }
    assert "output/trace 2.out" in (workspace / "BUG.md").read_text()
    with pytest.raises(FileExistsError):
        diagramlib.prepare_workspace(task)


@pytest.mark.parametrize("problem", ["missing", "empty", "symlink", "outside", "config"])
def test_bad_input_fails_only_its_finding(work: Path, adapter: Path, problem: str) -> None:
    trace = work / "spec/output/trace 1.out"
    if problem == "missing":
        trace.unlink()
    elif problem == "empty":
        trace.write_bytes(b"")
    elif problem == "symlink":
        trace.unlink()
        trace.symlink_to(work / "spec/output/trace 2.out")
    else:
        index = work / "spec/findings.json"
        doc = json.loads(index.read_text())
        if problem == "outside":
            doc["findings"][0]["counterexample"] = "spec/MC.cfg"
        else:
            doc["findings"][0]["config"] = "missing.cfg"
        index.write_text(json.dumps(doc))
    batch = diagramlib.run_parallel_diagrams(diagramlib.DiagramConfig(adapter), work)
    assert batch.error is None
    assert [r.task.finding_id for r in batch.failed] == ["MC-1"]
    assert [r.task.finding_id for r in batch.successful] == ["MC-2"]
    assert not (work / "diagrams/MC-1").exists()


@pytest.mark.parametrize("name,answer", [("codex", "done"), ("claude-code", "transcript")])
def test_adapter_receives_only_the_rendered_brief(work: Path, adapter: Path, name: str, answer: str) -> None:
    if name != adapter.stem:
        adapter = adapter.rename(adapter.with_name(f"{name}.sh"))
    cfg = diagramlib.DiagramConfig(adapter, model="demo", effort="high")
    (result,) = diagramlib.run_parallel_diagrams(cfg, work, "MC-2").successful
    assert result.response.strip() == answer
    output = result.task.output_dir
    args = (output / "args").read_text().splitlines()
    assert "--model=demo" in args and "--effort=high" in args
    prompt = output / "diagram.prompt.md"
    assert [arg for arg in args if arg.startswith("--prompt")] == [f"--prompt-file={prompt}"]
    assert prompt.read_text() == prompts.render(
        "diagrams/BRIEF", tools_dir=str(TOOLS), example_dir=str(TOOLS / "example")
    )
    assert "diagrams/MC-2/workspace/picture.png" in output_index.render_target_index("demo", work)


@pytest.mark.parametrize("legacy", [False, True])
def test_index_matches_each_diagram_to_its_current_inputs(work: Path, adapter: Path, legacy: bool) -> None:
    batch = diagramlib.run_parallel_diagrams(diagramlib.DiagramConfig(adapter), work)
    assert len(batch.successful) == 2
    if legacy:
        for result in batch.successful:
            manifest = result.task.output_dir / "diagram.validated.json"
            manifest.write_text(json.dumps(json.loads(manifest.read_text())["files"]))

    def visible() -> set[str]:
        return {fid for fid, _, _ in diagramlib.validated_diagrams(work)}

    index = work / "spec/findings.json"
    doc = json.loads(index.read_text())
    first = doc["findings"][0]
    (work / "spec/Unrelated.tla").write_text("Changed")
    assert visible() == {"MC-1", "MC-2"}
    for field in ("title", "invariant", "summary"):
        doc["findings"][0] = {**first, field: "different finding"}
        index.write_text(json.dumps(doc))
        assert visible() == {"MC-2"}
    doc["findings"].pop(0)
    index.write_text(json.dumps(doc))
    assert visible() == {"MC-2"}

    for name in ("output/trace 2.out", "MC.cfg", "Local.tla"):
        path = work / "spec" / name
        original = path.read_bytes()
        path.write_bytes(original + b"changed")
        assert not visible()
        path.write_bytes(original)
        assert visible() == {"MC-2"}


def test_encoded_caption_links_are_decoded_once(work: Path, adapter: Path) -> None:
    with adapter.open("a") as stream:
        stream.write(
            'mv picture.png "Guava B6+%20.png"\n'
            'mv picture.dot "Guava B6+%20.dot"\n'
            'echo "![diagram](Guava%20B6+%2520.png)" > CAPTION.md\n'
        )
    batch = diagramlib.run_parallel_diagrams(diagramlib.DiagramConfig(adapter), work, "MC-2")
    assert len(batch.successful) == 1
    assert "diagrams/MC-2/workspace/Guava%20B6%2B%2520.png" in output_index.render_target_index("demo", work)


@pytest.mark.parametrize(
    "change,reason",
    [
        ("> ../diagram.last-message.txt", "final response"),
        ("> CAPTION.md", "CAPTION.md"),
        ("> Picture.tla", "No generated .tla"),
        ("> Picture.cfg", "No generated .cfg"),
        ("> graph.json", "No recorded diagram JSON"),
        ("rm picture.dot", "PNG/DOT pair"),
        ("echo broken > picture.png", "Invalid PNG"),
        ('echo "![diagram](%2E%2E%2Fpicture.png)" > CAPTION.md', "unsafe"),
        ("""echo '{"nodes":["A","B"],"edges":[]}' > graph.json""", "arrow not recorded"),
    ],
)
def test_invalid_delivery_keeps_usage_but_stays_out_of_the_index(
    work: Path, adapter: Path, change: str, reason: str
) -> None:
    with adapter.open("a") as stream:
        stream.write(change + "\n")
    (failed,) = diagramlib.run_parallel_diagrams(diagramlib.DiagramConfig(adapter), work, "MC-1").failed
    assert failed.validation_error and reason in failed.validation_error
    assert failed.usage and failed.usage.total_tokens == 42
    assert "## Finding Diagrams" not in output_index.render_target_index("demo", work)


def test_rate_limit_stops_queued_findings(work: Path, adapter: Path) -> None:
    cfg = diagramlib.DiagramConfig(script(adapter, f"exit {quota.RATE_LIMIT_RC}"), max_parallel=1)
    batch = diagramlib.run_parallel_diagrams(cfg, work)
    assert [r.returncode for r in batch.results] == [quota.RATE_LIMIT_RC, quota.RATE_LIMIT_RC]
    assert not (work / "diagrams/MC-2").exists()


def test_run_pad_rejects_a_previous_dot_after_tlc_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script(tmp_path / "bash", "exit 1")
    monkeypatch.setenv("PATH", str(tmp_path))
    (tmp_path / "old.dot").write_text("digraph { A -> B }")
    result = subprocess.run(
        [sys.executable, "-I", TOOLS / "run_pad.py", tmp_path, "MC.tla", "MC.cfg", "old"],
        capture_output=True,
        text=True,
    )
    assert result.returncode and "did not update old.dot" in result.stderr
    assert not (tmp_path / "old.png").exists()


def test_pipeline_diagrams_are_optional_and_failure_does_not_abort_reporting() -> None:
    pipeline = pipelinelib.Pipeline()
    assert not pipeline.enable_diagrams
    assert pipeline.parse_args(["--enable-diagrams", "demo"]) is None
    assert pipeline.enable_diagrams
    with mock.patch.object(pipeline, "_phase", side_effect=SystemExit(1)) as launch:
        pipeline.run_diagrams()
    launch.assert_called_once()


def test_reclassification_preserves_diagram_usage_without_counting_it_twice(work: Path) -> None:
    root = work.parent.parent
    summary = work / "summary.md"
    resource_summary.publish_findings_summary("demo", work, root)
    before = summary.read_text()
    assert resource_summary.DIAGRAMS.label not in before
    usage = resource_summary.UsageRecord("codex", None, 120, 80, 0.25, True)
    resource_summary.publish_diagram_summary("demo", work, {"MC-2": usage}, 8.0)
    after = summary.read_text()
    row = "| Finding diagrams (optional) | 8s | 120 total (80 cached) | $0.25 |\n"
    assert after.count(row) == 1 and after.replace(row, "") == before
    for _ in range(2):
        resource_summary.publish_findings_summary("demo", work, root)
        assert summary.read_text() == after
