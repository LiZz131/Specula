# OpenRaft Pre-Vote update: model-conformance pilot

Scope: does `new/spec` (the provisional update of `old/spec`) faithfully model `new/source`, which adds an optional Pre-Vote round? This is a developmental pilot. It is not a full model-checking campaign and makes no general conformance claim.

## Methods

1. **Reading the diffs.** I read `update.patch` (engine `pre_elect` / `handle_pre_vote_req` / `handle_pre_vote_resp`, `do_elect`, `become_following`, `RaftCore` tick / `ExternalCommand::Elect{pre_vote}` / `PreVoteResponse` filter / `SendPreVote`, the `Candidate::starting_time` addition and the network `pre_vote` default). I also read the full `old/spec → new/spec` diff (`base.tla`, `MC.tla`, `Trace.tla`, the new `Update.tla` and its cfgs).
2. **Engine-level Rust probes.** There are 22 tests in `out/harness/conformance_prevote_test.rs`. They ran in a scratch copy of `new/source` (`harness/new-src`, with one `mod` line added). The `new/source` snapshot itself was not modified. Each test pins the code's result for one model action or guard; the model's prediction is written in the test comments. Command: `timeout 900 cargo test --offline -p openraft --lib -- conformance_prevote --test-threads=2` gives 22 passed. The whole `engine::` suite (190 tests) also passes.
3. **TLC.** I ran the baseline spec and the repaired spec under bounded configs, each run ≤180 s, 4 workers, `-Xmx2G` (`out/harness/tlc.sh`). Probe module: `out/harness/Probe.tla`, which extends `Update`. These are validation-only probes and change no spec invariants.
4. **Trace validation.** `Trace.tla` was **not** exercised: neither source tree contains a trace emitter for `SPECULA_TRACE`. I only checked that it parses (SANY).

## Concrete differences

### D1: Pre-Vote win on a node that is no longer a voter (model error, REPAIRED)

- **Code.** `handle_pre_vote_resp` calls `elect()` → `do_elect`, and nothing on that path checks `is_voter`. `do_elect`'s `update_vote(&new_vote)` → `update_internal_server_state` → `is_leading()` is false for a non-member → `become_following()`. That drops the new candidate and any leader state, and the server state becomes **Learner**. `SaveVote` and `SendVote` are still emitted, and `RaftCore` runs `SendVote` without looking at `engine.candidate` (raft_core.rs:2339-2341, 1385-1478).
- **Evidence.** Rust tests `d1_prevote_win_after_removal_becomes_learner_not_candidate` and `d1c_do_elect_has_no_voter_check`.
- **Baseline model.** `DoElect` always sets `role="Candidate"` and `candidateActive=TRUE` and leaves the leader variables alone. Before the update this was harmless because every caller checked `InConfig`; the new caller `HandlePreVoteResponse` does not.
- **TLC.** Baseline `Probe-D1-conform` is violated in 4 s. Witness: single-voter leader → ExternalPreElect → joint config → uniform `<<{"2"}>>` → pre-vote win → node 1 becomes a non-voter "Candidate". The same trace violates `PreVoteElectOnlyByVoter`.
- **Repair** (`out/repaired-spec/base.tla`, two edits only):
  - In `DoElect`, when the node is not a voter: `candidateActive' = FALSE`, `role' = "Learner"`, `leaderActive' = FALSE`. For voters nothing changes. The vote bump, SaveVote and SendVote-pending are kept.
  - In `SendVoteRequest`, the guard becomes `candidateActive[i] \/ ~InConfig(i, effectiveConfig[i])`, so the orphaned SendVote is still dispatched, as in the code. For voters the guard is unchanged.
- **After repair.** `Probe-D1-conform` shows no violation in 180 s (about 905k distinct states, incomplete). The `CanaryNoD1` and `CanaryNoOrphanVoteReq` canaries are violated as expected, so the repaired paths are reachable. `MC-membership.cfg` completes with no error on both baseline and repaired (299,637 distinct states each).
- **Assumption.** This follows the model's existing reading that non-voters are *not contained* in the membership (`RoleFrom`). If a removed voter is retained as a learner, the code keeps the candidate (`d1b_…` test) — see Limitations.

### D2: stale Pre-Vote grant from outside the round's quorum set panics (code-defect candidate, NOT repaired)

- **Code.** `Candidate::grant_by` does `.expect("target not in quorum set")` (proposer/candidate.rs:107). `does_pre_candidate_vote_match` compares only leader ids, and a restarted round reuses the same probe vote `(term+1, self)` because the vote has not changed. So a delayed grant from a node outside the new round's frozen voter set reaches `grant_by` and panics. Learners of the frozen membership also panic.
- **Evidence.** Rust tests `d2_stale_prevote_grant_from_removed_node_panics` and `pvresp_granted_from_learner_panics`.
- **Model.** Such a grant is just added to `preGrants`; `IsQuorum` ignores it.
- **TLC.** `Probe-D2-canary-guided` (pruned with `OnlyOneCampaigns`) finds a 15-step witness in 145 s. A tick-started Pre-Vote round survives node 1's election win, the config shrinks to `{1,2}`, ExternalPreElect reuses probe `(2,1)`, and node 3's stale grant becomes deliverable. Unguided BFS and simulation found nothing within 180 s.
- **Why not repaired.** Per instructions, the implementation bug is not repaired into the model. I only added a `NOT MODELED` comment on `DeliverPreVoteResponse`.

### D3: an established leader keeps a live pre-candidate and later bumps its term (faithful, no repair)

- **Code.** `establish_leader` only takes `candidate`; `pre_candidate` survives. A later granted Pre-Vote response runs `elect()`; `is_leading` stays true, so the leader state is not cleared and the server becomes Candidate at term+1.
- **Evidence.** Rust test `d3_leader_inherits_prevote_round_and_bumps_term`.
- **Model.** Identical behavior. `MC_hunt_prevote_leader.cfg` violates `PreVoteNeverDemotesEstablishedLeader` in 29 s on the repaired spec. This is a code behavior worth reporting upstream (a liveness / disruption risk), not a model error.

### D4: undocumented assumption about the network's `pre_vote` (comment added, no behavior change)

The default `RaftNetworkV2::pre_vote` / `VoteTrait::pre_vote` synthesizes `Ok(granted)` without contacting the target. The model assumes a real forwarding implementation. I added an `ASSUMPTION` comment on `PreElect`.

## Verdicts per changed model element

| Element | Verdict | Code evidence |
|---|---|---|
| `NoLog` canonical None (prior repair) | correct | `Option<LogId>` None equality, log_id/mod.rs |
| `Init` pre-candidate vars | correct | engine_impl.rs:117 `pre_candidate: None` |
| `Follows(i,v)` | correct under the "non-voter not contained" reading | vote_handler/mod.rs:154-162, raft_state is_leading |
| `DoElect`: clears preCandidate | correct | engine_impl.rs:263-264 |
| `DoElect`: no `InConfig` guard | correct (code has none) | engine_impl.rs:262-289 |
| `DoElect`: post-state for a non-voter | **wrong → repaired (D1)** | vote_handler/mod.rs:149-162,234-250 |
| `DoElect`: `resetGreaterLog` parameter (External/Transfer no longer reset) | correct; fixes an old-model inaccuracy, since old code also reset only in the tick | raft_core.rs:2026-2027; old raft_core.rs:1922 |
| `DoElect` guards `~votePersistPending /\ ~replyPending` (inherited one-slot) | acceptable abstraction | `SaveVote` awaited inline, raft_core.rs:2274-2281 |
| `StartElection` / `ExternalElect` / `StartTransferElection` (`InConfig` moved into wrapper) | correct | raft_core.rs:1683-1695 |
| `PreElect`: probe vote term+1 / self, frozen effective config, self-grant, quorum → elect, else SendPreVote only (no vote/lease/role change) | correct | engine_impl.rs:149-165,298-322; tests `pe_*`, `single_voter_*`, `pe_frozen_config_*`, `pe_joint_*` |
| `PreElect`: requests sent atomically to `ConfigVoters(cfg)\{i}` | correct abstraction | `SendPreVote` condition None (command.rs:359); same drain; raft_core.rs:1385-1395 |
| `PreElect`: `~votePersistPending` guard (non-quorum branch) | acceptable (one-slot abstraction) | as above |
| `PreElect` comment on per-RPC errors not counted as grants | correct | raft_core.rs:1459-1470 |
| `PreElect`: network default `pre_vote` | **missing assumption → comment added (D4)** | network/v2/network.rs |
| `TickElect`: `~crashed`, `role /= Leader`, `InConfig` | correct | raft_core.rs:1966-1974 |
| `TickElect`: single voter `~candidateActive`, multi-voter `~leaseValid` | correct abstraction of `is_expired(now, election_timeout)` (time abstract; lease ⊂ timeout) | raft_core.rs:1987-2008, utime.rs:148-152 |
| `TickElect`: `\E usePreVote \in TickPreVoteModes`, pre-vote only if voterCount > 1 | correct (runtime toggle) | raft_core.rs:2010; runtime_config_handle.rs |
| `TickElect`: reset greater-log on both paths | correct | raft_core.rs:2026-2035 |
| `TickElect`: "fresh round in flight" skip omitted | sound over-approximation (it is a timing rate-limit; the code returns before the reset) | raft_core.rs:2014-2024 |
| `TickElect`: `enable_elect` flag omitted | over-approximation (pre-existing) | raft_core.rs:1976 |
| `ExternalPreElect`: voter-only, no role/lease check, no greater-log reset | correct | raft_core.rs:1683-1691; test `pe_on_leader_*`, `pe_does_not_touch_greater_log_*` |
| `HandlePreVoteRequest`: lease (committed ∧ lease live, never transfer), last log, `req.vote >= vote`, no mutation, immediate respond, response carries own last log | correct | engine_impl.rs:414-447, raft_core.rs:1551-1562; test `pvr_matrix` |
| `HandlePreVoteRequest`: `~votePersistPending` guard | acceptable (one-slot abstraction) | |
| `HandlePreVoteResponse`: runtime filter (pre-candidate exists ∧ leader-id match) | correct | raft_core.rs:1803-1820, 2066-2090 |
| `HandlePreVoteResponse`: grant tally on frozen config, win → DoElect without voter check | correct (the post-state fix is in `DoElect`) | engine_impl.rs:516-554 |
| `HandlePreVoteResponse`: reject with greater log → seenGreaterLog; never updates vote | correct | tests `pvresp_*` |
| `HandlePreVoteResponse`: foreign grant | **masks code panic (D2), not repaired** | candidate.rs:107 |
| `HandleVoteRequest`: clears preCandidate iff granted ∧ follows | correct | test `bf_vote_req_*` |
| `HandleVoteResponse`: lease TRUE on win / FALSE on adopt (prior repair); preCandidate kept on win, cleared on adopt ∧ follows | correct | engine_impl.rs:855-881, vote_handler:121-133; tests `d3_*`, `bf_vote_resp_*` |
| `HandleAppendEntries`: clears preCandidate iff Follows | correct | engine_impl.rs:586-591; tests `bf_append_entries_*` |
| `RefreshServerState`: clears preCandidate iff Follows | correct | engine_impl.rs:660-673; tests `bf_refresh_*` |
| `Restart`: preCandidate cleared | correct | `Engine::new` |
| `SendVoteRequest`: candidate guard | **repaired for the non-voter orphan SendVote (D1)** | raft_core.rs:2339-2341 |
| Unchanged actions with only frame additions (PersistVote, FinishVoteBroadcast, AppendJoint/UniformConfig, CommitMembership, FlushLog, SendAppendEntries, ExpireLease, DropMessage, Crash) | correct; pre-vote state is untouched in the code | |
| `MC.tla` wrappers / `preRoundFromLeader` history variable | not behavior; consistent | |
| `Trace.tla` extensions | not validated (no emitter) | |

## Invariant / property issues recorded for later (not edited)

- `PreVoteElectOnlyByVoter` (U3) states a guarantee the code lacks: the Pre-Vote win path has no `is_voter` check. It is violated by both the baseline and the repaired model, correctly. Treat it as a code-defect property, not a model invariant.
- `PreVoteNeverDemotesEstablishedLeader` (U1) is violated faithfully (D3).
- No invariant or property captures D2. A candidate property is "a delivered matching Pre-Vote grant comes from a member of the frozen membership" (`Probe.tla!CanaryNoForeignGrant`).

## Limitations and next steps

- **No trace validation was run.** Next step: build an engine-level ndjson emitter (fields listed in `Trace.tla!EventFieldsPresent`) and replay the Rust probes through `TraceSpec`.
- **The learner reading is unresolved.** The model treats every non-voter as not contained in the membership. OpenRaft can retain removed voters as learners, and then `is_leading`/`calc_server_state` differ: a learner with a self vote becomes Candidate/Leader, and its candidate survives (test `d1b`). This is pre-existing and also affects `RoleFrom`/`Follows`. Next step: decide whether to model contained learners (`Membership.nodes`).
- **TLC runs were bounded and mostly incomplete.** `MC.cfg`, `Update-focused.cfg`, `Probe-D1-conform` (repaired) and the D2 unguided searches timed out at 180 s without a violation; only `MC-membership.cfg` completed. Next step: a full campaign on the repaired spec, including the Update discharge/open cfgs.
- **The D2 panic is confirmed at engine level and reachable in the model**, but not demonstrated end to end in a `RaftCore` integration test. Next step: a `tests/elect` scenario (leader issues `trigger().elect(true)`, removes a voter, triggers again, and a delayed grant arrives).
- **The one-pending-IO abstraction is assumed, not checked.** The model's `~votePersistPending` guards on pre-vote handling rely on `SaveVote` being awaited inline; that was confirmed by reading the code only.
- **The Rust probes are engine-level.** RaftCore filters were checked by reading, not by tests.
