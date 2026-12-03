"""Tests for the optional outer-sandbox wrapping in the claude-code adapter (M1.3).

``_maybe_wrap_sandbox`` is the whole opt-in surface: off/unset must leave the
agent argv byte-for-byte (legacy); on must prepend the srt backend while keeping
the inner ``--dangerously-skip-permissions`` (YOLO) flag so the sandbox is one
outer layer, never nested.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from specular.adapters.utils.sandbox import warn_unsupported
from specular.adapters.utils.sandbox import wrap as _maybe_wrap_sandbox

BASE = ["claude", "--print", "--dangerously-skip-permissions", "--output-format", "json"]


class SandboxWrapTests(unittest.TestCase):
    def test_unset_is_byte_for_byte_unchanged(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SPECULAR_SANDBOX", None)
            self.assertEqual(_maybe_wrap_sandbox(list(BASE), "/tmp/ws"), BASE)

    def test_off_is_unchanged(self) -> None:
        with mock.patch.dict(os.environ, {"SPECULAR_SANDBOX": "off"}):
            self.assertEqual(_maybe_wrap_sandbox(list(BASE), "/tmp/ws"), BASE)

    def test_on_wraps_and_preserves_inner_flag(self) -> None:
        with mock.patch.dict(os.environ, {"SPECULAR_SANDBOX": "on", "SPECULAR_SANDBOX_BACKEND": "/x/backend.mjs"}):
            os.environ.pop("SPECULAR_SANDBOX_CONFIG", None)
            got = _maybe_wrap_sandbox(list(BASE), "/tmp/ws")
        self.assertEqual(got, ["node", "/x/backend.mjs", "--workspace", "/tmp/ws", "--", *BASE])
        self.assertIn("--dangerously-skip-permissions", got)  # inner YOLO preserved

    def test_explicit_trusted_config_is_forwarded(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "SPECULAR_SANDBOX": "on",
                "SPECULAR_SANDBOX_BACKEND": "/x/backend.mjs",
                "SPECULAR_SANDBOX_CONFIG": "/trusted/sandbox.json",
            },
        ):
            got = _maybe_wrap_sandbox(list(BASE), "/tmp/ws")
        self.assertEqual(
            got,
            [
                "node",
                "/x/backend.mjs",
                "--workspace",
                "/tmp/ws",
                "--config",
                "/trusted/sandbox.json",
                "--",
                *BASE,
            ],
        )

    def test_on_repo_relative_backend_resolves(self) -> None:
        with mock.patch.dict(os.environ, {"SPECULAR_SANDBOX": "on"}, clear=False):
            os.environ.pop("SPECULAR_SANDBOX_BACKEND", None)
            os.environ.pop("SPECULAR_SANDBOX_CONFIG", None)
            got = _maybe_wrap_sandbox(list(BASE), "/tmp/ws")
        backend = got[1]
        self.assertTrue(backend.endswith(os.path.join("scripts", "launch", "sandbox", "backend.mjs")))
        self.assertTrue(os.path.exists(backend))

    def test_adapter_write_paths_are_forwarded(self) -> None:
        with mock.patch.dict(os.environ, {"SPECULAR_SANDBOX": "on", "SPECULAR_SANDBOX_BACKEND": "/x/backend.mjs"}):
            os.environ.pop("SPECULAR_SANDBOX_CONFIG", None)
            got = _maybe_wrap_sandbox(["agent"], "/tmp/ws", write=["/state/a", "/state/b"])
        self.assertEqual(
            got,
            [
                "node",
                "/x/backend.mjs",
                "--workspace",
                "/tmp/ws",
                "--write",
                "/state/a",
                "--write",
                "/state/b",
                "--",
                "agent",
            ],
        )


class UnsupportedAgentWarningTests(unittest.TestCase):
    def _warnings(self, sandbox: str | None, agents: list[str]) -> str:
        env = {} if sandbox is None else {"SPECULAR_SANDBOX": sandbox}
        with mock.patch.dict(os.environ, env), mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            if sandbox is None:
                os.environ.pop("SPECULAR_SANDBOX", None)
            warn_unsupported(agents)
        return stderr.getvalue()

    def test_each_unsupported_agent_is_warned_once(self) -> None:
        lines = self._warnings("on", ["pi", "claude-code", "opencode", "pi"]).splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("agent 'opencode' does not support the sandbox; running it without the sandbox", lines[0])
        self.assertIn("agent 'pi'", lines[1])

    def test_supported_agents_or_sandbox_off_are_silent(self) -> None:
        self.assertEqual(self._warnings("on", ["claude-code", "codex", "cursor-cli"]), "")
        self.assertEqual(self._warnings(None, ["pi"]), "")
        self.assertEqual(self._warnings("off", ["pi"]), "")


@unittest.skipUnless(shutil.which("node"), "Node.js is required")
class BackendTranslationTests(unittest.TestCase):
    def test_write_paths_add_to_the_configuration(self) -> None:
        backend = Path(__file__).resolve().parents[2] / "scripts" / "launch" / "sandbox" / "backend.mjs"
        script = (
            f"import {{ translate }} from {json.dumps(backend.as_uri())};\n"
            "const cfg = { write: { allow: ['${WORKSPACE}'] } };\n"
            "process.stdout.write(JSON.stringify(translate(cfg, '/ws', ['~/.agent/chats']).filesystem.allowWrite));\n"
        )
        env = {**os.environ, "HOME": "/home/u", "SPECULAR_SANDBOX_EXTRA_WRITE": "/extra"}
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script], capture_output=True, text=True, env=env, check=False
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ["/ws", "/extra", "/home/u/.agent/chats"])


if __name__ == "__main__":
    unittest.main()
