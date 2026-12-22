# OpenRaft old→new update: conformance pilot of the provisional new spec

Scope: `old/source` → `new/source` adds `RaftMsg::TransferLeader`, `Raft::transfer_leader`, and
`Leased::lease_enabled` / `disable_lease` / `touch`-keeps-disabled (`utime.rs`). Metrics and wait changes
only affect display. The provisional `new/spec` adds this, plus a large set of "generation repairs"
(R1–R8: vote network, replication linkage, grant panic, startup containment, last-seen monotonicity,
self-response FIFO). As a result almost every action in `base.tla` differs from `old/spec`.
`new/spec` is kept unchanged. The repaired copy is in `out/repaired-spec/`; the diff is in `out/repair.diff`.
No invariant or property was edited.

## Methods
1. Diffed source (`diff -r old/source new/source`) and spec (`old/spec/base.tla` vs `new/spec/base.tla`,
   MC/Trace/Update). `engine/` and `proposer/` are byte-identical across the two source trees. So every
   Engine-level behavior the spec repaired (R1–R8) is pre-existing; only RaftCore's handler and `utime.rs` are new.
2. Read every changed action against new/source (file:line in the table below).
3. Executable probes, added as new test files only (`tests/tests/transfer_probe/main.rs`,
   `tests/tests/restart_probe/main.rs`). Run with
   `timeout 300 cargo test --offline -p tests --test <t> -- --test-threads=2 --nocapture`. All 6 passed
   (3.3 s + 3.8 s; first build 18.5 s). The existing `client_api t14_transfer_leader` also passed (6.6 s).
4. TLC (≤180 s, 4 workers, 2 GB heap): a scratch witness module `out/probes/ProbeRestart.tla` and
   bounded regression configs, run on both the baseline copy (`out/runs/baseline`) and the repaired copy
   (`out/runs/repaired`). Every command, duration and result is in `out/results.json`.

## Concrete differences

### D1 (REPAIRED): a restored Leader skips the blank entry the code appends — `base!Restart`, `base!RestartFromRecovered`
- **Code:** `Engine::startup` (engine_impl.rs:152-167), when `is_leader`, calls `update_internal_server_state`,
  which calls `become_leader` (vote_handler/mod.rs:186-240). `Leader::new` sets `noop_log_id` to
  `(vote leader id, last.next_index)` unless the last leader's entries already carry the vote's leader id
  (proposer/leader.rs:93-108). Then `if last_log_id < noop_log_id` appends a blank entry (vote_handler:233).
- **Spec:** `Restart` and `RestartFromRecovered` restore leadership with the durable log unchanged and
  emit only `RebuildReplicationStreams`/`Replicate`.
- **Reachable:** yes. In the model: establish → PersistVote(committed) → Crash before SubmitLog → Restart.
  TLC `ProbeRestart.cfg` finds a violation in baseline (11-step trace) and none in the repaired copy.
- **Source evidence:** `restart_probe`. With a durable committed vote T2-N0 and log `[(T1-N0,0)]`, the
  restarted node is Leader and its log is `[(T1-N0,0),(T2-N0,1)]`. The control case (an own entry
  already present) appends nothing.
- **Repair:** when `selfLeader` holds and the last log entry's leader id differs from the vote's, append
  `NewEntry(voteTerm, n, "blank", cfg, learners)`, set acceptedIndex to li+1, and add
  `AppendInputEntries`. Self-match stays at li until LocalIO, as in the election path. A model-only
  bound guard `needsBlank => li < MaxIndex` was added, like the existing MCVoteResponse bound.
- **Origin:** inherited from old/spec. The same code exists in old/source, so this is not caused by the
  update. It is repaired because both actions changed in new/spec (R4).

### D2 (NOT repaired; recorded): a Leader transferring to itself
`TransferLeader(n,…,to=n)` on the current Leader runs `ElectCore`. The spec keeps `leader=TRUE` with
role Candidate, which matches the code: `is_leading` means the leader is not cleared
(vote_handler:166-175, raft_state/mod.rs:345-371). Debug builds then fail the `debug_assert` in
`Engine::leader_handler` (engine_impl.rs:765-770), which runs every loop iteration (raft_core.rs:967).
`transfer_probe::probe_self_transfer_leader` confirms the panic at engine_impl.rs:765:9 and
`Err(Panicked)` afterwards.

The spec does not model this panic. It records it as the property `Update!LeaderVoteNotSuperseded`
(U7). In release builds the leader object survives, and `LeaderAppend`'s `voteCommitted[n]` guard
forbids client writes that the code would accept under the old committed vote. This only matters after
the assertion fails, so it is left for the invariant stage (see Limitations).

### D3 (faithful; code defect reproduced): transfer to a learner panics RaftCore
`ElectCore` (contained learner) makes a Candidate; the self grant reaches `Candidate::grant_by`, whose
progress holds voters only (candidate.rs:62-75), so `expect("target not in quorum set")` panics
(candidate.rs:92). `probe_learner_target` confirms the panic at candidate.rs:92:59 and the core returns
`Err(Panicked)`. The spec's R3 branch matches. `NoCorePanic`/`ElectOnlyByVoter` violations are the
expected findings, not model errors.

### D4 (NOT repaired; over-approximation): lease rejection right after restart
`RejectVoteRequest` allows a lease rejection whenever `voteCommitted ∧ leaseEnabled`. After restart the
stored vote is `Leased::new(now, Duration::default(), vote)` (storage/helper.rs:160), so its lease is 0
and expires as soon as time advances, until a same-vote `touch` re-arms it. The model therefore allows
extra rejections. This is sound for safety but imprecise for liveness. Fixing it would need another
state bit ("lease armed").

### Minor notes (no repair)
- `ReceiveAppend` has no `vo # n` guard. Every caller (Next, MCFollowerAppend) enforces `n # ldr`. For
  `vo = n` the code would take `become_leader`, not the following path.
- `FlushLog` updates leader self-match whenever `leader[n]` holds. The code also requires the IO's vote to
  match (`does_vote_match`, raft_core.rs:1337-1352). This is pre-existing and unchanged.
- `TransferLeader` restricts `to ∈ Server`; the code accepts any NodeId, and a non-member `to` behaves like
  the non-target branch.

## Verdicts for actions changed old→new (code: new/source/openraft/src)
| Action | Guards / simplifications | Verdict |
|---|---|---|
| ElectCore (new, shared) | term = last_seen.term+1; `update_vote` → `Leased::update` re-enables the lease; SaveVote+SendVote; candidate kept iff `contains` (Candidate role, leader kept), else become_following/Learner; dsts = effective voters\{n} computed at elect (commands run right after the handler) | Faithful: engine_impl.rs:223-249, vote_handler:126-175, raft_core.rs:1049-1062 |
| StartElection | up, IsVoter, MaxTerm bound; "union of tick and ExternalCommand::Elect = voter" | Faithful: raft_core.rs:1207-1213, 1442-1488 |
| TransferLeader (new) | exact vote equality including committed; to=n: disable_lease then elect (no voter/leader guard), so lease ends enabled; else disable only; MaxTerm bound | Faithful: raft_core.rs:1190-1202, utime.rs:126-138; confirmed by t14 and transfer probes |
| TransferLeaderIgnored (new) | vote mismatch → no-op | Faithful: raft_core.rs:1194; t14 second half |
| MCTransfer | from = receiver's own committed vote; ignored branch omitted as a stutter; API flush-wait omitted (the API sends anyway on timeout) | Sound restriction: raft/mod.rs:645-703 |
| PersistVote | selfRespPending only for a non-committed self vote | Faithful: other self responses fail `does_vote_match` or are no-ops (raft_core.rs:1669-1681, 1524-1549) |
| SendVoteRequests | after SaveVote completes; sends the stored request | Faithful: SaveVote is awaited before SendVote |
| ReceiveVoteRequest | `~c`, cand≠n, full LogId order, VoteLE; save/update/re-enable only if greater, else touch keeps the flag; last_seen monotone; become_following; grant recorded | Faithful: engine_impl.rs:293-343, vote_handler:94-162; lease-survives-touch confirmed by probe and its control |
| RejectVoteRequest (new) | lease (committed ∧ enabled, nondeterministic expiry), log, vote; no state change | Faithful, with D4 over-approximation |
| ReceiveVoteResponse | exact vote match; non-voter target → panic branch; win → commit vote, lease enabled, blank, new progress; establish's "existing leader ≥ vote" branch omitted | Faithful: unreachable because the candidate term > leader term (establish_handler); panic confirmed by probe |
| ReceiveVoteResponseOther (new, Trace only) | update_last_seen only | Faithful: engine_impl.rs:357-380 (greater-log flag omitted; timing only) |
| DropSelfVoteResponse (new) | candidate gone or changed | Faithful: does_vote_match |
| MCVoteResponse | self response first (FIFO); remote grant only after the peer's durable vote ≥ the request | Faithful: raft_core.rs:1112-1123 IOFlushed |
| LeaderAppend | frame change only (acceptedVoteIO) | Faithful except D2 (release-only, after the assertion) |
| ReceiveAppend / ReceiveAppendDirect | VoteLE committed; greater → update (re-enable) else touch; last membership in the suffix takes effect; "conflict truncation not modeled" | Faithful; truncation omitted (under-approximation, the MC never presents conflicts) |
| SubmitLog / FlushLog / SendAppendSuccess / Ack / Stale / SaveCommit / Apply | frames; durable log = submitted prefix | Faithful (FlushLog note above) |
| Crash | network and lease kept, volatile cleared | Faithful |
| Restart | `~panicked` sticky; is_leader needs containment (R4); lease reset to enabled | R4 and lease faithful; **D1 repaired** |
| RestartFromRecovered | Contains (R4) | **D1 repaired** |
| Next / Init | message-linked Next; lease_enabled initially true (utime.rs:31-76) | Faithful |
| Trace actions (TraceTransferLeader, TraceVoteResponsePanic, lease post-state) | — | Structurally consistent; **not executed** (no trace files present) |

## TLC results (see results.json)
- `ProbeRestart`: baseline VIOLATED (D1 witness, 1.0 s); repaired passes all 84 distinct states.
- `MC_crash_restart_small` (all 11 reference invariants, crash/restart/elect/append/ack): both copies pass
  (8.0 s / 7.8 s, 33,834 / 31,851 distinct states).
- `Update_focused`, `MC_hunt_transfer_learner` (with Update.tla): both copies violate `ElectOnlyByVoter`,
  the expected property finding from the transfer-to-learner defect, at the same depth.
- Canaries on the repaired copy: LeaseDisabled, NonVoterCandidate, TransferGrant, OldLeaderDeposed,
  AbsentElect_witness, CommitAfterTransfer_witness, TransferElectedLeader are all reachable as intended.
- `MC.cfg`, `Update_focused_residual`, `MC_crash_restart`: hit the 180 s limit with no violation on
  either copy (about 1.1–1.4 M distinct states). These runs are partial.

## Limitations and next actions
1. **D2 needs a decision at the invariant stage.** Either model the debug-assert panic (set `panicked`
   when `leader ∧ ~voteCommitted`), or model release semantics (Leader keeps appending under its old
   committed vote). Keep `LeaderVoteNotSuperseded` as the oracle.
2. **Trace validation was not run.** `Trace.tla` expects `../traces/*.ndjson`, which isn't present.
   Regenerate traces from new/source (including TransferLeader and Startup-with-blank events), then
   replay `RestartFromRecovered` against the repair.
3. **The repair has a bound artifact.** At `li = MaxIndex` a restored leader that needs a blank cannot
   restart. Use MaxIndex ≥ 3 in crash-heavy configs.
4. **Partial coverage.** Full-size MC/residual configs did not finish within 180 s. Bounds are 3 servers,
   MaxTerm ≤ 3, MaxIndex 2. No liveness was checked.
5. **Timing abstractions.** Lease expiry is nondeterministic (D4). The `transfer_leader` API's
   metrics-wait/give-up path and HigherVote notifications are not modeled. Log-conflict truncation is
   absent.
6. **Probes are single-shot integration tests.** Their timing (500 ms windows, `enable_elect=false`)
   could be flaky under load. They are evidence, not a regression suite.
7. This pilot is not a claim of independent bug discovery or general conformance. D3's code defect
   (and the R3 modeling) were already identified by the provisional spec's own campaign.
8. Changes to the source trees: two new test directories (`tests/tests/transfer_probe`,
   `tests/tests/restart_probe`) plus generated build and test output (`new/source/target/`,
   `new/source/tests/_log/`). No existing source file was edited, and `new/spec` is unchanged.
