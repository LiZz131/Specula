"""Agent spec template: copy this file to start a new agent's module.

Not in the agent registry. See ``docs/agents/adding-an-agent.md`` for the steps:
copy this file to ``<module>.py`` in this package, replace every ``<...>``
placeholder, and add the module to ``AGENTS`` in ``__init__.py``.

Every field of the agent spec is written out below; ``spec.py`` says what each
one means. Apart from the ``<...>`` placeholders and the stream hooks
``_error_payload``, ``_session_id``, ``_events`` and ``_Tracker``, every value
is the field's default: the agent does not have that behavior, and shared code
falls back as for an agent without it.

Those four stream hooks read a made-up JSON stream; rewrite them for the CLI's
own records:

    {"type": "session", "id": "<native session id>"}
    {"type": "text", "text": "<agent text>"}
    {"type": "result", "status": "success"}
    {"type": "result", "status": "error", "error": "<provider error text>"}
"""

from __future__ import annotations

from . import render
from .render import diagnostic_event, diagnostic_message, text_event
from .spec import AgentSpec, AgentStream, AgentTraits, AgentUsage, LogEvent, Record, StreamTracker


def _error_payload(record: Record) -> object | None:
    """The provider error text of a failed result, or ``None``.

    Shared code tests only this text for a rate limit, a policy block or a
    transient failure.
    """
    if record.get("type") != "result" or record.get("status") == "success":
        return None
    error = record.get("error")
    return error if isinstance(error, str) and error.strip() else None


def _session_id(record: Record) -> object | None:
    return record.get("id") if record.get("type") == "session" else None


def _events(record: object, concise: bool) -> list[LogEvent]:
    """The readable log lines of one record."""
    if not isinstance(record, dict):
        return []
    text = record.get("text")
    if record.get("type") == "text" and isinstance(text, str) and text:
        return [text_event(text, concise)]
    if record.get("type") == "result" and record.get("status") != "success":
        return diagnostic_event("error", diagnostic_message(record.get("error")) or "failed", concise)
    return []


class _Tracker(StreamTracker):
    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        if not isinstance(record, dict) or record.get("type") != "result":
            return False
        self.terminal_record = record
        self.successful_terminal = record.get("status") == "success"
        if not self.successful_terminal:
            self.structured_error = render.summary(str(record.get("error") or "failed"), None)
        # Returning True clears the provider errors seen before this record.
        return self.successful_terminal


SPEC = AgentSpec(
    name="<agent name>",
    alternate_names=(),
    plain_stream_names=frozenset(),
    model_env="<AGENT>_MODEL",
    effort_env="<AGENT>_EFFORT",
    default_effort=None,
    effort_reset=None,
    traits=AgentTraits(
        native_compaction=False,
        config_profile=False,
        last_message_file=False,
        quota_query=False,
        stop_hook=False,
        sandbox=False,
        task_complete_yield=False,
        tlc_tool_json=False,
        account_alias=False,
    ),
    compact=None,
    quota=None,
    no_quota_reason="<why Specular does not read this agent's quota>",
    skill_ref="name",
    stop_gate_subcommand=None,
    stream=AgentStream(
        error_payload=_error_payload,
        policy_payload=None,
        refusal=None,
        transient_text=lambda payload: False,
        session_id=_session_id,
        terminal_error=None,
        parser=_events,
        is_tool_echo=lambda record: False,
        activity_line=lambda record, raw_line: raw_line,
        plain_lines_are_agent_text=False,
        tracker=_Tracker,
        fragments_replace_message=False,
        raw_activity_chunks=False,
        plain_policy_block_tail=False,
        plain_rate_limit=False,
    ),
    usage=AgentUsage(
        scope=None,
        session_snapshots_summed=False,
        output_includes_reasoning=False,
        accumulate=None,
        compaction=None,
        private_tmpdir=False,
        subagents=None,
    ),
)
