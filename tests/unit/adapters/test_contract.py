"""The adapter exit codes: defined once, in contract.py."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from specular.adapters.utils import contract

SRC = Path(__file__).resolve().parents[3] / "src" / "specular"


class ExitCodes(unittest.TestCase):
    def test_values(self) -> None:
        expected = {
            "AUTH_REFRESH_FAILURE_RC": 72,
            "CONFIRMATION_YIELD_RC": 73,
            "TRANSIENT_FAILURE_RC": 74,
            "RATE_LIMIT_RC": 75,
            "POLICY_BLOCKED_RC": 76,
            "PLAIN_POLICY_DIAGNOSTIC_RC": 77,
            "PLAIN_TRANSIENT_DIAGNOSTIC_RC": 78,
            "RESUME_STATE_FAILURE_RC": 79,
        }
        for name, value in expected.items():
            with self.subTest(name=name):
                self.assertEqual(getattr(contract, name), value)

    def test_no_other_module_defines_an_exit_code(self) -> None:
        definition = re.compile(r"^\s*\w+\s*(?::[^=]+)?=\s*7[2-9]\b", re.MULTILINE)
        literal = re.compile(r"(?:==|return)\s*7[2-9]\b")
        offenders = []
        for path in sorted(SRC.rglob("*.py")):
            if path.name == "contract.py":
                continue
            text = path.read_text(encoding="utf-8")
            offenders += [f"{path.relative_to(SRC)}: {m.group(0).strip()}" for m in definition.finditer(text)]
            offenders += [f"{path.relative_to(SRC)}: {m.group(0).strip()}" for m in literal.finditer(text)]
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
