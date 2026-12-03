"""Agent spec for Cursor CLI."""

from .spec import AgentSpec

SPEC = AgentSpec(
    name="cursor-cli",
    model_env="CURSOR_MODEL",
    effort_env="CURSOR_EFFORT",
)
