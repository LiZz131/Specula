"""Adapter: copilot-cli
Capabilities: model-select, effort-select, auto-approve, autopilot, background
stop-gate: NOT supported — Copilot CLI has no stop-hook mechanism. The
generic gate env vars (SPECULAR_PHASE/SPECULAR_WORK_DIR; see
src/specular/stop_gate.py) are simply never read here, so the execution
layer fails open by construction; the launcher-side acceptance audit
still applies to runs through this adapter.

Unified interface for invoking GitHub Copilot CLI.

Usage:
  scripts/launch/adapters/copilot-cli.sh [options]

Options:
  --prompt "..."         Task prompt (mutually exclusive with --prompt-file)
  --prompt-file file.md  Read prompt from file (mutually exclusive with --prompt)
  --max-turns N          Mapped to --max-autopilot-continues (0=unlimited, omits flag)
  --model MODEL          AI model to use (default: $COPILOT_MODEL or Copilot CLI default)
  --claude-alias NAME    Accepted for adapter compatibility; ignored
  --effort LEVEL         Reasoning effort; mapped to Copilot CLI's
                         --reasoning-effort (requires Copilot CLI 1.0.4+)
  --log output.log       Log file path (required)
  --resume-state PATH    Persist/resume the exact native Copilot session
  --system-prompt-file F Load F as Copilot custom instructions (an AGENTS.md
                         in a private COPILOT_CUSTOM_INSTRUCTIONS_DIRS entry)
  --background           Run in background, print PID to stdout (default: foreground)
  --help                 Show this help
"""

# Python port of copilot-cli.sh; the behavior, known bugs included, is pinned
# by tests/unit/adapters/test_copilot_cli.py. Run by path from copilot-cli.sh,
# like claude_code.py (see claude-code.sh for why not `python3 -m`).

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import IO

if __package__:
    from .agents.copilot_cli import SPEC
    from .utils import copilot_usage
    from .utils.contract import POLICY_BLOCKED_RC, RATE_LIMIT_RC, TRANSIENT_FAILURE_RC, merge_exit_status
    from .utils.event_stream import StreamStatus, stream_events, stream_exit_status
    from .utils.policy import failed_log_has_policy_block
    from .utils.resume import ResumeStateError, capture_session_id, read_session_id
    from .utils.run_lock import RunLockError, inherited_run_lock_fds
    from .utils.sandbox import wrap as wrap_in_sandbox
    from .utils.termination import Terminated, die_of, terminate_by_exception
    from .utils.transient import failed_log_has_transient_failure
else:
    from agents.copilot_cli import SPEC  # type: ignore[import-not-found, no-redef]
    from utils import copilot_usage  # type: ignore[import-not-found, no-redef]
    from utils.contract import (  # type: ignore[import-not-found, no-redef]
        POLICY_BLOCKED_RC,
        RATE_LIMIT_RC,
        TRANSIENT_FAILURE_RC,
        merge_exit_status,
    )
    from utils.event_stream import (  # type: ignore[import-not-found, no-redef]
        StreamStatus,
        stream_events,
        stream_exit_status,
    )
    from utils.policy import failed_log_has_policy_block  # type: ignore[import-not-found, no-redef]
    from utils.resume import (  # type: ignore[import-not-found, no-redef]
        ResumeStateError,
        capture_session_id,
        read_session_id,
    )
    from utils.run_lock import RunLockError, inherited_run_lock_fds  # type: ignore[import-not-found, no-redef]
    from utils.sandbox import wrap as wrap_in_sandbox  # type: ignore[import-not-found, no-redef]
    from utils.termination import (  # type: ignore[import-not-found, no-redef]
        Terminated,
        die_of,
        terminate_by_exception,
    )
    from utils.transient import (  # type: ignore[import-not-found, no-redef]
        failed_log_has_transient_failure,
    )

HELP = __doc__
ADAPTER = SPEC.name
# Unlike codex (stdin) and claude-code (stdin), the copilot CLI accepts the
# prompt ONLY as a command-line argument (-p <text>) — it exposes no stdin or
# prompt-file input. A single argv argument is capped at MAX_ARG_STRLEN (128 KiB
# on Linux), so an oversized prompt (e.g. a debate turn embedding a prior
# transcript) would otherwise fail deep in exec with a cryptic "Argument list
# too long" and no output. Fail loudly and early, and steer to an agent that can
# take large prompts.
MAX_PROMPT_BYTES = 124000
_FULL_UUID = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")


def _die(message: str) -> int:
    print(f"copilot-cli adapter: {message}", file=sys.stderr)
    return 1


def _shell_pwd() -> str:
    """Bash's ``$PWD``: the logical working directory the wrapper exported."""
    return os.environ.get("PWD") or os.getcwd()


def _tmpdir() -> str:
    """Mirror bash ``${TMPDIR:-/tmp}``."""
    return os.environ.get("TMPDIR") or "/tmp"


def _command_output(data: bytes) -> bytes:
    """Mirror bash ``$(...)``: NUL bytes are dropped, trailing newlines removed."""
    return data.replace(b"\0", b"").rstrip(b"\n")


def _copilot_help() -> str:
    """``copilot --help 2>&1 || true``: what the installed CLI advertises.

    Capability probing is more robust than parsing version strings across
    stable/prerelease channels.
    """
    try:
        result = subprocess.run(["copilot", "--help"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    except OSError:
        return ""
    return result.stdout.decode(errors="replace")


# ── Usage and exit status ──


def collect_usage(session_id: str, log_file: str) -> int:
    """Write ``<log>.usage.json`` from Copilot's session store; return a status."""
    try:
        return int(copilot_usage.main([session_id, log_file]))
    except Exception as exc:  # A crash only means "usage unavailable", as it did in its own process.
        print(f"copilot-cli adapter: usage collection failed: {exc}", file=sys.stderr)
        return 1


def failed_log_status(log_file: str) -> int | None:
    """Classify a failed CLI run from the tail of its plain log, or ``None``."""
    if failed_log_has_policy_block(Path(log_file)):
        return POLICY_BLOCKED_RC
    if failed_log_has_transient_failure(Path(log_file)):
        return TRANSIENT_FAILURE_RC
    return None


def _launch(cmd: list[str], stdout: int | IO[bytes]) -> subprocess.Popen[bytes] | OSError:
    # Like the shell, the provider inherits the run-lock lease as is.
    try:
        lock_fds = inherited_run_lock_fds()
    except RunLockError:
        lock_fds = ()
    try:
        return subprocess.Popen(cmd, stdout=stdout, stderr=subprocess.STDOUT, pass_fds=lock_fds)
    except OSError as exc:
        return exc


def _launch_status(exc: OSError) -> int:
    """A shell reports 127 for a command it cannot find, 126 for one it cannot run."""
    return 127 if isinstance(exc, FileNotFoundError) else 126


def _run_to_log(cmd: list[str], log_file: str) -> int:
    """``cmd > "$LOG_FILE" 2>&1``: the CLI's exit status."""
    try:
        log = open(log_file, "wb")
    except OSError as exc:
        print(f"copilot-cli adapter: {log_file}: {exc.strerror}", file=sys.stderr)
        return 1
    with log:
        process = _launch(cmd, log)
        if isinstance(process, OSError):
            with contextlib.suppress(OSError):
                log.write(f"copilot-cli adapter: failed to launch {cmd[0]}: {process}\n".encode())
            return _launch_status(process)
    return process.wait()


def run_plain(cmd: list[str], log_file: str) -> int:
    """Run Copilot with its output going straight to the log (no activity log)."""
    copilot_rc = _run_to_log(cmd, log_file)
    usage_rc = collect_usage("", log_file)
    rc = merge_exit_status(copilot_rc, 0, failed_log_status=lambda: failed_log_status(log_file))
    # A failed usage write turns an ordinary exit status, success included,
    # into 1; a retry status is kept.
    if usage_rc != 0 and rc not in (RATE_LIMIT_RC, POLICY_BLOCKED_RC, TRANSIENT_FAILURE_RC):
        return 1
    return rc


def _drain(stream: IO[bytes]) -> None:
    with contextlib.suppress(OSError):
        while stream.read(65536):
            pass


def run_streamed(
    cmd: list[str],
    log_file: str,
    activity_log: str,
    copilot_help: str,
    *,
    model: str,
    effort: str,
    resume_state: str,
) -> int:
    """Run Copilot through the event stream, which writes the log and activity log."""
    # JSON streaming arrived after the first Copilot CLI releases. Old clients
    # still stream plain output through the helper without unsupported flags.
    json_stream = "--output-format" in copilot_help
    stream_adapter = "copilot"
    if json_stream:
        cmd = [*cmd, "--output-format", "json"]
        stream_adapter = "copilot-json"
    if "--stream" in copilot_help:
        cmd = [*cmd, "--stream", "on"]

    session_capture: Callable[[str], None] | None = None
    if resume_state:
        resume_cwd = os.getcwd()

        def session_capture(session_id: str) -> None:
            capture_session_id(
                resume_state, adapter=ADAPTER, session_id=session_id, cwd=resume_cwd, model=model, effort=effort
            )

    process = _launch(cmd, subprocess.PIPE)
    source: Iterable[bytes]
    if isinstance(process, OSError):
        copilot_rc = _launch_status(process)
        source = [f"copilot-cli adapter: failed to launch {cmd[0]}: {process}\n".encode()]
    else:
        assert process.stdout is not None
        source = process.stdout

    status: StreamStatus | None = None
    try:
        status = stream_events(
            stream_adapter, Path(activity_log), Path(log_file), source, session_capture=session_capture
        )
        stream_rc = stream_exit_status(status)
    except OSError as exc:
        print(f"adapter event stream failed: {exc}", file=sys.stderr)
        stream_rc = 1
        if not isinstance(process, OSError) and process.stdout is not None:
            _drain(process.stdout)
    if not isinstance(process, OSError):
        if process.stdout is not None:
            with contextlib.suppress(OSError):
                process.stdout.close()
        copilot_rc = process.wait()

    session_id = status.session_id if status is not None and status.session_id is not None else ""
    usage_rc = collect_usage(session_id, log_file)
    rc = merge_exit_status(
        copilot_rc,
        stream_rc,
        # Only a plain stream leaves a failed CLI's diagnostics unclassified.
        failed_log_status=None if json_stream else lambda: failed_log_status(log_file),
    )
    if rc != 0:
        return rc
    return 1 if usage_rc != 0 else 0


# ── Main ──


class _SandboxSetup:
    """The sandbox prefix and the new session directory to remove if unused."""

    def __init__(self, prefix: list[str], new_session_dir: str) -> None:
        self.prefix = prefix
        self.new_session_dir = new_session_dir


def prepare_sandbox(cmd: list[str], resume_session_id: str) -> _SandboxSetup | int:
    """Make this run's own Copilot state writable in the outer srt sandbox.

    Copilot exits when it cannot register its session, so the launch may write
    this one session's directory and lock in $COPILOT_HOME/session-state, chosen
    up front with --session-id for a new session (appended to ``cmd``). Other
    sessions, which a later run may resume, stay read-only, as do settings, MCP
    configuration, agents, skills, hooks and plugins. The session database (the
    token usage that .usage.json reports) is writable too; Copilot keeps it in
    WAL mode, and the WAL files are created first because srt skips a write path
    that does not exist on Linux.
    """
    copilot_home = os.environ.get("COPILOT_HOME", "")
    if not copilot_home:
        home = os.environ.get("HOME", "")
        if not home:
            return _die("SPECULAR_SANDBOX=on needs HOME or COPILOT_HOME to find Copilot's state")
        copilot_home = home + "/.copilot"
    sandbox_session_id = resume_session_id
    if not sandbox_session_id:
        sandbox_session_id = str(uuid.uuid4())
        cmd.extend(["--session-id", sandbox_session_id])
    # srt matches physical paths, so resolve a relative or symlinked COPILOT_HOME.
    try:
        os.makedirs(f"{copilot_home}/session-state/{sandbox_session_id}", exist_ok=True)
        os.makedirs(f"{copilot_home}/session-state/.session-operation-locks", exist_ok=True)
        copilot_home = os.path.realpath(copilot_home, strict=True)
    except OSError:
        return _die("cannot prepare Copilot's session state for the sandbox")
    session_dir = f"{copilot_home}/session-state/{sandbox_session_id}"
    session_lock = f"{copilot_home}/session-state/.session-operation-locks/{sandbox_session_id}.lock"
    store = f"{copilot_home}/session-store.db"
    new_session_dir = "" if resume_session_id else session_dir
    try:
        Path(session_lock).touch()
        if os.path.isfile(store):
            Path(f"{store}-wal").touch()
            Path(f"{store}-shm").touch()
    except OSError:
        if new_session_dir:
            with contextlib.suppress(OSError):
                os.rmdir(new_session_dir)
        return _die("cannot prepare Copilot's session state for the sandbox")
    # The rollback journal matters only while Copilot creates a new database (macOS).
    writes = [session_dir, session_lock, store, f"{store}-wal", f"{store}-shm", f"{store}-journal"]
    prefix = wrap_in_sandbox([], os.environ.get("SPECULAR_WORK_DIR") or _shell_pwd(), write=writes)
    return _SandboxSetup(prefix, new_session_dir)


def main(argv: list[str]) -> int:
    prompt = ""
    prompt_file = ""
    max_turns = ""
    assert SPEC.model_env is not None
    model = os.environ.get(SPEC.model_env, "")
    # Copilot CLI has no effort variable (#10): only --effort sets it.
    effort = os.environ.get(SPEC.effort_env, "") if SPEC.effort_env else ""
    log_file = ""
    resume_state = ""
    resume_state_set = False
    system_prompt_file = ""
    system_prompt_file_set = False

    for arg in argv:
        if arg.startswith("--prompt="):
            prompt = arg.removeprefix("--prompt=")
        elif arg.startswith("--prompt-file="):
            prompt_file = arg.removeprefix("--prompt-file=")
        elif arg.startswith("--max-turns="):
            max_turns = arg.removeprefix("--max-turns=")
        elif arg.startswith("--model="):
            model = arg.removeprefix("--model=")
        elif arg.startswith("--claude-alias=") or arg == "--background":
            pass  # accepted; the launcher does the backgrounding
        elif arg.startswith("--effort="):
            effort = arg.removeprefix("--effort=")
        elif arg.startswith("--log="):
            log_file = arg.removeprefix("--log=")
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

    # The model now carries the wrapper fallback or the explicit flag. Always
    # remove the environment variable before spawning Copilot so `--model=` can
    # genuinely clear an inherited COPILOT_MODEL and return to settings.json /
    # CLI defaults.
    for name in (SPEC.model_env, "SPECULAR_RESUME_STATE", "SPECULAR_RESUME_MODEL", "SPECULAR_RESUME_EFFORT"):
        os.environ.pop(name, None)

    # ── Validate arguments ──
    if prompt and prompt_file:
        return _die("--prompt and --prompt-file are mutually exclusive")
    if not prompt and not prompt_file:
        return _die("one of --prompt or --prompt-file is required")
    if not log_file:
        return _die("--log is required")
    if resume_state_set and not resume_state:
        return _die("--resume-state requires a path")
    if system_prompt_file_set and not system_prompt_file:
        return _die("--system-prompt-file requires a path")
    if system_prompt_file and not os.path.isfile(system_prompt_file):
        return _die(f"system prompt file not found: {system_prompt_file}")

    # ── Resolve prompt ──
    if prompt_file:
        if not os.path.isfile(prompt_file):
            return _die(f"prompt file not found: {prompt_file}")
        try:
            with open(prompt_file, "rb") as f:
                prompt = os.fsdecode(_command_output(f.read()))
        except OSError as exc:
            return _die(f"cannot read prompt file: {exc}")

    # ── Guard prompt size ──
    prompt_bytes = len(os.fsencode(prompt))
    if prompt_bytes > MAX_PROMPT_BYTES:
        error = (
            f"copilot-cli adapter: prompt is {prompt_bytes} bytes, over the ~{MAX_PROMPT_BYTES}-byte limit "
            "the copilot CLI accepts as a command-line argument (it has no stdin/prompt-file input). "
            "Use --agent=codex or --agent=claude-code for large-context or --debate prompts."
        )
        print(error, file=sys.stderr)
        try:
            with open(log_file, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write(error + "\n")
        except OSError:
            print(f"copilot-cli adapter: unable to write diagnostic log: {log_file}", file=sys.stderr)
        return 1

    # ── Build command ──
    #
    # Note: --background is handled by the caller (launch scripts use & directly).
    # The adapter always runs the command in the foreground and redirects to log.
    # Copilot CLI reads skills from project .github/skills/ or global ~/.agents/skills/.
    copilot_help = _copilot_help()
    if "--autopilot" not in copilot_help:
        return _die(
            "autonomous execution requires --autopilot, but the installed Copilot CLI "
            "does not advertise it; upgrade Copilot CLI"
        )

    resume_session_id = ""
    if resume_state:
        if "--output-format" not in copilot_help:
            return _die(
                "--resume-state requires Copilot CLI JSON output so the exact session ID can be captured; "
                "upgrade Copilot CLI"
            )
        if "--resume" not in copilot_help or "--session-id" not in copilot_help:
            return _die(
                "--resume-state requires Copilot CLI 1.0.51+ exact-session resume semantics; upgrade Copilot CLI"
            )
        try:
            saved = read_session_id(resume_state, adapter=ADAPTER, cwd=os.getcwd(), model=model, effort=effort)
        except (OSError, ResumeStateError) as exc:
            print(f"adapter resume state failed: {exc}", file=sys.stderr)
            return 1
        resume_session_id = (saved or "").rstrip("\n")

    # Keep the scripting channel free of version-specific stats footers. Provider
    # diagnostics still go to stderr, which is captured below for policy recovery.
    cmd = ["copilot", "-p", prompt, "--allow-all", "--autopilot", "--silent"]
    # Context-control phases (specular.context_control.CONTEXT_CONTROL_PHASES) get the context tools.
    context_mcp = os.environ.get("SPECULAR_CONTEXT_MCP_JSON", "")
    tlc_tool = os.environ.get("SPECULAR_TLC_TOOL_JSON", "")
    if os.environ.get("SPECULAR_PHASE") in ("incremental", "main") and context_mcp:
        cmd += ["--additional-mcp-config", context_mcp]
    elif tlc_tool:
        cmd += ["--additional-mcp-config", tlc_tool]

    if resume_session_id:
        if not _FULL_UUID.fullmatch(resume_session_id):
            return _die("saved session ID is not a full UUID; refusing ambiguous resume")
        # --session-id creates a blank session when a UUID no longer exists. A full
        # UUID passed to --resume instead fails when no stored session matches, so a
        # stale state can never receive a context-free continuation prompt.
        cmd += ["--resume", resume_session_id]

    if model:
        cmd += ["--model", model]

    if effort:
        if "--reasoning-effort" in copilot_help:
            cmd += ["--reasoning-effort", effort]
        elif "--effort" in copilot_help:
            # Short alias added after the canonical flag; retain this fallback for
            # unusual prerelease builds that advertise only the alias.
            cmd += ["--effort", effort]
        else:
            return _die("--effort requires Copilot CLI 1.0.4+ (installed client does not advertise --reasoning-effort)")

    # Map --max-turns to --max-autopilot-continues (skip if 0 = unlimited)
    if max_turns and max_turns != "0":
        cmd += ["--max-autopilot-continues", max_turns]

    # ── Optional outer srt sandbox ──
    # Opt-in via SPECULAR_SANDBOX=on, read in any letter case as utils/sandbox.py
    # reads it; off/unset leaves the copilot argv unchanged.
    prefix: list[str] = []
    new_session_dir = ""
    if os.environ.get("SPECULAR_SANDBOX", "").lower() == "on":
        if "--session-id" not in copilot_help:
            return _die("SPECULAR_SANDBOX=on requires Copilot CLI --session-id (1.0.51+); upgrade Copilot CLI")
        setup = prepare_sandbox(cmd, resume_session_id)
        if isinstance(setup, int):
            return setup
        prefix, new_session_dir = setup.prefix, setup.new_session_dir

    # From here on the run owns temporary files; remove them on every exit, a
    # termination signal included, as the shell adapter's EXIT trap did.
    temporary_files: list[str] = []
    system_prompt_dir = ""
    terminated: Terminated | None = None
    try:
        with terminate_by_exception():
            # ── System prompt ──
            #
            # Copilot CLI has no system-prompt flag. Its documented
            # COPILOT_CUSTOM_INSTRUCTIONS_DIRS (comma-separated; see `copilot help
            # environment`) adds directories whose AGENTS.md is loaded as custom
            # instructions, which Copilot renders into the system prompt of every
            # session, including --resume, so they survive compaction. The file is
            # staged as AGENTS.md in a private directory appended to any inherited
            # list. Staging failures only lose the system-prompt copy: the rules
            # still lead the prompt.
            if system_prompt_file:
                staged = False
                try:
                    system_prompt_dir = tempfile.mkdtemp(prefix="specular-copilot-rules-", dir=_tmpdir())
                    if "," not in system_prompt_dir:
                        shutil.copy(system_prompt_file, os.path.join(system_prompt_dir, "AGENTS.md"))
                        staged = True
                except OSError:
                    pass
                if staged:
                    inherited = os.environ.get("COPILOT_CUSTOM_INSTRUCTIONS_DIRS", "")
                    os.environ["COPILOT_CUSTOM_INSTRUCTIONS_DIRS"] = (
                        f"{inherited},{system_prompt_dir}" if inherited else system_prompt_dir
                    )
                else:
                    print("copilot-cli adapter: system prompt not staged; continuing without it", file=sys.stderr)

            activity_log = os.environ.get("SPECULAR_ACTIVITY_LOG", "")
            if resume_state and not activity_log:
                try:
                    fd, activity_log = tempfile.mkstemp(
                        prefix="specular-copilot-activity-", suffix=".jsonl", dir=_tmpdir()
                    )
                except OSError:
                    return _die("unable to create temporary activity log for session capture")
                os.close(fd)
                temporary_files.append(activity_log)

            if not activity_log:
                return run_plain([*prefix, *cmd], log_file)
            return run_streamed(
                [*prefix, *cmd],
                log_file,
                activity_log,
                copilot_help,
                model=model,
                effort=effort,
                resume_state=resume_state,
            )
    except Terminated as exc:
        terminated = exc
        return 128 + exc.signum
    finally:
        for path in temporary_files:
            with contextlib.suppress(OSError):
                os.remove(path)
        if system_prompt_dir:
            shutil.rmtree(system_prompt_dir, ignore_errors=True)
        if new_session_dir:
            # rmdir only removes it while empty, i.e. when Copilot never started the session.
            with contextlib.suppress(OSError):
                os.rmdir(new_session_dir)
        if terminated is not None:
            die_of(terminated.signum)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
