"""Agent spec for Cursor CLI."""

from __future__ import annotations

from typing import Any

from .spec import AgentQuota, AgentSpec, AgentTraits


def quota_check(query: Any) -> Any:
    """Plan usage for the account `cursor-agent` is logged into."""
    from specular import quota

    return quota.cursor_quota(query)


SPEC = AgentSpec(
    name="cursor-cli",
    model_env="CURSOR_MODEL",
    effort_env="CURSOR_EFFORT",
    traits=AgentTraits(quota_query=True, sandbox=True),
    quota=AgentQuota(
        check=quota_check,
        raw_output_file=".usage-cursor-cli.json",
        # The check reads an undocumented endpoint.
        opt_in_env="SPECULAR_CURSOR_QUOTA",
        # Auto-pool and API-pool models draw from different usage.
        model_dependent=True,
    ),
    skill_ref="skill_file",
)
