# OpenRaft TransferLeader update: new/spec vs new/source (developmental pilot)

## Scope and method
- **Source diff** (old → new): `RaftMsg::TransferLeader{from,to}` and its handler (`core/raft_core.rs:1190-1202`), the public `Raft::transfer_leader` (`raft/mod.rs:645-703`), and `Leased::lease_enabled` / `disable_lease` / `touch` (`utime.rs`). The metrics, wait and test changes have no effect on the model.
- **Spec diff** (old/spec → new/spec): `base.tla` has 581 changed lines. Besides the update, the new spec includes earlier "generation repairs" R1–R8 (vote network, replication linkage, panic on grant, startup containment, last_seen), plus new `MC.tla`, `Update.tla`, `Trace.tla` and cfgs. Every changed action was reviewed against new/source (verdicts below).
- **TLC**: every run used ≤180 s, 4 workers and `-Xmx2G`. Commands and durations are in `results.json` and logs in `runs/`. The full `MC.cfg` does not finish in 180 s (more than 1.5M distinct states when it was cut off), so I used targeted small-bound configs. The same harness `probes/Probe.tla` was run against both new/spec (baseline) and `repaired-spec`. Probe properties live only in the harness; no spec invariant was edited.
- new/spec is preserved. My first runs wrote TLC trace files (`Update_TTrace_*`) into it; I moved them to `runs/ttrace/`. Repairs are in `repaired-spec/`, with the diff in `repaired-spec.diff`; the changes are marked `REPAIR D1`, `D2`, `D3`.

## Verdict
The model surface for the update itself is faithful to new/source: `TransferLeader`, `TransferLeaderIgnored`, `ElectCore` as called by the transfer, and the `leaseEnabled` lifecycle. I found **3 source-backed behavioral errors** in other changed actions and repaired them. Several real code defects that the model reproduces were left in place on purpose.

### Concrete differences and repairs
| ID | Action | Difference | Source | Repair | TLC evidence (baseline → repaired) |
|---|---|---|---|---|---|
| D1 | `ReceiveAppend` (new R2) | A follower appending membership entries left the committed membership unchanged. The code sets committed := previous effective for each of the last two membership entries. | `membership_state/mod.rs:137-151`; `following_handler/mod.rs:219-243` | Set committed to the old effective (one membership entry) or to the second-to-last suffix membership. | `D1_follower_committed_membership`: violated (follower effective=3, committed=0, should be 2) → pass, 108k states |
| D2 | `ReceiveVoteResponse` won branch | The model set last_seen := (t,n,committed) unconditionally. The code's `update_last_seen` only raises it. After a rejection response (the new `ReceiveVoteResponseOther`), the model lowered last_seen, so the next `elect()`, including a transfer-triggered one, would pick a smaller term than the code. | `vote_handler/mod.rs:97-112,126-127`; `engine_impl.rs:357-380,644-669` | Raise last_seen only if it is ≤ the committed vote. | `D2_last_seen_monotone` (adds a real vote-rejection delivery): violated, node 1 last_seen (1,3,F)→(1,1,T) → pass |
| D3 | `Restart`, `RestartFromRecovered` | On startup a leader runs `become_leader`, which appends a blank entry when the last log entry is not its own (`last_log_id < noop_log_id`). The model skipped this: a leader that crashed after saving its vote but before its blank was flushed came back with no entry of its own term and could not commit. | `engine_impl.rs:152-176`; `vote_handler/mod.rs:186-239`; `proposer/leader.rs:72-128`; `leader_handler/mod.rs:50-93` | Append the blank (acceptedIndex+1; self match stays at the old last index). Added a MaxIndex model bound in `MCRestart`. | `D3_leader_own_entry`: violated after Elect→win→PersistVote→Crash→Restart → pass |

### Real code behavior the model reproduces (not repaired)
- **C1, learner as transfer target**: the handler calls `elect()` with no voter check. The learner becomes Candidate, because `is_leading` only requires containment. Its own vote response then reaches `Candidate::grant_by`, which panics with `expect("target not in quorum set")` because the progress tracker holds only voters (`candidate.rs:62-75,91-96`). TLC: `P_learner_panic` breaks NoCorePanic in 12 steps and `P_learner_elect` breaks ElectOnlyByVoter, on both specs.
- **C2, leader self-transfer**: `elect()` on a Leader keeps the Leader object while the vote becomes uncommitted. The `leader_handler` debug_assert (`engine_impl.rs:765-770`) then fails in debug builds. This was already possible before the update through `ExternalCommand::Elect`. TLC: `P_self_transfer` breaks LeaderVoteNotSuperseded.
- **C3, target absent from membership**: it creates a vote, sends SendVote, then falls back to following. TLC: `Update_canary_AbsentElect_witness` reaches this state on both specs.
- Reachability probes (lease disabled, transfer-candidate granted, commit after transfer) behave the same on both specs.

### Regression (no violations; residual reference + update properties)
`R_smoke_voter_targets` (incl. NoCorePanic, ElectOnlyByVoter, ElectedLeaderWasVoter with voter targets), `R_smoke_all_targets` and `R_smoke_membership` (reduced bounds) all complete with no violation on both specs: 580k/508k, 789k/696k and 157k/157k distinct states (baseline/repaired). The repaired spec has fewer states mainly because of the D3 restart bound and the blank entry. An earlier, larger `R_smoke_membership` hit the 180 s cap on baseline (incomplete); its repaired run was killed by the tool timeout and is not logged. SANY parses all four repaired modules. Both original witness configs still reach their states on the repaired spec.

## Action verdicts
Legend: ✔ matches source; ≈ accepted abstraction; ✘ error (repaired).

| Action / element | Verdict and code basis |
|---|---|
| `TransferLeader` guard `up[n]` | ✔ handler runs in the live RaftCore |
| guard `to \in Server` | ≈ the code accepts any NodeId; a non-member `to` behaves like the `to≠n` branch, which is covered |
| guard: vote equality on (term, node, committed) | ✔ `raft_core.rs:1194`, exact `==` on Vote |
| `to = n` → `lastSeenTerm<MaxTerm` | ≈ bound only |
| `to = n` → `ElectCore` (disable_lease, then elect; lease re-enabled by `Leased::update`) | ✔ `raft_core.rs:1197-1199`, `utime.rs:126-131`, `vote_handler:152-157` |
| `to ≠ n` → leaseEnabled := FALSE, nothing else | ✔ `utime.rs:134-138`; no vote change |
| comment "WITHOUT is_voter / not-Leader / enable_elect guards" | ✔ compare `raft_core.rs:1207-1213,1442-1492` |
| comment on API (non-target sends at once; target waits or times out) | ✔ `raft/mod.rs:645-703` |
| `TransferLeaderIgnored` | ✔ mismatch means no-op (`raft_core.rs:1194`) |
| `ElectCore`: t = last_seen.term+1, self vote, last_seen := new vote | ✔ `engine_impl.rs:223-249`, `vote_handler:97-112` |
| candidate snapshot of `configs` (voters only, no learner progress) | ✔ `engine_impl.rs:126-141`, `candidate.rs:62-75` |
| contained → Candidate, Leader object kept (`UNCHANGED leader`) | ✔ `vote_handler:168-176` (is_leading, so nothing is done); `raft_state/mod.rs:345-349` |
| not contained → become_following (candidate, leader := FALSE, Learner) | ✔ `vote_handler:244-255`; calc_server_state gives Learner |
| SaveVote + SendVote, targets = effective voters \ self, last log id = in-memory last | ✔ `engine_impl.rs:243-249`, `raft_core.rs:1049-1062`, `command.rs:238,246` |
| acceptedVoteIO := TRUE | ✔ `vote_handler:156` |
| `StartElection` guard `IsVoter`; comment "union of tick and ExternalCommand callers = voter" | ✔ (≈ timing and not-Leader check abstracted) `raft_core.rs:1442-1492,1207-1213` |
| `PersistVote` (self-response flag for a non-committed self vote) | ≈ code answers itself on every SaveVote (`raft_core.rs:1670-1681`); the other cases are dropped by `does_vote_match` or are no-ops |
| `SendVoteRequests` (after the save; payload in voteReqs) | ✔ SaveVote is awaited before SendVote runs |
| `ReceiveVoteRequest` guards `cand≠n`, `~c`, LogId freshness, VoteLE | ✔ `engine_impl.rs:293-343` (full LogId compare, `log_id` derive order) |
| SaveVote/update only if strictly greater, else touch; last_seen monotone; become_following | ✔ `vote_handler:126-165` |
| comment "with an enabled lease both outcomes are admitted; a disabled lease is expired at once" | ≈ strict `now > last_update` (`utime.rs:141-147`): equal-instant rejection omitted (O1) |
| grant only after vote I/O flush | ✔ `raft_core.rs:1112-1123` (IOFlushed condition) |
| `RejectVoteRequest` (lease / log / vote legs, no state change) | ✔ lease and log legs return before `update_vote`; the vote leg's `update_last_seen` cannot raise last_seen (`vote_handler:127-137`) |
| `ReceiveVoteResponse` grant guards (candidate, exact vote, `~c`) | ✔ `engine_impl.rs:347-380`, `raft_core.rs:1260` (does_vote_match) |
| won: commit vote, blank entry, lease re-enabled, match reset (self=old last, others −1) | ✔ `engine_impl.rs:644-669`, `leader.rs:112-128`; **last_seen ✘ D2 repaired** |
| non-voter grant → panic (R3) | ✔ `candidate.rs:91-96`, `progress/mod.rs:320-331` |
| `ReceiveVoteResponseOther` | ✔ only last_seen changes (`engine_impl.rs:357-401`; seen_greater_log is timing-only) |
| `DropSelfVoteResponse` | ✔ (≈ durable vote stands in for the queued sender vote) `raft_core.rs:1524-1549` |
| `LeaderAppend` (frame changes only: acceptedVoteIO := FALSE) | ✔ `leader_handler:71-74`; guard `voteCommitted` see O6 |
| `ReceiveAppend` vote, lease, role, membership effective | ✔ `engine_impl.rs:408-477`, `following_handler`; **committed membership ✘ D1 repaired**; ≈ no truncation |
| `ReceiveAppendDirect` (now a wrapper) | ✔ same-term data suffix |
| `FlushLog` durable = submitted prefix | ✔ fixes the old whole-log copy |
| `Crash` clears in-memory queues | ✔ |
| `Restart` R4 containment, lease re-enabled (`Leased::new`), `~panicked` | ✔ `raft_state/mod.rs:369-383`, `storage/helper.rs:160`; ≈ sticky panic (O4); **startup blank ✘ D3 repaired** |
| `RestartFromRecovered` `Contains` guard | ✔; **blank ✘ D3 repaired** |
| `SubmitLog`/`SendAppendSuccess`/`AcknowledgeReplication`/`DropStaleResponse`/`SaveCommit`/`ApplyCommitted` | ✔ frame-only changes (new variables unchanged) |
| MC `MCTransfer` (from := receiver's committed vote, ignored branch omitted as a stutter) | ≈ input narrowing (O3); the omitted branch changes only `commands`, which is outside the VIEW |
| MC `MCVoteRequest`/`MCVoteResponse` (FIFO self-first, durable gating, MaxIndex bound) | ✔ `raft_core.rs:1065,1093,1670-1681` / bound only |
| MC `MCFollowerAppend`, `MCAck` (prefix-agreeing, flushed) | ✔ / ≈ bounded linkage |
| MC `MCAddLearner` guard `3 ∉ voters` | ≈ input restriction |
| MC `MCView` excludes `commands`, `acceptedVoteIO` | ✔ neither is read by any guard |
| Trace: `TraceTransferLeader`, `TraceVoteResponsePanic`, accept/reject alternatives | ✔ structure matches; not runnable here (no traces) |

## Limitations (actionable)
1. **No trace replay**: no `traces/` directory is present, so `Trace.tla` was only parsed. Re-run trace validation on the repaired spec, especially `Startup` events after D3 and `ReceiveAppend` with membership after D1.
2. **Bounded, partial checking**: the full `MC.cfg` and the original `Update_*.cfg` campaigns exceed 180 s and were not run. Rerun them, starting with `Update_full_residual`, `Update_open_residual` and `MC_hunt_transfer_*`, against `repaired-spec` with a larger time budget.
3. **The lease has no behavioral effect in MCNext (O2)**: vote acceptance is untimed and lease rejection is never generated. To test the update's lease semantics, add a timed or nondeterministic rejection delivery to MC, e.g. the `MCVoteReject` pattern plus `RejectVoteRequest`.
4. **API abstraction (O3)**: uncommitted `from` votes and the target's metrics wait, timeout and give-up are not explored. Consider an MC variant with `from` taken from any node's vote.
5. **Unrepaired pre-existing gaps**: follower commit/membership-commit propagation, heartbeats, log truncation, the release-build stale-Leader write path (O6), and sticky panic (O4).
6. **Invariant work (deferred, nothing edited)**: see `invariant_issues_for_later` in `results.json`. In short: separate the oracles that real defects violate (C1/C2) from the regression configs, and consider promoting LastSeenMonotone, LeaderHasOwnEntry and FollowerCommittedMembership.
7. Source reasoning was done by reading the code only; nothing was compiled or executed. This pilot does not establish general conformance and is not a claim of independent bug discovery.
