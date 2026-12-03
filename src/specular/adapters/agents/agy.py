"""Agent spec for Antigravity CLI."""

from .spec import AgentSpec

SPEC = AgentSpec(
    name="agy",
    model_env="AGY_MODEL",
    effort_env="AGY_EFFORT",
)
