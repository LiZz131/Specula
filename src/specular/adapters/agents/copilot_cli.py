"""Agent spec for Copilot CLI."""

from .spec import AgentSpec

SPEC = AgentSpec(
    name="copilot-cli",
    # Copilot versions before JSON output emit arbitrary agent text on stdout.
    # The wrapper uses the internal ``copilot-json`` only after capability
    # probing proves that non-JSON lines are out-of-band CLI diagnostics.
    alternate_names=("copilot", "copilot-json"),
    plain_stream_names=frozenset({"copilot-cli", "copilot"}),
    model_env="COPILOT_MODEL",
)
