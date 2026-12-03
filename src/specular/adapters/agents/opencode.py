"""Agent spec for OpenCode."""

from . import render
from .render import diagnostic_event, diagnostic_message, line_event, text_event
from .spec import AgentSpec, AgentStream, LogEvent, Record, StreamTracker


def _error_payload(record: Record) -> object | None:
    if record.get("type") != "error":
        return None
    return record.get("error") if record.get("error") is not None else record


def _session_id(record: Record) -> object | None:
    return record.get("sessionID")


def _terminal_error(record: object | None, agent_ended: bool, terminating_tool_completed: bool) -> str | None:
    if not isinstance(record, dict):
        return "stream ended without an OpenCode step_finish event"
    part = record.get("part")
    reason = part.get("reason") if isinstance(part, dict) else None
    if not isinstance(reason, str) or reason.casefold() != "stop":
        detail = render.summary(str(reason), 60) if reason is not None else "missing"
        return f"final OpenCode step_finish reason was {detail}; expected stop"
    return None


def _events(record: object, concise: bool) -> list[LogEvent]:
    if not isinstance(record, dict):
        return []
    if record.get("type") == "error":
        error = record.get("error")
        message = diagnostic_message(error)
        if isinstance(error, dict):
            message = diagnostic_message(error.get("data")) or message
            name = error.get("name")
            if not message and isinstance(name, str):
                message = name
        return diagnostic_event("error", message, concise)
    part = record.get("part")
    if not isinstance(part, dict):
        return []
    if part.get("type") == "text":
        text = part.get("text")
        return [text_event(text, concise)] if isinstance(text, str) else []
    if part.get("type") != "tool":
        return []
    name = part.get("tool")
    state = part.get("state")
    arguments = state.get("input") if isinstance(state, dict) else None
    events = [line_event(render.tool_summary(name, arguments))] if isinstance(name, str) else []
    if isinstance(state, dict) and state.get("status") == "error":
        error = diagnostic_message(state.get("error"))
        if error:
            tool_name = render.summary(name, 60) if isinstance(name, str) else "tool"
            events.extend(diagnostic_event("tool error", f"{tool_name}: {error}", concise))
    return events


class _Tracker(StreamTracker):
    def __init__(self) -> None:
        super().__init__()
        # Whether the stream went on after its latest provider error.
        self.recovery_activity = False

    def observe(self, record: object, new_error: bool, errors_pending: bool) -> bool:
        if new_error:
            self.recovery_activity = False
        if not isinstance(record, dict):
            return False
        if errors_pending:
            part = record.get("part")
            # OpenCode may retry a failed provider request internally. A
            # new step is sufficient recovery evidence even when the
            # successful response is empty; text/tool activity is the
            # equivalent evidence for older stream formats.
            if record.get("type") == "step_start" or (isinstance(part, dict) and part.get("type") in {"text", "tool"}):
                self.recovery_activity = True
        if record.get("type") != "step_finish":
            return False
        self.terminal_record = record
        part = record.get("part")
        reason = part.get("reason") if isinstance(part, dict) else None
        self.successful_terminal = isinstance(reason, str) and reason.casefold() == "stop"
        return self.recovery_activity and self.successful_terminal


SPEC = AgentSpec(
    name="opencode",
    model_env="OPENCODE_MODEL",
    effort_env="OPENCODE_EFFORT",
    stream=AgentStream(
        error_payload=_error_payload,
        session_id=_session_id,
        terminal_error=_terminal_error,
        parser=_events,
        tracker=_Tracker,
    ),
)
