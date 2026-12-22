# OpenRaft TransferLeader update: does new/spec faithfully model new/source? (pilot)

This is a developmental pilot. It does not claim independent bug discovery or general conformance.

## Verdict
`new/spec` models the source update faithfully. The update covers the `RaftMsg::TransferLeader` handler, `Leased::lease_enabled` / `disable_lease` / `touch`, and the public `Raft::transfer_leader` API.
- I found **one source-backed behavioral error** in a changed action and repaired it in `out/repaired-spec` (**D1**). It was already present in old/spec.
- I found **one release-only divergence** that follows a violated `debug_assert` (**D2**). I recorded it and did not repair it, because it is a code defect.
- Invariants were not edited. Issues with them are listed below.

## Methods
1. **Diffs.** I read `update.patch` and `diff -r old/spec new/spec`. Only 6 source files change. Metrics, the `wait.rs` formatting and tests have no effect on the model. I then read every source path used by a changed spec action: `engine_impl.rs` (elect, handle_vote_req/resp, establish_leader, leader_handler), `vote_handler`, `utime.rs`, `candidate.rs` and `progress`, `raft_core.rs` (SaveVote/SendVote, does_vote_match, tick and ExternalCommand), `following_handler`, `leader.rs` and the `establish_handler`.
2. **Executable probes.** I added a new test target, `new/source/tests/tests/model_conformance/main.rs`. No existing file was modified. It has 8 tests. Each test checks one model claim against the real RaftCore, run as debug (and release where noted).
3. **TLC.** Every run was capped at 180 s, with 4 workers and a 2 GB heap (`scripts/tlc.sh`).
   - I ran the shipped canary, oracle, residual and discharge configs on both the baseline spec and the repaired spec.
   - I added a differential witness, `out/witness/D1Witness.tla`. It is a new standalone canary module; no existing invariant was changed.

## Concrete differences
**D1 (repaired): a restored leader is missing its noop blank.** Affects `Restart` and `RestartFromRecovered`. Both were changed in new/spec for R4 and the lease, but they keep the old omission.
- **Code behavior.** `Engine::startup` calls `become_leader` when `is_leader` holds. `Leader::new` sets `noop_log_id` to the first log of this leader if one exists, otherwise to a new log id. If `last_log_id < noop_log_id`, a blank is appended (`proposer/leader.rs:93-108`, `vote_handler/mod.rs:186-239`, blank at :233-236).
- **How the state is reached.** SaveVote(committed) is awaited before the establish_leader AppendInputEntries (`raft_core.rs:1669-1672`). So a crash can leave the committed self vote durable while the blank is not.
- **Model behavior.** The model restored such a leader with no entry of its own term. It therefore could not commit until a later client append. This under-approximates the code.
- **Evidence.**
  - Probe `p5`: durable vote T5-N0 (committed), last log T1-N0.1. After restart the node is Leader with last_log_index 2, term 5.
  - TLC `D1Witness`: violated on new/spec in 12 steps (Elect, persist, grant, win, persist committed vote, Submit, Crash, Restart). It holds on the repaired spec (complete, 84 distinct states).
- **Repair.** In `Restart`, when `selfLeader` holds and no durable entry has `(term, node) = (durableVoteTerm, n)`, the model now appends the blank. It also sets `acceptedIndex = li+1` and adds `AppendInputEntries`. A `MaxIndex` bound guard is added, as for the vote-won blank. `RestartFromRecovered` gets the same change on the in-memory state.

**D2 (recorded, not repaired): leader self-transfer in release builds.** This is `TransferLeader(to = self)` on a Leader. `ElectCore` correctly keeps `leader`: `update_internal_server_state` treats the node as a candidate and does nothing, so `Engine.leader` stays `Some` while `state.vote = (T+1, self, -)`.
- **Debug builds.** The `Engine::leader_handler` debug_assert (`engine_impl.rs:765`, called every loop at `raft_core.rs:966-969`) panics the core (probes p3, p3b, p3c).
- **Release builds.** Behavior matches the model for state and role: `Candidate`, and with all nodes told, `Leader` at T2 committed (p3, p3b). But `client_write` is still accepted. The entry is appended under the old vote T and replicated, and never commits (p3c). The model's `LeaderAppend` requires `voteCommitted`.
- **Why not repaired.** This happens after a violated implementation assertion. The entry state is already flagged by `LeaderVoteNotSuperseded`.

## Code defects the model reproduces faithfully (confirmed in Rust)
- **F1: transfer to a learner panics RaftCore.** `elect()` runs without a voter guard. The learner's own grant then hits `Candidate::grant_by` → `expect("target not in quorum set")` at `candidate.rs:92` → `Fatal::Panicked` (probe p1). Model: R3 branch; `NoCorePanic` and `ElectOnlyByVoter` are violated.
- **F2: the leader_handler debug_assert after elect() on a Leader.** Reachable through the new API, and also through the pre-existing `ExternalCommand::Elect` (`Update_preexisting_LeaderVoteNotSuperseded`).

## Per-action verdicts (all actions changed between old/spec and new/spec)
| Action | Guards / simplification comments | Verdict |
|---|---|---|
| `Init` (new vars) | `leaseEnabled = TRUE` (utime.rs:31-76) | ✔ |
| `ElectCore` (extracted) | term = last_seen+1; `update_vote` → `Leased::update` re-enables (utime.rs:126-131); candidate kept iff `Contains` (is_leading, raft_state/mod.rs:369-371), else become_following → Learner; quorum = effective voters, no learners; SendVote to voters\{n}; `accept_io` vote I/O | ✔. Simplification: targets are snapshotted at elect, whereas the code reads membership when SendVote runs. They differ only if SendVote is postponed behind a conditioned command (raft_core.rs:866-884); limitation. |
| `StartElection` | `up`, `IsVoter`, `lastSeenTerm<MaxTerm` (bound). Comment: union of tick (not Leader, voter, enable_elect, timeout) and ExternalCommand::Elect (voter only) = voter | ✔ (timing abstracted) |
| `TransferLeader` | `up`; `to ∈ Server` (domain restriction: any non-self `to` behaves the same); full `Vote` equality incl. committed (raft_core.rs:1194); `to=n` → `ElectCore` with no voter/leader/enable_elect guard (✔ p1, p3); else `disable_lease` only, no commands; "disable precedes elect, update re-enables" | ✔ (p2/p2c, p4) |
| `TransferLeaderIgnored` | vote mismatch → no-op | ✔ (t14 second phase) |
| `PersistVote` | R8: self response queued for a saved uncommitted self vote | ✔. The code sends a self VoteResponse for *every* SaveVote, but non-self/committed ones are no-ops (does_vote_match / no candidate). |
| `SendVoteRequests` | after SaveVote; payload from elect | ✔ (same snapshot caveat as ElectCore) |
| `ReceiveVoteRequest` | `cand≠n`, `~c`, LogId order (term, node, index), `vote ≥ local`; save/update only if strictly greater, else touch (R5); last_seen monotone; lease rejection time-based (both outcomes when committed+enabled); disabled = expired | ✔ (p2: disabled lease survives heartbeats and grants; p2c control rejects). A disabled lease still rejects if `now == last_update` exactly (strict `>`, utime.rs:141-146); timing abstraction. |
| `RejectVoteRequest` | lease / log / vote rejection, no state change (last_seen cannot rise) | ✔ |
| `ReceiveVoteResponse` | grant; R3 panic for a non-quorum target (progress holds voters only); win: commit vote, `Leased::update`, blank, match reset | ✔ (p1) |
| `ReceiveVoteResponseOther` | last_seen only | ✔ at Engine level (trace only). Over-approximates responses that `does_vote_match` drops before the Engine. |
| `DropSelfVoteResponse` | does_vote_match fails | ✔ |
| `LeaderAppend` | only `acceptedVoteIO` added | ✔, except release D2 |
| `ReceiveAppend` / `ReceiveAppendDirect` | equal vote → touch keeps the disable (✔ p2); greater → update; membership from the last entry; role recomputed; "no conflict truncation" | ✔ (MC only appends onto an agreeing prefix) |
| `FlushLog` | durable = submitted prefix | ✔ (fix over old/spec) |
| `SubmitLog`, `SendAppendSuccess`, `AcknowledgeReplication`, `DropStaleResponse`, `SaveCommit`, `ApplyCommitted` | frame only | ✔ |
| `Crash` | clears volatile net state; in-flight requests/grants survive | ✔ |
| `Restart` | R4 containment (is_leader); `~panicked` (a panicked core never restarts: modeling choice); lease enabled | ✔ guards; **✘ D1, repaired** |
| `RestartFromRecovered` | `Contains` | ✔ guard; **✘ D1, repaired** |
| MC: `MCTransfer` | `voteCommitted[n]`, `from` = receiver's vote ("ignored branch is a stutter") | ✔ under the API contract (`from` = the Leader's vote) |
| MC: `MCVoteRequest`, `MCVoteResponse`, `MCFollowerAppend`, `MCAck`, `MCDropSelfResp`, `MCAddLearner` (`3∉Voters`), `MCView` (drops `commands`; also `acceptedVoteIO`, which no guard reads) | R8 FIFO; grant only after durable vote (IOFlushed, raft_core.rs:1112-1123); MaxIndex bounds | ✔ |
| Trace: `TraceTransferLeader`, `TraceVoteRequest/Response/Panic`, `ValidatePostState` (lease, vote-I/O kind) | | Consistent with the code but **not executed**: no traces or harness in the workspace |
| Update.tla | wrappers, Env rely/discharge, properties | lens only; no behavior defined |

## TLC results (full table in results.json)
Baseline and repaired results agree on every shipped config:
- **Canaries.** All 11 shipped canaries are violated as expected. `AbsentElect` and `CommitAfterTransfer` time out in the broad config, but their dedicated witness configs do reach the violation.
- **Oracles.** `NoCorePanic`, `LeaderVoteNotSuperseded` (full and pre-existing) and `ElectOnlyByVoter` (focused, hunt_learner) are violated.
- **Not finished.** `MC.cfg`, full/focused/open residual, discharge, `ElectedLeaderWasVoter`, and hunt voter/membership found no violation within 180 s. These runs are incomplete (about 0.4M–0.76M distinct states each).
- **Superseded attempts.** My first `MC_hunt_*` runs used the wrong module, and my first `focused_residual` run hit a natural bounded deadlock without `-deadlock`. Both were rerun; the superseded attempts are listed in results.json.

## Invariant issues (for a later stage; nothing edited)
- `ElectOnlyByVoter` encodes a documented contract that the code violates (F1). Keep it separated as a finding oracle.
- `LeaderVoteNotSuperseded`: its violation is pre-existing (`ExternalCommand::Elect`), not introduced by the update. Attribute it accordingly.
- There is no property for the restored-leader noop. Consider promoting `CanaryD1`.
- Safety invariants (`LeaderCompleteness`, `CommittedLogAgreement`) were never completed within the cap.

## Limitations and next steps
1. **No trace replay.** `Trace.tla` depends on traces and a harness (`harness/split_core_trace.py`, instrumentation) that are not in the workspace. Engine state is `pub(crate)`, so external tests cannot capture it. Next step: add capture hooks in a copy of the source tree and replay p1–p5 through `Trace.tla`.
2. **No full model checking.** Every TLC run was capped at 180 s, and none of the residual/safety configs finished. Next step: a scheduled campaign, using a symmetry or smaller-bound split.
3. **D2 is unmodeled.** If release semantics matter, add a Leader-object vote variable, or model the debug panic explicitly as a `panicked` branch.
4. **Remaining abstractions** (bounded under/over-approximations, not repaired):
   - SendVote targets are snapshotted at elect (they can differ if the command is postponed).
   - MC delivers no vote-rejection responses.
   - Time and lease arithmetic are nondeterministic.
   - A panicked core never restarts.
5. **Untested API path.** The probes exercise the RaftMsg handler through the public API with `flushed_log = None`. The target-side metrics wait and timeout are not modeled; they don't affect state, because the message is sent either way.
6. **Housekeeping.** TLC wrote `*_TTrace_*` dump files into `new/spec` and `out/repaired-spec` during these runs. I deleted them afterwards, so `new/spec` again has its original 32 files. `scripts/tlc.sh` now runs on a scratch copy. Cargo created `new/source/target/`, which is build output only.
7. **What D1 evidence covers.** P5 builds the crash state by rewriting the vote in storage. It does not crash a real node between SaveVote and the log flush.
