"""Agent spec for Pi."""

from .spec import AgentSpec

SPEC = AgentSpec(
    name="pi",
    model_env="PI_MODEL",
    effort_env="PI_EFFORT",
)
