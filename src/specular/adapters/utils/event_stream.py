"""Tee adapter JSONL into activity, readable, and usage logs.

The `.activity.jsonl` sidecar holds the useful adapter event stream, minus
tool-result echo records (see `_is_tool_echo`). Pi's cumulative
`message_update` snapshots are reduced to their incremental event before they
are persisted. Non-JSON diagnostics still reach the sidecar and readable log.
"""

from __future__ import annotations

import contextlib
import json
import re
import sys
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, TextIO, cast

from .contract import RATE_LIMIT_RC, RESUME_STATE_FAILURE_RC
from .policy import (
    PLAIN_POLICY_DIAGNOSTIC_RC,
    POLICY_BLOCKED_RC,
    final_diagnostic_has_policy_block,
    looks_policy_blocked,
)
from .resume import ResumeStateError, capture_session_id
from .text import SUMMARY_LIMIT, summary
from .transient import (
    PLAIN_TRANSIENT_DIAGNOSTIC_RC,
    TRANSIENT_FAILURE_RC,
    final_diagnostic_has_transient_failure,
    looks_transient,
)
from .usage import PiSubagentResult, UsageTotals, accumulate_usage, pi_subagent_results

try:
    from ..agents import AGENTS, AgentSpec, AgentStream, LogEvent, find_agent
    from ..agents import claude_code as claude_code_agent
    from ..agents import cursor_cli as cursor_cli_agent
    from ..agents import pi as pi_agent
except ImportError:  # Run by path: ``utils`` is a top-level package beside ``agents``.
    from agents import AGENTS, AgentSpec, AgentStream, LogEvent, find_agent  # type: ignore[import-not-found, no-redef]
    from agents import claude_code as claude_code_agent  # type: ignore[no-redef]
    from agents import cursor_cli as cursor_cli_agent  # type: ignore[no-redef]
    from agents import pi as pi_agent  # type: ignore[no-redef]


@dataclass(frozen=True)
class StreamStatus:
    activity_ok: bool
    log_ok: bool
    resume_ok: bool
    terminal_record: object | None
    structured_error: str | None
    rate_limit_error: str | None
    policy_block_error: str | None
    plain_policy_block_error: str | None
    transient_error: str | None
    plain_transient_error: str | None
    session_id: str | None
    successful_terminal: bool
    terminal_error: str | None
    plain_diagnostics: tuple[str, ...]
    # The CLI's last non-JSON line after its final JSON event, and how many
    # non-blank lines that trailing run has.
    final_plain_diagnostic: str
    final_plain_line_count: int
    subagent_results: tuple[PiSubagentResult, ...]
    usage: dict[str, object]


_INVALID_RECORD = object()
# Enough trailing non-JSON lines to reach a diagnostic past its ID trailers.
_PLAIN_DIAGNOSTIC_TAIL_LINES = 8


# Plan usage limits that reset on their own count as rate limits: Codex's
# "You've hit your usage limit. ... Try again at <time>." (usage_limit_reached)
# and OpenCode Go's "5-hour usage limit reached" carry no 429 or "rate limit"
# in the text. Exhausted credits and spend caps need someone to act, so they
# stay ordinary failures.
_RATE_LIMIT_RE = re.compile(
    r"(?:\b429\b|rate[\s_-]*limit|too many requests|quota|resource[\s_-]*exhausted|"
    r"insufficient[\s_-]*quota|usage[\s_-]*limit)",
    re.IGNORECASE,
)


def _looks_rate_limited(value: object, depth: int = 0) -> bool:
    """Inspect only fields inside a structured provider error."""
    if depth > 3:
        return False
    if isinstance(value, str):
        return bool(_RATE_LIMIT_RE.search(value))
    if not isinstance(value, dict):
        return False
    for key in ("statusCode", "status_code", "status"):
        status_code = value.get(key)
        if status_code == 429 or status_code == "429":
            return True
    # errorType/errorCode: Copilot's session.error (e.g. "rate_limit",
    # "user_weekly_rate_limited"), whose message need not name the limit.
    for key in ("name", "type", "code", "errorType", "errorCode", "message", "errorMessage", "responseBody"):
        if _looks_rate_limited(value.get(key), depth + 1):
            return True
    return any(_looks_rate_limited(value.get(key), depth + 1) for key in ("data", "error"))


def _policy_diagnostic(value: object, depth: int = 0) -> str:
    """Extract a readable diagnostic from an already classified error payload."""
    if depth > 4:
        return ""
    if isinstance(value, str):
        return summary(value, None)
    if not isinstance(value, dict):
        return ""
    for key in ("message", "errorMessage", "error_message", "result", "responseBody", "response_body"):
        message = value.get(key)
        if isinstance(message, str) and message.strip():
            return summary(message, None)
    for key in ("data", "error", "cause", "body", "response"):
        diagnostic = _policy_diagnostic(value.get(key), depth + 1)
        if diagnostic:
            return diagnostic
    for key in ("code", "errorCode", "error_code", "errorType", "error_type", "name", "type"):
        code = value.get(key)
        if isinstance(code, str) and looks_policy_blocked(code):
            return summary(code, None)
    return ""


def _agent_stream(adapter_name: str, record: object) -> AgentStream | None:
    """The stream of a resolved agent name, when ``record`` is a JSON object."""
    spec = AGENTS.get(adapter_name)
    return spec.stream if spec is not None and isinstance(record, dict) else None


def _structured_policy_block_error(adapter_name: str, record: object) -> str | None:
    """Classify policy blocks only inside explicit provider-error envelopes."""
    stream = _agent_stream(adapter_name, record)
    if stream is None:
        return None
    record = cast(dict[str, object], record)
    if stream.refusal is not None:
        refusal = stream.refusal(record)
        if refusal is not None:
            return _policy_diagnostic(refusal) or "provider safeguards refused the request"
    if stream.policy_payload is not None:
        payload = stream.policy_payload(record, looks_policy_blocked)
    else:
        payload = stream.error_payload(record)
    if payload is None or not looks_policy_blocked(payload):
        return None
    return _policy_diagnostic(payload) or "provider content policy blocked the request"


def _structured_rate_limit_error(adapter_name: str, record: object) -> str | None:
    """Return a diagnostic only for an explicit provider-error record."""
    stream = _agent_stream(adapter_name, record)
    if stream is None:
        return None
    payload = stream.error_payload(cast(dict[str, object], record))
    if payload is None or not _looks_rate_limited(payload):
        return None
    return _policy_diagnostic(payload) or "provider rate limit"


def _structured_transient_error(adapter_name: str, record: object) -> str | None:
    """Return a diagnostic only for an explicit failed provider envelope."""
    stream = _agent_stream(adapter_name, record)
    if stream is None:
        return None
    payload = stream.error_payload(cast(dict[str, object], record))
    if payload is None:
        return None
    if not stream.transient_text(payload) and not looks_transient(payload):
        return None
    return _policy_diagnostic(payload) or "provider reported a transient failure"


def _session_id(adapter_name: str, record: object) -> str | None:
    """Extract only documented, unambiguous native session identifiers."""
    stream = _agent_stream(adapter_name, record)
    if stream is None:
        return None
    value = stream.session_id(cast(dict[str, object], record))
    return value if isinstance(value, str) and value else None


def _terminal_error(
    adapter_name: str,
    record: object | None,
    *,
    pi_agent_ended: bool = False,
    pi_terminating_tool_completed: bool = False,
) -> str | None:
    """Reject streams that end between agent turns instead of completing."""
    spec = AGENTS.get(adapter_name)
    if spec is None or spec.stream.terminal_error is None:
        return None
    return spec.stream.terminal_error(record, pi_agent_ended, pi_terminating_tool_completed)


def _is_tool_echo(adapter_name: str, record: object) -> bool:
    """True for records that only replay a tool's output back to the model.

    Nothing downstream reads them — not the parsers, not the adapter's result
    lookup — yet they carry the full text of every file the agent opened, which
    is the bulk of a long phase's stream. Each agent's stream says which of its
    records are echoes (see ``AgentStream.is_tool_echo``)."""
    stream = _agent_stream(adapter_name, record)
    return stream is not None and stream.is_tool_echo(cast(dict[str, object], record))


def _read_line(
    adapter_name: str, line: str, concise: bool, *, structured: bool = True
) -> tuple[bool, list[LogEvent], object]:
    """One line -> (persist raw?, readable events, parsed record or sentinel).

    Never raises on malformed input: a line that is not JSON is the CLI's own
    diagnostic, and losing it is worse than showing it."""
    stream = AGENTS[adapter_name].stream
    if not structured:
        # A plain stream is arbitrary agent text. Even a line that happens to
        # be valid JSON must remain text rather than masquerading as a
        # provider event envelope.
        text = summary(line, SUMMARY_LIMIT if concise else None)
        return True, [LogEvent(text=text)] if text else [], _INVALID_RECORD
    try:
        record = json.loads(line)
    except (TypeError, ValueError):
        text = summary(line, SUMMARY_LIMIT if concise else None)
        if stream.plain_lines_are_agent_text:
            return True, [LogEvent(text=text)] if text else [], _INVALID_RECORD
        is_error = any(term in text.casefold() for term in ("error", "failed", "require", "invalid", "unknown"))
        if text and (is_error or not concise):
            return True, [LogEvent(text=f"adapter error: {text}" if is_error else text)], _INVALID_RECORD
        return True, [], _INVALID_RECORD
    if _is_tool_echo(adapter_name, record):
        return False, [], record
    return True, stream.parser(record, concise), record


def parse_events(adapter_name: str, lines: list[str], *, concise: bool = True) -> list[str]:
    """Convert raw JSONL records into readable activity without raising on malformed input."""
    if adapter_name not in AGENTS:
        return []
    events: list[str] = []
    for line in lines:
        events.extend(event.text for event in _read_line(adapter_name, line, concise)[1] if event.text)
    return events


def _agent_spec(adapter: str) -> AgentSpec:
    """Look up an agent name or alternate name; an unknown name raises ``KeyError``."""
    spec = find_agent(adapter)
    if spec is None:
        raise KeyError(adapter)
    return spec


def stream_events(
    adapter: str,
    activity_path: Path,
    log_path: Path,
    source: Iterable[bytes] | None = None,
    *,
    session_capture: Callable[[str], None] | None = None,
) -> StreamStatus:
    """Persist both views independently and report sink health.

    A sink can fail after hours of work (disk full, revoked mount, broken pipe).
    Keep consuming the source and writing the other sink, then report all sink
    failures at EOF so the underlying CLI never receives SIGPIPE from us. The
    activity sidecar is progress telemetry; agent.log is the scheduler-facing
    durable result and therefore the only sink that affects helper status.
    """
    source = source if source is not None else sys.stdin.buffer
    spec = _agent_spec(adapter)
    adapter_name = spec.name
    structured_stream = spec.structured_stream(adapter)
    usage_totals = UsageTotals()
    last_event = ""
    fragment_active = False
    pi_message_had_fragments = False
    line_open = False
    terminal_record: object | None = None
    pi_agent_ended = False
    pi_terminating_tool_completed = False
    opencode_recovery_activity = False
    structured_error: str | None = None
    rate_limit_error: str | None = None
    policy_block_error: str | None = None
    transient_error: str | None = None
    successful_terminal = False
    captured_session_id: str | None = None
    seen_session_ids: set[str] = set()
    final_plain_diagnostic = ""
    # The trailing run of non-JSON lines, so Claude Code's policy fallback can
    # look past the correlation-ID lines that follow its diagnostic.
    final_plain_block: deque[str] = deque(maxlen=_PLAIN_DIAGNOSTIC_TAIL_LINES)
    final_plain_line_count = 0
    plain_diagnostics: list[str] = []
    subagent_results: list[PiSubagentResult] = []
    raw_failures: list[str] = []
    readable_failures: list[str] = []
    resume_failures: list[str] = []
    raw_log: BinaryIO | None = None
    log: TextIO | None = None

    # encoding/errors explicitly: the agent writes whatever it likes, and the
    # ambient locale must not be able to kill a run with a UnicodeEncodeError.
    try:
        raw_log = activity_path.open("wb")
    except OSError as exc:
        raw_failures.append(f"activity log {activity_path}: {exc}")
    try:
        log = log_path.open("w", encoding="utf-8", errors="replace")
    except OSError as exc:
        readable_failures.append(f"readable log {log_path}: {exc}")

    def write_raw(data: bytes) -> None:
        nonlocal raw_log
        if not data or raw_log is None:
            return
        try:
            raw_log.write(data)
            raw_log.flush()
        except OSError as exc:
            raw_failures.append(f"activity log {activity_path}: {exc}")
            with contextlib.suppress(OSError):
                raw_log.close()
            raw_log = None

    def write_readable(data: str) -> None:
        nonlocal log
        if not data or log is None:
            return
        try:
            log.write(data)
            log.flush()
        except OSError as exc:
            readable_failures.append(f"readable log {log_path}: {exc}")
            with contextlib.suppress(OSError):
                log.close()
            log = None

    def handle_line(raw_line: bytes, *, raw_already_written: bool) -> None:
        nonlocal fragment_active, last_event, line_open, pi_message_had_fragments
        nonlocal pi_agent_ended, pi_terminating_tool_completed
        nonlocal opencode_recovery_activity
        nonlocal captured_session_id, final_plain_diagnostic, final_plain_line_count
        nonlocal policy_block_error, rate_limit_error
        nonlocal transient_error
        nonlocal structured_error, successful_terminal, terminal_record
        decoded = raw_line.decode(errors="replace")
        keep, events, record = _read_line(adapter_name, decoded, concise=False, structured=structured_stream)
        if structured_stream and decoded.strip():
            if record is _INVALID_RECORD:
                # In a promised JSON stream, non-JSON output belongs to the CLI
                # rather than the agent. Retain it separately from rendered
                # agent.log content so quoted policy text cannot be mistaken
                # for a provider diagnostic.
                plain_diagnostics.append(decoded)
                final_plain_diagnostic = decoded
                final_plain_block.append(decoded)
                final_plain_line_count += 1
            else:
                # Only the final non-JSON stream output may serve as the
                # out-of-band fallback: its last line (Claude Code's policy
                # check skips trailing ID lines). A later JSON event supersedes it.
                final_plain_diagnostic = ""
                final_plain_block.clear()
                final_plain_line_count = 0
        detected_session_id = _session_id(adapter_name, record)
        if detected_session_id is not None and detected_session_id not in seen_session_ids:
            seen_session_ids.add(detected_session_id)
            # A best-effort caller must never guess between distinct native
            # sessions observed in one stream. Resume-state callbacks below
            # additionally turn the mismatch into an integrity failure.
            captured_session_id = detected_session_id if len(seen_session_ids) == 1 else None
            if session_capture is not None:
                try:
                    session_capture(detected_session_id)
                except ResumeStateError as exc:
                    # Keep draining the native process. Raising here would
                    # close the pipe early and can turn a useful diagnostic
                    # into SIGPIPE.
                    resume_failures.append(str(exc))

        accumulate_usage(adapter_name, record, usage_totals)
        detected_rate_limit = _structured_rate_limit_error(adapter_name, record)
        detected_policy_block = _structured_policy_block_error(adapter_name, record)
        detected_transient = _structured_transient_error(adapter_name, record)
        if detected_rate_limit is not None:
            rate_limit_error = detected_rate_limit
            transient_error = None
            if adapter_name == "opencode":
                opencode_recovery_activity = False
        elif detected_policy_block is not None:
            policy_block_error = detected_policy_block
            transient_error = None
            if adapter_name == "opencode":
                opencode_recovery_activity = False
        elif detected_transient is not None:
            transient_error = detected_transient
            if adapter_name == "opencode":
                opencode_recovery_activity = False
        if adapter_name == "claude-code":
            if isinstance(record, dict) and record.get("type") == "result":
                terminal_record = record
                successful_terminal = not claude_code_agent.result_failed(record)
                if successful_terminal:
                    rate_limit_error = None
                    policy_block_error = None
                    transient_error = None
        elif adapter_name == "codex":
            if isinstance(record, dict) and record.get("type") in {"turn.completed", "turn.failed"}:
                terminal_record = record
                successful_terminal = record.get("type") == "turn.completed"
                if successful_terminal:
                    rate_limit_error = None
                    policy_block_error = None
                    transient_error = None
        elif adapter_name == "copilot-cli":
            if isinstance(record, dict) and record.get("type") == "result":
                terminal_record = record
                successful_terminal = record.get("exitCode") in (0, "0")
                if successful_terminal:
                    rate_limit_error = None
                    policy_block_error = None
                    transient_error = None
        elif adapter_name == "opencode":
            if any(
                error is not None for error in (rate_limit_error, policy_block_error, transient_error)
            ) and isinstance(record, dict):
                part = record.get("part")
                # OpenCode may retry a failed provider request internally. A
                # new step is sufficient recovery evidence even when the
                # successful response is empty; text/tool activity is the
                # equivalent evidence for older stream formats.
                if record.get("type") == "step_start" or (
                    isinstance(part, dict) and part.get("type") in {"text", "tool"}
                ):
                    opencode_recovery_activity = True
            if isinstance(record, dict) and record.get("type") == "step_finish":
                terminal_record = record
                part = record.get("part")
                reason = part.get("reason") if isinstance(part, dict) else None
                successful_terminal = isinstance(reason, str) and reason.casefold() == "stop"
                if opencode_recovery_activity and isinstance(reason, str) and reason.casefold() == "stop":
                    rate_limit_error = None
                    policy_block_error = None
                    transient_error = None
        elif adapter_name == "pi":
            if (
                isinstance(record, dict)
                and record.get("type") == "message_end"
                and isinstance(record.get("message"), dict)
                and record["message"].get("role") == "assistant"
            ):
                terminal_record = record
                pi_agent_ended = False
                pi_terminating_tool_completed = False
                structured_error = pi_agent.stop_error(record)
                reason = record["message"].get("stopReason")
                successful_terminal = isinstance(reason, str) and reason.casefold() == "stop"
                if successful_terminal:
                    rate_limit_error = None
                    policy_block_error = None
                    transient_error = None
            elif pi_agent.terminating_tool_succeeded(record):
                pi_terminating_tool_completed = True
            elif isinstance(record, dict) and record.get("type") == "agent_end":
                pi_agent_ended = True
                if pi_terminating_tool_completed:
                    successful_terminal = True
                    rate_limit_error = None
                    policy_block_error = None
                    transient_error = None
            child_results = pi_subagent_results(record)
            subagent_results.extend(child_results)
        elif adapter_name == "cursor-cli":
            if isinstance(record, dict) and record.get("type") == "result":
                terminal_record = record
                successful_terminal = not cursor_cli_agent.result_failed(record)
                if successful_terminal:
                    rate_limit_error = None
                    policy_block_error = None
                    transient_error = None
                else:
                    structured_error = summary(str(record.get("result") or record.get("subtype")), None)
        elif adapter_name == "agy":
            if isinstance(record, dict) and record.get("event") == "result":
                res = record.get("result")
                if isinstance(res, dict):
                    terminal_record = record
                    successful_terminal = res.get("status") == "SUCCESS"
                    if successful_terminal:
                        rate_limit_error = None
                        policy_block_error = None
                        transient_error = None
                    else:
                        detail = res.get("error") or f"agy status={res.get('status')}"
                        structured_error = summary(str(detail), None)
        if keep and not raw_already_written:
            write_raw(spec.stream.activity_line(record, raw_line) if isinstance(record, dict) else raw_line)
        for event in events:
            if event.message_end:
                if fragment_active:
                    if line_open:
                        write_readable("\n")
                if not pi_message_had_fragments and event.text:
                    last_event = event.text
                    write_readable(event.text.rstrip("\n") + "\n")
                fragment_active = False
                pi_message_had_fragments = False
                line_open = False
                continue
            if event.fragment:
                if not event.text:
                    continue
                last_event = ""
                fragment_active = True
                if adapter_name in {"pi", "cursor-cli"}:
                    pi_message_had_fragments = True
                write_readable(event.text)
                line_open = not event.text.endswith("\n")
                continue
            if not event.text or event.text == last_event:
                continue
            if fragment_active and line_open:
                write_readable("\n")
            fragment_active = False
            line_open = False
            last_event = event.text
            write_readable(event.text.rstrip("\n") + "\n")

    try:
        read1 = getattr(source, "read1", None)
        if callable(read1):
            read_chunk = cast(Callable[[int], bytes], read1)
            pending = bytearray()
            while chunk := read_chunk(1 << 16):
                raw_already_written = adapter_name == "copilot-cli"
                if raw_already_written:
                    # Copilot has no filtered tool-echo records. Writing each
                    # chunk immediately preserves liveness for pre-JSON CLIs,
                    # whose text mode emits token-by-token without newlines.
                    write_raw(chunk)
                parts = chunk.split(b"\n")
                pending.extend(parts[0])
                for part in parts[1:]:
                    handle_line(bytes(pending) + b"\n", raw_already_written=raw_already_written)
                    pending = bytearray(part)
            if pending:
                handle_line(bytes(pending), raw_already_written=adapter_name == "copilot-cli")
        else:
            # Tests and library callers historically pass an iterable of complete
            # lines. Preserve that contract while real pipe readers use chunks.
            for raw_line in source:
                raw_already_written = adapter_name == "copilot-cli"
                if raw_already_written:
                    write_raw(raw_line)
                handle_line(raw_line, raw_already_written=raw_already_written)
    finally:
        for sink_name, path, sink in (
            ("activity log", activity_path, raw_log),
            ("readable log", log_path, log),
        ):
            if sink is None:
                continue
            try:
                sink.close()
            except OSError as exc:
                target = raw_failures if sink_name == "activity log" else readable_failures
                target.append(f"{sink_name} {path}: {exc}")

    for failure in raw_failures:
        print(f"adapter event stream warning: {failure}", file=sys.stderr)
    for failure in readable_failures:
        print(f"adapter event stream failed: {failure}", file=sys.stderr)
    for failure in resume_failures:
        print(f"adapter resume state failed: {failure}", file=sys.stderr)
    plain_policy_block_error = None
    claude = adapter_name == "claude-code"
    # Library callers may pass lines without terminators; never merge two
    # physical lines into one diagnostic. Other adapters keep the final line.
    plain_policy = "\n".join(line.rstrip("\r\n") for line in final_plain_block) if claude else final_plain_diagnostic
    if structured_stream and not successful_terminal and final_diagnostic_has_policy_block(plain_policy, claude=claude):
        plain_policy_block_error = summary(plain_policy, None)
    plain_transient_error = None
    if structured_stream and not successful_terminal and final_diagnostic_has_transient_failure(final_plain_diagnostic):
        plain_transient_error = summary(final_plain_diagnostic, None)
    if (
        adapter_name == "cursor-cli"
        and structured_stream
        and not successful_terminal
        and rate_limit_error is None
        and final_plain_diagnostic
        and _looks_rate_limited(final_plain_diagnostic)
    ):
        # Cursor reports a rate/usage limit only as the CLI's own stderr text
        # (no error event), which stream_events sees as the final non-JSON line.
        rate_limit_error = summary(final_plain_diagnostic, None)
    return StreamStatus(
        activity_ok=not raw_failures,
        log_ok=not readable_failures and not resume_failures,
        resume_ok=not resume_failures,
        terminal_record=terminal_record,
        structured_error=structured_error,
        rate_limit_error=rate_limit_error,
        policy_block_error=policy_block_error,
        plain_policy_block_error=plain_policy_block_error,
        transient_error=transient_error,
        plain_transient_error=plain_transient_error,
        session_id=captured_session_id,
        successful_terminal=successful_terminal,
        terminal_error=_terminal_error(
            adapter_name,
            terminal_record,
            pi_agent_ended=pi_agent_ended,
            pi_terminating_tool_completed=pi_terminating_tool_completed,
        ),
        plain_diagnostics=tuple(plain_diagnostics),
        final_plain_diagnostic=final_plain_diagnostic,
        final_plain_line_count=final_plain_line_count,
        subagent_results=tuple(subagent_results),
        usage=usage_totals.as_payload(adapter_name),
    )


def main(argv: list[str]) -> int:
    # An optional trailing ``--codex-profile=NAME`` binds the resume state to
    # that Codex config profile; it is never positional.
    codex_profile = ""
    if argv and argv[-1].startswith("--codex-profile="):
        codex_profile = argv[-1].removeprefix("--codex-profile=")
        argv = argv[:-1]
    if len(argv) not in {3, 4, 7, 8} or find_agent(argv[0]) is None or (codex_profile and len(argv) < 7):
        print(
            "usage: python -m specular.adapters.utils.event_stream "
            "{agy|claude|codex|copilot|cursor-cli|opencode|pi} ACTIVITY_JSONL LOG_FILE "
            "[SESSION_ID_FILE] [RESUME_STATE CWD MODEL EFFORT [--codex-profile=NAME]]",
            file=sys.stderr,
        )
        return 2
    session_id_path = Path(argv[3]) if len(argv) in {4, 8} else None
    session_capture: Callable[[str], None] | None = None
    if len(argv) in {7, 8}:
        adapter_name = _agent_spec(argv[0]).name
        offset = 4 if len(argv) == 8 else 3

        def explicit_capture(session_id: str) -> None:
            capture_session_id(
                argv[offset],
                adapter=adapter_name,
                session_id=session_id,
                cwd=argv[offset + 1],
                model=argv[offset + 2],
                effort=argv[offset + 3],
                codex_profile=codex_profile,
            )

        session_capture = explicit_capture
    try:
        status = stream_events(
            argv[0],
            Path(argv[1]),
            Path(argv[2]),
            session_capture=session_capture,
        )
    except OSError as exc:
        print(f"adapter event stream failed: {exc}", file=sys.stderr)
        return 1
    if session_id_path is not None:
        try:
            session_id_path.write_text(
                f"{status.session_id}\n" if status.session_id is not None else "",
                encoding="utf-8",
            )
        except OSError as exc:
            # This sidecar only supports best-effort usage collection. Losing it
            # must not turn an otherwise successful native agent run into a
            # failure; resume-state persistence remains fail-closed above.
            print(f"adapter event stream warning: session ID file {session_id_path}: {exc}", file=sys.stderr)
    if not status.resume_ok:
        return RESUME_STATE_FAILURE_RC
    if status.rate_limit_error is not None:
        print(
            f"adapter event stream rate limited: {summary(status.rate_limit_error, None)}",
            file=sys.stderr,
        )
        return RATE_LIMIT_RC
    if status.policy_block_error is not None:
        print(
            f"adapter event stream policy blocked: {summary(status.policy_block_error, None)}",
            file=sys.stderr,
        )
        return POLICY_BLOCKED_RC
    if status.transient_error is not None:
        print(
            f"adapter event stream transient failure: {summary(status.transient_error, None)}",
            file=sys.stderr,
        )
        return TRANSIENT_FAILURE_RC
    if not status.log_ok:
        return 1
    if status.plain_policy_block_error is not None:
        print(
            f"adapter event stream plain policy diagnostic: {summary(status.plain_policy_block_error, None)}",
            file=sys.stderr,
        )
        return PLAIN_POLICY_DIAGNOSTIC_RC
    if status.plain_transient_error is not None:
        print(
            f"adapter event stream plain transient diagnostic: {summary(status.plain_transient_error, None)}",
            file=sys.stderr,
        )
        return PLAIN_TRANSIENT_DIAGNOSTIC_RC
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
