# OpenRaft Pre-Vote update: does new/spec match new/source? (pilot)

This is a developmental pilot. It is not a general conformance claim, and it is not a claim of independent bug discovery.

## 1. Method

- **Diffs read.** I read `update.patch` and the old/new source diff. The source change is the Pre-Vote feature:
  - `Engine::pre_elect`, `new_pre_candidate`, `handle_pre_vote_req` and `handle_pre_vote_resp`
  - `do_elect` and `become_following` now clear `pre_candidate`
  - `RaftCore` gains the tick pre-vote branch, `Elect{pre_vote}`, `RequestPreVote`, `PreVoteResponse` correlation and `SendPreVote` dispatch
  - the `enable_pre_vote` config and runtime switch

  I also read the old/spec → new/spec diff (`base.tla`, `MC.tla`, `Trace.tla`, cfgs, new `Update.tla`). Every changed action was then compared against the new source by hand.
- **Rust probes.** I copied new/source into `harness/new-source-copy` and added one test file, `engine/tests/pilot_prevote_conformance_test.rs` (also in `out/pilot/rust/`), plus its `mod` line in the copy. new/source itself is untouched. Each of the 5 engine-level probes (P1–P5) drives the real `Engine` through a sequence that the model also admits.
- **TLC.**
  - Pilot probe module: `out/pilot/tla/Pilot.tla` (extends `Update`).
  - Discriminating runs, baseline vs repaired.
  - Regression of all 22 shipped cfgs on both specs.
  - Limits: every run ≤180 s, 4 workers, 2 GB heap.
  - The host disk had only about 2–3 GB free. Large BFS runs filled it, so I discarded those 3 runs and used simulation (seed 7, depth 50, `-Dtlc2.TLC.stopAfter=40`) for the large cfgs.
  - Every command, rc and duration is in `out/results.json` and `out/pilot/tla/runs.jsonl`.
- `Trace.tla` parses under SANY, but no NDJSON traces exist, so trace validation was not run.

## 2. Concrete differences

| ID | Kind | Status |
|---|---|---|
| D1 | Model error (exposed by the update) | **Repaired (R1)** |
| D2 | Code defect (panic) that the model hides | Recorded, not repaired |
| D3 | Code defect the model reproduces faithfully | No change |
| D4 | Code behaviour the model reproduces faithfully | No change |

**D1 – a node outside the voter set never sends the vote requests of its election.**

- *What the code does.* `handle_pre_vote_resp` calls `elect()` with no voter check (`engine_impl.rs:516-554`). In `do_elect` (`engine_impl.rs:262-289`), `update_vote` → `update_internal_server_state` → `become_following` clears the candidate. `SaveVote` and `SendVote` are still queued. `spawn_parallel_vote_requests` (`raft_core.rs:1385-1405`, `2339-2341`) sends term+1 `VoteRequest`s to every effective voter and never looks at `engine.candidate`. Probe P3 passes, confirming this.
- *What the baseline model does.* `SendVoteRequest` requires `candidateActive[i]`, so these requests are never sent.
- *Is it reachable?* Yes. A Leader that still holds a pre-candidate (D3) appends a config without itself, then a pre-vote quorum arrives. `PilotNoNonVoterElect` is violated by BFS in 132 s.
- *Baseline check.* `PilotNonVoterCanDispatch` is violated in 4 s.
- **Repair R1.** I removed the `candidateActive[i]` conjunct from `SendVoteRequest` in `out/repaired-spec/base.tla`; this is the only spec edit.
- *After the repair.*
  - `PilotNoNonVoterVoteReq` is witnessed in 4 s; the baseline shows no witness in 180 s.
  - `PilotNonVoterCanDispatch` holds for 180 s of simulation.
  - `PilotR1Scope` holds over 46,407 traces (15.2M states): the change adds sends only in elections by a node outside its voter set.

**D2 – a leftover grant from a removed voter crashes the code, but not the model.**

- Pre-vote rounds at the same term reuse the same vote (term+1, self), so they share one leader id.
- `does_pre_candidate_vote_match` (`raft_core.rs:2066-2090`) compares only the leader id, so it accepts a delayed *granted* response from an earlier round.
- If the sender is not a voter of the current round's membership, `Candidate::grant_by` panics with `.expect("target not in quorum set")` (`vec_progress.rs:177-189`). Probe P1 passes, confirming the panic.
- The model instead adds the sender to `preGrants` and carries on. `PilotNoNonMemberPreGrant` is violated by BFS in 122 s.
- This is an implementation defect, so I did not repair it into the model. It is recorded for the invariant stage.

**D3 – a leftover pre-candidate makes a Leader start a new election (faithful).**

- A tick while Candidate creates a pre-candidate. `establish_leader` (`engine_impl.rs:855-881`) does not clear it, so a later pre-vote quorum makes the Leader call `do_elect` at term+1.
- Probe P2 passes: the code behaves exactly like the model.
- Properties U4 and U5 are violated identically in baseline and repaired.

**D4 – old grants count in a new round (faithful).** A delayed grant from an earlier round with the same vote counts toward a later round. Probe P4 passes, and the model keeps such messages too.

## 3. Verdicts per changed action, guard and simplification comment

"OK" means the item matches new/source.

**Constants and helpers**

- `PreVoteSetting` / `ReferencePreVoteSetting = {FALSE,TRUE}`: **OK.** The flag is an `AtomicBool` that can be flipped at runtime (`runtime_config_handle.rs`), and `Config::enable_pre_vote` defaults to `None`, which is treated as false.
- `MultiVoter`: **OK.** It matches `voter_ids().count() > 1`, and joint configs use the union of voters.
- `LogLE` (prior-model repair already in new/spec): **OK.** `Option<LogId>` `None == None`.
- `PreVoteCleared` / `PreVoteClearedIf`: **OK.** The comment's claim holds: only `do_elect`, `become_following` and `Engine::new` clear the pre-candidate.

**DoElect**

- **OK** for the `stays` split, `PreVoteCleared`, and keeping `leaderActive` on a voter (P2: the `Leader` struct is kept).
- The comment "guarded tick/external callers always satisfy InConfig" is OK. One nit: the transfer caller (`raft_core.rs:1666-1677`) has no voter check in code, while the model guards it with `InConfig`. This predates the update.
- The SendVote follow-up was wrong: see D1.

**ElectGuard**

- `~crashed`, `InConfig` (= `is_voter`) and `term < MaxTerm` (a model bound): **OK.**
- `~votePersistPending` / `~replyPending`: **OK** as an abstraction. `SaveVote` is awaited inside `run_engine_commands` before the next event, and `replyPending` always implies `votePersistPending`.

**StartElection(resetGreater)**: **OK.** Only the tick path resets the greater-log flag (`raft_core.rs:2026`). External and transfer elections do not.

**PreElect**

- **OK.** The self-quorum branch goes straight to `elect` (single voter). Otherwise the pre-candidate takes vote (term+1, self, uncommitted), the last log and the effective config, grants itself, and queues `SendPreVote`. `vote`, role, lease and the real candidate are left untouched (P2: a real candidate can coexist with a pre-candidate).
- `preStartRole` is a ghost variable used only by the update's checks.

**TickElect / TickPreElect**

- Guards `role ≠ Leader`, voter check and the flag/voter-count split: **OK.**
- The rate limit on restarting an in-flight round is modelled as nondeterminism: **OK** (sound over-approximation).
- Not modelled, unchanged from the old spec: `enable_elect`, and the single-voter "candidate exists → skip" check (`raft_core.rs:1990-1994`). The latter is a pre-existing over-approximation.

**ExternalElect / ExternalPreElect / StartTransferElection**: **OK.** Voter check, no Leader check (the TODO at `raft_core.rs:1685`), no greater-log reset.

**PersistVote, FinishVoteBroadcast, and the membership / log / message actions** (`Append*`, `CommitMembership`, `FlushLog`, `SendAppendEntries`, `ExpireLease`, `DropMessage`, `Crash`): **OK.** Only their frame changed, and none of them touch `pre_candidate` in code.

**SendVoteRequest**: **Repaired (D1).**

**SendPreVoteRequest / FinishPreVoteBroadcast**

- **OK.** Requests carry the pre-candidate's vote and last log and go to the frozen voters minus self. That frozen set equals the effective voters at the moment of dispatch, because dispatch runs right after the event. There is no durability guard, which is correct because no vote is saved.
- Comment "transport errors and timeouts are message loss": **OK** (`raft_core.rs:1458-1472`).
- Comment "the default `pre_vote` impl that always grants is outside the modelled transport": **acknowledged limitation.** Clusters where some peers lack a `pre_vote` implementation, so it always grants (even under a lease), are not covered.

**HandleVoteRequest**: **OK.** The pre-candidate is cleared exactly when the vote is granted and the node does not lead with it (`become_following`).

**HandlePreVoteRequest**: **OK.**

- The lease is always honoured, with no transfer bypass.
- Log check: `req.last_log < mine` → reject.
- Grant iff `req.vote >= vote`.
- No state change, and the reply is sent immediately (`when: None`).
- The reply's `vote` field holds the candidate's vote; this abstraction is OK because `handle_pre_vote_resp` never reads `resp.vote`.
- The `~votePersistPending` / `~replyPending` guards are the same awaited-IO abstraction as above.

**HandleVoteResponse**

- New clearing condition `adopt ∧ stripped.node ≠ i`: **OK** (`update_vote` → `become_following`).
- Lease repair already in new/spec (win → TRUE, adopt → FALSE): **OK** (`vote_handler.rs:126-136`).
- Not repaired, predates the update: the model does not apply the runtime `does_candidate_vote_match` filter to rejected responses (spurious-only over-approximation).

**HandlePreVoteResponse**

- `matches` (pre-candidate exists and leader id is equal): **OK.**
- Grant → `preGrants` ∪ {source}; quorum → `DoElect`: **OK.**
- Rejection → greater-log flag only, and the vote is never adopted: **OK** (P5).
- Guards `~votePersistPending` / `~replyPending`: OK as the awaited-IO abstraction. Note that `HandleVoteResponse` has no such guard, which is an inconsistency that predates the update.
- The `term < MaxTerm` bound disables the whole step at MaxTerm: a model bound only.
- Missing panic for a sender outside the round's voter set: see D2.

**RefreshServerState / HandleAppendEntries / Restart**: **OK.** They clear the pre-candidate on `become_following` (on every accepted append, including same-leader heartbeats) and on restart.

**MC.tla** (`MCTickPreElect` and `MCExternalPreElect` bounded by `MaxPreVoteCount`; reactive set extended), **Init** and **TypeOK**: **OK.**

## 4. Results

- **Regression.** All 22 shipped cfgs (`MC`, `MC-membership`, `base`, 11 `Update-*`, 8 `Canary-*`) gave the same first-violation outcome in baseline and repaired under the same simulation seed.
  - Expected violations: U4 (`Update-full-U4`) and U5 (`Update-full`, `-focus`, `-open`), i.e. D3.
  - Every canary was witnessed except `CanaryNoPreGrantCounted`.
- **Rust.** 5/5 pilot probes pass, and 173/173 engine tests pass, including the upstream Pre-Vote tests.

## 5. Invariant issues recorded for later (no invariants were edited)

1. U4 `PreVoteNeverDemotesLeader` and U5 `NoStalePreCandidateAtLeader` fail because of faithful code behaviour (D3). Keep them as defect detectors, not as passing gates.
2. `CanaryNoPreGrantCounted` cannot fire with 3 uniform voters: one remote grant is already a quorum, so `DoElect` clears `preGrants`. It needs a 5-voter or joint-config canary cfg.
3. Add a check for D2 (a granted, matching pre-vote response whose sender is outside the round's voters), or model the panic as a crash.
4. U1–U3 were never violated, but only within bounded and simulated runs.

## 6. Limitations and next actions

- **Bounded runs only.** No exhaustive check completed for the large cfgs (180 s limit, disk full). The regression is simulation-based, so "no violation" means "none found". *Next:* free disk space, or run BFS with an in-memory queue on a dedicated host.
- **Trace validation not run** (no traces). *Next:* instrument the harness copy to emit NDJSON for P1–P5 and replay them through `Trace.tla`.
- **Membership is barely modelled.** Followers never receive membership through AppendEntries, so D1 and D2 are reachable in the model only through Leader-side config changes. In code, D2 is also reachable on a follower: round 1, then membership change via append (which clears the round), then round 2 at the same term, then a stale grant arrives. *Next:* add follower membership replication.
- **Out-of-scope transport.** Mixed clusters where the default `pre_vote` always grants, plus timer and lease timing (rate limit, `smaller_log_timeout`), are abstracted.
- **Older over-approximations left alone.** `HandleVoteResponse` skips the runtime `candidate_vote` filter; the transfer path has an `InConfig` guard the code lacks; the single-voter skip is missing. *Next:* assess these in a separate pass of the old model.
- **Evidence strength.** The Rust probes are engine-level: they show the reachable engine state, not an end-to-end cluster run. D2 also relies on reading the runtime filter code. *Next:* write a deterministic `tests/` integration test with blocked and delayed pre-vote RPCs.
