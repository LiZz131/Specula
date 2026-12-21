"""Every adapter starts: `<adapter>.sh --help` succeeds with the Python that setup accepts.

An adapter runs its Python code with `$SPECULAR_PYTHON` when it is set (the installed
`specular` command sets it to its own interpreter) and with the first `python3` on
`PATH` otherwise (the repository's `./specular` script). `specular setup` checks the
same interpreter for Python 3.10 or newer, so both ways are tested here with the
interpreter that runs the tests. The adapters come from the directory, so a new one is
covered without editing this file, and every adapter must pass the same checks.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ADAPTERS = sorted((Path(__file__).resolve().parents[2] / "scripts/launch/adapters").glob("*.sh"))


@pytest.mark.parametrize("via", ["SPECULAR_PYTHON", "PATH"])
@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda path: path.stem)
def test_adapter_answers_help(tmp_path: Path, adapter: Path, via: str) -> None:
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    if via == "SPECULAR_PYTHON":
        env["SPECULAR_PYTHON"] = sys.executable
    else:
        (tmp_path / "python3").symlink_to(sys.executable)
        env["PATH"] = f"{tmp_path}:{env['PATH']}"
    result = subprocess.run(
        ["bash", str(adapter), "--help"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60
    )
    assert (result.returncode, result.stderr) == (0, ""), result.stderr
    assert result.stdout.strip()
