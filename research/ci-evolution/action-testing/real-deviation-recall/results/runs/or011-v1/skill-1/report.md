# OpenRaft Pre-Vote update: does new/spec model new/source faithfully? (developmental pilot)

## Verdict
The provisional new spec is close to the code, but it is **not fully faithful**. I found two
behavioural deviations that the source confirms, and repaired both in `out/repaired-spec/base.tla`.
Only `TickElect` and `SendVoteRequest` changed. No invariants or properties were edited.
I also found two code paths that panic, which the model does not represent. I recorded these
for later and did not repair them, because modelling a panic would mean writing an
implementation bug into the model. Every other changed action and guard is either faithful
or a declared or justified abstraction (table below).

## Methods
1. Read `update.patch` and diffed new against old source for engine_impl.rs, vote_handler, raft_core.rs,
   candidate.rs, notification, raft_msg, command, runtime_config, trigger and network.
   I also diffed old/spec against new/spec, both with and without comments.
2. Traced every changed model action through: callers and dispatch (`runtime_loop`,
   `process_raft_msg`/`process_notification`, `handle_tick_election`, `ExternalCommand::Elect`,
   the `Notification::PreVoteResponse` filter `does_pre_candidate_vote_match`); the handler; and
   callees (`update_vote`, `update_internal_server_state`, `become_following`/`become_leader`,
   `establish_leader`, `Candidate::grant_by`/`VecProgress::update`, `calc_server_state`,
   `Membership::contains`/`is_voter`/`voter_ids`, `Leased::is_expired`).
3. Ran the existing engine tests on new/source: `engine::tests`, 45 passed, 24 s.
4. Wrote 7 engine-level probe tests in a **scratch copy** (`scratch/new-source`) so the
   immutable snapshot stays untouched. The copy has one added `mod` line. Probe file:
   `out/probes/probe_pre_vote_test.rs`. All 7 pass, 10 s. The log is in `out/probes/`.
5. Ran TLC witness searches with action properties in a separate `Probe.tla`
   (`out/tlc/probes/`). These are *not* spec invariants. Each property is expected to be violated
   when the behaviour is reachable. Each run was ≤180 s, 4 workers, `-Xmx2G`.

## Concrete differences

| ID | Kind | Model location | Code evidence | Action |
|---|---|---|---|---|
| R1 | Model allows a step the code refuses | `TickElect`: a single voter whose candidate is still active may tick-elect again | `raft_core.rs:1988-1995`: `voter_count == 1 && candidate_ref().is_some()` → return. The same guard is in old source at :1895 | **Repaired**: added `MultiVoter(i,cfg) \/ ~candidateActive[i]`. TLC probe R1: baseline violated (7 states), repaired passes (66 states, exhaustive) |
| R2 | Code takes a step the model refuses | `DoElect` with `stays = FALSE` (only reachable through `HandlePreVoteResponse`, which has no voter check) clears the candidate. `SendVoteRequest` then needs `candidateActive`, so no VoteReq is ever sent | `do_elect` pushes `SendVote` unconditionally (`engine_impl.rs:262-289`). Runtime sends it to all effective voters (`raft_core.rs:1385-1393,2339`). PROBE-2a: commands `[SaveVote T2-N1, CloseReplicationStreams, SendVote]`, state Learner, no candidate | **Repaired**: `SendVoteRequest` guard is now `candidateActive[i] \/ ~InConfig(i, candidateConfig[i])`. TLC: R2 path reachable in baseline (5 s). Repaired R2Send witness found (12 s). Baseline R2Send not found in 180 s; the guard rules it out structurally |
| D3 | Code defect (panic) not represented | `HandlePreVoteResponse` counts a matching grant from a node outside `preCandidateConfig` and continues | The filter compares leader id only (`raft_core.rs:2066-2090`). Two rounds can have the same leader id (term+1, self) with different memberships. `grant_by` → `progress.update(..).expect("target not in quorum set")` (`candidate.rs:105-107`). PROBE-1: **panicked** | Not repaired (implementation bug). TLC probe D3: reachable in the model (17-state trace, 39 s) |
| D4 | Abstraction gap plus code defect | `RoleFrom`/`stays` treat a non-voter as "not contained". Code `is_leading` uses `nodes.contains` (learners included) | PROBE-2b: a pre-vote win on a node demoted to learner keeps the candidate (state Candidate). The local self-grant then hits `grant_by(self)` → **panic** | Not repaired. The model has no learner-vs-removed distinction. Recorded |
| D5 | Ordering abstraction (not repaired) | `HandlePreVoteRequest`/`HandlePreVoteResponse` require `~votePersistPending /\ ~replyPending` | Code can serve them in the window between `save_vote` and the LocalIO notification. Pre-vote request responds `when: None` (`raft_core.rs:1551-1562`). Commands run after each message (`raft_core.rs:1300-1320`) | Reasoning argument: request handling is read-only, PersistVote changes neither vote, lastLog nor lease, and votes only grow. So every window response (and any crash-in-window outcome) can be reproduced after PersistVote. Not proved mechanically |
| D6 | Assumption | The model's transport always reaches the peer handler | The default `RaftNetworkV2::pre_vote` (and the v1 adapter) synthesizes `Ok(granted)` without contacting the peer (`network/v2/network.rs`, `vote_trait.rs`) | Not modelled. The model assumes the network implements `pre_vote` |
| D7 | Timing abstraction | A tick may restart a pre-vote round at any time. `enable_elect` and election timeouts are ignored | `raft_core.rs:2010-2024` rate limit, `:1975` enable_elect | Over-approximation that the comment declares. OK |
| F1 | Faithful reproduction of a defect | A Leader keeps a pre-candidate created while Candidate, and a later pre-vote quorum demotes it | PROBE-3: Leader → Candidate at T2. `establish_leader` does not clear `pre_candidate` (`engine_impl.rs:855-881`) | No repair. **Invariant note:** `PreVoteNeverDemotesLeader` (U4) is expected to be violated by the faithful model (a real code behaviour) |
| F2 | Faithful | A stale grant from an earlier round with the same leader id counts toward the restarted round | PROBE-1b | No repair |

## Verdicts per changed action (repaired spec)
- **DoElect**: faithful. It clears the pre-candidate first (`engine_impl.rs:263`). Vote is term+1, uncommitted. Candidate state snapshots effective config. For a voter, `update_internal_server_state` → `is_leading` → nothing, so leader stays (`@`). For a non-voter → `become_following`: candidate, leader and pre-candidate cleared, role Learner (under the model's non-voter=removed convention, D4). Lease 0 → `leaseValid FALSE`. SaveVote → `votePersistPending`. SendVote → `sendVotePending`. Full fidelity needs R2.
- **ElectGuard** (`~crashed`, `InConfig`, `term<MaxTerm`, `~votePersistPending`, `~replyPending`): `InConfig` matches `is_voter` in both tick and external callers. Term bound is a model bound. The persistence guards are the inherited atomic-command abstraction (save_vote is awaited inline, `raft_core.rs:2273-2300`).
- **StartElection** (`resetGreater`): faithful. `reset_greater_log` is called only in `handle_tick_election` (`raft_core.rs:2027`), never in elect. This corrects the old model, which reset it on every start.
- **PreElect**: faithful. pre-vote = (term+1, self, uncommitted). The pre-candidate snapshots effective membership and last log (`new_pre_candidate`). It self-grants, and a self quorum leads to `elect()`. Otherwise it pushes SendPreVote. vote, role, lease, candidate and leader are untouched. `grant_by(self)` is safe because both callers check is_voter. A self quorum is only reachable through ExternalPreElect, since the tick needs >1 voter.
- **TickElect / TickPreElect**: `role≠Leader` matches `server_state == Leader` → return. Branch selection matches `pre_vote = flag && voter_count > 1`. `MultiVoter` uses union cardinality, matching `voter_ids()` collected into a BTreeSet. `PreVoteSetting` models the runtime AtomicBool. **R1** single-voter guard was missing; now repaired. Rate limit and timeouts: D7.
- **ExternalElect / ExternalPreElect / StartTransferElection**: faithful. Only `is_voter` is checked, with no leader check (TODO in code) and no seen_greater reset.
- **SendPreVoteRequest / FinishPreVoteBroadcast**: faithful under immediate dispatch. Targets are effective voters minus self, which equal the frozen config at dispatch time. There is no durability precondition. Errors and timeouts are not grants, which the model represents as loss. See D6.
- **HandlePreVoteRequest**: faithful. Lease check `committed && !is_expired(now,0)` has no transfer bypass. The log check `!(req < mine)` equals `LogLE` (total order, None=None repair correct). Vote check `req >= local` equals `VoteLE` (boundary: equal grants, PROBE-4). It mutates no state and responds at once. The response carries the request's candidate vote (runtime `candidate_vote`) and the responder's in-memory last log. Guards: D5.
- **HandlePreVoteResponse**: the filter (pre-candidate exists, leader id equal) matches `matches` on term+node. A grant adds to `preGrants`, and a quorum over the frozen set leads to `elect()`. A rejection with a greater log sets `seenGreaterLog`. The vote is never adopted. Deviations: D3 (out-of-set grant panics), and R2 (effect of win on a non-voter). The `term<MaxTerm` guard on a win is a model bound.
- **HandleVoteRequest** (pre-candidate clearing): faithful. `update_vote` runs only when lease and log pass. Equal and strict grants both call `update_internal_server_state`, so another node's vote → `become_following` clears the pre-candidate (PROBE-5, including the equal re-grant). A rejection does not clear it.
- **HandleVoteResponse** (clearing and lease change): faithful. `establish_leader` keeps the pre-candidate (PROBE-3). adopt → `update_vote(non-committed)` → lease 0, and `become_following` when the node is not self. The lease "REPAIR" in new spec is correct (`vote_handler:126-136`, `engine_impl.rs:872`). Side note, unreachable in the model: an *equal* non-self-voter adopt would also clear the candidate in code, and `stripped.node = i` would not clear the candidate in code while the model clears it. Both need a vote of i newer than i's durable vote, so they are unreachable without storage reversion.
- **HandleAppendEntries / RefreshServerState** (clearing): faithful with respect to the pre-candidate. `become_following` clears it. `become_leader` and `is_leading` do not.
- **Restart / Init**: faithful. `Engine::new` sets `pre_candidate: None`.
- **LogLE repair** (None == None): correct (derived Option ordering).

## Commands and durations
See `out/results.json`. Main runs: cargo engine tests 24 s, probe tests 10 s. TLC probes: R1 1 s and 1 s; R2 5 s; D3 39 s; R2Send repaired 12 s; R2Send baseline 180 s timeout, no witness. MC-membership smoke run: baseline and repaired each hit the 180 s limit with no invariant violation, so the smoke test is incomplete.

## Limitations (actionable)
1. **No complete model checking**: MC.cfg and MC-membership.cfg do not finish in 180 s. Next step: run a bounded campaign on the repaired spec with the existing Update-*.cfg files, expecting U4 to fail (F1).
2. **Invariant issues for the next stage**: `PreVoteNeverDemotesLeader` (U4) and `NoStalePreCandidateAtLeader` (U5) describe desired behaviour that the code violates (PROBE-3). Decide whether they are bug hunts or invariants. Consider adding a property that flags D3/D4 (grant from outside the quorum set) as a known-defect detector.
3. **D3/D4 panics** are confirmed only at engine level. The runtime filter was checked by reading the code, not by an end-to-end integration test. Next step: add a `tests/` integration test (membership change between two `trigger().elect(true)` rounds).
4. **D4**: the model cannot distinguish learner from removed node (`contains` vs `is_voter`). Adding a nodes-map variable would be needed to model it.
5. **D5** rests on a commutation argument, not a mechanical refinement check. **D6** (default network synthesizes grants) is outside the model. Model it if mixed-version clusters are in scope.
6. **No trace validation**: Trace.tla needs an NDJSON engine trace harness, which is not present in the source tree. It was not run.
7. Effective-membership changes on followers (through append-entries) are not modelled, so some D3 code paths (follower rounds) are only covered by the engine probes.
