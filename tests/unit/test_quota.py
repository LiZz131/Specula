"""Per-agent quota checks (an agent spec's quota query) and the call sites that use them."""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import time
import unittest
from collections.abc import Iterator, Mapping
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from specular import phaselib, quota
from specular import pipelinelib as pl
from specular import schedulerlib as sl
from specular.adapters.agents import AGENTS, AgentQuota, AgentSpec, AgentTraits

AGENT = "agent-under-test"  # registered with a fake check where a test needs one
UNCHECKED = "agent-without-check"  # never registered
SHORT, LONG = "50", "90"


def window(used: float, *, minutes: int | None = 60, resets_in: float | None = None) -> quota.QuotaWindow:
    resets_at = "" if resets_in is None else datetime.fromtimestamp(time.time() + resets_in, timezone.utc).isoformat()
    return quota.QuotaWindow("w", used, minutes, resets_at)


def fake_check(*statuses: quota.QuotaStatus) -> mock.Mock:
    return mock.Mock(side_effect=list(statuses)) if statuses else mock.Mock(return_value=quota.QuotaStatus())


def registered(
    checks: Mapping[str, quota.QuotaCheck], *, model_dependent: bool = False, clear: bool = False
) -> mock._patch[object]:
    """Patch the registry quota.py reads so each named agent has its check."""
    agents: dict[str, AgentSpec] = {} if clear else dict(AGENTS)
    for name, check in checks.items():
        agent_quota = AgentQuota(check=check, raw_output_file=f".usage-{name}.json", model_dependent=model_dependent)
        agents[name] = AgentSpec(name=name, traits=AgentTraits(quota_query=True), quota=agent_quota)
    return mock.patch.object(quota, "AGENTS", agents)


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


class Sched(sl.Scheduler):
    """A scheduler that records its log and the tasks it starts, and never sleeps."""

    def __init__(self, log_dir: str, *task_flags: str) -> None:
        super().__init__()
        self.log_dir = log_dir
        self.task_flags = list(task_flags)
        self.task_targets = [f"t{i}|g|l|r" for i in range(len(task_flags))]
        self.lines: list[str] = []
        self.started: list[int] = []

    def log(self, msg: str) -> None:
        self.lines.append(msg)

    def _sleep(self, secs: int) -> None:
        pass

    def run_task(self, idx: int) -> None:
        self.started.append(idx)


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
        with registered({AGENT: check}):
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
            registered({AGENT: fake_check(quota.QuotaStatus(windows=(over,)))}),
            self.assertRaises(SystemExit),
        ):
            wait(AGENT, sleeps, logs)
        self.assertEqual(sleeps, [])
        self.assertIn(f"{AGENT} is over quota: {quota.describe(over, SHORT)}", logs[0])

    def test_a_check_that_raises_leaves_the_usage_unknown(self) -> None:
        sleeps: list[float] = []
        logs: list[str] = []
        with registered({AGENT: mock.Mock(side_effect=RuntimeError)}):
            wait(AGENT, sleeps, logs)
        self.assertEqual((sleeps, logs), ([], ["WARN: usage fetch failed, proceeding"]))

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
            with registered({}, clear=True):
                p.wait_for_phase_quota("analyze")
            waited.assert_not_called()
            with registered({agent: fake_check()}):
                p.wait_for_phase_quota("analyze")
        self.assertEqual(waited.call_args.kwargs["agent"], agent)

    def test_rate_limit_wait_uses_a_registered_agents_check(self) -> None:
        phase = phaselib.Phase()
        phase._rate_limit_agent = AGENT
        with (
            registered({AGENT: fake_check()}),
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
            with registered(checks):
                self.assertEqual(s.quota_agents(0), [AGENT])
                self.assertFalse(s.check_usage(list(checks)))
            self.assertEqual((Path(tmp) / ".reset_at").read_text(), over.resets_at)
        self.assertEqual(s.over_report, f"{AGENT} {quota.describe(over, LONG)}")
        for check in checks.values():
            check.assert_called_once()

    def test_scheduler_proceeds_when_a_check_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            s = Sched(tmp)
            with registered({AGENT: mock.Mock(side_effect=RuntimeError)}):
                self.assertTrue(s.check_usage([AGENT]))
        self.assertEqual(s.lines, [f"WARN: usage fetch failed for {AGENT}"])

    def test_scheduler_asks_a_check_once_unless_it_depends_on_the_model(self) -> None:
        models = {AGENT: {"model-a", "model-b"}}
        check = fake_check()
        with tempfile.TemporaryDirectory() as tmp, registered({AGENT: check}):
            s = Sched(tmp)
            self.assertTrue(s.check_usage([AGENT], models))
            self.assertEqual([call.args[0].model for call in check.call_args_list], [None])
            check.reset_mock()
            with registered({AGENT: check}, model_dependent=True):
                self.assertTrue(s.check_usage([AGENT], models))
            self.assertEqual([call.args[0].model for call in check.call_args_list], ["model-a", "model-b"])

    def test_scheduler_gives_a_model_dependent_check_the_models_of_each_task(self) -> None:
        check = fake_check()
        profiles = {
            "a": {"agent": AGENT, "model": "model-a"},
            "b": {"agent": AGENT, "model": "model-b"},
            "c": {"agent": AGENT},
        }
        routing = {
            "version": 1,
            "default_profile": "a",
            "profiles": profiles,
            "phases": {"analyze": "b", "confirm": "c"},
        }
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(os.environ, {"SPECULAR_MODEL": "model-from-env"}),
            registered({AGENT: check}, model_dependent=True, clear=True),
        ):
            config = Path(tmp) / "agents.json"
            config.write_text(json.dumps(routing))
            s = Sched(tmp, f"--agent={AGENT} --model=model-a", f"--agent={AGENT}", f"--agent-config={config}")
            s.main_loop()
        self.assertEqual(sorted(s.started), [0, 1, 2])
        self.assertEqual(
            [call.args[0].model for call in check.call_args_list],
            ["model-a", "model-from-env", "model-a", "model-b", "model-from-env"],
        )


class TestRegisteredAgents(unittest.TestCase):
    """The quota facts of the real agents, as users and the log directory see them."""

    def test_claude_code_and_opted_in_cursor_have_a_check(self) -> None:
        names = ("agy", "claude-code", "codex", "copilot-cli", "cursor-cli", "opencode", "pi")
        with mock.patch.dict(os.environ, {"SPECULAR_CURSOR_QUOTA": "1"}):
            checked = {name for name in names if quota.check_for_agent(name) is not None}
        self.assertEqual(checked, {"claude-code", "cursor-cli"})

    def test_reasons_for_agents_without_a_check(self) -> None:
        expected = {
            "codex": "codex app-server reports ChatGPT-plan limits (account/rateLimits/read), not wired up yet",
            "agy": "agy -p /usage reports remaining quota, not wired up yet",
            "copilot-cli": "Copilot has no documented query for remaining quota",
            "opencode": "usage depends on the provider OpenCode is configured with",
            "pi": "pi has no usage query",
            "cursor-cli": "off unless SPECULAR_CURSOR_QUOTA=1",
            "claude": "no usage query is known for this agent",  # an alternate name is not an agent name
            "new-agent": "no usage query is known for this agent",
        }
        for agent, reason in expected.items():
            with self.subTest(agent=agent):
                self.assertEqual(quota.no_check_reason(agent), reason)

    def test_scheduler_keeps_cursors_raw_answer_per_model(self) -> None:
        with cursor_home(), tempfile.TemporaryDirectory() as tmp:  # not logged in: no request is made
            os.environ["SPECULAR_CURSOR_QUOTA"] = "1"
            s = Sched(tmp)
            self.assertTrue(s.check_usage(["cursor-cli"], {"cursor-cli": {"model-a", "model-b"}}))
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), [".usage-cursor-cli.json"])
        self.assertEqual(s.lines, ["WARN: usage fetch failed for cursor-cli"] * 2)

    def test_scheduler_asks_claude_code_once_and_keeps_its_old_file_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sl, "EXP_DIR", Path(tmp)):
            s = Sched(tmp)  # no usage.sh: the check is unavailable
            self.assertTrue(s.check_usage(["claude-code"], {"claude-code": {"model-a", "model-b"}}))
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), [".usage.json"])
        self.assertEqual(s.lines, ["WARN: usage fetch failed for claude-code"])


def cursor_body(**overrides: object) -> dict[str, object]:
    start = 1_000_000_000_000  # milliseconds
    body: dict[str, object] = {
        "billingCycleStart": str(start),
        "billingCycleEnd": str(start + 30 * 24 * 60 * 60 * 1000),
        "planUsage": {"autoPercentUsed": 10.0, "apiPercentUsed": 20.0},
        "autoBucketModels": ["default", "model-in-auto-pool"],
    }
    return {**body, **overrides}


@contextlib.contextmanager
def cursor_home() -> Iterator[Path]:
    """A home directory, with no other Cursor account named in the environment."""
    with (
        tempfile.TemporaryDirectory() as home,
        mock.patch.object(Path, "home", return_value=Path(home)),
        mock.patch.dict(os.environ),
    ):
        for var in ("CURSOR_API_KEY", "CURSOR_CONFIG_DIR"):
            os.environ.pop(var, None)
        yield Path(home)


def cursor_login(home: Path) -> None:
    auth = home / ".config" / "cursor" / "auth.json"
    auth.parent.mkdir(parents=True)
    auth.write_text(json.dumps({"accessToken": "token"}))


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
        with cursor_home() as home:
            self.assertEqual(quota.cursor_quota(query).error, "unavailable")  # not logged in

            cursor_login(home)
            response = mock.MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps(cursor_body()).encode()
            with mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
                self.assertEqual(quota.cursor_quota(query).error, "")
            request = urlopen.call_args.args[0]
            self.assertEqual(
                (request.full_url, request.get_header("Authorization")), (quota.CURSOR_USAGE_URL, "Bearer token")
            )
            self.assertNotIn("Authorization", request.headers)  # not repeated to the target of a redirect

            with mock.patch("urllib.request.urlopen", side_effect=OSError):
                self.assertEqual(quota.cursor_quota(query).error, "fetch")

    def test_a_run_that_may_use_another_account_is_not_checked(self) -> None:
        query = quota.QuotaQuery(usage_script=Path("/nonexistent"))
        for var in ("CURSOR_API_KEY", "CURSOR_CONFIG_DIR"):
            with self.subTest(var=var), cursor_home() as home, mock.patch("urllib.request.urlopen") as urlopen:
                cursor_login(home)
                os.environ[var] = "set"
                self.assertEqual(quota.cursor_quota(query).error, "unavailable")
                urlopen.assert_not_called()

    def test_the_check_runs_only_when_opted_in(self) -> None:
        with mock.patch.dict(os.environ):
            os.environ.pop("SPECULAR_CURSOR_QUOTA", None)
            self.assertIsNone(quota.check_for_agent("cursor-cli"))
            self.assertIn("SPECULAR_CURSOR_QUOTA", quota.no_check_reason("cursor-cli"))
            os.environ["SPECULAR_CURSOR_QUOTA"] = "1"
            check = quota.check_for_agent("cursor-cli")
            assert check is not None
            query = quota.QuotaQuery(usage_script=Path("/nonexistent"))
            with mock.patch.object(quota, "cursor_quota") as cursor_quota:
                self.assertIs(check(query), cursor_quota.return_value)
            cursor_quota.assert_called_once_with(query)
