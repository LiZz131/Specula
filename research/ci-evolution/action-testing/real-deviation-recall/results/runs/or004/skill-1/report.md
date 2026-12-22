# OpenRaft TransferLeader update: model-conformance pilot

Scope: does `new/spec` (the provisional update) model `new/source` faithfully? This is a developmental pilot, not a conformance claim.
The baseline `new/spec` is untouched. Repairs are in `out/repaired-spec/` (diff: `out/repaired-spec.diff`). No invariants were edited.

## Method
1. I read `update.patch` (source diff) and diffed `old/spec` against `new/spec`. Every action in `base.tla` changed in some way (new actions, rewritten guards, or frame-only `UNCHANGED` edits). MC wrappers were added or changed.
2. For each changed action I traced the whole code path:
   - the dispatch and filters in the RaftCore loop (`core/raft_core.rs` `runtime_loop`, `handle_api_msg`, `handle_notification`, `does_vote_match`);
   - the Engine handler;
   - its callees (`VoteHandler::update_vote` / `update_internal_server_state` / `become_following`, `Leased::{update,touch,disable_lease,is_expired}`, `Candidate::grant_by`/`VecProgress::update`, `EstablishHandler::establish`, `FollowingHandler::append_membership`, `MembershipState::append`, `StorageHelper::get_membership`);
   - guard boundaries.
3. Empirical probes: I added the test-only file `new/source/tests/tests/zz_model_probe/main.rs` (copy in `out/probes/`). No existing source file or Cargo file was changed.
   - Command: `timeout 300 cargo test --offline -p tests --test zz_model_probe -- --test-threads=2 --nocapture`
   - Result: 4/4 passed. Build 13 s, run 2 s.
4. TLC, each run ≤180 s, 4 workers, `-Xmx2G`. Configs and logs are in `out/tlc/`; the run summary is in `out/tlc/summary.txt`. I ran baseline and repaired on the same bounded configs, plus audit canaries (`out/tlc/AuditCanary.tla`).

## Concrete differences and repairs

| id | action | direction | repair | source evidence |
|---|---|---|---|---|
| A1 | `MC!MCTransfer` (MC.tla:52) | model refuses code steps | dropped the `voteCommitted[n]` guard and pass `voteCommitted[n]` instead of `TRUE` | `raft/mod.rs:645-650`: `from: Vote` is caller-supplied and unchecked. `raft_core.rs:1194` compares the full `Vote`, including `committed`. So a receiver holding a non-committed vote equal to `from` disables its lease, and if `to==self` it runs `elect()` from a non-committed vote. |
| A2 | `ReceiveAppend` (base.tla:634) | model misses a state change | committed membership := previous effective membership (or the second-to-last membership entry when the suffix has ≥2) | `following_handler/mod.rs:219-243` applies the last two membership entries through `MembershipState::append` (`membership_state/mod.rs:137-151`: `self.committed = self.effective.clone()`). This is observable: Trace.tla:140 validates `committed_membership_index`. |
| A3 | `ReceiveVoteResponseOther` (base.tla:546) | model allows steps the code refuses | added a `candidate[n]` guard | `raft_core.rs:1260` calls `handle_vote_resp` only if `does_vote_match(sender_vote)` (`:1524-1549`). That requires a live Candidate whose vote is the sender vote. Stale responses, or responses arriving with no candidate, are dropped before `update_last_seen`. |
| A4 | `Restart` (base.tla:817; formula unchanged from the old spec, but the action changed) | wrong post-state | committed membership = second-to-last membership after `last_applied` if there are two, otherwise the applied (state-machine) membership. `committedConfigs` now follows the same choice (it was the effective config). | `storage/helper.rs:189-257` (`get_membership`, `last_membership_in_log`) |

Discrimination evidence:
- **A1:** `CanaryUncommittedTransfer` holds on the baseline (10,012 states, exhaustive) and is violated on the repaired spec at depth 10.
- **A2:** `CanaryFollowerCommittedMembership` holds on the baseline (25,216 states) and is violated on the repaired spec.
- **Crash + membership config:** 59,239 states (baseline) vs 59,243 (repaired), so A2/A4 add reachable states.
- **A3:** affects only trace replay; the action is in neither `Next` nor `MCNext`.
- **Non-discriminating canary:** `CanaryReElect` was violated by both specs, so I don't count it as evidence.

Bounded MC safety invariants (all 13 `MC*` invariants), repaired spec: no violations.
- `small.cfg`: 583,895 distinct states, 40 s
- `smallcrash.cfg`: 28,872 states, 3 s
- `crashmem.cfg`: 59,243 states, 5 s
- Baseline on the same configs: 230,800, 9,222 and 59,239 states, no violations.
- Baseline `smoke.cfg` (TransferLimit 2): 1,533,141 states, 105 s, no violations.
- Repaired spec on `smoke.cfg` and `crash.cfg`: timed out at 180 s with no violation found, so not exhaustive.

## Verdicts per changed action (guards and comments included)
- **ElectCore / StartElection — faithful.**
  - The term is `last_seen.term+1` (`engine_impl.rs:223-249`).
  - `update_vote` always takes the greater-vote path, so `Leased::update` re-enables the lease and pushes SaveVote. SendVote has no condition (`command.rs:246`). Targets are the effective voters at execution time (`raft_core.rs:1049`); execution is immediate after each message (`raft_core.rs:946,996`).
  - Candidate kept iff `is_leading` = contained (`raft_state/mod.rs:369-371`). The Leader object is kept in that case and dropped in `become_following` otherwise.
  - Caller guards: tick `server_state!=Leader ∧ is_voter ∧ enable_elect`, plus `ExternalCommand::Elect` `is_voter`. Their union is enabled exactly when the node is a voter, as the comment says.
- **TransferLeader — handler faithful.** The guard is exact Vote equality. The handler runs `disable_lease`, then `elect` for `to==id`, with no voter/leader guards. The `to==self` disable is overwritten by `update()`.
  - The public API filters are subsumed. The `fail` predicate `!(from >= flushed vote)` only blocks sends that the handler's equality would reject anyway, because votes are monotone and flushed ≤ accepted. The `ok`/timeout wait only delays the send.
  - The domain restriction lives in MC; it is A1.
- **TransferLeaderIgnored — faithful.** No state or commands change.
- **PersistVote / DropSelfVoteResponse — faithful.**
  - SaveVote sends the self VoteResponse after `save_vote` (`raft_core.rs:1669-1681`) on the FIFO notification channel.
  - Self responses for non-self or committed votes are either dropped or reach `handle_vote_resp` as no-ops, so omitting the flag for them is sound.
- **SendVoteRequests — faithful.** The `dsts` snapshot is equivalent because commands run immediately.
- **ReceiveVoteRequest / RejectVoteRequest — faithful modulo time.** The check order (lease, then last-log-id, then vote), `>=` boundaries, the save-only-if-greater rule, monotone `last_seen`, `touch` keeping a disabled lease, and `become_following` all match.
  - Boundary note, not repaired: a disabled lease is "expired" only when `now > last_update` (`utime.rs:142-147`). At exactly equal instants the code can still reject. The model treats a disabled lease as always expired; this is time abstraction.
- **ReceiveVoteResponse — faithful.**
  - The R3 panic is confirmed by probe P2: a learner target panics at `candidate.rs:92`.
  - On winning: `establish` (a greater vote than the old Leader proceeds), a fresh Leader with progress reset, and `update_vote(committed)` re-enables the lease.
- **ReceiveVoteResponseOther — deviation A3.**
- **LeaderAppend — faithful for the changed part** (`acceptedVoteIO` only). See defect D1 for the guard `voteCommitted`.
- **ReceiveAppend / ReceiveAppendDirect — deviation A2.** Lease handling (greater → `update`, equal → `touch`) and role recomputation are faithful.
  - Not repaired: `Len(ents)>=1` refuses heartbeats (empty AppendEntries), which the code processes through `update_vote`/`touch` (`engine_impl.rs:452-466`). Conflict truncation is not modeled either. Both gaps predate the update.
- **FlushLog — faithful** (`durableLogs` is now a prefix up to the submitted index).
- **SubmitLog, SendAppendSuccess, AcknowledgeReplication, DropStaleResponse, SaveCommit, ApplyCommitted — frame-only changes; faithful** for the new variables. The commit rule uses `state.vote.is_same_leader` (`replication_handler/mod.rs:226`), matching `NewCommitAfter`.
- **Crash — faithful.**
- **Restart — deviation A4.** The R4 containment guard and the lease re-enable (`helper.rs:160`, `Leased::new`) are faithful.
- **RestartFromRecovered — faithful.** `Contains` matches `is_leader` (`raft_state/mod.rs:381`).
- **MCVoteRequest / MCVoteResponse / MCFollowerAppend / MCAck — faithful as an environment.**
  - Responses are gated by the responder's flushed vote (`raft_core.rs:1112-1123`).
  - Citation drift (cosmetic): `engine_impl.rs:247-249` should be `:644-669`, and `vote_handler:174-182` should be `:168-176`.

## Code defects (reproduced or flagged, not repaired) and invariant issues for later
- **D1 — a Leader transferring to itself.**
  - Probe P1: `transfer_leader(leader_vote, to=leader)` panics RaftCore in a debug build at `engine_impl.rs:765`. The `leader_handler` debug_assert fails because the Leader object survives `elect()`.
  - In release builds the stale Leader keeps acting: `client_write` and replication go through `leader_handler`.
  - The model does neither. It blocks `LeaderAppend` (`voteCommitted`) and `MCFollowerAppend`, and it has no panic. Update!U7 `LeaderVoteNotSuperseded` flags the state as an invariant violation.
  - Decision: keep it as a flagged defect; don't model it.
- **D2 — a learner as transfer target panics** (P2). This is reproduced faithfully by the R3 branch. U1 `ElectOnlyByVoter`, U2 `NoCorePanic` and U5 `ElectedLeaderWasVoter` are defect detectors and are expected to be violated.
- **Invariant notes for the next stage:**
  - With A1, the non-target branch can disable the lease on a non-committed vote. `DisabledLeaseOnlyByTransfer` still holds by construction, but U3/U4 should be re-run on the repaired spec.
  - `committedConfigs` is unread by any invariant.

## Limitations (actionable)
1. **No full model-checking campaign.** The repaired `smoke`/`crash` configs exceed 180 s. Next step: run `small.cfg`-scale configs with TransferLimit 2, or add symmetry/VIEW reductions.
2. **No trace replay.** There are no traces or harness in the workspace (`traces/`, `split_core_trace.py` are absent). A2/A4 are observable through `committed_membership_index`, and A3 changes which Engine-unit traces replay. Regenerate the traces and replay them against `out/repaired-spec`.
3. **Pre-existing gaps not repaired:** heartbeats (empty append), follower `handle_commit_entries`, `HigherVote`, and conflict truncation. MC also excludes `RejectVoteRequest`/`ReceiveVoteResponseOther`, so `last_seen` raised by rejections is unexplored. A panicked node never restarts.
4. **Time and lease are abstracted**, including the `now == last_update` boundary.
5. **D1 behaves differently in debug and release builds.** Decide whether the model should encode a panic (debug) or a stale-Leader behavior (release) before checking U7-related properties.
6. **The probes are smoke-level** (they print and check for a panic). A1's path (a non-committed `from`) was confirmed by code reading and by a probe showing exact-equality rejection for a committed local vote (P3). The positive non-committed case was not reproduced end to end.
