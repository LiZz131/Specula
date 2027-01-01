"""Offline checks of the evidence. The TLC part needs REAL_TLA2TOOLS."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import evidence

MODEL = """---- MODULE M ----
EXTENDS Naturals
VARIABLE x
Init == x = 0
Next == x < 3 /\\ x' = x + 1
Small == x < 4
Never == x # 2
====
"""
SMALL = {"kind": "property", "module": "M", "config": "Small.cfg", "property": "Small"}


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store, self.spec = (Path(temp.name) / name for name in ("evidence", "spec"))
        self.store.mkdir()
        self.spec.mkdir()
        (self.spec / "M.tla").write_text(MODEL)
        for name in ("Small", "Never"):
            (self.spec / f"{name}.cfg").write_text(f"INIT Init\nNEXT Next\nINVARIANT {name}\nCHECK_DEADLOCK FALSE\n")

    def put(self, *entries, promises=()):
        rest = {"claim": "c", "relied_on_by": "code"}
        rows = [{"id": str(i), **rest, **entry} for i, entry in enumerate(entries)]
        (self.store / "index.json").write_text(json.dumps({"evidence": rows}))
        (self.store / "promises.json").write_text(json.dumps({"promises": list(promises)}))

    def test_unusable_entries(self):
        edit = {"file": "M.tla", "old": "x < 3", "new": "x < 9"}
        self.put(SMALL, {"kind": "guess"}, {"id": "0"}, {**SMALL, "broken": ["x"]}, {**SMALL, "broken": [edit]})
        found = evidence.problems(self.store, self.spec)
        for part in ("0: needs `broken`", "1: needs claim", "0: the id is missing or used twice", "3: each edit needs"):
            self.assertTrue(any(line.startswith(part) for line in found), part)
        self.assertFalse([line for line in found if line.startswith("4:")])

    def test_promise_needs_an_enabled_property_or_a_reason(self):
        said = {"promise": "p", "property": "Small"}
        rows = [
            {"id": "good", **said, "configs": ["Small.cfg"]},
            {"id": "lost", **said, "configs": ["Small.cfg", "Never.cfg"]},
            {"id": "half", "promise": "p"},
            {"id": "outside", "promise": "p", "out_of_scope": "why"},
        ]
        self.put(promises=rows)
        self.assertEqual(
            evidence.problems(self.store, self.spec),
            ["lost: Small is not enabled in Never.cfg", "half: needs promise, property and configs, or out_of_scope"],
        )
        (self.store / "promises.json").unlink()
        self.assertEqual(evidence.problems(self.store, self.spec), ["promises.json is missing"])

    def test_overview(self):
        rows = [
            {"id": "a", "promise": "p", "source": "docs", "property": "Small", "configs": ["Small.cfg"]},
            {"id": "b", "promise": "q", "source": "test", "out_of_scope": "time"},
        ]
        self.put(SMALL, promises=rows)
        text = evidence.overview(self.store)
        self.assertIn("- `a`: p (from: docs) **Small in Small.cfg**", text)
        self.assertIn("- `b`: q (from: test) **out of scope: time**", text)
        self.assertIn("- `0` (property, Small.cfg, relied on by code): c", text)

    def test_edits_stay_inside_and_fit_once(self):
        for edit, why in (
            ({"file": "../evidence/index.json", "old": "c", "new": ""}, "leaves its directory"),
            ({"file": "M.tla", "old": "none", "new": ""}, "0 times in M.tla"),
        ):
            with self.subTest(why), self.assertRaisesRegex(ValueError, why):
                self.put()
                evidence.break_copy(self.spec, [edit])

    @unittest.skipUnless(os.getenv("REAL_TLA2TOOLS"), "needs a real tla2tools.jar")
    def test_property(self):
        never = {**SMALL, "config": "Never.cfg", "property": "Never", "expect": "violated"}
        good, weak = ([{"file": "M.tla", "old": "x < 3", "new": new}] for new in ("x < 9", "x < 2"))
        self.put({**SMALL, "broken": good}, {**SMALL, "broken": weak}, never, {**SMALL, "expect": "violated"})
        result = evidence.check(self.store, self.spec, [Path(os.environ["REAL_TLA2TOOLS"])], limit=60)
        self.assertEqual((result["0"], result["2"]), ("", ""))
        self.assertIn("the broken copy is not reported", result["1"])
        self.assertIn("no longer reports Small", result["3"])
        self.assertIn("x < 3", (self.spec / "M.tla").read_text())


if __name__ == "__main__":
    unittest.main()
