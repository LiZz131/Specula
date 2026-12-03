"""Agent spec for Claude Code."""

from .spec import AgentSpec

SPEC = AgentSpec(
    name="claude-code",
    alternate_names=("claude",),
    model_env="CLAUDE_MODEL",
    effort_env="CLAUDE_EFFORT",
    # Phase launches pass max, so an ambient CLAUDE_EFFORT (for example one an
    # IDE injects) cannot silently downgrade a pipeline.
    default_effort="max",
    effort_reset="default",
)
