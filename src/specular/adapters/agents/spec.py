"""The shape of an agent spec.

Stdlib-only: an adapter run by path imports the registry without the
``specular`` package on ``sys.path`` (see ``scripts/launch/adapters/claude-code.sh``).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Compacts a native session in place: (session state, log file, Claude Code
# account alias) -> receipt. See ``specular.native_compaction``.
CompactClient = Callable[[dict[str, Any], Path, str], Awaitable[dict[str, Any]]]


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

    def structured_stream(self, name: str) -> bool:
        """Whether the stream read under ``name`` holds JSON records only."""
        return name not in self.plain_stream_names
