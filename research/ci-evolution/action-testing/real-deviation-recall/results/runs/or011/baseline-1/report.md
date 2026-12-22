# Testing the OpenRaft Pre-Vote update: old/spec → new/spec vs new/source

This is a developmental pilot. It is not a general conformance claim and not a claim of independent bug discovery.

## Verdict

The provisional new spec models the new Pre-Vote code faithfully except for **one source-backed behavioral error (R1)**, which is repaired in `out/repaired-spec/`. Two further code-vs-model differences come from **implementation panics**. They are recorded but not repaired into the model (D2, D3). The model **faithfully reproduces** two other code defects (U1 and stale-round grants). The baseline `new/spec/` is unchanged, and no invariants or properties were edited.

## Methods (all inside /home/ubuntu/work)

1. **Diff review.** I compared `update.patch` (the source diff) with the old/spec → new/spec diff for `base.tla`, `MC.tla` and `Trace.tla`; `Update.tla` is new. I read the new code for `engine_impl.rs` (`do_elect`, `pre_elect`, `handle_pre_vote_req`, `handle_pre_vote_resp`, `establish_leader`), `vote_handler/mod.rs` (`update_vote`, `update_internal_server_state`, `become_following`), `raft_core.rs` (`handle_tick_election`, `ExternalCommand::Elect`, the PreVoteResponse filter, `spawn_parallel_vote_requests`, SaveVote), `candidate.rs` (`grant_by`), `raft_state/mod.rs` (`is_leading`, `calc_server_state`) and `utime.rs` (`is_expired`).
2. **Engine-level Rust conformance suite.** File: `out/evidence/rust/model_conformance_test.rs`, 13 tests. It runs in a scratch copy (`scratch/new-source`) whose only change is one added `mod` line (`engine_mod_rs_scratch.patch`); the immutable snapshot is untouched.
   - An exhaustive matrix for `handle_pre_vote_req`: 8,100 cases checked against the model predicate `~(committed ∧ leaseValid) ∧ LogLE ∧ VoteLE`, plus a check that the step mutates nothing.
   - A 72-case matrix for the runtime filter plus `handle_pre_vote_resp`.
   - Scenario tests for each changed action.
3. **Trace validation with the spec's own `Trace.tla`.** The suite writes 12 NDJSON traces (pre/post snapshots, plus RunCommands for multi-event traces). TLC replays each one against the baseline and the repaired spec.
   - **Negative controls:** 5 mutated traces. Both specs must reject all of them, which shows the validator is not vacuous.
4. **Directed TLC witnesses** (scratch modules in `out/evidence/tla-probes/`, not part of the spec) to check that each divergence is reachable in the model. I also ran existing spec cfgs as bounded sanity checks (≤180 s, 4 workers, 2 GB).
5. **Existing tests on pristine new/source** with outer timeouts and `--test-threads=2`:
   - the pre-vote unit tests
   - the full `openraft` lib suite: 486/486 passed
   - `tests --test elect`: 8/8 passed, including `t12_pre_vote`: 6/6 passed

## Concrete differences

| ID | Kind | Summary | Action |
|---|---|---|---|
| **R1** | Model error, **repaired** | `DoElect` lost its `InConfig` guard in the update and is now reachable from a pre-vote win (`HandlePreVoteResponse`) on a node outside the effective config. The model then installs an active Candidate, which can go on to win. In the code, `do_elect → update_vote → update_internal_server_state` finds `is_leading = false` and runs `become_following`. That clears the candidate, leader and pre-candidate and sets the server state to Learner, while SaveVote and SendVote are still issued. | Repaired `DoElect` and a companion change to `SendVoteRequest` |
| D2 | Code panic, not modeled | A stale same-term grant from a node outside the current pre-candidate's frozen quorum set reaches `Candidate::grant_by(..).expect("target not in quorum set")` and **panics RaftCore**. The model silently adds the node to `preGrants`, which `IsQuorum` then ignores. | Recorded; implementation defect |
| D3 | Code panic, outside the encoding | A pre-vote win on a node *retained as a learner* keeps the candidate (`is_leading` uses `contains`, which includes learners). The local self-grant then panics in `grant_by`. The model's membership is voters-only, so it cannot express this case. | Recorded; limitation |
| F1 | Faithfully reproduced code defect (U1) | A pre-round started while Candidate, by the timer or by `trigger().elect(true)`, survives `establish_leader`. A late grant makes the established Leader call `elect()` and bump its term. Shown in code (`conf_u1_…`) and in the model (TLC finds a timer-only `PreVoteNeverDemotesEstablishedLeader` violation in 14 states). | No repair |
| F2 | Faithfully reproduced | Successive pre-rounds at the same term share one leader_id, so grants from an earlier round count toward a later round (`conf_stale_round_grant_counts`). The model matches only on term/node. | No repair |
| I1 | Inherited from old spec, not in update scope | `DoElect`/`StartElection` ignore `transfer`: `SendVoteRequest` always sends `transfer=FALSE`, so leadership-transfer votes never bypass the lease. The code sends `leadership_transfer` (`engine_impl.rs:280-286`). The new comment that "elect_by_leadership_transfer requires a voter" is inaccurate: `raft_core.rs:1665-1676` checks only vote equality and `to == id`. | Recorded for later |
| I2 | Inherited, latent | `HandleVoteResponse` clears `candidateActive` on adopt even when `stripped.node = i`; the code keeps the candidate (`conf_self_vote_adoption_…`). This is unreachable in the model, which has no state reversion. The new pre-candidate line for that case is correct. | Recorded |

### R1: the repair and its evidence (`out/repaired-spec/base.tla`)

- **`DoElect`:** introduces `leading == InConfig(i, effectiveConfig[i])` and sets:
  - `candidateActive' = leading`
  - `role' = RoleFrom(i, nv, cfg)` (Candidate or Learner)
  - `leaderActive' = IF leading THEN @ ELSE FALSE`
  - `preCandidateActive' = FALSE` (as before)
  - The vote bump, SaveVote pending and SendVote pending are kept.
- **`SendVoteRequest`:** the `candidateActive[i]` guard is removed. SendVote is executed by `spawn_parallel_vote_requests` whether or not a candidate exists. The guards on the pending flag, `candidateVote = vote` and durability remain. Responses to such requests are dropped by the model, because both `HandleVoteResponse` branches require `candidateActive`; the runtime filter drops them in the code.
- **Source:**
  - pre-vote win path: `engine_impl.rs:535-540` (win → `elect()`)
  - `do_elect`: `:262-289` (`update_vote` at `:278`, SendVote at `:280-288`)
  - `vote_handler/mod.rs:148,154-162,234-249`
  - `raft_state/mod.rs:416-440,453-455`
- **Code evidence:** `conf_pre_vote_win_on_removed_node` passes. Its trace is **rejected by the baseline** `Trace.tla` and **accepted by the repaired** spec.
- **Model impact:** witness `ProbeRemovedWin`. In the baseline, a removed leader's stale pre-round wins and the node becomes **Leader at term 2 of `<<{2,3}>>`**, a config it isn't in (`NonMemberNotElectedAtTerm2` violated). The repaired spec explores the same script cleanly; the node ends as a Learner and its vote requests are still sent.
- **Assumption:** a removed node is not retained as a learner. This is the convention `Follows`/`RoleFrom` already use; see D3.

## Verdicts per changed action, guard and simplification

**OK** means the action matches the code, including guards; line numbers refer to new/source.

- **`TickPreVoteModes` constant and its `ASSUME`.** OK. `RuntimeConfig.enable_pre_vote` is an AtomicBool, default `None→false` (`config.rs:624-626`), and is toggled with Relaxed ordering (`runtime_config_handle.rs`).
- **`NoLog` canonical None** (prior repair). OK: `Option<LogId>::None` is a single value.
- **`Follows`.** OK under voters-only membership. The code's `is_leading` uses `membership.contains`, which includes learners (D3).
- **`Init` pre-vote variables.** OK (`Engine::new: pre_candidate None`).
- **`DoElect`.**
  - Guards: `~crashed` OK; the `MaxTerm` bound is a modeling bound; `~votePersistPending ∧ ~replyPending` is the inherited single-slot convention (SaveVote is awaited in `run_engine_commands`).
  - Clears the pre-candidate: OK (`:263-264`).
  - `messages' = msgs`: OK.
  - Greater-log reset only from the tick: OK (`raft_core.rs:2026-2027`). This also fixes an old-spec inaccuracy, since the old `StartElection` reset it on every path.
  - Missing voter handling: **R1, repaired**. Ignored `transfer`: I1.
- **`StartElection`.** The `InConfig` guard is OK for `ExternalElect` (`raft_core.rs:1683`). For transfer it is inaccurate (I1).
- **`PreElect`.**
  - Self-quorum → `DoElect`: OK (`:308-315`, `grant_by(id)`).
  - Otherwise:
    - Frozen effective config, `pv = term+1` self vote, grants `{i}`: OK (traces `pre_elect_joint`, `pre_elect_on_candidate`).
    - PreVoteReq to `ConfigVoters \ {i}`: OK (`raft_core.rs:1385-1393`).
    - Vote, role, candidate, leader and lease unchanged: OK.
    - `~votePersistPending`: convention.
  - Comment "SendPreVote has no I/O precondition, dispatched in the same drain": OK (`command.rs` condition `None`).
- **`TickElect`.**
  - `role ≠ Leader`: OK (`:1966`). `InConfig`: OK (`:1971`). Single voter requires `~candidateActive`: OK (`:1988-1995`).
  - Multi-voter requires `~leaseValid`: sound over-approximation, because `is_expired(now, timeout)` implies the lease has expired (`utime.rs:148-153`). This is new relative to the old spec and is backed by the code.
  - Pre-vote only when `voterCount > 1`: OK (`:2012`). Reset before either path: OK.
  - Omitting the "fresh round in flight" skip: sound over-approximation, since time is abstract. `enable_elect` is not modeled (inherited).
  - The tick path is checked by review and the runtime `t12` tests only; it has no engine-level trace.
- **`ExternalPreElect`.** OK: only the voter check (`:1683-1691`). There is no leader check; the code has a TODO about rejecting leaders. No greater-log reset.
- **`HandleVoteRequest`.** The pre-candidate is cleared iff the vote is granted (equal or strict) and the node `Follows`: OK. Traces: `vote_req_cancels_pre_round`; a lease-rejected request keeps the pre-candidate.
- **`HandlePreVoteRequest`.** Lease, then log, then `VoteLE`; no mutation; the response carries the probe vote; `transfer` is ignored: OK. Evidence: the 8,100-case matrix and 3 traces. `~votePersistPending`: convention.
- **`HandleVoteResponse`.**
  - `leaseValid` repair (wins → TRUE, adopt → FALSE): OK. Wins checked by the u1 trace; adopt checked against `update_vote` (zero lease when uncommitted).
  - Pre-candidate cleared on adopt ∧ `Follows`: OK. Kept on wins: OK (u1 trace).
  - Inherited: I2.
- **`HandlePreVoteResponse`.**
  - Match on term and node: OK (`raft_core.rs:1815-1816, 2067-2090`).
  - Win → `DoElect` with no leader or voter guard: OK. This is what reproduces F1.
  - Grant accumulation and greater-log setting: OK (72-case matrix, traces `pre_vote_win`, `pre_vote_reject_greater_log`).
  - Stale-grant behavior: F2 is faithful; D2 is not modeled.
- **`HandleAppendEntries`.** The pre-candidate is cleared when `Follows`, including an equal-vote heartbeat: OK (trace `heartbeat_cancels_pre_round`).
- **`RefreshServerState`.** OK by review (`refresh_server_state → update_internal_server_state`).
- **`Restart`.** OK (pre-candidate `None`).
- **Frame-only changes** to `Crash`, `Drop`, `ExpireLease`, `FlushLog`, `Append*Config`, `CommitMembership`, `SendAppendEntries`, `PersistVote`, `FinishVoteBroadcast`, `TypeOK`: OK.
- **`MC.tla`** (`preRoundFromLeader`, `RecordPreRound`, `MCExternalPreElect` budget) and **`Update.tla`** (lens, `EnvMembership` rely, properties, canaries) are verification scaffolding, not behavior.
- **`Trace.tla`.** Usable and discriminating: 12/12 code traces accepted by the repaired spec, and 5/5 negative controls rejected by both specs.

## Results summary

| Check | Baseline | Repaired |
|---|---|---|
| Code traces accepted (12) | 11 (rejects `pre_vote_win_on_removed_node`) | 12 |
| Negative traces rejected (5) | 5 | 5 |
| U1 hunt (`MC_hunt_prevote_leader_tickonly`) | Violated, 9 s (faithful to code) | Violated, 14 s |
| Canary pre-vote win | Reachable, 1 s | Reachable, 1 s |
| `MC.cfg`, 175 s bound | No violation, 1.69M distinct states (partial) | No violation, 1.19M distinct states (partial) |
| `ProbeRemovedWin` | Non-member elected Leader | Clean |
| `ProbeWitness` (D2 path reachable in model) | Reachable, silent | Same (not repaired) |
| Rust conformance suite | 13/13 pass on new code | n/a |

## Invariant/property issues recorded for later (not edited)

- `PreVoteNeverDemotesEstablishedLeader` is violated in both specs. The violation reflects a real code behavior (F1), so the property should be kept as a code-defect detector and not weakened.
- Suggested new property `PreVoteGrantFromFrozenVoter`: no matched, granted PreVoteResp is consumed from a node outside `ConfigVoters(preCandidateConfig)`. It would flag the D2 panic path; `ProbeWitness` shows that path is reachable.
- `PreVoteElectOnlyByVoter` (U3) remains violated after R1, because the code still bumps the term on a non-member win. This is correct and should be kept.
- `PreCandidateProbesNextSelfTerm` can fail in the code only through self-vote adoption under state reversion, which the model does not include.
- A candidate property that a non-member never holds an active candidate (`NonMemberHasNoCandidate`) holds after R1.

## Limitations (actionable)

1. **The tick path is not traced.** `handle_tick_election` lives in RaftCore, and no harness drives it. Next step: a RaftCore-level harness with a mock clock and network, so traces can cover the tick and the "fresh round" rate limit.
2. **Learners are not modeled.** Membership is voters-only, so D3 and the retained-learner variants are outside the model. Next step: add a `nodes` set distinct from voters, and use it in `Follows`, `RoleFrom` and `DoElect`.
3. **Panics are not modeled** (D2, D3). Decide whether the next stage should model a panic as a Crash, or keep the model benign and rely on the suggested property.
4. **Follower membership never changes in the model.** `HandleAppendEntries` does not replicate config, so the follower-side path to D2 (a config change between same-term rounds) is reachable only through the leader/admin path.
5. **Inherited defects not repaired:** I1 (transfer flag and the transfer-path guard) and I2.
6. **The network default `pre_vote` implementation**, which synthesizes a grant with `last_log=None`, is out of scope. The model assumes the network forwards to `Raft::pre_vote`.
7. **TLC runs are bounded and partial.** `MC.cfg` timed out at 175 s, and the BFS probe `ProbeStale` timed out without a result. This is not a model-checking campaign.
8. **The `HandleAppendEntries` trace covers only the vote part.** The engine harness calls `update_vote` as a proxy for an empty `append_entries`.

Artifacts: the repaired spec is in `out/repaired-spec/`; Rust tests, traces, probes, the runner script and log summaries are in `out/evidence/`. Commands and durations are in `out/results.json`.
