"""Behavior tests for the GitHub Copilot CLI adapter (copilot-cli.sh)."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import time
import unittest
from pathlib import Path

from .harness import (
    COPILOT_SH,
    REPO_ROOT,
    AdapterCase,
    AdapterRun,
)

EVENT_STREAM_COMMAND = [
    sys.executable,
    "-I",
    "-c",
    (
        "import sys; sys.path.insert(0, sys.argv.pop(1)); "
        "from specular.adapters.utils.event_stream import main; "
        "raise SystemExit(main(sys.argv[1:]))"
    ),
    str(REPO_ROOT / "src"),
]


class CopilotAdapter(AdapterCase):
    CMD = ["bash", str(COPILOT_SH)]
    DEFAULT_HELP = "--autopilot"

    def invoke(self, flags: list[str], *, env_extra: dict[str, str] | None = None) -> AdapterRun:
        env = {"COPILOT_HELP_TEXT": self.DEFAULT_HELP}
        env.update(env_extra or {})
        return self.run_adapter(self.CMD, flags, fake_name="copilot", fixture_text="copilot ran\n", env_extra=env)

    def base_flags(self, base: Path) -> list[str]:
        return [self.with_prompt_file(base), f"--log={base}/out.log"]

    @staticmethod
    def seed_usage(base: Path, session_id: str) -> None:
        root = base / ".copilot"
        root.mkdir()
        with sqlite3.connect(root / "session-store.db") as connection:
            connection.execute(
                """
                CREATE TABLE assistant_usage_events (
                    session_id TEXT NOT NULL,
                    model TEXT NOT NULL,
                    copilot_usage_model TEXT,
                    input_tokens INTEGER,
                    output_tokens INTEGER,
                    cache_read_tokens INTEGER,
                    cache_write_tokens INTEGER,
                    reasoning_tokens INTEGER,
                    total_nano_aiu INTEGER,
                    duration_ms INTEGER
                )
                """
            )
            connection.execute(
                "INSERT INTO assistant_usage_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (session_id, "gpt-6-astra", None, 100, 30, 70, 20, 5, 1_200_000_000_000, 400),
            )

    def test_json_stream_collects_usage_by_exact_session_id(self) -> None:
        base = self.sandbox()
        session_id = "10111111-1111-4111-8111-111111111111"
        self.seed_usage(base, session_id)
        fixture = json.dumps({"type": "result", "sessionId": session_id, "exitCode": 0, "usage": {}})
        result = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "SPECULAR_ACTIVITY_LOG": str(base / "out.activity.jsonl"),
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
                "TMPDIR": str(base),
            },
            run_dir=base,
        )

        self.assertEqual(result["returncode"], 0, result["stderr"])
        payload = json.loads((base / "out.usage.json").read_text())
        self.assertEqual(payload["agent"], "copilot-cli")
        self.assertEqual(payload["session_id"], session_id)
        self.assertEqual(payload["usage"]["input_tokens"], 10)
        self.assertEqual(payload["usage"]["cached_input_tokens"], 70)
        self.assertEqual(payload["usage"]["cache_write_input_tokens"], 20)
        self.assertEqual(payload["usage"]["output_tokens"], 30)
        self.assertEqual(payload["usage"]["total_tokens"], 130)
        self.assertEqual(payload["request_count"], 1)
        self.assertEqual(payload["ai_credits"], 1200.0)
        self.assertEqual(payload["total_cost_usd"], 12.0)

    def test_missing_usage_database_writes_unavailable_not_zero(self) -> None:
        base = self.sandbox()
        session_id = "20222222-2222-4222-8222-222222222222"
        fixture = json.dumps({"type": "result", "sessionId": session_id, "exitCode": 0, "usage": {}})
        result = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "SPECULAR_ACTIVITY_LOG": str(base / "out.activity.jsonl"),
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
                "TMPDIR": str(base),
            },
            run_dir=base,
        )

        self.assertEqual(result["returncode"], 0, result["stderr"])
        payload = json.loads((base / "out.usage.json").read_text())
        self.assertFalse(payload["usage_complete"])
        self.assertEqual(payload["usage"], {})
        self.assertIn("database unavailable", payload["usage_warning"])

    def test_usage_write_failure_preserves_exit_status(self) -> None:
        cases = [
            (75, None, 75),
            (76, None, 76),
            (
                9,
                {
                    "errorType": "model_at_capacity",
                    "message": "Selected model is at capacity. Please try again.",
                    "statusCode": 503,
                },
                74,
            ),
            (0, None, 1),
        ]
        for native_rc, error_data, expected_rc in cases:
            with self.subTest(native_rc=native_rc, expected_rc=expected_rc):
                base = self.sandbox()
                session_id = "30333333-3333-4333-8333-333333333333"
                self.seed_usage(base, session_id)
                (base / "out.usage.json").mkdir()
                events = []
                if error_data is not None:
                    events.append(json.dumps({"type": "session.error", "data": error_data}))
                events.append(json.dumps({"type": "result", "sessionId": session_id, "exitCode": int(native_rc != 0)}))
                result = self.run_adapter(
                    self.CMD,
                    self.base_flags(base),
                    fake_name="copilot",
                    fixture_text="\n".join(events),
                    env_extra={
                        "ADAPTER_EXIT_CODE": str(native_rc),
                        "SPECULAR_ACTIVITY_LOG": str(base / "out.activity.jsonl"),
                        "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
                        "TMPDIR": str(base),
                    },
                    run_dir=base,
                )
                self.assertIn("usage write failed", result["stderr"])
                self.assertEqual(result["returncode"], expected_rc, result["stderr"])

    def test_resume_state_captures_result_id_then_uses_fail_closed_resume(self) -> None:
        base = self.sandbox()
        state = base / "resume.json"
        session_id = "11111111-1111-4111-8111-111111111111"
        fixture = json.dumps({"type": "result", "sessionId": session_id, "exitCode": 0, "usage": {}})
        flags = [*self.base_flags(base), f"--resume-state={state}"]
        env = {
            "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream\n--session-id\n--resume",
            "TMPDIR": str(base),
        }

        fresh = self.run_adapter(
            self.CMD,
            flags,
            fake_name="copilot",
            fixture_text=fixture,
            env_extra=env,
            run_dir=base,
        )
        self.assertEqual(fresh["returncode"], 0, fresh["stderr"])
        self.assertNotIn("--session-id", fresh["argv"])
        self.assertNotIn("--resume", fresh["argv"])
        self.assertNotIn("--continue", fresh["argv"])
        self.assertEqual(json.loads(state.read_text())["session_id"], session_id)

        resumed = self.run_adapter(
            self.CMD,
            flags,
            fake_name="copilot",
            fixture_text=fixture,
            env_extra=env,
            run_dir=base,
        )
        self.assertEqual(resumed["returncode"], 0, resumed["stderr"])
        index = resumed["argv"].index("--resume")
        self.assertEqual(resumed["argv"][index + 1], session_id)
        self.assertNotIn("--session-id", resumed["argv"])
        self.assertNotIn("--continue", resumed["argv"])

    def test_result_only_transient_failure_captures_session_before_resume_status(self) -> None:
        base = self.sandbox()
        state = base / "resume.json"
        session_id = "22222222-2222-4222-8222-222222222222"
        fixture = "\n".join(
            [
                json.dumps(
                    {
                        "type": "session.error",
                        "data": {
                            "errorType": "model_at_capacity",
                            "message": "Selected model is at capacity. Please try again.",
                            "statusCode": 503,
                        },
                    }
                ),
                json.dumps({"type": "result", "sessionId": session_id, "exitCode": 1, "usage": {}}),
            ]
        )
        result = self.run_adapter(
            self.CMD,
            [*self.base_flags(base), f"--resume-state={state}"],
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "ADAPTER_EXIT_CODE": "9",
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream\n--session-id\n--resume",
                "TMPDIR": str(base),
            },
            run_dir=base,
        )
        self.assertEqual(result["returncode"], 74, result["stderr"])
        self.assertEqual(json.loads(state.read_text())["session_id"], session_id)

    def test_structured_rate_limit_code_maps_to_retry_status(self) -> None:
        # Copilot classifies limits in errorType/errorCode; the message text
        # alone need not name them.
        base = self.sandbox()
        session_id = "44444444-4444-4444-8444-444444444444"
        fixture = "\n".join(
            [
                json.dumps(
                    {
                        "type": "session.error",
                        "data": {
                            "errorType": "rate_limit",
                            "errorCode": "user_weekly_rate_limited",
                            "message": "Sorry, you have reached your weekly limit. Please try again in 3 hours.",
                        },
                    }
                ),
                json.dumps({"type": "result", "sessionId": session_id, "exitCode": 1, "usage": {}}),
            ]
        )
        result = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "ADAPTER_EXIT_CODE": "1",
                "SPECULAR_ACTIVITY_LOG": str(base / "out.activity.jsonl"),
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
                "TMPDIR": str(base),
            },
            run_dir=base,
        )
        self.assertEqual(result["returncode"], 75, result["stderr"])

    def test_resume_plumbing_environment_is_stripped_before_spawn(self) -> None:
        base = self.sandbox()
        result = self.invoke(
            self.base_flags(base),
            env_extra={
                "SPECULAR_RESUME_STATE": "/ambient/state",
                "SPECULAR_RESUME_MODEL": "ambient-model",
                "SPECULAR_RESUME_EFFORT": "ambient-effort",
            },
        )
        self.assertEqual(result["resumeenv"], "<unset>|<unset>|<unset>")

    def test_resume_only_uses_full_id_never_session_id_or_continue(self) -> None:
        base = self.sandbox()
        state = base / "resume.json"
        session_id = "33333333-3333-4333-8333-333333333333"
        state.write_text(
            json.dumps(
                {
                    "version": 1,
                    "adapter": "copilot-cli",
                    "session_id": session_id,
                    "cwd": str(base),
                    "model": "",
                    "effort": "",
                }
            )
        )
        fixture = "\n".join(
            [
                json.dumps({"type": "session.start", "data": {"sessionId": session_id}}),
                json.dumps({"type": "result", "sessionId": session_id, "exitCode": 0}),
            ]
        )
        result = self.run_adapter(
            self.CMD,
            [*self.base_flags(base), f"--resume-state={state}"],
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream\n--session-id\n--resume",
                "TMPDIR": str(base),
            },
            run_dir=base,
        )
        self.assertEqual(result["returncode"], 0, result["stderr"])
        index = result["argv"].index("--resume")
        self.assertEqual(result["argv"][index + 1], session_id)
        self.assertNotIn("--session-id", result["argv"])
        self.assertNotIn("--continue", result["argv"])

    def test_resume_state_rejects_non_uuid_before_copilot_launch(self) -> None:
        base = self.sandbox()
        state = base / "resume.json"
        state.write_text(
            json.dumps(
                {
                    "version": 1,
                    "adapter": "copilot-cli",
                    "session_id": "session-name-or-prefix",
                    "cwd": str(base),
                    "model": "",
                    "effort": "",
                }
            )
        )
        result = self.run_adapter(
            self.CMD,
            [*self.base_flags(base), f"--resume-state={state}"],
            fake_name="copilot",
            fixture_text="unused",
            env_extra={
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--session-id\n--resume",
            },
            run_dir=base,
        )
        self.assertEqual(result["returncode"], 1)
        self.assertIn("not a full UUID", result["stderr"])
        self.assertEqual(result["argv"], [])

    def test_resume_capability_and_binding_fail_closed_before_copilot_launch(self) -> None:
        cases = [
            ("missing-json", "--autopilot\n--resume", "", "JSON output"),
            ("missing-exact-resume", "--autopilot\n--output-format", "", "exact-session resume"),
            ("legacy-resume-only", "--autopilot\n--output-format\n--resume", "", "1.0.51+"),
            ("session-id-only", "--autopilot\n--output-format\n--session-id", "", "1.0.51+"),
            (
                "binding-mismatch",
                "--autopilot\n--output-format\n--session-id\n--resume",
                "--model=new-model",
                "resume state failed",
            ),
        ]
        for name, help_text, extra_flag, diagnostic in cases:
            with self.subTest(name=name):
                base = self.sandbox()
                state = base / "resume.json"
                state.write_text(
                    json.dumps(
                        {
                            "version": 1,
                            "adapter": "copilot-cli",
                            "session_id": "44444444-4444-4444-8444-444444444444",
                            "cwd": str(base),
                            "model": "old-model" if extra_flag else "",
                            "effort": "",
                        }
                    )
                )
                flags = [*self.base_flags(base)]
                if extra_flag:
                    flags.append(extra_flag)
                flags.append(f"--resume-state={state}")
                result = self.run_adapter(
                    self.CMD,
                    flags,
                    fake_name="copilot",
                    fixture_text="unused",
                    env_extra={"COPILOT_HELP_TEXT": help_text},
                    run_dir=base,
                )
                self.assertEqual(result["returncode"], 1)
                self.assertIn(diagnostic, result["stderr"])
                self.assertEqual(result["argv"], [])

    def test_stream_session_change_is_fail_closed_before_native_rate_limit(self) -> None:
        base = self.sandbox()
        state = base / "resume.json"
        original_id = "55555555-5555-4555-8555-555555555555"
        changed_id = "66666666-6666-4666-8666-666666666666"
        state.write_text(
            json.dumps(
                {
                    "version": 1,
                    "adapter": "copilot-cli",
                    "session_id": original_id,
                    "cwd": str(base),
                    "model": "",
                    "effort": "",
                }
            )
        )
        fixture = "\n".join(
            [
                json.dumps({"type": "session.start", "data": {"sessionId": changed_id}}),
                json.dumps({"type": "session.error", "data": {"statusCode": 429}}),
            ]
        )
        result = self.run_adapter(
            self.CMD,
            [*self.base_flags(base), f"--resume-state={state}"],
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "ADAPTER_EXIT_CODE": "75",
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream\n--session-id\n--resume",
                "TMPDIR": str(base),
            },
            run_dir=base,
        )
        self.assertEqual(result["returncode"], 1, result["stderr"])
        self.assertIn("changed session ID", result["stderr"])
        self.assertEqual(json.loads(state.read_text())["session_id"], original_id)

    def test_command_construction(self) -> None:
        base = self.sandbox()
        r = self.invoke(self.base_flags(base))
        self.assertEqual(r["returncode"], 0)
        # --silent suppresses Copilot's stats footer without hiding provider
        # diagnostics written to stderr.
        self.assertEqual(r["argv"], ["-p", "the prompt", "--allow-all", "--autopilot", "--silent"])

    def test_autopilot_requires_supported_cli(self) -> None:
        base = self.sandbox()
        r = self.invoke(self.base_flags(base), env_extra={"COPILOT_HELP_TEXT": "--allow-all"})
        self.assertEqual(r["returncode"], 1)
        self.assertIn("does not advertise it; upgrade Copilot CLI", r["stderr"])
        self.assertEqual(r["argv"], [])  # help probe only; task was never launched

    def test_model_flag_appended(self) -> None:
        base = self.sandbox()
        r = self.invoke(self.base_flags(base) + ["--model=gpt-5"])
        self.assertEqual(
            r["argv"],
            ["-p", "the prompt", "--allow-all", "--autopilot", "--silent", "--model", "gpt-5"],
        )

    def test_model_from_env(self) -> None:
        base = self.sandbox()
        r = self.invoke(self.base_flags(base), env_extra={"COPILOT_MODEL": "envmodel"})
        self.assertEqual(r["argv"][-2:], ["--model", "envmodel"])
        self.assertEqual(r["modelenv"], "<unset>")

    def test_explicit_empty_model_clears_env(self) -> None:
        base = self.sandbox()
        r = self.invoke(self.base_flags(base) + ["--model="], env_extra={"COPILOT_MODEL": "envmodel"})
        self.assertNotIn("--model", r["argv"])
        self.assertEqual(r["modelenv"], "<unset>")

    def test_max_turns_maps_to_autopilot_continues(self) -> None:
        base = self.sandbox()
        r = self.invoke(self.base_flags(base) + ["--max-turns=4"])
        self.assertEqual(r["argv"][-2:], ["--max-autopilot-continues", "4"])

    def test_max_turns_zero_omits_flag(self) -> None:
        base = self.sandbox()
        r = self.invoke(self.base_flags(base) + ["--max-turns=0"])
        self.assertNotIn("--max-autopilot-continues", r["argv"])

    def test_alias_ignored_and_effort_forwarded(self) -> None:
        base = self.sandbox()
        r = self.invoke(
            self.base_flags(base) + ["--claude-alias=claude", "--effort=high"],
            env_extra={"COPILOT_HELP_TEXT": "  --autopilot\n  --reasoning-effort <level>"},
        )
        self.assertEqual(r["returncode"], 0)
        self.assertEqual(
            r["argv"],
            ["-p", "the prompt", "--allow-all", "--autopilot", "--silent", "--reasoning-effort", "high"],
        )

    def test_effort_alias_fallback(self) -> None:
        base = self.sandbox()
        r = self.invoke(
            self.base_flags(base) + ["--effort=max"],
            env_extra={"COPILOT_HELP_TEXT": "  --autopilot\n  --effort <level>"},
        )
        self.assertEqual(r["returncode"], 0)
        self.assertEqual(r["argv"][-2:], ["--effort", "max"])

    def test_effort_requires_supported_cli(self) -> None:
        base = self.sandbox()
        r = self.invoke(self.base_flags(base) + ["--effort=high"])
        self.assertEqual(r["returncode"], 1)
        self.assertIn("requires Copilot CLI 1.0.4+", r["stderr"])
        self.assertEqual(r["argv"], [])  # help probe only; task was never launched

    def test_explicit_empty_effort_keeps_old_cli_compatible(self) -> None:
        base = self.sandbox()
        r = self.invoke(self.base_flags(base) + ["--effort="])
        self.assertEqual(r["returncode"], 0, r["stderr"])
        self.assertEqual(r["argv"], ["-p", "the prompt", "--allow-all", "--autopilot", "--silent"])

    def test_output_redirected_to_log(self) -> None:
        base = self.sandbox()
        self.invoke(self.base_flags(base))
        self.assertEqual((base / "out.log").read_text(), "copilot ran\n")

    def test_specular_activity_uses_json_stream(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        fixture = "\n".join(
            [
                json.dumps(
                    {
                        "type": "assistant.message",
                        "data": {"content": "Inspecting input handling."},
                    }
                ),
                json.dumps(
                    {
                        "type": "tool.execution_start",
                        "data": {"toolName": "bash", "arguments": {"command": "pwd"}},
                    }
                ),
                json.dumps({"type": "assistant.message", "data": {"content": "done"}}),
                json.dumps({"type": "result", "exitCode": 0}),
            ]
        )
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base) + ["--effort=high"],
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "SPECULAR_ACTIVITY_LOG": str(activity),
                "COPILOT_HELP_TEXT": "--autopilot\n--reasoning-effort\n--output-format\n--stream",
            },
        )
        self.assertEqual(r["returncode"], 0, r["stderr"])
        self.assertIn("--reasoning-effort", r["argv"])
        self.assertEqual(r["argv"][r["argv"].index("--reasoning-effort") + 1], "high")
        self.assertEqual(r["argv"][-4:], ["--output-format", "json", "--stream", "on"])
        self.assertEqual(activity.read_text(), fixture)
        self.assertEqual(
            (base / "out.log").read_text(),
            "Inspecting input handling.\nrunning pwd\ndone\n",
        )

    def test_old_cli_falls_back_to_plain_stream(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text="old copilot completed\n",
            env_extra={"SPECULAR_ACTIVITY_LOG": str(activity), "COPILOT_HELP_TEXT": "--autopilot\n--stream"},
        )
        self.assertEqual(r["returncode"], 0, r["stderr"])
        self.assertNotIn("--output-format", r["argv"])
        self.assertEqual(r["argv"][-2:], ["--stream", "on"])
        self.assertEqual(activity.read_text(), "old copilot completed\n")
        self.assertEqual((base / "out.log").read_text(), "old copilot completed\n")

    def test_old_cli_plain_text_does_not_infer_error_prefixes(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        fixture = "Tests failed before the fix; they pass now.\nAPI Error: 529 overloaded_error\n"
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={"SPECULAR_ACTIVITY_LOG": str(activity), "COPILOT_HELP_TEXT": "--autopilot\n--stream"},
        )
        self.assertEqual(r["returncode"], 0, r["stderr"])
        self.assertEqual((base / "out.log").read_text(), fixture)
        self.assertEqual(activity.read_text(), fixture)

    def test_old_cli_json_shaped_policy_text_is_not_an_error_event(self) -> None:
        fixture = json.dumps(
            {
                "type": "session.error",
                "data": {
                    "errorType": "cyber_policy",
                    "message": "The old run quoted a content policy blocked response.",
                },
            }
        )
        for native_rc in ("0", "9"):
            with self.subTest(native_rc=native_rc):
                base = self.sandbox()
                activity = base / "out.activity.jsonl"
                r = self.run_adapter(
                    self.CMD,
                    self.base_flags(base),
                    fake_name="copilot",
                    fixture_text=fixture,
                    env_extra={
                        "SPECULAR_ACTIVITY_LOG": str(activity),
                        "COPILOT_HELP_TEXT": "--autopilot\n--stream",
                        "ADAPTER_EXIT_CODE": native_rc,
                    },
                )
                self.assertEqual(r["returncode"], int(native_rc), r["stderr"])
                self.assertEqual((base / "out.log").read_text(), fixture + "\n")
                self.assertEqual(activity.read_text(), fixture)

    def test_old_cli_plain_policy_failure_maps_to_shared_status(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        fixture = "HTTP 400: This content was flagged for possible cybersecurity risk.\n"
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "SPECULAR_ACTIVITY_LOG": str(activity),
                "COPILOT_HELP_TEXT": "--autopilot\n--stream",
                "ADAPTER_EXIT_CODE": "9",
            },
        )
        self.assertEqual(r["returncode"], 76, r["stderr"])

    def test_cli_without_stream_support_falls_back_without_new_flags(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text="legacy copilot completed\n",
            env_extra={"SPECULAR_ACTIVITY_LOG": str(activity), "COPILOT_HELP_TEXT": "--autopilot"},
        )
        self.assertEqual(r["returncode"], 0, r["stderr"])
        self.assertNotIn("--output-format", r["argv"])
        self.assertNotIn("--stream", r["argv"])
        self.assertEqual(activity.read_text(), "legacy copilot completed\n")
        self.assertEqual((base / "out.log").read_text(), "legacy copilot completed\n")

    def test_plain_stream_updates_raw_activity_before_a_newline(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        log = base / "out.log"
        proc = subprocess.Popen(
            [*EVENT_STREAM_COMMAND, "copilot", str(activity), str(log)],
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            self.assertIsNotNone(proc.stdin)
            assert proc.stdin is not None
            proc.stdin.write(b"partial token")
            proc.stdin.flush()

            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if activity.is_file() and activity.read_bytes() == b"partial token":
                    break
                time.sleep(0.01)
            self.assertEqual(activity.read_bytes(), b"partial token")

            proc.stdin.write(b" final\n")
            proc.stdin.close()
            self.assertEqual(proc.wait(timeout=2), 0)
            self.assertEqual(activity.read_bytes(), b"partial token final\n")
            self.assertEqual(log.read_text(), "partial token final\n")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def test_session_error_is_logged_but_cli_owns_status(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        fixture = "\n".join(
            [
                json.dumps(
                    {
                        "type": "session.error",
                        "data": {
                            "errorType": "rate_limit\u001b[2J",
                            "message": "quota\u001b]0;spoof\u0007 exhausted",
                            "statusCode": 429,
                        },
                    }
                ),
                json.dumps({"type": "assistant.message", "data": {"content": "recovered"}}),
                json.dumps({"type": "result", "exitCode": 0}),
            ]
        )
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "SPECULAR_ACTIVITY_LOG": str(activity),
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
            },
        )
        self.assertEqual(r["returncode"], 0, r["stderr"])
        self.assertEqual(
            (base / "out.log").read_text(),
            "adapter error: rate_limit / HTTP 429: quota exhausted\nrecovered\n",
        )

    def test_cli_failure_is_preserved_with_session_error(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        fixture = json.dumps({"type": "session.error", "data": {"message": "fatal"}})
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "SPECULAR_ACTIVITY_LOG": str(activity),
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
                "ADAPTER_EXIT_CODE": "9",
            },
        )
        self.assertEqual(r["returncode"], 9, r["stderr"])

    def test_policy_session_error_overrides_native_failure(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        fixture = json.dumps(
            {
                "type": "session.error",
                "data": {
                    "errorType": "cyber_policy",
                    "message": "This content was flagged for possible cybersecurity risk.",
                    "statusCode": 400,
                },
            }
        )
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "SPECULAR_ACTIVITY_LOG": str(activity),
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
                "ADAPTER_EXIT_CODE": "9",
            },
        )
        self.assertEqual(r["returncode"], 76, r["stderr"])

    def test_transient_session_error_maps_to_resume_status(self) -> None:
        fixture = json.dumps(
            {
                "type": "session.error",
                "data": {
                    "errorType": "model_at_capacity",
                    "message": "Selected model is at capacity. Please try again.",
                    "statusCode": 503,
                },
            }
        )
        for native_rc, expected in (("0", 74), ("9", 74), ("75", 75), ("76", 76)):
            with self.subTest(native_rc=native_rc):
                base = self.sandbox()
                activity = base / "out.activity.jsonl"
                r = self.run_adapter(
                    self.CMD,
                    self.base_flags(base),
                    fake_name="copilot",
                    fixture_text=fixture,
                    env_extra={
                        "SPECULAR_ACTIVITY_LOG": str(activity),
                        "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
                        "ADAPTER_EXIT_CODE": native_rc,
                    },
                )
                self.assertEqual(r["returncode"], expected, r["stderr"])

    def test_native_retry_statuses_are_not_passed_through(self) -> None:
        stream = json.dumps({"type": "session.start", "data": {"sessionId": "session-1"}})
        for native_rc in ("72", "74"):
            for streaming in (False, True):
                with self.subTest(native_rc=native_rc, streaming=streaming):
                    base = self.sandbox()
                    env_extra = {"ADAPTER_EXIT_CODE": native_rc}
                    if streaming:
                        env_extra["SPECULAR_ACTIVITY_LOG"] = str(base / "out.activity.jsonl")
                        env_extra["COPILOT_HELP_TEXT"] = "--autopilot\n--output-format\n--stream"
                        r = self.run_adapter(
                            self.CMD,
                            self.base_flags(base),
                            fake_name="copilot",
                            fixture_text=stream,
                            env_extra=env_extra,
                        )
                    else:
                        r = self.invoke(self.base_flags(base), env_extra=env_extra)
                    self.assertEqual(r["returncode"], 1, r["stderr"])

    def test_json_stream_plain_policy_diagnostic_uses_failed_cli_status(self) -> None:
        fixture = "\n".join(
            [
                json.dumps({"type": "session.start", "data": {"sessionId": "session-1"}}),
                "HTTP 400: This content was flagged for possible cybersecurity risk.",
            ]
        )
        for native_rc, expected in (("9", 76), ("75", 75), ("0", 0)):
            with self.subTest(native_rc=native_rc):
                base = self.sandbox()
                activity = base / "out.activity.jsonl"
                r = self.run_adapter(
                    self.CMD,
                    self.base_flags(base),
                    fake_name="copilot",
                    fixture_text=fixture,
                    env_extra={
                        "SPECULAR_ACTIVITY_LOG": str(activity),
                        "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
                        "ADAPTER_EXIT_CODE": native_rc,
                    },
                )
                self.assertEqual(r["returncode"], expected, r["stderr"])

    def test_json_stream_plain_transient_diagnostic_uses_failed_cli_status(self) -> None:
        fixture = "\n".join(
            [
                json.dumps({"type": "session.start", "data": {"sessionId": "session-1"}}),
                "Selected model is at capacity. Please try again.",
            ]
        )
        for native_rc, expected in (("9", 74), ("75", 75), ("76", 76), ("0", 0)):
            with self.subTest(native_rc=native_rc):
                base = self.sandbox()
                activity = base / "out.activity.jsonl"
                r = self.run_adapter(
                    self.CMD,
                    self.base_flags(base),
                    fake_name="copilot",
                    fixture_text=fixture,
                    env_extra={
                        "SPECULAR_ACTIVITY_LOG": str(activity),
                        "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
                        "ADAPTER_EXIT_CODE": native_rc,
                    },
                )
                self.assertEqual(r["returncode"], expected, r["stderr"])

    def test_nonstream_transient_failure_uses_failed_log_fallback(self) -> None:
        base = self.sandbox()
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text="Selected model is at capacity. Please try again.\n",
            env_extra={
                "COPILOT_HELP_TEXT": "--autopilot",
                "ADAPTER_EXIT_CODE": "9",
            },
        )
        self.assertEqual(r["returncode"], 74, r["stderr"])

    def test_nonstream_typeerror_fetch_failure_uses_failed_log_fallback(self) -> None:
        base = self.sandbox()
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text="TypeError: fetch failed\n",
            env_extra={
                "COPILOT_HELP_TEXT": "--autopilot",
                "ADAPTER_EXIT_CODE": "9",
            },
        )
        self.assertEqual(r["returncode"], 74, r["stderr"])

    def test_old_stream_transient_failure_uses_failed_log_fallback(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text="Selected model is at capacity. Please try again.\n",
            env_extra={
                "SPECULAR_ACTIVITY_LOG": str(activity),
                "COPILOT_HELP_TEXT": "--autopilot\n--stream",
                "ADAPTER_EXIT_CODE": "9",
            },
        )
        self.assertEqual(r["returncode"], 74, r["stderr"])

    def test_successful_stream_terminal_suppresses_later_plain_policy_diagnostic(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        fixture = "\n".join(
            [
                json.dumps({"type": "result", "exitCode": 0}),
                "HTTP 400: This content was flagged for possible cybersecurity risk.",
            ]
        )
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "SPECULAR_ACTIVITY_LOG": str(activity),
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
                "ADAPTER_EXIT_CODE": "9",
            },
        )
        self.assertEqual(r["returncode"], 9, r["stderr"])

    def test_policy_session_error_followed_by_success_result_is_recovered(self) -> None:
        base = self.sandbox()
        activity = base / "out.activity.jsonl"
        fixture = "\n".join(
            [
                json.dumps(
                    {
                        "type": "session.error",
                        "data": {"errorType": "cyber_policy", "message": "content policy blocked response"},
                    }
                ),
                json.dumps({"type": "assistant.message", "data": {"content": "recovered"}}),
                json.dumps({"type": "result", "exitCode": 0}),
            ]
        )
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text=fixture,
            env_extra={
                "SPECULAR_ACTIVITY_LOG": str(activity),
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
            },
        )
        self.assertEqual(r["returncode"], 0, r["stderr"])

    def test_progress_off_failed_policy_diagnostic_exits_shared_status(self) -> None:
        base = self.sandbox()
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text="HTTP 400: output blocked by content filtering policy\n",
            env_extra={"COPILOT_HELP_TEXT": "--autopilot", "ADAPTER_EXIT_CODE": "9"},
        )
        self.assertEqual(r["returncode"], 76, r["stderr"])
        self.assertIn("--silent", r["argv"])

    def test_progress_off_successful_policy_quote_remains_success(self) -> None:
        base = self.sandbox()
        r = self.run_adapter(
            self.CMD,
            self.base_flags(base),
            fake_name="copilot",
            fixture_text="The old log said output blocked by content filtering policy.\n",
            env_extra={"COPILOT_HELP_TEXT": "--autopilot"},
        )
        self.assertEqual(r["returncode"], 0, r["stderr"])

    def test_text_transcript_quote_before_id_line_is_not_a_policy_block(self) -> None:
        # Copilot's text-mode log is the agent transcript, so a trailing ID
        # line is not a CLI trailer to look past (unlike Claude Code's).
        transcripts = (
            "The earlier run said: This content was flagged for possible cybersecurity risk.\nRequest ID: req_1\n",
            "The earlier run said: Opus 4.8's safeguards flagged this message.\nRequest ID: req_1\n",
        )
        for transcript in transcripts:
            for streaming in (False, True):
                with self.subTest(transcript=transcript, streaming=streaming):
                    base = self.sandbox()
                    env_extra = {"COPILOT_HELP_TEXT": "--autopilot", "ADAPTER_EXIT_CODE": "9"}
                    if streaming:
                        env_extra["SPECULAR_ACTIVITY_LOG"] = str(base / "out.activity.jsonl")
                        env_extra["COPILOT_HELP_TEXT"] = "--autopilot\n--stream"
                    r = self.run_adapter(
                        self.CMD,
                        self.base_flags(base),
                        fake_name="copilot",
                        fixture_text=transcript,
                        env_extra=env_extra,
                        run_dir=base,
                    )
                    self.assertEqual(r["returncode"], 9, r["stderr"])

    @unittest.skipUnless(Path("/dev/full").exists(), "requires /dev/full")
    def test_readable_log_failure_keeps_raw_stream_and_fails_adapter(self) -> None:
        for cli_rc, expected in (("0", 1), ("9", 9)):
            with self.subTest(cli_rc=cli_rc):
                base = self.sandbox()
                log = base / "out.log"
                log.symlink_to("/dev/full")
                activity = base / "out.activity.jsonl"
                first = json.dumps({"type": "assistant.message", "data": {"content": "first"}})
                final = json.dumps({"type": "assistant.message", "data": {"content": "final"}})
                fixture = "\n".join([first, final])
                r = self.run_adapter(
                    self.CMD,
                    [self.with_prompt_file(base), f"--log={log}"],
                    fake_name="copilot",
                    fixture_text=fixture,
                    env_extra={
                        "SPECULAR_ACTIVITY_LOG": str(activity),
                        "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
                        "ADAPTER_EXIT_CODE": cli_rc,
                    },
                )
                self.assertEqual(r["returncode"], expected, r["stderr"])
                self.assertIn("readable log", r["stderr"])
                self.assertEqual(activity.read_text(), fixture)

    def test_raw_activity_failure_drains_cli_without_failing_adapter(self) -> None:
        base = self.sandbox()
        activity = base / "bad-activity"
        activity.mkdir()
        log = base / "out.log"
        final = json.dumps({"type": "assistant.message", "data": {"content": "final"}})
        r = self.run_adapter(
            self.CMD,
            [self.with_prompt_file(base), f"--log={log}"],
            fake_name="copilot",
            fixture_text=final,
            env_extra={
                "SPECULAR_ACTIVITY_LOG": str(activity),
                "COPILOT_HELP_TEXT": "--autopilot\n--output-format\n--stream",
            },
        )
        self.assertEqual(r["returncode"], 0, r["stderr"])
        self.assertIn("activity log", r["stderr"])
        self.assertEqual(log.read_text(), "final\n")

    def test_log_required(self) -> None:
        base = self.sandbox()
        r = self.invoke([self.with_prompt_file(base)])
        self.assertEqual(r["returncode"], 1)
        self.assertIn("--log is required", r["stderr"])

    def test_prompt_xor_prompt_file(self) -> None:
        base = self.sandbox()
        r = self.invoke(["--prompt=x", self.with_prompt_file(base), f"--log={base}/out.log"])
        self.assertEqual(r["returncode"], 1)
        self.assertIn("mutually exclusive", r["stderr"])

    def test_unknown_option(self) -> None:
        base = self.sandbox()
        r = self.invoke(self.base_flags(base) + ["--bogus"])
        self.assertEqual(r["returncode"], 1)
        self.assertIn("unknown option", r["stderr"])

    def test_oversized_prompt_rejected(self) -> None:
        # copilot takes the prompt only as an argv argument (no stdin/prompt-file
        # input into the CLI), so a prompt over MAX_ARG_STRLEN is rejected up front
        # rather than sent to exec, where it would fail with E2BIG and no output.
        base = self.sandbox()
        log = base / "out.log"
        log.write_text("stale output\n")
        r = self.invoke([self.with_prompt_file(base, "x" * 130000), f"--log={base}/out.log"])
        self.assertEqual(r["returncode"], 1)
        self.assertIn("the copilot CLI accepts", r["stderr"])
        self.assertEqual(r["argv"], [])  # copilot was never invoked
        self.assertEqual(log.read_text(), r["stderr"])
        self.assertNotIn("stale output", log.read_text())

    def test_help(self) -> None:
        r = self.invoke(["--help"])
        self.assertEqual(r["returncode"], 0)
        self.assertIn("Adapter: copilot-cli", r["stdout"])
