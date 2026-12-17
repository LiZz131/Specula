"""EXPERIMENT ONLY: does a literal mktemp name collide on macOS? Prints, never asserts."""

from __future__ import annotations

import json
import tempfile
import threading
import time
from pathlib import Path

from .harness import CODEX_SH, COPILOT_SH, AdapterCase, AdapterRun

HELP = "--autopilot\n--output-format\n--stream\n--session-id\n--resume"
SID = "11111111-1111-4111-8111-111111111111"
FIXTURE = json.dumps({"type": "result", "sessionId": SID, "exitCode": 0, "usage": {}})


class Exp(AdapterCase):
    def copilot(self, tmp: Path, ready: Path | None = None) -> AdapterRun:
        base = self.sandbox()
        env = {"COPILOT_HELP_TEXT": HELP, "TMPDIR": str(tmp)}
        if ready is not None:
            env.update({"ADAPTER_READY_FILE": str(ready), "ADAPTER_WAIT_SECONDS": "15"})
        return self.run_adapter(
            ["bash", str(COPILOT_SH)],
            [self.with_prompt_file(base), f"--log={base}/out.log", f"--resume-state={base}/resume.json"],
            fake_name="copilot",
            fixture_text=FIXTURE,
            env_extra=env,
            run_dir=base,
        )

    def test_copilot_overlap(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        ready = Path(tempfile.mkdtemp()) / "ready"
        out: dict[str, AdapterRun] = {}
        first = threading.Thread(target=lambda: out.update(a=self.copilot(tmp, ready)))
        first.start()
        while not ready.exists():
            time.sleep(0.05)
        print("TMPDIR during first run:", sorted(p.name for p in tmp.iterdir()))
        second = self.copilot(tmp)
        first.join()
        print("COPILOT OVERLAP first rc", out["a"]["returncode"], "| second rc", second["returncode"])
        print("second stderr:", second["stderr"].strip()[-300:])

    def test_copilot_stale_file(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        (tmp / "specular-copilot-activity-XXXXXX.jsonl").write_text("")
        r = self.copilot(tmp)
        print("COPILOT STALE rc", r["returncode"], "| stderr:", r["stderr"].strip()[-300:])

    def test_codex_stale_file(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        (tmp / "specular-codex-session-XXXXXX.id").write_text("")
        base = self.sandbox()
        fixture = "\n".join(
            [
                json.dumps({"type": "thread.started", "thread_id": SID}),
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "done"}}),
            ]
        )
        r = self.run_adapter(
            ["bash", str(CODEX_SH)],
            [self.with_prompt_file(base), f"--log={base}/out.log", "--max-turns=0"],
            fake_name="codex",
            fixture_text=fixture,
            env_extra={"TMPDIR": str(tmp)},
            run_dir=base,
        )
        print("CODEX STALE rc", r["returncode"], "| stderr:", r["stderr"].strip()[-300:])
