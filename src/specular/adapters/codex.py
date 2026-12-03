"""Adapter: codex
Capabilities: max-turns, model-select, effort-select, auto-approve, background, stop-gate, resume

Unified interface for invoking Codex CLI.

Usage:
  scripts/launch/adapters/codex.sh [options]

Options:
  --prompt "..."         Task prompt (mutually exclusive with --prompt-file)
  --prompt-file file.md  Read prompt from file (mutually exclusive with --prompt)
  --max-turns N          Max iterations, 0=unlimited (required) (Not currently supported with Codex, https://github.com/openai/codex/issues/12336)
  --log output.log       Log file path (required)
  --background           Run in background, print PID to stdout (default: foreground)
  --claude-alias NAME    Accepted for launcher compatibility; ignored.
  --model NAME           Model to use; passed to codex as -m. Env: CODEX_MODEL.
                         Empty -> codex config.toml default.
  --effort LEVEL         Reasoning effort (e.g. minimal|low|medium|high|ultra);
                         passed as -c model_reasoning_effort. Env: CODEX_EFFORT.
                         Empty -> codex config.toml default.
  --codex-profile NAME   Codex config profile; passed as -p. The file
                         $CODEX_HOME/NAME.config.toml must exist (Codex itself
                         silently ignores a missing one). No env fallback.
  --resume-state PATH    Persist the exact Codex session ID and resume it when
                         the state already contains one. Never selects --last.
  --system-prompt-file F Pass F's text as Codex developer_instructions (skipped
                         when config.toml sets its own developer_instructions).
  --help                 Show this help
"""

# Python port of codex.sh; the behavior, known bugs included, is pinned by
# tests/unit/adapters/test_codex.py. Run by path from codex.sh, like
# claude_code.py (see claude-code.sh for why not `python3 -m`).

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from types import FrameType
from typing import IO, Any

if __package__:
    from .agents.codex import SPEC
    from .utils.contract import (
        AUTH_REFRESH_FAILURE_RC,
        PLAIN_POLICY_DIAGNOSTIC_RC,
        PLAIN_TRANSIENT_DIAGNOSTIC_RC,
        POLICY_BLOCKED_RC,
        RATE_LIMIT_RC,
        RESUME_STATE_FAILURE_RC,
        TRANSIENT_FAILURE_RC,
    )
    from .utils.event_stream import StreamStatus, stream_events, stream_exit_status
    from .utils.resume import ResumeStateError, capture_session_id, read_session_id
    from .utils.run_lock import RunLockError, inherited_run_lock_fds
    from .utils.sandbox import wrap as wrap_in_sandbox
else:
    from agents.codex import SPEC  # type: ignore[import-not-found, no-redef]
    from utils.contract import (  # type: ignore[import-not-found, no-redef]
        AUTH_REFRESH_FAILURE_RC,
        PLAIN_POLICY_DIAGNOSTIC_RC,
        PLAIN_TRANSIENT_DIAGNOSTIC_RC,
        POLICY_BLOCKED_RC,
        RATE_LIMIT_RC,
        RESUME_STATE_FAILURE_RC,
        TRANSIENT_FAILURE_RC,
    )
    from utils.event_stream import (  # type: ignore[import-not-found, no-redef]
        StreamStatus,
        stream_events,
        stream_exit_status,
    )
    from utils.resume import (  # type: ignore[import-not-found, no-redef]
        ResumeStateError,
        capture_session_id,
        read_session_id,
    )
    from utils.run_lock import RunLockError, inherited_run_lock_fds  # type: ignore[import-not-found, no-redef]
    from utils.sandbox import wrap as wrap_in_sandbox  # type: ignore[import-not-found, no-redef]

HELP = __doc__
ADAPTER = SPEC.name
CCUSAGE = "ccusage@20.0.19"
STOP_GATE_PY = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "stop_gate.py"))
# `grep -E '^[[:space:]]*developer_instructions[[:space:]]*='`, line by line.
_DEVELOPER_INSTRUCTIONS_RE = re.compile(rb"^[ \t\v\f\r]*developer_instructions[ \t\v\f\r]*=", re.MULTILINE)


class _Terminated(Exception):
    """A termination signal arrived while this run owns files to clean up."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def _die(message: str) -> int:
    print(f"codex adapter: {message}", file=sys.stderr)
    return 1


def _strip_suffix(path: str, suffix: str) -> str:
    """Mirror bash ``${path%suffix}``."""
    return path[: -len(suffix)] if path.endswith(suffix) else path


def _codex_home() -> str:
    """Mirror bash ``${CODEX_HOME:-$HOME/.codex}``."""
    return os.environ.get("CODEX_HOME") or os.environ.get("HOME", "") + "/.codex"


def _shell_pwd() -> str:
    """Bash's ``$PWD``: the logical working directory the wrapper exported."""
    return os.environ.get("PWD") or os.getcwd()


def _command_output(data: bytes) -> bytes:
    """Mirror bash ``$(...)``: NUL bytes are dropped, trailing newlines removed."""
    return data.replace(b"\0", b"").rstrip(b"\n")


def merge_exit_status(codex_rc: int, stream_rc: int) -> int:
    """Combine the Codex CLI's exit status with the event stream's."""
    transient_classified = False
    if stream_rc == RESUME_STATE_FAILURE_RC:
        # Session-integrity failure is fail-closed even when the native CLI also
        # reports a retryable status. Never resume a state whose exact ID changed.
        rc = 1
    elif RATE_LIMIT_RC in (codex_rc, stream_rc):
        rc = RATE_LIMIT_RC  # Rate limiting remains the highest-priority retry outcome.
    elif stream_rc == POLICY_BLOCKED_RC:
        rc = POLICY_BLOCKED_RC
    elif codex_rc == POLICY_BLOCKED_RC:
        rc = codex_rc  # Preserve an already-normalized policy outcome over transient status.
    elif codex_rc != 0 and stream_rc == PLAIN_POLICY_DIAGNOSTIC_RC:
        rc = POLICY_BLOCKED_RC
    elif stream_rc == TRANSIENT_FAILURE_RC:
        # A structured provider envelope is authoritative over an ordinary CLI
        # failure (and over an accidental zero exit), but not over 75/76 above.
        rc = TRANSIENT_FAILURE_RC
        transient_classified = True
    elif codex_rc != 0 and stream_rc == PLAIN_TRANSIENT_DIAGNOSTIC_RC:
        rc = TRANSIENT_FAILURE_RC
        transient_classified = True
    elif codex_rc == 0:
        # A plain diagnostic is only actionable when the CLI itself failed.
        # Structured policy failures use POLICY_BLOCKED_RC above and remain
        # authoritative even if a provider CLI accidentally exits zero.
        rc = 0 if stream_rc in (PLAIN_POLICY_DIAGNOSTIC_RC, PLAIN_TRANSIENT_DIAGNOSTIC_RC) else stream_rc
    else:
        rc = codex_rc
    if rc == TRANSIENT_FAILURE_RC and not transient_classified:
        # Native 74 is EX_IOERR; only a classified provider diagnostic may expose
        # Specular's retry/resume contract to the phase runner.
        return 1
    if rc == AUTH_REFRESH_FAILURE_RC:
        return 1  # Likewise never a native passthrough.
    return rc


# ── Usage ──


def _write_usage_json(path: str, session_id: str | None, session_file: str | None) -> None:
    with open(path, "w") as f:
        json.dump(
            {
                "agent": ADAPTER,
                "session_id": session_id,
                "session_file": session_file,
                "total_cost_usd": None,
                "usage": {},
            },
            f,
            indent=2,
        )
        f.write("\n")


def find_rollout(sessions_dir: Path, session_id: str) -> Path | None:
    """The rollout file of exactly this session, or ``None``.

    Normal Codex rollout filenames end in the thread UUID, which is both exact
    and cheap to locate. Fall back to the first session_meta record for layouts
    whose filename does not expose the ID.
    """
    for path in sorted(sessions_dir.rglob("rollout-*.jsonl")):
        if path.is_file() and path.name.endswith(f"-{session_id}.jsonl"):
            return path

    for path in sorted(sessions_dir.rglob("rollout-*.jsonl")):
        try:
            with path.open(encoding="utf-8") as stream:
                first = json.loads(stream.readline())
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if first.get("type") != "session_meta":
            continue
        payload = first.get("payload")
        if isinstance(payload, dict) and payload.get("id") == session_id:
            return path
    return None


class _UnusableReport(Exception):
    """The ccusage report cannot be attributed to this session."""


def ccusage_usage(report: bytes, root_session_file: str, exact_session_id: str, sessions_dir: Path) -> dict[str, Any]:
    """This session's usage, its descendant sessions included, from a ccusage report.

    Raises ``_UnusableReport`` when the report is malformed or lacks the session.
    """
    try:
        data = json.loads(report)
    except ValueError as exc:
        raise _UnusableReport from exc

    parents = {}
    files_by_id = {}
    for path in sorted(sessions_dir.rglob("rollout-*.jsonl")):
        try:
            if not path.is_file():
                continue
            with path.open(encoding="utf-8") as stream:
                first = json.loads(stream.readline())
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if first.get("type") != "session_meta":
            continue
        payload = first.get("payload")
        if not isinstance(payload, dict):
            continue
        session_id = payload.get("id") or payload.get("session_id")
        if not isinstance(session_id, str) or not session_id:
            continue
        files_by_id[session_id] = path.stem
        parent_id = payload.get("parent_thread_id")
        source = payload.get("source")
        subagent = source.get("subagent") if isinstance(source, dict) else None
        if parent_id is None and isinstance(subagent, dict):
            thread_spawn = subagent.get("thread_spawn")
            if isinstance(thread_spawn, dict):
                parent_id = thread_spawn.get("parent_thread_id")
            if parent_id is None:
                parent_id = payload.get("forked_from_id")
        if isinstance(parent_id, str) and parent_id:
            parents[session_id] = parent_id

    included_ids = {exact_session_id}
    changed = True
    while changed:
        changed = False
        for child_id, parent_id in parents.items():
            if parent_id in included_ids and child_id not in included_ids:
                included_ids.add(child_id)
                changed = True

    target_files = {root_session_file}
    target_files.update(files_by_id[session_id] for session_id in included_ids if session_id in files_by_id)

    sessions = data.get("sessions")
    if not isinstance(sessions, list):
        raise _UnusableReport
    rows_by_file = {}
    for session in sessions:
        if not isinstance(session, dict):
            raise _UnusableReport
        session_file = session.get("sessionFile")
        if not isinstance(session_file, str) or not session_file:
            continue
        if session_file in rows_by_file:
            raise _UnusableReport
        rows_by_file[session_file] = session

    root = rows_by_file.get(root_session_file)
    if root is None:
        raise _UnusableReport
    # ccusage omits descendants with no incremental billable events, including
    # fully deduplicated fork history. Those sessions contribute zero usage.
    selected = [rows_by_file[name] for name in sorted(target_files) if name in rows_by_file]

    def token_total(key: str, legacy_key: str | None = None, default: int | None = None) -> int:
        total = 0
        for row in selected:
            value = row.get(key)
            if value is None and legacy_key is not None:
                value = row.get(legacy_key)
            if value is None and default is not None:
                value = default
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
                or (isinstance(value, float) and not value.is_integer())
            ):
                raise _UnusableReport(key)
            total += int(value)
        return total

    costs = []
    for row in selected:
        cost = row.get("costUSD")
        if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost < 0:
            raise _UnusableReport
        costs.append(float(cost))

    usage = {
        "input_tokens": token_total("inputTokens"),
        "cached_input_tokens": token_total("cacheReadTokens", "cachedInputTokens"),
        "cache_write_input_tokens": token_total("cacheCreationTokens", default=0),
        "output_tokens": token_total("outputTokens"),
        "reasoning_output_tokens": token_total("reasoningOutputTokens"),
        "total_tokens": token_total("totalTokens"),
    }
    return {
        "agent": ADAPTER,
        "session_id": exact_session_id,
        "session_file": root_session_file,
        "total_cost_usd": math.fsum(costs),
        "usage": usage,
    }


def _ccusage_report(root_session_file: str, exact_session_id: str, sessions_dir: Path) -> str | None:
    """The usage JSON text from ccusage, or ``None`` when it is unavailable."""
    try:
        result = subprocess.run(
            ["npx", "--yes", CCUSAGE, "codex", "session", "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    try:
        usage = ccusage_usage(result.stdout, root_session_file, exact_session_id, sessions_dir)
    except (_UnusableReport, OSError, AttributeError, TypeError):
        # Any report or session layout the post-processor cannot read means
        # "usage unavailable", never a failed run.
        return None
    return json.dumps(usage, indent=2)


def write_usage_file(
    log_file: str,
    exact_session_id: str,
    *,
    resume_state: str,
    resume_cwd: str,
    model: str,
    effort: str,
    codex_profile: str,
) -> int:
    """Write ``<log>.usage.json`` for exactly this session; return a status."""
    sessions_dir = Path(_codex_home() + "/sessions")
    usage_file = _strip_suffix(log_file, ".log") + ".usage.json"

    if resume_state:
        try:
            exact_session_id = _read_resume_session_id(resume_state, resume_cwd, model, effort, codex_profile)
        except (OSError, ResumeStateError) as exc:
            print(f"adapter resume state failed: {exc}", file=sys.stderr)
            return 1

    try:
        _write_usage_json(usage_file, exact_session_id or None, None)
    except OSError as exc:
        print(f"codex adapter: usage write failed: {exc}", file=sys.stderr)
        return 1

    if not exact_session_id:
        print("codex adapter: usage unavailable: exact thread.started ID was not captured", file=sys.stderr)
        return 0

    if not sessions_dir.is_dir():
        print(f"codex adapter: usage unavailable: sessions directory not found: {sessions_dir}", file=sys.stderr)
        return 0

    # Every run is keyed exclusively by the documented thread.started ID from
    # this Codex stream. Never guess with timestamps (or `--last`): another
    # concurrent Codex process may be creating or resuming a rollout.
    try:
        session_path = find_rollout(sessions_dir, exact_session_id)
    except OSError:
        session_path = None
    if session_path is None:
        print(f"codex adapter: usage unavailable: session {exact_session_id} was not found", file=sys.stderr)
        return 0

    session_file = _strip_suffix(session_path.name, ".jsonl")

    report: str | None = None
    if shutil.which("npx"):
        report = _ccusage_report(session_file, exact_session_id, sessions_dir)
        if report is None:
            print(f"codex adapter: usage unavailable for session {exact_session_id}", file=sys.stderr)
    else:
        print("codex adapter: usage unavailable: npx was not found", file=sys.stderr)

    try:
        if report is not None:
            # No trailing newline, as the shell adapter wrote it.
            with open(usage_file, "w") as f:
                f.write(report)
        else:
            _write_usage_json(usage_file, exact_session_id, session_file)
    except OSError as exc:
        print(f"codex adapter: usage write failed: {exc}", file=sys.stderr)
        return 1
    return 0


# ── Run ──


def _read_resume_session_id(resume_state: str, cwd: str, model: str, effort: str, codex_profile: str) -> str:
    return (
        read_session_id(
            resume_state,
            adapter=ADAPTER,
            cwd=cwd,
            model=model,
            effort=effort,
            codex_profile=codex_profile,
        )
        or ""
    )


def _code_mode_state(prefix: list[str]) -> str | None:
    """Codex's resolved ``code_mode`` feature, ``true`` or ``false``; ``None`` on failure."""
    try:
        result = subprocess.run(
            [*prefix, "codex", "features", "list"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            check=False,
        )
    except OSError as exc:
        print(f"codex adapter: {exc}", file=sys.stderr)
        result = None
    if result is None or result.returncode != 0:
        print("codex adapter: could not read the configured Code Mode state", file=sys.stderr)
        return None
    # awk '$1 == "code_mode" {print $NF}'
    values = [
        fields[-1] for line in result.stdout.splitlines() if (fields := line.split()) and fields[0] == b"code_mode"
    ]
    state = _command_output(b"\n".join(values)).decode(errors="replace")
    if state not in ("true", "false"):
        print("codex adapter: Code Mode state was missing or invalid", file=sys.stderr)
        return None
    return state


def _feed(stdin: IO[bytes], data: bytes) -> None:
    """``printf '%s' "$PROMPT" | codex``: a CLI that stops reading is not an error."""
    with contextlib.suppress(OSError):
        stdin.write(data)
    with contextlib.suppress(OSError):
        stdin.close()


def _drain(stream: IO[bytes]) -> None:
    with contextlib.suppress(OSError):
        while stream.read(65536):
            pass


def run_codex(
    log_file: str,
    prompt: bytes,
    *,
    model: str,
    effort: str,
    codex_profile: str,
    system_prompt_file: str,
    resume_state: str,
    resume_cwd: str,
    resume_session_id: str,
) -> int:
    last_message_file = _strip_suffix(log_file, ".log") + ".last-message.txt"
    activity_log = os.environ.get("SPECULAR_ACTIVITY_LOG") or "/dev/null"
    # ── Optional outer srt sandbox (M1.3) ──
    # Opt-in via SPECULAR_SANDBOX=on (exactly; see #8); additive — off/unset
    # leaves the codex argv byte-for-byte. One outer layer wraps codex and every
    # descendant (TLC/MCP/build); the inner --dangerously-bypass-approvals-and-sandbox
    # stays (YOLO, no nested second sandbox).
    prefix: list[str] = []
    if os.environ.get("SPECULAR_SANDBOX") == "on":
        prefix = wrap_in_sandbox([], os.environ.get("SPECULAR_WORK_DIR") or _shell_pwd())
    code_mode_enabled = ""
    tlc_tool = os.environ.get("SPECULAR_TLC_TOOL_CODEX", "")
    if tlc_tool:
        # A nested override replaces boolean code_mode=true with a table. Preserve
        # Codex's resolved feature state in the same environment as the session.
        state = _code_mode_state(prefix)
        if state is None:
            return 1
        code_mode_enabled = state
    # Feed the prompt via stdin (`-`), never as one argv element: Linux caps a
    # single argument at MAX_ARG_STRLEN, while confirmation/debate prompts can be
    # substantially larger.
    cmd = [*prefix, "codex", "exec", "--dangerously-bypass-approvals-and-sandbox"]
    cmd += ["--output-last-message", last_message_file]
    # Keep one large tool result from jumping past Codex's auto-compaction point.
    cmd += ["-c", "tool_output_token_limit=10000"]
    # Context-control phases (specular.context_control.CONTEXT_CONTROL_PHASES) get the context tools.
    context_config = os.environ.get("SPECULAR_CONTEXT_CODEX_CONFIG", "")
    if os.environ.get("SPECULAR_PHASE") in ("incremental", "main") and context_config:
        cmd += ["-c", f"mcp_servers.specular_context={context_config}"]
    if tlc_tool:
        cmd += ["-c", f"mcp_servers.specular_tlc={tlc_tool}"]
        # Keep a blocking TLC wait out of Code Mode's yielding exec/wait loop.
        cmd += ["-c", 'features.code_mode.direct_only_tool_namespaces=["mcp__specular_tlc"]']
        cmd += ["-c", f"features.code_mode.enabled={code_mode_enabled}"]
    # Model / reasoning effort (additive — empty leaves codex config.toml default).
    if model:
        cmd += ["-m", model]
    if effort:
        cmd += ["-c", f"model_reasoning_effort={effort}"]
    if codex_profile:
        cmd += ["-p", codex_profile]
    # Codex has no system-prompt file flag; its documented `developer_instructions`
    # config string is injected into the session as developer instructions and
    # survives compaction. It is an exec-level override, so it also applies to
    # `resume`. The text is encoded as a TOML basic string (JSON string escapes
    # are valid TOML) and travels in argv, so it must stay small. A user's own
    # config.toml developer_instructions is never replaced: the rules then stay in
    # the task prompt only. Only the base config.toml is checked (#21).
    if system_prompt_file:
        codex_config = _codex_home() + "/config.toml"
        try:
            with open(codex_config, "rb") as f:
                user_sets_it = os.path.isfile(codex_config) and bool(_DEVELOPER_INSTRUCTIONS_RE.search(f.read()))
        except OSError:
            user_sets_it = False
        if user_sets_it:
            print(
                f"codex adapter: {codex_config} sets developer_instructions; "
                "leaving it in place (system prompt file not applied)",
                file=sys.stderr,
            )
        else:
            try:
                with open(system_prompt_file, encoding="utf-8") as stream:
                    text = stream.read()
            except (OSError, UnicodeError):
                return _die(f"cannot read system prompt file: {system_prompt_file}")
            developer_instructions = json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")
            cmd += ["-c", f"developer_instructions={developer_instructions}"]
    if resume_session_id:
        cmd += ["resume", resume_session_id]
    cmd += ["--json", "-"]

    # Never let a failed/retried turn reuse the preceding turn's answer.
    try:
        os.remove(last_message_file)
    except FileNotFoundError:
        pass
    except OSError as exc:
        return _die(f"cannot remove {last_message_file}: {exc}")

    session_capture: Callable[[str], None] | None = None
    if resume_state:

        def session_capture(session_id: str) -> None:
            capture_session_id(
                resume_state,
                adapter=ADAPTER,
                session_id=session_id,
                cwd=resume_cwd,
                model=model,
                effort=effort,
                codex_profile=codex_profile,
            )

    # Like the shell pipeline, the provider inherits the run-lock lease as is.
    try:
        lock_fds = inherited_run_lock_fds()
    except RunLockError:
        lock_fds = ()
    process: subprocess.Popen[bytes] | None = None
    source: Iterable[bytes]
    try:
        process = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=lock_fds
        )
    except OSError as exc:
        # A shell prints the launch failure into the pipeline and reports 126/127.
        codex_rc = 127 if isinstance(exc, FileNotFoundError) else 126
        source = [f"codex adapter: failed to launch {cmd[0]}: {exc}\n".encode()]
    else:
        assert process.stdin is not None and process.stdout is not None
        feeder = threading.Thread(target=_feed, args=(process.stdin, prompt), daemon=True)
        feeder.start()
        source = process.stdout

    status: StreamStatus | None = None
    try:
        status = stream_events(ADAPTER, Path(activity_log), Path(log_file), source, session_capture=session_capture)
        stream_rc = stream_exit_status(status)
    except OSError as exc:
        print(f"adapter event stream failed: {exc}", file=sys.stderr)
        stream_rc = 1
        if process is not None and process.stdout is not None:
            _drain(process.stdout)
    if process is not None:
        if process.stdout is not None:
            with contextlib.suppress(OSError):
                process.stdout.close()
        codex_rc = process.wait()

    codex_rc = merge_exit_status(codex_rc, stream_rc)

    exact_session_id = ""
    if not resume_state and status is not None and status.session_id is not None:
        exact_session_id = status.session_id

    usage_rc = write_usage_file(
        log_file,
        exact_session_id,
        resume_state=resume_state,
        resume_cwd=resume_cwd,
        model=model,
        effort=effort,
        codex_profile=codex_profile,
    )
    if codex_rc != 0:
        return codex_rc
    return usage_rc


# ── Stop gate (execution layer) ──


def _hooks_root() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        return _shell_pwd()
    if result.returncode != 0:
        return _shell_pwd()
    return os.fsdecode(_command_output(result.stdout))


def arm_stop_gate() -> str | None:
    """Write the Stop hook for this run; return the hooks root to clean up, if any.

    Generic gate interface: the phase launcher exports SPECULAR_PHASE +
    SPECULAR_WORK_DIR (see src/specular/stop_gate.py). Parallel workers may
    narrow gate state/PID scanning with SPECULAR_STOP_GATE_WORK_DIR. Codex
    discovers hooks from the project layer (<git toplevel of cwd>/.codex/hooks.json),
    so arm the gate by writing a Stop hook there; per-run specifics travel via
    env, so the file content is identical for every run. A hooks.json THIS run
    created is removed again on exit, so foreign checkouts are not left
    polluted; a pre-existing foreign hooks.json is never touched — the gate
    disarms with a warning instead (the launcher-side acceptance audit still
    applies). Known limitation: concurrent codex agents sharing one toplevel
    race that cleanup (hooks are read at codex startup, so running agents are
    unaffected).

    The whole setup is fail-open: any failure disarms the gate with a warning,
    never stops the adapter before codex even starts.
    """
    work_dir = os.environ.get("SPECULAR_WORK_DIR", "")
    gate_work_dir = os.environ.get("SPECULAR_STOP_GATE_WORK_DIR") or work_dir
    if not (
        os.environ.get("SPECULAR_PHASE")
        and work_dir
        and (os.environ.get("SPECULAR_STOP_GATE") or "on") != "off"
        and os.path.isdir(work_dir)
        and os.path.isdir(gate_work_dir)
    ):
        return None
    hooks_root = _hooks_root()
    hooks_file = os.path.join(hooks_root, ".codex", "hooks.json")
    preexisted = os.path.exists(hooks_file)
    try:
        armed = subprocess.run([sys.executable, STOP_GATE_PY, "reset", gate_work_dir], check=False).returncode == 0
    except OSError:
        armed = False
    if armed:
        if not preexisted:
            hook = (
                '{\n  "hooks": {\n    "Stop": [\n      { "hooks": [ { "type": "command", '
                f'"command": "python3 \'{STOP_GATE_PY}\' codex", "timeout": 60 }} ] }}\n    ]\n  }}\n}}\n'
            )
            try:
                os.makedirs(os.path.join(hooks_root, ".codex"), exist_ok=True)
                with open(hooks_file, "w") as f:
                    f.write(hook)
            except OSError as exc:
                print(f"codex adapter: {exc}", file=sys.stderr)
                armed = False
        else:
            try:
                with open(hooks_file, "rb") as f:
                    has_gate = b"stop_gate.py" in f.read()
            except OSError:
                has_gate = False
            if not has_gate:
                print(
                    f"codex adapter: {hooks_file} exists without the stop gate; "
                    "leaving it untouched (gate disarmed for this run)",
                    file=sys.stderr,
                )
    if not armed:
        print("codex adapter: stop-gate setup failed; continuing without the gate", file=sys.stderr)
    if not preexisted and os.path.exists(hooks_file):
        return hooks_root
    return None


def _disarm_stop_gate(hooks_root: str) -> None:
    with contextlib.suppress(OSError):
        os.remove(os.path.join(hooks_root, ".codex", "hooks.json"))
    with contextlib.suppress(OSError):
        os.rmdir(os.path.join(hooks_root, ".codex"))


@contextlib.contextmanager
def _terminate_by_exception() -> Iterator[None]:
    """Turn termination signals into ``_Terminated`` so cleanup still runs."""

    def _raise(signum: int, _frame: FrameType | None) -> None:
        raise _Terminated(signum)

    previous = {signum: signal.signal(signum, _raise) for signum in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)}
    try:
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def main(argv: list[str]) -> int:
    prompt = ""
    prompt_file = ""
    max_turns = ""
    log_file = ""
    resume_state = ""
    resume_state_set = False
    codex_profile = ""
    codex_profile_set = False
    system_prompt_file = ""
    system_prompt_file_set = False
    # Read adapter-specific environment defaults before parsing so an explicit
    # empty flag can still win and clear them.
    assert SPEC.model_env is not None and SPEC.effort_env is not None
    effort = os.environ.get(SPEC.effort_env, "")
    model = os.environ.get(SPEC.model_env, "")

    for arg in argv:
        if arg.startswith("--prompt="):
            prompt = arg.removeprefix("--prompt=")
        elif arg.startswith("--prompt-file="):
            prompt_file = arg.removeprefix("--prompt-file=")
        elif arg.startswith("--max-turns="):
            max_turns = arg.removeprefix("--max-turns=")
        elif arg.startswith("--log="):
            log_file = arg.removeprefix("--log=")
        elif arg == "--background" or arg.startswith("--claude-alias="):
            pass  # accepted; the launcher does the backgrounding
        elif arg.startswith("--effort="):
            effort = arg.removeprefix("--effort=")
        elif arg.startswith("--model="):
            model = arg.removeprefix("--model=")
        elif arg.startswith("--codex-profile="):
            codex_profile = arg.removeprefix("--codex-profile=")
            codex_profile_set = True
        elif arg.startswith("--resume-state="):
            resume_state = arg.removeprefix("--resume-state=")
            resume_state_set = True
        elif arg.startswith("--system-prompt-file="):
            system_prompt_file = arg.removeprefix("--system-prompt-file=")
            system_prompt_file_set = True
        elif arg in ("--help", "-h"):
            print(HELP)
            return 0
        else:
            return _die(f"unknown option: {arg}")

    # The resolved values are carried by argv below.  Do not leak the wrapper's
    # fallback variables into Codex itself: an explicit `--model=` / `--effort=`
    # must genuinely return to config.toml defaults.
    for name in (
        SPEC.model_env,
        SPEC.effort_env,
        "SPECULAR_RESUME_STATE",
        "SPECULAR_RESUME_MODEL",
        "SPECULAR_RESUME_EFFORT",
    ):
        os.environ.pop(name, None)

    # ── Validate arguments ──
    if prompt and prompt_file:
        return _die("--prompt and --prompt-file are mutually exclusive")
    if not prompt and not prompt_file:
        return _die("one of --prompt or --prompt-file is required")
    if not max_turns:
        # Required but never used: Codex has no turn limit (#9).
        return _die("--max-turns is required")
    if not log_file:
        return _die("--log is required")
    if resume_state_set and not resume_state:
        return _die("--resume-state requires a path")
    if resume_state and os.path.isdir(resume_state):
        return _die(f"--resume-state must be a file path: {resume_state}")
    if system_prompt_file_set and not system_prompt_file:
        return _die("--system-prompt-file requires a path")
    if system_prompt_file and not os.path.isfile(system_prompt_file):
        return _die(f"system prompt file not found: {system_prompt_file}")
    if codex_profile_set:
        if not codex_profile or "/" in codex_profile or codex_profile in (".", ".."):
            return _die("--codex-profile requires a profile name")
        # Codex falls back to the base config when the profile file is missing,
        # which would silently run the wrong model/provider.
        codex_profile_file = f"{_codex_home()}/{codex_profile}.config.toml"
        if not os.path.isfile(codex_profile_file):
            return _die(f"Codex profile file not found: {codex_profile_file}")

    # ── Resolve prompt ──
    if prompt_file:
        if not os.path.isfile(prompt_file):
            return _die(f"prompt file not found: {prompt_file}")
        try:
            with open(prompt_file, "rb") as f:
                prompt_bytes = _command_output(f.read())
        except OSError as exc:
            return _die(f"cannot read prompt file: {exc}")
    else:
        prompt_bytes = os.fsencode(prompt)

    resume_cwd = os.getcwd()
    resume_session_id = ""
    if resume_state:
        try:
            resume_session_id = _read_resume_session_id(resume_state, resume_cwd, model, effort, codex_profile)
        except (OSError, ResumeStateError) as exc:
            print(f"adapter resume state failed: {exc}", file=sys.stderr)
            return _die(f"invalid or incompatible resume state: {resume_state}")

    hooks_root = arm_stop_gate()
    terminated: _Terminated | None = None
    try:
        with _terminate_by_exception() if hooks_root is not None else contextlib.nullcontext():
            # Launch scripts already background the adapter process when they
            # pass --background. Keep Codex in this adapter's foreground so the
            # parent can wait on the real work.
            return run_codex(
                log_file,
                prompt_bytes,
                model=model,
                effort=effort,
                codex_profile=codex_profile,
                system_prompt_file=system_prompt_file,
                resume_state=resume_state,
                resume_cwd=resume_cwd,
                resume_session_id=resume_session_id,
            )
    except _Terminated as exc:
        terminated = exc
        return 128 + exc.signum
    finally:
        if hooks_root is not None:
            _disarm_stop_gate(hooks_root)
        if terminated is not None:
            # Die of the signal itself, as the shell adapter did after its EXIT trap.
            signal.signal(terminated.signum, signal.SIG_DFL)
            os.kill(os.getpid(), terminated.signum)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
