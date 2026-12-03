"""Agent spec for Antigravity CLI."""

from .spec import AgentSpec, AgentTraits

SPEC = AgentSpec(
    name="agy",
    model_env="AGY_MODEL",
    effort_env="AGY_EFFORT",
    no_quota_reason="agy -p /usage reports remaining quota, not wired up yet",
    traits=AgentTraits(sandbox=True),
    skill_ref="skill_file",
)
