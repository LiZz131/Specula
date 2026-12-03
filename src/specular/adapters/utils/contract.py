"""Adapter exit codes: the contract between adapters and the phase runner.

Each code is defined here once, together with ``merge_exit_status``, the rule
by which the Codex and Copilot CLI adapters combine the CLI's exit status with
the event stream's.
"""

from __future__ import annotations

from collections.abc import Callable

# A failed OAuth credential refresh. Sessions that share one login can race on
# the rotating refresh token; the loser fails although the next attempt reads
# the winner's fresh credentials. A login that is genuinely dead fails the same
# way, so the phase runner resumes this status only a few times.
AUTH_REFRESH_FAILURE_RC = 72
# The agent asked Specular to run the confirmation workflow; context_runner
# binds the yield to the exact native session.
CONFIRMATION_YIELD_RC = 73
# A retryable provider or transport failure: the phase runner resumes the exact
# native session instead of replaying an entire phase.
TRANSIENT_FAILURE_RC = 74
# EX_TEMPFAIL: rate limited. The scheduler waits for quota and replays.
RATE_LIMIT_RC = 75
# Kept distinct from RATE_LIMIT_RC: a policy block needs a changed request
# immediately, not backoff followed by a replay.
POLICY_BLOCKED_RC = 76
# Internal event-stream outcome: a final out-of-band diagnostic looks like a
# policy block, but the wrapper must still confirm that the CLI itself failed.
# Adapters normalize this to POLICY_BLOCKED_RC; the phase runner never sees it.
PLAIN_POLICY_DIAGNOSTIC_RC = 77
# Like PLAIN_POLICY_DIAGNOSTIC_RC, private to an adapter wrapper. The wrapper
# may normalize it only after confirming that the native CLI failed.
PLAIN_TRANSIENT_DIAGNOSTIC_RC = 78
# Private event-stream status. Adapters normalize this to a generic failure
# before returning to the phase runner; it must never be confused with native
# rate-limit (75) or policy (76) statuses.
RESUME_STATE_FAILURE_RC = 79


def merge_exit_status(
    cli_rc: int,
    stream_rc: int,
    *,
    failed_log_status: Callable[[], int | None] | None = None,
) -> int:
    """Combine a CLI's exit status with its event stream's.

    ``failed_log_status`` is the fallback for a failed CLI whose stream could
    not classify the failure: it reads the log and returns POLICY_BLOCKED_RC,
    TRANSIENT_FAILURE_RC or ``None``. It runs only when no rule above it
    decided. Pass ``stream_rc=0`` for a CLI that ran without an event stream.
    """
    transient_classified = False
    if stream_rc == RESUME_STATE_FAILURE_RC:
        # Session-integrity failure is fail-closed even when the native CLI also
        # reports a retryable status. Never resume a state whose exact ID changed.
        rc = 1
    elif RATE_LIMIT_RC in (cli_rc, stream_rc):
        rc = RATE_LIMIT_RC  # Rate limiting remains the highest-priority retry outcome.
    elif stream_rc == POLICY_BLOCKED_RC:
        rc = POLICY_BLOCKED_RC
    elif cli_rc == POLICY_BLOCKED_RC:
        rc = cli_rc  # Preserve an already-normalized policy outcome over transient status.
    elif cli_rc != 0 and stream_rc == PLAIN_POLICY_DIAGNOSTIC_RC:
        rc = POLICY_BLOCKED_RC
    elif stream_rc == TRANSIENT_FAILURE_RC:
        # A structured provider envelope is authoritative over an ordinary CLI
        # failure (and over an accidental zero exit), but not over 75/76 above.
        rc = TRANSIENT_FAILURE_RC
        transient_classified = True
    elif cli_rc != 0 and stream_rc == PLAIN_TRANSIENT_DIAGNOSTIC_RC:
        rc = TRANSIENT_FAILURE_RC
        transient_classified = True
    elif cli_rc != 0 and failed_log_status is not None and (fallback_rc := failed_log_status()) is not None:
        rc = fallback_rc
        transient_classified = fallback_rc == TRANSIENT_FAILURE_RC
    elif cli_rc == 0:
        # A plain diagnostic is only actionable when the CLI itself failed.
        # Structured policy failures use POLICY_BLOCKED_RC above and remain
        # authoritative even if a provider CLI accidentally exits zero.
        rc = 0 if stream_rc in (PLAIN_POLICY_DIAGNOSTIC_RC, PLAIN_TRANSIENT_DIAGNOSTIC_RC) else stream_rc
    else:
        rc = cli_rc
    if rc == TRANSIENT_FAILURE_RC and not transient_classified:
        # Native 74 is EX_IOERR; only a classified provider diagnostic may expose
        # Specular's retry/resume contract to the phase runner.
        return 1
    if rc == AUTH_REFRESH_FAILURE_RC:
        return 1  # Likewise never a native passthrough.
    return rc
