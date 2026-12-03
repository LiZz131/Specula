"""The shape of an agent spec.

Stdlib-only: an adapter run by path imports the registry without the
``specular`` package on ``sys.path`` (see ``scripts/launch/adapters/claude-code.sh``).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from ...resource_summary import UsageRecord
    from ..utils.usage import PiSubagentResult, UsageTotals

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


Record = dict[str, object]


@dataclass(frozen=True)
class LogEvent:
    """One piece of an agent's readable log, rendered from one record."""

    text: str = ""
    # Streamed text that continues the current line, not a line of its own.
    fragment: bool = False
    # The end of a streamed message; ``text`` is then the whole message, shown
    # only when no fragment of it was streamed.
    message_end: bool = False


def _no_events(record: object, concise: bool) -> list[LogEvent]:
    return []


def _not_tool_echo(record: Record) -> bool:
    return False


def _same_activity_line(record: Record, raw_line: bytes) -> bytes:
    return raw_line


def _no_error_payload(record: Record) -> object | None:
    return None


def _no_transient_text(payload: object) -> bool:
    return False


def _no_session_id(record: Record) -> object | None:
    return None


class StreamTracker:
    """How one stream of an agent ends, kept by the agent's own rules.

    Shared stream code creates one per stream (``AgentStream.tracker``) and
    passes it every record. This base tracker finds no terminal record.
    """

    def __init__(self) -> None:
        # The last record that ends a turn, and whether the stream completed.
        self.terminal_record: object | None = None
        self.successful_terminal = False
        # The agent's own failure reason, besides the shared error classifiers.
        self.structured_error: str | None = None
        # The ``terminal_error`` hook's two flags (Pi's ``agent_end`` event and
        # completed terminating tool after the terminal record).
        self.agent_ended = False
        self.terminating_tool_completed = False
        self.subagent_results: list[PiSubagentResult] = []

    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        """Read one record; return whether it clears the provider errors seen so far.

        ``record`` is a parsed JSON value or a sentinel for a non-JSON line.
        ``new_error``: the shared classifiers found a provider error in this
        record. ``errors_pending``: some provider error is set after this record.
        """
        return False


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
class AgentStream:
    """How shared stream code reads one agent's JSON records."""

    # The provider-error payload of a failed record, or ``None`` for a record
    # that reports no failure. Shared code tests only this payload for a rate
    # limit, a policy block or a transient failure: agent text outside it may
    # quote an old error.
    error_payload: Callable[[Record], object | None] = _no_error_payload
    # The payload tested for a policy block, when it is not ``error_payload``.
    # It receives the shared policy-block test, to choose between parts of a
    # record by which of them names the block.
    policy_payload: Callable[[Record, Callable[[object], bool]], object | None] | None = None
    # The text to quote when the record is a refusal the agent reports without
    # policy wording, or ``None``. A refusal counts as a policy block as is.
    refusal: Callable[[Record], object | None] | None = None
    # Whether a payload is one of the agent's own transient-failure texts,
    # besides those the shared transient test knows.
    transient_text: Callable[[object], bool] = _no_transient_text
    # The native session id a record carries, if any. Shared code keeps it only
    # when it is a non-empty string.
    session_id: Callable[[Record], object | None] = _no_session_id
    # Why the stream did not complete, judged from its last terminal record
    # (``None`` when there was none), or ``None`` when it completed. The two
    # flags are Pi's: whether an ``agent_end`` event and a completed terminating
    # tool followed that record. ``None`` here: the agent has no completion check.
    terminal_error: Callable[[object | None, bool, bool], str | None] | None = None
    # The readable log events of one parsed JSON value (not always an object),
    # concise for a progress view or whole for ``agent.log``.
    parser: Callable[[object, bool], list[LogEvent]] = _no_events
    # Whether a record only replays a tool's output back to the model. Such
    # records are left out of the activity sidecar and the readable log.
    is_tool_echo: Callable[[Record], bool] = _not_tool_echo
    # The line the activity sidecar keeps for a record, given its raw line.
    activity_line: Callable[[Record, bytes], bytes] = _same_activity_line
    # Whether a non-JSON line is the agent's own text, shown as is, rather
    # than a CLI diagnostic whose wording decides how it is shown.
    plain_lines_are_agent_text: bool = False
    # Creates the tracker of one stream.
    tracker: Callable[[], StreamTracker] = StreamTracker
    # Whether a message's streamed fragments stand in for its whole text: the
    # message end then shows the whole text only when no fragment was shown.
    fragments_replace_message: bool = False
    # Whether the activity sidecar keeps each chunk as read, before it is split
    # into lines, rather than the line ``activity_line`` gives for each record.
    raw_activity_chunks: bool = False
    # Whether the policy fallback reads the trailing block of non-JSON lines by
    # Claude Code's rules (safeguard text, Request ID lines after it), rather
    # than only the final non-JSON line.
    plain_policy_block_tail: bool = False
    # Whether the final non-JSON line of a failed stream may report a rate limit.
    plain_rate_limit: bool = False


@dataclass(frozen=True)
class AgentUsage:
    """How shared usage code reads one agent's token usage and cost.

    See ``specular.adapters.utils.usage`` and ``specular.resource_summary``.
    """

    # What one usage file of the agent covers. ``"invocation"``: this run only,
    # also when it resumed a session. ``"session"``: the native session's
    # running total, so the summary counts the growth between snapshots of one
    # session. ``None``: counted as this run's usage, but whether a retried
    # run's snapshot repeats earlier usage is not known.
    scope: Literal["invocation", "session"] | None = None
    # Known bug #23: the context runner sums this agent's turn snapshots
    # although each covers the whole session. Fixing #23 removes this field.
    session_snapshots_summed: bool = False
    # The agent's output token count already includes its reasoning tokens, so
    # its ``UsageTotals`` do not add them to the total again.
    output_includes_reasoning: bool = False
    # Adds one stream record to the totals: (record, ``UsageTotals``, the
    # shared ``token_count``).
    accumulate: Callable[[Record, UsageTotals, Callable[[object], int]], None] | None = None
    # The usage of one native compaction, from its receipt
    # (``specular.resource_summary.UsageRecord``). ``None`` here, or from the
    # hook: the compaction's usage is unknown, so the invocation that includes
    # it is published as incomplete.
    compaction: Callable[[dict[str, Any]], UsageRecord | None] | None = None
    # The adapter runs the CLI with its own ``TMPDIR``, where the agent keeps
    # its subagents' session files (passed to ``subagents``).
    private_tmpdir: bool = False
    # Adds the agent's subagent sessions to the stream's usage payload:
    # (payload, the stream's subagent results, the CLI's environment, the
    # private ``TMPDIR`` or ``None``) -> payload.
    subagents: (
        Callable[
            [dict[str, object], Sequence[PiSubagentResult], Mapping[str, str], Path | None],
            dict[str, object],
        ]
        | None
    ) = None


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
    stream: AgentStream = AgentStream()
    usage: AgentUsage = AgentUsage()

    def structured_stream(self, name: str) -> bool:
        """Whether the stream read under ``name`` holds JSON records only."""
        return name not in self.plain_stream_names
