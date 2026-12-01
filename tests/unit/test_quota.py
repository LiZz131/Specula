"""Per-agent quota checks (quota.QUOTA_CHECKS) and the call sites that use them."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from specular import phaselib, quota
from specular import pipelinelib as pl
from specular import schedulerlib as sl

AGENT = "agent-under-test"  # registered with a fake check where a test needs one
UNCHECKED = "agent-without-check"  # never registered
SHORT, LONG = "50", "90"


def window(used: float, *, minutes: int | None = 60, resets_in: float | None = None) -> quota.QuotaWindow:
    resets_at = "" if resets_in is None else datetime.fromtimestamp(time.time() + resets_in, timezone.utc).isoformat()
    return quota.QuotaWindow("w", used, minutes, resets_at)


def fake_check(*statuses: quota.QuotaStatus) -> mock.Mock:
    return mock.Mock(side_effect=list(statuses)) if statuses else mock.Mock(return_value=quota.QuotaStatus())


def wait(agent: str, sleeps: list[float], logs: list[str], **kwargs: object) -> None:
    quota.wait_for_quota(
        usage_script="/nonexistent/usage.sh",
        q5=SHORT,
        q7=LONG,
        max_waits="3",
        claude_alias="claude",
        sleep_fn=sleeps.append,
        log_fn=logs.append,
        agent=agent,
        **kwargs,  # type: ignore[arg-type]
    )


class TestOverWindows(unittest.TestCase):
    def test_threshold_follows_the_window_length(self) -> None:
        used = (float(SHORT) + float(LONG)) / 2  # over the short threshold only
        limit = quota.SHORT_WINDOW_MAX_MINUTES
        status = quota.QuotaStatus(
            windows=(window(used, minutes=limit), window(used, minutes=limit + 1), window(used, minutes=None))
        )
        self.assertEqual(quota.over_windows(status, SHORT, LONG), [(status.windows[0], SHORT)])


class TestWaitForQuota(unittest.TestCase):
    def test_a_registered_agent_is_gated_by_its_own_check(self) -> None:
        over = window(float(SHORT) + 1)
        check = fake_check(quota.QuotaStatus(windows=(over,)), quota.QuotaStatus(windows=(window(0),)))
        sleeps: list[float] = []
        logs: list[str] = []
        with mock.patch.dict(quota.QUOTA_CHECKS, {AGENT: check}):
            wait(AGENT, sleeps, logs, model="model-under-test")
        self.assertEqual(check.call_count, 2)
        self.assertEqual(check.call_args.args[0].model, "model-under-test")
        self.assertEqual(len(sleeps), 1)
        self.assertIn(quota.describe(over, SHORT), logs[0])

    def test_a_reset_past_the_wait_limit_is_reported_not_waited_for(self) -> None:
        over = window(float(SHORT) + 1, resets_in=quota.MAX_QUOTA_WAIT_SECONDS + 3600)
        sleeps: list[float] = []
        logs: list[str] = []
        with (
            mock.patch.dict(quota.QUOTA_CHECKS, {AGENT: fake_check(quota.QuotaStatus(windows=(over,)))}),
            self.assertRaises(SystemExit),
        ):
            wait(AGENT, sleeps, logs)
        self.assertEqual(sleeps, [])
        self.assertIn(f"{AGENT} is over quota: {quota.describe(over, SHORT)}", logs[0])

    def test_an_agent_without_a_check_waits_only_after_a_rate_limit(self) -> None:
        sleeps: list[float] = []
        logs: list[str] = []
        wait(UNCHECKED, sleeps, logs)
        self.assertEqual((sleeps, logs), ([], []))
        wait(UNCHECKED, sleeps, logs, reactive=True)
        self.assertEqual(sleeps, [quota.RATE_LIMIT_FALLBACK_SECONDS])
        self.assertIn(quota.no_check_reason(UNCHECKED), logs[0])


class TestThresholdAliases(unittest.TestCase):
    def test_thresholds_can_be_named_by_window_length(self) -> None:
        s = sl.Scheduler()
        self.assertIsNone(s.parse_args(["--threshold-short", SHORT, "--threshold-long", LONG]))
        self.assertEqual((s.threshold, s.threshold_7day), (SHORT, LONG))

        env = {"QUOTA_5H": "1", "QUOTA_7D": "2", "QUOTA_SHORT": SHORT, "QUOTA_LONG": LONG}
        with mock.patch.dict(os.environ, env):
            p = pl.Pipeline()
        self.assertEqual((p.quota_5h, p.quota_7d), (SHORT, LONG))


class TestCallSites(unittest.TestCase):
    def test_pipeline_phase_gate_uses_the_phase_agents_check(self) -> None:
        p = pl.Pipeline()
        self.assertIsNone(p.parse_args(["--agent=codex", "t|g|l|r"]))
        agent = p._agent_selection("analyze").agent
        with mock.patch.object(p, "wait_for_quota") as waited:
            with mock.patch.dict(quota.QUOTA_CHECKS, clear=True):
                p.wait_for_phase_quota("analyze")
            waited.assert_not_called()
            with mock.patch.dict(quota.QUOTA_CHECKS, {agent: fake_check()}):
                p.wait_for_phase_quota("analyze")
        self.assertEqual(waited.call_args.kwargs["agent"], agent)

    def test_rate_limit_wait_uses_a_registered_agents_check(self) -> None:
        phase = phaselib.Phase()
        phase._rate_limit_agent = AGENT
        with (
            mock.patch.dict(quota.QUOTA_CHECKS, {AGENT: fake_check()}),
            mock.patch.object(quota, "wait_for_quota") as waited,
            mock.patch("specular.phaselib.time.sleep") as sleep,
        ):
            phase._wait_for_rate_limit()
        self.assertEqual(waited.call_args.kwargs["agent"], AGENT)
        self.assertTrue(waited.call_args.kwargs["reactive"])
        sleep.assert_not_called()

    def test_scheduler_checks_and_reports_every_agent_a_task_runs(self) -> None:
        over = window(float(LONG) + 1, minutes=None, resets_in=3600)
        checks = {AGENT: fake_check(quota.QuotaStatus(windows=(over,))), "other-agent": fake_check()}
        with tempfile.TemporaryDirectory() as tmp:
            s = sl.Scheduler()
            s.log_dir = tmp
            s.log = lambda msg: None  # type: ignore[method-assign]
            s.threshold, s.threshold_7day = SHORT, LONG
            s.task_flags = [f"--agent={AGENT}"]
            with mock.patch.dict(quota.QUOTA_CHECKS, checks):
                self.assertEqual(s.quota_agents(0), [AGENT])
                self.assertFalse(s.check_usage(list(checks)))
            self.assertEqual((Path(tmp) / ".reset_at").read_text(), over.resets_at)
        self.assertEqual(s.over_report, f"{AGENT} {quota.describe(over, LONG)}")
        for check in checks.values():
            check.assert_called_once()


def cursor_body(**overrides: object) -> dict[str, object]:
    start = 1_000_000_000_000  # milliseconds
    body: dict[str, object] = {
        "billingCycleStart": str(start),
        "billingCycleEnd": str(start + 30 * 24 * 60 * 60 * 1000),
        "planUsage": {"autoPercentUsed": 10.0, "apiPercentUsed": 20.0},
        "autoBucketModels": ["default", "model-in-auto-pool"],
    }
    return {**body, **overrides}


class TestCursorQuota(unittest.TestCase):
    def pool(self, model: str | None, cursor_model: str = "") -> str:
        with mock.patch.dict(os.environ, {"CURSOR_MODEL": cursor_model}):
            windows = quota.cursor_windows(json.dumps(cursor_body()).encode(), model)
        assert windows is not None and len(windows) == 1
        return windows[0].name

    def test_the_model_picks_the_pool(self) -> None:
        self.assertEqual(self.pool("model-in-auto-pool"), "cursor-auto")
        self.assertEqual(self.pool("auto"), "cursor-auto")  # the CLI's name for "default"
        self.assertEqual(self.pool(None), "cursor-auto")  # no model: the CLI default
        self.assertEqual(self.pool("named-model"), "cursor-api")
        self.assertEqual(self.pool(None, cursor_model="named-model"), "cursor-api")

    def test_the_billing_cycle_is_the_window(self) -> None:
        body = cursor_body()
        windows = quota.cursor_windows(json.dumps(body).encode(), "named-model")
        assert windows is not None
        start, end = int(str(body["billingCycleStart"])), int(str(body["billingCycleEnd"]))
        self.assertEqual(windows[0].used_percent, body["planUsage"]["apiPercentUsed"])  # type: ignore[index]
        self.assertEqual(windows[0].window_minutes, (end - start) // 60_000)
        self.assertEqual(datetime.fromisoformat(windows[0].resets_at).timestamp(), end / 1000)

    def test_bad_responses_are_parse_failures(self) -> None:
        bodies = [b"not json", cursor_body(planUsage=None), cursor_body(planUsage={"autoPercentUsed": None})]
        for body in bodies:
            with self.subTest(body=body):
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.assertIsNone(quota.cursor_windows(raw, "model-in-auto-pool"))

    def test_the_cli_login_is_sent_only_to_cursor(self) -> None:
        query = quota.QuotaQuery(usage_script=Path("/nonexistent"))
        with tempfile.TemporaryDirectory() as home, mock.patch.object(Path, "home", return_value=Path(home)):
            self.assertEqual(quota.cursor_quota(query).error, "unavailable")  # not logged in

            auth = Path(home) / ".config" / "cursor" / "auth.json"
            auth.parent.mkdir(parents=True)
            auth.write_text(json.dumps({"accessToken": "token"}))
            response = mock.MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps(cursor_body()).encode()
            with mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
                self.assertEqual(quota.cursor_quota(query).error, "")
            request = urlopen.call_args.args[0]
            self.assertEqual(
                (request.full_url, request.get_header("Authorization")), (quota.CURSOR_USAGE_URL, "Bearer token")
            )

            with mock.patch("urllib.request.urlopen", side_effect=OSError):
                self.assertEqual(quota.cursor_quota(query).error, "fetch")
