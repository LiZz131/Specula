"""The shape of an agent spec.

Stdlib-only: an adapter run by path imports the registry without the
``specular`` package on ``sys.path`` (see ``scripts/launch/adapters/claude-code.sh``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

Record = dict[str, object]


def _no_error_payload(record: Record) -> object | None:
    return None


def _no_transient_text(payload: object) -> bool:
    return False


def _no_session_id(record: Record) -> object | None:
    return None


@dataclass(frozen=True)
class AgentTraits:
    """Facts about one agent that shared code branches on.

    Empty for now: a trait is added by the change that first reads it.
    """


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
    stream: AgentStream = AgentStream()

    def structured_stream(self, name: str) -> bool:
        """Whether the stream read under ``name`` holds JSON records only."""
        return name not in self.plain_stream_names
