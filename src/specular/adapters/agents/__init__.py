"""The agent registry: one agent spec per agent.

Stdlib-only, and importable both as ``specular.adapters.agents`` and, when an
adapter is run by path, as the top-level package ``agents``.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from . import agy, claude_code, codex, copilot_cli, cursor_cli, opencode, pi
from .spec import AgentQuota, AgentSpec, AgentStream, AgentTraits, AgentUsage, LogEvent

__all__ = [
    "AGENTS",
    "AgentQuota",
    "AgentSpec",
    "AgentStream",
    "AgentTraits",
    "AgentUsage",
    "LogEvent",
    "find_agent",
]

# Keyed by agent name only. Shared code that keys on an adapter's file name
# reads this mapping, so an alternate name there finds nothing.
AGENTS: Mapping[str, AgentSpec] = MappingProxyType(
    {spec.name: spec for spec in (m.SPEC for m in (agy, claude_code, codex, copilot_cli, cursor_cli, opencode, pi))}
)

_BY_ANY_NAME: Mapping[str, AgentSpec] = MappingProxyType(
    {name: spec for spec in AGENTS.values() for name in (spec.name, *spec.alternate_names)}
)


def find_agent(name: str) -> AgentSpec | None:
    """Return the spec for an agent name or alternate name, or ``None``."""
    return _BY_ANY_NAME.get(name)
