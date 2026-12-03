"""The agent registry: one agent spec per agent, looked up by name."""

from __future__ import annotations

import ast
import subprocess
import sys
import unittest
from pathlib import Path

from specular.adapters.agents import AGENTS, find_agent

ADAPTERS_DIR = Path(__file__).resolve().parents[3] / "src" / "specular" / "adapters"
AGENT_NAMES = ("agy", "claude-code", "codex", "copilot-cli", "cursor-cli", "opencode", "pi")


class AgentLookup(unittest.TestCase):
    def test_every_agent_has_a_spec(self) -> None:
        self.assertEqual(sorted(AGENTS), sorted(AGENT_NAMES))
        for name in AGENT_NAMES:
            with self.subTest(agent=name):
                spec = find_agent(name)
                assert spec is not None
                self.assertEqual(spec.name, name)
                self.assertIs(AGENTS[name], spec)

    def test_alternate_names_resolve_to_their_agent(self) -> None:
        cases = (("claude", "claude-code"), ("copilot", "copilot-cli"), ("copilot-json", "copilot-cli"))
        for alternate, name in cases:
            with self.subTest(alternate=alternate):
                spec = find_agent(alternate)
                assert spec is not None
                self.assertEqual(spec.name, name)

    def test_alternate_names_are_not_agent_names(self) -> None:
        # Shared code that keys on an adapter's file name looks up agent names only.
        for alternate in ("claude", "copilot", "copilot-json"):
            with self.subTest(alternate=alternate):
                self.assertNotIn(alternate, AGENTS)

    def test_stream_is_structured_except_for_plain_copilot(self) -> None:
        plain = {"copilot", "copilot-cli"}
        for name in (*AGENT_NAMES, "claude", "copilot", "copilot-json"):
            with self.subTest(name=name):
                spec = find_agent(name)
                assert spec is not None
                self.assertEqual(spec.structured_stream(name), name not in plain)

    def test_model_and_effort_settings(self) -> None:
        # agent: (model env, effort env, default effort, effort reset value)
        expected = {
            "agy": ("AGY_MODEL", "AGY_EFFORT", None, None),
            "claude-code": ("CLAUDE_MODEL", "CLAUDE_EFFORT", "max", "default"),
            "codex": ("CODEX_MODEL", "CODEX_EFFORT", None, None),
            "copilot-cli": ("COPILOT_MODEL", None, None, None),
            "cursor-cli": ("CURSOR_MODEL", "CURSOR_EFFORT", None, None),
            "opencode": ("OPENCODE_MODEL", "OPENCODE_EFFORT", None, None),
            "pi": ("PI_MODEL", "PI_EFFORT", None, None),
        }
        for name, settings in expected.items():
            with self.subTest(agent=name):
                spec = AGENTS[name]
                self.assertEqual((spec.model_env, spec.effort_env, spec.default_effort, spec.effort_reset), settings)

    def test_native_compaction(self) -> None:
        compactors = {"claude-code", "codex", "copilot-cli", "opencode", "pi"}
        for name, spec in AGENTS.items():
            with self.subTest(agent=name):
                self.assertEqual(spec.traits.native_compaction, name in compactors)
                self.assertEqual(spec.compact is not None, name in compactors)

    def test_only_codex_takes_a_config_profile(self) -> None:
        for name, spec in AGENTS.items():
            with self.subTest(agent=name):
                self.assertEqual(spec.traits.config_profile, name == "codex")

    def test_only_codex_writes_a_last_message_file(self) -> None:
        for name, spec in AGENTS.items():
            with self.subTest(agent=name):
                self.assertEqual(spec.traits.last_message_file, name == "codex")

    def test_quota_query(self) -> None:
        # Every agent either has a quota query or says why it has none.
        queried = {"claude-code", "cursor-cli"}
        for name, spec in AGENTS.items():
            with self.subTest(agent=name):
                self.assertEqual(spec.traits.quota_query, name in queried)
                self.assertEqual(spec.quota is not None, name in queried)
                self.assertEqual(spec.no_quota_reason is None, name in queried)

    def test_skill_references(self) -> None:
        expected = {
            "agy": "skill_file",
            "claude-code": "name",
            "codex": "invocation",
            "copilot-cli": "name",
            "cursor-cli": "skill_file",
            "opencode": "skill_file",
            "pi": "skill_file",
        }
        self.assertEqual({name: spec.skill_ref for name, spec in AGENTS.items()}, expected)

    def test_stop_hook(self) -> None:
        subcommands = {"claude-code": "claude", "codex": "codex"}
        for name, spec in AGENTS.items():
            with self.subTest(agent=name):
                self.assertEqual(spec.traits.stop_hook, name in subcommands)
                self.assertEqual(spec.stop_gate_subcommand, subcommands.get(name))

    def test_sandbox(self) -> None:
        sandboxed = {"agy", "claude-code", "codex", "copilot-cli", "cursor-cli"}
        for name, spec in AGENTS.items():
            with self.subTest(agent=name):
                self.assertEqual(spec.traits.sandbox, name in sandboxed)

    def test_only_copilot_yields_with_task_complete(self) -> None:
        for name, spec in AGENTS.items():
            with self.subTest(agent=name):
                self.assertEqual(spec.traits.task_complete_yield, name == "copilot-cli")

    def test_only_copilot_takes_the_tlc_tool_json(self) -> None:
        for name, spec in AGENTS.items():
            with self.subTest(agent=name):
                self.assertEqual(spec.traits.tlc_tool_json, name == "copilot-cli")

    def test_only_claude_code_takes_an_account_alias(self) -> None:
        for name, spec in AGENTS.items():
            with self.subTest(agent=name):
                self.assertEqual(spec.traits.account_alias, name == "claude-code")

    def test_usage_scope(self) -> None:
        scopes = {"claude-code": "invocation", "codex": "session", "copilot-cli": "session"}
        for name, spec in AGENTS.items():
            with self.subTest(agent=name):
                self.assertEqual(spec.usage.scope, scopes.get(name))
                # Known bug #23: the context runner sums Copilot's session snapshots.
                self.assertEqual(spec.usage.session_snapshots_summed, name == "copilot-cli")

    def test_usage_hooks(self) -> None:
        reasoning_in_output = {"agy", "cursor-cli", "opencode"}
        streamed = {"agy", "cursor-cli", "opencode", "pi"}
        compaction = {"claude-code", "opencode", "pi"}
        subagents = {"opencode", "pi"}
        for name, spec in AGENTS.items():
            with self.subTest(agent=name):
                usage = spec.usage
                self.assertEqual(usage.output_includes_reasoning, name in reasoning_in_output)
                self.assertEqual(usage.accumulate is not None, name in streamed)
                self.assertEqual(usage.compaction is not None, name in compaction)
                self.assertEqual(usage.subagents is not None, name in subagents)
                self.assertEqual(usage.private_tmpdir, name == "pi")

    def test_compaction_clients_do_not_import_the_copilot_sdk(self) -> None:
        script = "import sys, specular.native_compaction; print('copilot' in sys.modules)"
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=False)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "False"), result.stderr)

    def test_unknown_name_has_no_spec(self) -> None:
        for name in ("", "gemini", "Claude-Code", "claude_code"):
            with self.subTest(name=name):
                self.assertIsNone(find_agent(name))


class NoAgentNameComparisons(unittest.TestCase):
    """Shared usage code reads the registry instead of comparing agent names."""

    MODULES = (
        "context_runner.py",
        "policy_recovery.py",
        "resource_summary.py",
        "adapters/utils/usage.py",
        "adapters/utils/json_cli.py",
    )

    def test_usage_modules_compare_no_agent_name(self) -> None:
        names = {name for spec in AGENTS.values() for name in (spec.name, *spec.alternate_names)}
        for module in self.MODULES:
            tree = ast.parse((ADAPTERS_DIR.parent / module).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Compare):
                    continue
                literals = {
                    inner.value
                    for operand in (node.left, *node.comparators)
                    for inner in ast.walk(operand)
                    if isinstance(inner, ast.Constant) and isinstance(inner.value, str)
                }
                with self.subTest(module=module, line=node.lineno):
                    self.assertFalse(literals & names)


class RunByPath(unittest.TestCase):
    """An adapter run by path has its own directory, not ``src``, on ``sys.path``."""

    def _run(self, module: str) -> list[str]:
        script = (
            "import sys; sys.path.insert(0, sys.argv[1]); before = set(sys.modules)\n"
            f"import {module}\n"
            "loaded = {name.split('.')[0] for name in set(sys.modules) - before}\n"
            "print('\\n'.join(sorted(n for n in loaded if n not in sys.stdlib_module_names)))\n"
        )
        result = subprocess.run(
            [sys.executable, "-I", "-c", script, str(ADAPTERS_DIR)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.split()

    def test_registry_imports_only_the_standard_library(self) -> None:
        self.assertEqual(self._run("agents"), ["agents"])

    def test_event_stream_finds_the_registry(self) -> None:
        self.assertEqual(self._run("utils.event_stream"), ["agents", "utils"])


if __name__ == "__main__":
    unittest.main()
