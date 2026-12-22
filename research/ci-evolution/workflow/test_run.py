"""Offline checks for the two-session protocol."""

import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import run

REPAIR = """Motivation: Count grants for the current attempt
Problem: Equal counts can include stale votes
Evidence: vote.rs, accept_reply compares the attempt ID
Changes: Track the attempt in base.tla and MC.tla
Impact: Distinguishes stale grants without disabling their arrival"""


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.case = self.root / "case"
        self.out = self.root / "run"
        for name in ("old-source", "new-source", "spec"):
            (self.case / name).mkdir(parents=True)
        (self.case / "spec/base.tla").write_text("old")
        (self.case / "model-scope.md").write_text("scope")
        (self.case / "answer.md").write_text("held out")
        self.start = ["start", str(self.case), str(self.out)]
        self.calls = []
        self.report = "ready"
        self.revision = None
        self.session = None
        self.real_run = subprocess.run
        env = patch.dict(os.environ, TLA2TOOLS="")
        env.start()
        self.addCleanup(env.stop)
        cli = patch.object(run.subprocess, "run", side_effect=self.invoke)
        cli.start()
        self.addCleanup(cli.stop)

    def invoke(self, cmd, **kwargs):
        if cmd[0] != "codex":
            return self.real_run(cmd, **kwargs)
        work = kwargs["cwd"]
        role = work.name
        self.calls.append((role, cmd))
        self.assertFalse((work / "answer.md").exists())
        self.assertEqual((work / "old-spec/base.tla").read_text(), "old")
        if role == "model":
            (work / "spec/base.tla").write_text("updated")
        else:
            self.assertFalse((work / "model.md").exists())
            if "resume" not in cmd:
                self.assertEqual((work / "spec/base.tla").read_text(), "updated")
            (work / "spec/Update.tla").write_text("predicate")
            if self.revision:
                (work / "spec/base.tla").write_text(self.revision)
                (work / "spec/MC.tla").write_text("wrapper")
        events = [
            {"type": "thread.started", "thread_id": self.session or role + "-id"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": self.report}},
            {"type": "turn.completed"},
        ]
        for event in events:
            print(json.dumps(event), file=kwargs["stdout"])

    def test_handoff_and_repair(self):
        self.assertEqual(run.main(self.start), 0)
        self.assertEqual([role for role, _ in self.calls], ["model", "properties"])
        self.assertTrue(all("resume" not in cmd for _, cmd in self.calls))
        self.assertIn("tla-update-scope", (self.out / "model.prompt.md").read_text())
        self.assertIn("name: action-notes", (self.out / "model.prompt.md").read_text())
        self.assertIn("name: property-update", (self.out / "properties.prompt.md").read_text())
        self.assertFalse((self.out / "model-repairs.md").exists())
        self.assertEqual(run.main(["repair", str(self.out), "properties", "check timing"]), 0)
        self.assertEqual(run.main(["repair", str(self.out), "model", "refine state"]), 0)
        self.assertEqual([cmd[-2] for _, cmd in self.calls[2:]], ["properties-id", "model-id", "properties-id"])
        self.assertEqual((self.case / "spec/base.tla").read_text(), "old")
        self.assertTrue((self.out / "previous-spec-04/Update.tla").exists())

    def test_custom_skill_and_failure_evidence(self):
        (self.root / "custom.md").write_text("my scope rules")
        check = [sys.executable, "-c", "import sys; print(sys.argv[1]); sys.exit(7)", "{spec}"]
        config = self.root / "experiment.json"
        config.write_text(json.dumps({"model": ["custom.md"], "properties": [], "checks": {"probe": check}}))
        self.assertEqual(run.main([*self.start, "--config", str(config)]), 2)
        self.assertIn("my scope rules", (self.out / "model.prompt.md").read_text())
        self.assertNotIn("name: property-update", (self.out / "properties.prompt.md").read_text())
        self.assertEqual((self.out / "checks-02/probe.log").read_text().strip(), str(self.out / "properties/spec"))
        self.assertEqual(json.loads((self.out / "run.json").read_text())["checks"], {"probe": "failed"})

    def test_property_repair_is_local_and_recorded_per_turn(self):
        self.report = REPAIR
        self.revision = "refined"
        self.assertEqual(run.main(self.start), 0)
        self.assertEqual((self.out / "model/spec/base.tla").read_text(), "updated")
        self.assertEqual((self.out / "properties/spec/base.tla").read_text(), "refined")
        first = (self.out / "02-properties.diff").read_text()
        self.assertIn("-updated", first)
        self.assertIn("+refined", first)
        self.assertIn("b/spec/MC.tla", first)
        self.revision = "refined again"
        self.assertEqual(run.main(["repair", str(self.out), "properties", "check recovery"]), 0)
        self.assertEqual((self.out / "02-properties.diff").read_text(), first)
        self.assertIn("-refined", (self.out / "03-properties.diff").read_text())
        record = (self.out / "model-repairs.md").read_text()
        self.assertIn(REPAIR, record)
        self.assertIn("02-properties.diff", record)
        self.assertIn("03-properties.diff", record)

    def test_settling_a_note_is_not_a_model_repair(self):
        self.revision = "\\* assumption: settled\nupdated"
        original = self.invoke

        def notes_only(cmd, **kwargs):
            original(cmd, **kwargs)
            if kwargs["cwd"].name == "properties":
                (kwargs["cwd"] / "spec/MC.tla").unlink()

        with patch.object(run.subprocess, "run", side_effect=notes_only):
            self.assertEqual(run.main(self.start), 0)
        self.assertIn("+\\* assumption: settled", (self.out / "02-properties.diff").read_text())
        self.assertFalse((self.out / "model-repairs.md").exists())

    def test_missing_evidence_requires_review_until_supplied(self):
        self.revision = "refined"
        self.report = REPAIR.replace("Evidence:", "Unverified:")
        self.assertEqual(run.main(self.start), 2)
        self.assertIn("Missing fields — Evidence", (self.out / "model-repairs.md").read_text())
        self.assertIn("+refined", (self.out / "02-properties.diff").read_text())
        self.revision = None
        self.assertEqual(run.main(["repair", str(self.out), "properties", "review"]), 2)
        self.report = REPAIR
        self.assertEqual(run.main(["repair", str(self.out), "properties", "provide evidence"]), 0)
        self.assertEqual(json.loads((self.out / "run.json").read_text())["pending_repairs"], [])

    def test_reject_scope_edit(self):
        def bad(cmd, **kwargs):
            self.invoke(cmd, **kwargs)
            if kwargs["cwd"].name == "properties":
                (kwargs["cwd"] / "model-scope.md").write_text("moved the goalposts")

        with (
            patch.object(run.subprocess, "run", side_effect=bad),
            self.assertRaisesRegex(SystemExit, "outside its role"),
        ):
            run.main(self.start)
        self.assertEqual(json.loads((self.out / "run.json").read_text())["status"], "failed")

    def test_reject_reused_session(self):
        self.session = "same"
        with self.assertRaisesRegex(SystemExit, "Unexpected session"):
            run.main(self.start)

    def test_request_review_without_autonomous_retries(self):
        self.report = "NEEDS_MODEL_REVIEW\nMissing distinction"
        self.assertEqual(run.main(self.start), 2)
        self.assertEqual(len(self.calls), 2)


if __name__ == "__main__":
    unittest.main()
