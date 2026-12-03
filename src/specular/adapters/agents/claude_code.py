"""Agent spec for Claude Code."""

from collections.abc import Callable

from .spec import AgentSpec, AgentStream, Record


def result_failed(record: Record) -> bool:
    """Whether a ``result`` record ends the run with a failure."""
    if record.get("type") != "result":
        return False
    subtype = record.get("subtype")
    api_status = record.get("api_error_status")
    return (
        record.get("is_error") is True
        or (isinstance(subtype, str) and subtype.casefold().startswith("error"))
        or record.get("terminal_reason") == "api_error"
        or api_status not in (None, "", 0, "0")
    )


def _error_payload(record: Record) -> object | None:
    # The failed result as a whole. Its ``result`` string is not read here:
    # Claude Code's adapter classifies a failed result's status and text as a
    # rate limit or transient failure itself.
    return record if result_failed(record) else None


def _policy_payload(record: Record, blocked: Callable[[object], bool]) -> object | None:
    # Claude commonly stores the provider diagnostic in the terminal result
    # string, which is deliberately not a generic recursive field of the shared
    # policy test: successful reports may quote an old error.
    if not result_failed(record):
        return None
    return record if blocked(record) else record.get("result")


def _refusal(record: Record) -> object | None:
    if not result_failed(record):
        return None
    # Imported here: the registry itself imports only the standard library.
    try:
        from ..utils.policy import looks_claude_safeguard_block, refusal_policy_block
    except ImportError:  # Run by path: ``utils`` is a top-level package beside ``agents``.
        from utils.policy import (  # type: ignore[import-not-found, no-redef]
            looks_claude_safeguard_block,
            refusal_policy_block,
        )
    result = record.get("result")
    # Real-time safeguard blocks: a failed envelope's refusal stop (without an
    # API status) is authoritative even when the wording is not recognized.
    if refusal_policy_block(record) or looks_claude_safeguard_block(result):
        return result or ""
    return None


def _session_id(record: Record) -> object | None:
    return record.get("session_id")


SPEC = AgentSpec(
    name="claude-code",
    alternate_names=("claude",),
    model_env="CLAUDE_MODEL",
    effort_env="CLAUDE_EFFORT",
    # Phase launches pass max, so an ambient CLAUDE_EFFORT (for example one an
    # IDE injects) cannot silently downgrade a pipeline.
    default_effort="max",
    effort_reset="default",
    stream=AgentStream(
        error_payload=_error_payload,
        policy_payload=_policy_payload,
        refusal=_refusal,
        session_id=_session_id,
    ),
)
