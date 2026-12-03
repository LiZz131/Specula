"""Agent spec for Codex."""

from . import render
from .render import diagnostic_event, diagnostic_message, line_event, text_event
from .spec import AgentSpec, AgentStream, LogEvent, Record, StreamTracker


def _error_payload(record: Record) -> object | None:
    return record.get("error") if record.get("type") == "turn.failed" else None


def _session_id(record: Record) -> object | None:
    return record.get("thread_id") if record.get("type") == "thread.started" else None


def _events(record: object, concise: bool) -> list[LogEvent]:
    if not isinstance(record, dict):
        return []
    record_type = record.get("type")
    if record_type == "error":
        return diagnostic_event("error", diagnostic_message(record), concise)
    if record_type == "turn.failed":
        return diagnostic_event("error", diagnostic_message(record.get("error")), concise)
    if record_type not in {"item.started", "item.updated", "item.completed"}:
        return []
    item = record.get("item")
    if not isinstance(item, dict):
        return []
    item_type = item.get("type")
    if item_type == "error":
        # Codex explicitly defines error items as non-fatal notifications. They
        # still belong in agent.log, but only a terminal turn.failed event should
        # turn an otherwise successful CLI invocation into a failure.
        return diagnostic_event("warning", diagnostic_message(item), concise)
    if record_type == "item.completed" and item_type == "agent_message":
        text = item.get("text")
        return [text_event(text, concise)] if isinstance(text, str) else []
    if record_type != "item.started" or not isinstance(item_type, str):
        return []
    if item_type == "command_execution":
        return [line_event(render.tool_summary(item_type, {"command": item.get("command")}))]
    if item_type in {"mcp_tool_call", "web_search"}:
        name = item.get("tool") or item_type
        return [line_event(render.tool_summary(str(name), item.get("arguments")))]
    return []


def _is_tool_echo(record: Record) -> bool:
    item = record.get("item")
    return record.get("type") == "item.completed" and isinstance(item, dict) and item.get("type") == "command_execution"


class _Tracker(StreamTracker):
    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        if not isinstance(record, dict) or record.get("type") not in {"turn.completed", "turn.failed"}:
            return False
        self.terminal_record = record
        self.successful_terminal = record.get("type") == "turn.completed"
        return self.successful_terminal


SPEC = AgentSpec(
    name="codex",
    model_env="CODEX_MODEL",
    effort_env="CODEX_EFFORT",
    stream=AgentStream(
        error_payload=_error_payload,
        session_id=_session_id,
        parser=_events,
        is_tool_echo=_is_tool_echo,
        tracker=_Tracker,
    ),
)
