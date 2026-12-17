"""Unit tests for the opt-in IronTLA backend integration."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_SCRIPT = REPO_ROOT / "scripts" / "tlc" / "install_irontla.sh"
VALIDATE_SCRIPT = REPO_ROOT / "scripts" / "tlc" / "validate.sh"


class TestIronTLARunModelCheck(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.work = self.root / "work"
        self.tmp = self.root / "tmp"
        for directory in (self.work, self.tmp, self.root / "lib", self.root / "src/specular", self.root / "scripts/tlc"):
            directory.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "scripts/tlc/run_model_check.sh", self.root / "scripts/tlc/run_model_check.sh")
        shutil.copy2(REPO_ROOT / "src/specular/tlc_resources.py", self.root / "src/specular/tlc_resources.py")
        self.spec = self.work / "MC.tla"
        self.config = self.work / "MC.cfg"
        self.spec.write_text("---- MODULE MC ----\n====\n")
        self.config.write_text("SPECIFICATION Spec\n")

        self.args_log = self.root / "irontla.args"
        self.fake_irontla = self.root / "lib" / "irontla"
        self.fake_irontla.write_text(
            "#!/bin/sh\n"
            ': "${FAKE_IRONTLA_LOG:?}"\n'
            'printf \'%s\\n\' "$@" > "$FAKE_IRONTLA_LOG"\n'
            'exit "${FAKE_IRONTLA_EXIT:-0}"\n'
        )
        self.fake_irontla.chmod(0o755)

    def _run(self, extra_args: list[str] | None = None, **env_updates: str) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        for key in (
            "SPECULAR_TLC_BACKEND",
            "SPECULAR_IRONTLA_BIN",
            "SPECULAR_IRONTLA_GPU",
            "SPECULAR_IRONTLA_FLAGS",
            "SPECULAR_TLC_ADMISSION_STATUS",
            "FAKE_IRONTLA_EXIT",
        ):
            env.pop(key, None)
        env.update(
            {
                "SPECULAR_ROOT": str(self.root),
                "SPECULAR_TLC_BACKEND": "irontla",
                "SPECULAR_TLC_MEMORY_LIMIT": "4G",
                "SPECULAR_TLC_RESOURCE_DIR": str(self.root / "resources"),
                "SPECULAR_TLC_SCOPE": str(self.root / "run"),
                "TMPDIR": str(self.tmp),
                "FAKE_IRONTLA_LOG": str(self.args_log),
            }
        )
        env.update(env_updates)
        cmd = [
            "bash",
            str(self.root / "scripts/tlc/run_model_check.sh"),
            "-s",
            str(self.spec),
            "-c",
            str(self.config),
            "-m",
            "1G",
            "-M",
            "1G",
            "-w",
            "auto",
            "-t",
            "0",
            "-o",
            str(self.work / "mc.log"),
        ]
        if extra_args:
            cmd.extend(extra_args)
        return subprocess.run(cmd, cwd=self.work, env=env, capture_output=True, text=True, timeout=15, check=False)

    def test_runs_without_tla2tools_or_java_and_resolves_auto_workers(self) -> None:
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = self.args_log.read_text().splitlines()
        self.assertIn("-config", args)
        self.assertIn(str(self.spec), args)
        self.assertIn("-workers", args)
        self.assertNotIn("--gpu", args)
        self.assertNotIn("--no-gpu", args)

    def test_gpu_mode_and_extra_flags(self) -> None:
        res_on = self._run(SPECULAR_IRONTLA_GPU="on", SPECULAR_IRONTLA_FLAGS="--compact")
        self.assertEqual(res_on.returncode, 0, res_on.stdout + res_on.stderr)
        self.assertEqual(self.args_log.read_text().splitlines()[:2], ["--gpu", "--compact"])

        res_off = self._run(SPECULAR_IRONTLA_GPU="off")
        self.assertEqual(res_off.returncode, 0, res_off.stdout + res_off.stderr)
        self.assertEqual(self.args_log.read_text().splitlines()[0], "--no-gpu")

    def test_propagates_invariant_violation_exit_code(self) -> None:
        result = self._run(FAKE_IRONTLA_EXIT="12")
        self.assertEqual(result.returncode, 12, result.stdout + result.stderr)

    def test_rejects_dumptrace_and_invalid_backend(self) -> None:
        res_dump = self._run(extra_args=["-j", "trace.json"])
        self.assertNotEqual(res_dump.returncode, 0)
        self.assertIn("-dumptrace", res_dump.stderr)

        res_bad = self._run(SPECULAR_TLC_BACKEND="unknown")
        self.assertNotEqual(res_bad.returncode, 0)
        self.assertIn("SPECULAR_TLC_BACKEND", res_bad.stderr)

    def test_missing_binary_reports_installer(self) -> None:
        self.fake_irontla.unlink()
        result = self._run(SPECULAR_IRONTLA_BIN=str(self.root / "missing-irontla"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("install_irontla.sh", result.stderr)


class TestIronTLAValidateAndInstaller(unittest.TestCase):
    def test_validate_uses_irontla_and_passes_json_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_log = root / "seen_json"
            fake = root / "irontla"
            fake.write_text(
                "#!/bin/sh\n"
                f'printf "%s\\n" "$JSON" > "{env_log}"\n'
                'exit "${FAKE_RC:-0}"\n'
            )
            fake.chmod(0o755)
            env = os.environ.copy()
            env["SPECULAR_TLC_BACKEND"] = "irontla"
            env["SPECULAR_IRONTLA_BIN"] = str(fake)
            res = subprocess.run(
                ["bash", str(VALIDATE_SCRIPT), "-p", "1", "-s", "Trace.tla", "-c", "Trace.cfg", "sample.ndjson"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertEqual(env_log.read_text().strip(), "sample.ndjson")
            self.assertIn("1 of 1 trace(s) passed", res.stdout)

    def test_installer_help_has_no_side_effects(self) -> None:
        res = subprocess.run(["bash", str(INSTALL_SCRIPT), "--help"], capture_output=True, text=True, timeout=5, check=False)
        self.assertEqual(res.returncode, 0)
        self.assertIn("IRONTLA_VERSION", res.stdout)


if __name__ == "__main__":
    unittest.main()
