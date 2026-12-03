"""Adapter exit codes: the contract between adapters and the phase runner.

Each code is defined here once. ``scripts/launch/adapters/codex.sh`` and
``copilot-cli.sh`` keep shell copies until they are ported to Python.
"""

from __future__ import annotations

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
