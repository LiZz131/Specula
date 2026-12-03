"""Agent spec for OpenCode."""

from .spec import AgentSpec

SPEC = AgentSpec(
    name="opencode",
    model_env="OPENCODE_MODEL",
    effort_env="OPENCODE_EFFORT",
)
