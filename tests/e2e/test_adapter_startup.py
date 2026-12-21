"""Every adapter starts: `<adapter>.sh --help` succeeds with the Python that setup accepts.

An adapter runs its Python code with `$SPECULAR_PYTHON` when it is set (the installed
`specular` command sets it to its own interpreter) and with the first `python3` on
`PATH` otherwise (the repository's `./specular` script). `specular setup` checks the
same interpreter for Python 3.10 or newer, so both ways are tested here with the
interpreter that runs the tests. When `SPECULAR_PYTHON` is set, the `python3` first on
`PATH` fails loudly, so an adapter that ignores the variable fails the test. The
adapters come from the directory, so a new one is covered without editing this file,
and every adapter must pass the same checks. An adapter that prints its help from the
shell script runs no Python for `--help`; for it the test checks that the script runs.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ADAPTERS = sorted((Path(__file__).resolve().parents[2] / "scripts/launch/adapters").glob("*.sh"))
assert ADAPTERS, "no adapters found"


def _write_python3(directory: Path, body: str) -> None:
    directory.mkdir()
    script = directory / "python3"
    script.write_text(f"#!/bin/sh\n{body}\n")
    script.chmod(0o755)


@pytest.mark.parametrize("via", ["SPECULAR_PYTHON", "PATH"])
@pytest.mark.parametrize("adapter", ADAPTERS, ids=lambda path: path.stem)
def test_every_adapter_answers_help_with_the_python_setup_accepts(tmp_path: Path, adapter: Path, via: str) -> None:
    env = {"HOME": str(tmp_path)}
    if via == "SPECULAR_PYTHON":
        env["SPECULAR_PYTHON"] = sys.executable
        _write_python3(tmp_path / "bin", 'echo "python3 on PATH used despite SPECULAR_PYTHON" >&2; exit 1')
    else:
        _write_python3(tmp_path / "bin", f'exec {shlex.quote(sys.executable)} "$@"')
    env["PATH"] = f"{tmp_path / 'bin'}:/usr/bin:/bin"
    result = subprocess.run(
        ["bash", str(adapter), "--help"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60
    )
    assert (result.returncode, result.stderr) == (0, ""), result
    assert result.stdout.strip(), result
