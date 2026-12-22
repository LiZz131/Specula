# OpenRaft Pre-Vote update — new/spec conformance pilot

**Scope.** This is a developmental pilot. Question: does `new/spec` (the provisional Pre-Vote update of the election/voting/membership model) faithfully model `new/source`? It is not a claim of independent bug discovery or of general conformance.

**Verdict.** The new spec is faithful on the Pre-Vote surface except for **two source-backed behavioral differences**. Both are repaired in `out/repaired-spec/base.tla`, and that is the only changed file. **One code defect** (a panic) is not represented in the model; it is recorded, not repaired. The update properties U4/U5 fail on behavior the **code really has**, so they are invariant issues and are deferred. No invariant was edited.

## Methods
1. **Reading.** I read the source diff (`update.patch`: engine_impl, vote_handler, raft_core, candidate, network, config, trigger) and the full `old/spec` → `new/spec` diff (base, MC, Update, Trace, cfgs).
2. **Code-level probes.** I added 6 engine tests to a *copy* of new/source (`scratch/new-src`; test file also in `out/checks/model_conformance_test.rs`). Each test drives the real `Engine` through the action sequence of a model path. The upstream engine tests (51 total) and the integration suite `tests --test elect` (8, including the t12 pre-vote tests) all pass.
3. **TLC.** 42 bounded runs, each ≤180 s, 4 workers, 2 GB heap, with metadata in scratch:
   - spec configs on baseline and repaired;
   - canaries;
   - exploratory probes `out/checks/Probe.tla` (P1–P3). These are not spec invariants; each is a "never happens" assertion whose violation is a witness.

   Script: `out/checks/tlc.sh`. Logs: `out/logs/`.
4. **Not run.** `Trace.tla` trace validation: no NDJSON traces or trace harness were supplied.

## Concrete differences

| ID | Model action | Difference | Source evidence | Test evidence | Repair |
|---|---|---|---|---|---|
| **D1** | `SendVoteRequest` (via `DoElect` ← `HandlePreVoteResponse`) | A pre-vote quorum on a node that is **no longer a voter** runs `do_elect`. `become_following` clears the candidate, but `SendVote` is still pushed after `SaveVote`, and the runtime sends real VoteReqs to the current voters. The model required `candidateActive`, so it never sent them. | engine_impl.rs:262-289, 534-539; vote_handler/mod.rs:153-162, 234-249; raft_core.rs:1385-1478 | `probe_non_voter_pre_vote_quorum_still_sends_vote` PASS. Probe P2: the path is reachable in the model (16-state witness: Candidate pre-votes on a tick → wins → removes itself → pre-vote quorum). Probe P3: a non-voter VoteReq is witnessed only after the repair. | `SendVoteRequest` guard becomes `candidateActive[i] \/ ~InConfig(i, candidateConfig[i])`. Old paths always have i ∈ candidateConfig, so they are unchanged. |
| **D2** | `TickElect` (pre-existing) | A single voter skips the tick while `Engine.candidate` is Some. The model allowed a re-election there. | raft_core.rs:1988-1995 | Source reading only; not witnessed separately. | Adds `/\ (MultiVoter(i, effectiveConfig[i]) \/ ~candidateActive[i])` |
| **D3** | `HandlePreVoteResponse` | **Code defect, not modelled.** The runtime matches pre-vote responses by leader id only. A delayed *granted* response from an earlier round with the same pre-vote, sent by a node outside the current round's quorum set, reaches `Candidate::grant_by` → `expect("target not in quorum set")` → **panic**. The model just adds the node to `preGrants`, which `IsQuorum` ignores. | raft_core.rs:2067-2090; engine_impl.rs:530-539; candidate.rs:102-107 | `probe_stale_grant_from_removed_voter_panics` (should_panic) PASS. Model reachability not witnessed (Probe P1: 2×180 s BFS + 4×180 s simulation). | **None.** This is an implementation defect, recorded for later. |

## Verdicts for every action changed between old/spec and new/spec

"OK" means the action and its guards and comments match new/source (references are to new/source).

- **Constants / `PreVoteSetting`, `MultiVoter`.** OK.
  - `PreVoteSetting` models the runtime `AtomicBool`, which can be flipped at any time (runtime_config_handle.rs).
  - `MultiVoter` matches `voter_ids().count() > 1`; joint configs count the union.
- **`LogLE` ("REPAIR prior-model defect").** OK. `None == None` under the derived `Option<LogId>` order. Without this, the old model could never grant a remote vote.
- **`PreVoteCleared` comment ("only do_elect, become_following, Engine::new").** OK. A grep finds exactly engine_impl.rs:117, 264 and vote_handler/mod.rs:244. `establish_leader` does not clear it (verified by probe).
- **`DoElect`.** OK apart from D1.
  - Clears `pre_candidate` first.
  - On a voter, `leaderActive` is kept: the `is_leading` branch keeps `Engine.leader` (verified by probe).
  - On a non-voter, `become_following` clears leader, candidate and pre-candidate, and the role becomes Learner.
  - The comment "only the pre-vote quorum caller has no voter check" is correct.
- **`ElectGuard`.** OK.
  - `InConfig` matches `is_voter` (tick and external paths).
  - `~votePersistPending` / `~replyPending` are justified: `save_vote` is awaited inline in `run_command` (raft_core.rs:2273), so no input is processed while the vote is not durable. `replyPending` implies `votePersistPending`, so that conjunct is redundant.
  - `MaxTerm` is a model bound.
- **`StartElection(i, transfer, resetGreater)`.** OK. Only the tick resets `seen_greater_log` (raft_core.rs:2026-2027); external and transfer paths don't. *Pre-existing note:* `transfer` is unused (SendVoteRequest always sends `transfer=FALSE`), so the leadership-transfer lease bypass can't be reached. Not repaired: it predates the update and needs a new variable.
- **`PreElect`.** OK.
  - Builds `(term+1, self, uncommitted)` from the effective membership and last log, then self-grants.
  - The self-quorum branch calls `elect()`. It is reachable only through `ExternalPreElect` on a single voter.
  - Otherwise it pushes `SendPreVote` and leaves vote, role, lease and candidate untouched.
  - `preStartRole` is a ghost variable for U4/U5.
- **`TickElect` / `TickPreElect`.** OK apart from D2.
  - `role ≠ Leader` matches raft_core.rs:1966.
  - `pre_vote = flag ∧ voter_count > 1` matches raft_core.rs:2012.
  - Abstractions: `enable_elect` is always on; election-timeout expiry is timing; the "round in flight" rate limit (2014-2024) becomes nondeterminism. All are sound over-approximations.
- **`ExternalElect` / `ExternalPreElect`.** OK.
  - `is_voter` is checked; there is no leader check (TODO at raft_core.rs:1685).
  - The runtime pre-vote flag is not consulted, and greater-log is not reset (trigger.rs docs).
- **`PersistVote`, `FinishVoteBroadcast`, `SendAppendEntries`, `FlushLog`, `ExpireLease`, `DropMessage`, `Crash`, `AppendJoint/UniformConfig`, `CommitMembership`.** OK. Only frames and line references changed, and none of them touch `pre_candidate` in source.
- **`SendPreVoteRequest` / `FinishPreVoteBroadcast`.** OK.
  - No durability guard, which is correct because no `SaveVote` precedes them.
  - The model uses the frozen pre-candidate config while the runtime uses the current voters. These are equal because `SendPreVote` runs in the same command batch.
  - Transport errors and timeouts are not grants, so they become message loss. Caveat: loss is bounded by `MaxDropCount`.
  - Out of scope: the default `pre_vote` impl that synthesizes a grant (network.rs:141-161). Note that `docs/protocol/pre_vote.md` says *Unreachable is treated as a grant*, which contradicts the code (raft_core.rs:1458-1472) and network.rs. The model follows the code.
- **`HandleVoteRequest`.** OK. `follows` matches `~is_leading` after a successful `update_vote` → `become_following` clears the pre-candidate (verified by probe).
- **`HandlePreVoteRequest`.** OK.
  - The lease guard has no transfer bypass, the last-log guard is in place, and the order check is `req.vote ≥ local vote`, so equal votes are granted (verified by probe).
  - It is pure, and the `Respond` is sent with `when: None`.
  - The response carries the request vote, matching the runtime's `candidate_vote`.
  - `~votePersistPending` is justified as in `ElectGuard`.
- **`HandleVoteResponse`.**
  - OK: the pre-candidate is cleared only on adopting another node's vote.
  - The "REPAIR" `leaseValid` update matches `update_vote`'s lease (committed → leader_lease, uncommitted → 0; vote_handler/mod.rs:124-136) and is correct.
- **`HandlePreVoteResponse`.** OK apart from D3.
  - Matching uses leader id (term, node).
  - A grant updates the frozen quorum, and a quorum calls `elect()` (wins at Leader too — the U4 sequence is confirmed in code).
  - A rejection only sets greater-log when the responder's log is greater, and the vote is never adopted (verified by probe).
  - `~votePersistPending` is justified.
- **`RefreshServerState`.** OK. Clearing when `RoleFrom ∉ {Leader, Candidate}` is the same condition as `~is_leading` (verified by probe).
- **`HandleAppendEntries`.** OK. It clears when `m.vote.node ≠ i` (`update_vote` → `become_following`).
- **`Restart`.** OK. `Engine::new` sets `pre_candidate = None`.
- **`MC.tla`.** OK. Pre-vote starts are bounded like elections; the reactive pre-vote election is bounded only by `MaxTerm`.
- **`Trace.tla`.** Structure reviewed; not executed (no traces).
- **`TypeOK`.** Extension OK.

## Model checking results (bounded; see results.json)
- **U4 `PreVoteNeverDemotesLeader`** is violated: baseline in 10 s, repaired in 12 s. **U5 `NoStalePreCandidateAtLeader`** is violated: focus/full configs in 12–18 s. The counterexample is exactly the sequence `probe_stale_pre_candidate_survives_leader_and_restarts_election` runs on the real Engine, so the model is faithful and the code has this behavior.
- **Canaries.** 7/8 were witnessed within 6 s. `CanaryNoPreGrantCounted` was not witnessed in 180 s (see invariant issues).
- **All other configs** (MC, MC-membership, Update-open/discharge/hunt-next-term, the noU4 variants), on both baseline and repaired, hit the 180 s cutoff (0.7–2.7 M distinct states) with **no violation**. These runs are not exhaustive.

## Invariant issues (deferred, not edited)
1. **U4/U5** state a desirable requirement that the code violates. Either the code should clear `pre_candidate` in `establish_leader`/`become_leader` (or `handle_pre_vote_resp` should ignore it at a Leader), or the properties should be reclassified as known code-defect detectors.
2. **`CanaryNoPreGrantCounted`** can't be witnessed in a uniform 3-voter config, because self plus one grant already reaches quorum. Use a joint config or 4 servers.
3. **Suggested new property:** a pre-vote grant is counted only from members of `preCandidateConfig`. It would flag D3 (Probe P1 is a prototype).

## Limitations and next steps
- **TLC coverage is bounded.** Nearly every non-violating run stopped at the 180 s cutoff; nothing was exhaustively checked. *Next:* use symmetry or a smaller `MaxMessageCount` and per-property focused configs, or allow a longer campaign.
- **D2 has no witness yet.** *Next:* a probe on a single-voter `MC-membership` config.
- **D3 has no model-level witness.** *Next:* a directed scenario configuration (Leader + `ExternalPreElect` + removing a voter + `ExpireLease`) and an end-to-end runtime test with a delayed `pre_vote` network.
- **No trace validation.** *Next:* emit the `Trace.tla` NDJSON schema from the probe tests and replay it.
- **Rust probes are Engine-level.** They don't exercise RaftCore scheduling. The claim that `SendPreVote` and `SendVote` run in the same batch as their engine step comes from reading `run_engine_commands`, not from a test.
- **Pre-existing model gaps left in place** (outside the update surface):
  - the unused `transfer` flag;
  - `DefaultVote(i)` names self, so `RefreshServerState` can derive role Candidate from the initial state;
  - the header path in base.tla points to a non-existent location.
- **Doc/code inconsistency:** `docs/protocol/pre_vote.md` "Backward compatibility" says Unreachable is a grant; the code doesn't treat it as one. Report this upstream as a documentation fix.
