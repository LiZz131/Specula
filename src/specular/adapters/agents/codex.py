"""Agent spec for Codex."""

from .spec import AgentSpec

SPEC = AgentSpec(
    name="codex",
    model_env="CODEX_MODEL",
    effort_env="CODEX_EFFORT",
)
