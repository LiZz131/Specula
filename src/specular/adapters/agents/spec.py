"""The shape of an agent spec.

Stdlib-only: an adapter run by path imports the registry without the
``specular`` package on ``sys.path`` (see ``scripts/launch/adapters/claude-code.sh``).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

# Compacts a native session in place: (session state, log file, Claude Code
# account alias) -> receipt. See ``specular.native_compaction``.
CompactClient = Callable[[dict[str, Any], Path, str], Awaitable[dict[str, Any]]]

# Reads the agent's remaining quota: ``specular.quota.QuotaQuery`` ->
# ``specular.quota.QuotaStatus``.
QuotaCheck = Callable[[Any], Any]

# How the agent's prompts refer to a Specular skill. See ``specular.skill_refs``.
#   name        the bare skill name; the agent finds the installed skill by name.
#   invocation  ``$<skill>``, prefixed with the Specular Codex plugin name when
#               that plugin is enabled.
#   skill_file  the path of the skill's ``SKILL.md`` in the Specular checkout.
SkillRef = Literal["name", "invocation", "skill_file"]


@dataclass(frozen=True)
class AgentTraits:
    """Facts about one agent that shared code branches on.

    A trait is added by the change that first reads it.
    """

    # The CLI can compact an existing session in place (``AgentSpec.compact``).
    native_compaction: bool = False
    # The adapter accepts a config profile (``codex_profile``).
    config_profile: bool = False
    # The adapter writes the agent's final answer to a separate
    # ``.last-message.txt`` file next to the log; the log holds the CLI
    # transcript instead.
    last_message_file: bool = False
    # The pipeline can read the agent's remaining quota before work starts
    # and after a rate limit (``AgentSpec.quota``).
    quota_query: bool = False
    # The adapter installs Specular's Stop hook, which runs ``stop_gate.py``
    # when the agent tries to end its turn (``AgentSpec.stop_gate_subcommand``).
    stop_hook: bool = False
    # The adapter runs the agent in Specular's sandbox when ``SPECULAR_SANDBOX=on``.
    sandbox: bool = False
    # The agent ends a context-control invocation by calling its native
    # ``task_complete`` tool, not by ending its turn with the yield line.
    task_complete_yield: bool = False
    # The agent's MCP config takes the TLC server entry from
    # ``SPECULAR_TLC_TOOL_JSON`` (which adds ``tools`` and ``timeout``) instead
    # of the ``SPECULAR_TLC_TOOL_CONFIG`` file.
    tlc_tool_json: bool = False
    # The adapter runs under a Claude Code account alias (``--claude-alias``).
    account_alias: bool = False


@dataclass(frozen=True)
class AgentQuota:
    """How the pipeline reads one agent's remaining quota. See ``specular.quota``."""

    check: QuotaCheck
    # File in the scheduler's log directory that keeps the provider's raw answer.
    raw_output_file: str
    # The check runs only when this environment variable is set to a true value.
    opt_in_env: str | None = None
    # The answer depends on the model about to run, so a task is checked once
    # per model instead of once per agent.
    model_dependent: bool = False


@dataclass(frozen=True)
class AgentSpec:
    """Everything shared code needs to know about one agent."""

    name: str
    alternate_names: tuple[str, ...] = ()
    # Names (agent name or alternate names) whose stream may carry plain text
    # besides JSON records. Every other name reads a structured stream.
    plain_stream_names: frozenset[str] = frozenset()
    # Environment variables the adapter reads when no model or effort is given.
    model_env: str | None = None
    effort_env: str | None = None
    # The effort a phase launch passes when none was selected; it overrides
    # ``effort_env``. ``None`` passes nothing and leaves the choice to the adapter.
    default_effort: str | None = None
    # An effort value the adapter treats as "pass no effort to the CLI".
    effort_reset: str | None = None
    traits: AgentTraits = AgentTraits()
    # Set exactly when ``traits.native_compaction`` is true.
    compact: CompactClient | None = None
    # Set exactly when ``traits.quota_query`` is true.
    quota: AgentQuota | None = None
    # Why the agent has no quota query, shown to users; set exactly when
    # ``traits.quota_query`` is false.
    no_quota_reason: str | None = None
    skill_ref: SkillRef = "name"
    # The ``stop_gate.py`` subcommand the agent's Stop hook runs; set exactly
    # when ``traits.stop_hook`` is true.
    stop_gate_subcommand: str | None = None

    def structured_stream(self, name: str) -> bool:
        """Whether the stream read under ``name`` holds JSON records only."""
        return name not in self.plain_stream_names
