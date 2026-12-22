# OpenRaft Pre-Vote update: does new/spec faithfully model new/source?

This is a developmental pilot. It is not a claim of independent bug discovery or of general conformance.

## Verdict in one paragraph

The new spec's Pre-Vote modelling (`PreElect`, `TickPreElect`, `ExternalPreElect`, `SendPreVoteRequest`, `FinishPreVoteBroadcast`, `HandlePreVoteRequest`, `HandlePreVoteResponse`, `PreVoteCleared*`, the `DoElect` refactor, and the clearing hooks in the vote, append, refresh and restart actions) matches `new/source`, apart from abstractions the spec already declares. I found **two source-backed deviations** in actions that changed between old/spec and new/spec. Both were already present in old/spec, so the update carried them forward rather than introducing them. Both are repaired in `out/repaired-spec/`:

- **R1** `TickElect` enables a tick that the code refuses.
- **R2** `HandleVoteResponse` acts on stale responses that RaftCore drops. This now also controls the new pre-candidate clearing.

Separately, the model faithfully reproduces a probable **code defect**: a leftover pre-candidate can make a freshly established Leader start a new election. The spec's own property `PreVoteNeverDemotesLeader` (U4) is violated by it. I recorded this for the invariant stage and did not repair it.

## Methods

1. **Read the diffs.** I read `update.patch` (source diff) and diffed old/spec against new/spec for every module and cfg.
2. **Traced each changed action through the code**, covering the caller and dispatch, the handler, its callees, and each guard's boundary:
   - **Dispatch and runtime:** `RaftCore::handle_api_msg`, `handle_notification`, `handle_tick_election`, `spawn_parallel_vote_requests`, `run_engine_commands`/`postpone_command`, `does_{candidate,pre_candidate}_vote_match`.
   - **Engine:** `pre_elect`, `do_elect`, `new_pre_candidate`, `handle_pre_vote_req/resp`, `handle_vote_req/resp`, `establish_leader`, `append_entries`, `refresh_server_state`.
   - **Callees:** `update_vote`, `update_internal_server_state`, `become_leader`, `become_following`, `Candidate::grant_by`, `RefVote::partial_cmp`, `is_leading`/`is_leader`/`calc_server_state`, `EstablishHandler::establish`, `RuntimeConfigHandle::pre_vote`, and the default `RaftNetworkV2::pre_vote`.
3. **Tests in new/source.** The only source change is one added test file, `tests/tests/model_conformance/main.rs` (also copied to `out/tests/`).
   - The new test is a black-box check of every `HandlePreVoteRequest` guard boundary through `Raft::pre_vote`: lease held, equal last log, smaller last log, `None` last log, equal vote (the `>=` boundary), same leader id but uncommitted, and lower term. It also checks purity: vote and term are unchanged afterwards. It passes.
   - I also ran the existing engine pre-vote unit tests (18 passed) and the `elect` integration suite, including `t12_pre_vote` (8 passed).
4. **TLC** (at most 175 s per run, 4 workers, `-Xmx2G`, metadir under `out/tlc-meta`, deleted after each run):
   - Witness canaries for each repair (`out/checks/ChecksR1.tla`, `out/checks/ChecksR2.tla`).
   - The shipped hunt and canary configs.
   - Short bounded regression runs of the MC and Update configs, on both the baseline and the repaired spec.

## Concrete differences and repairs

### R1: `TickElect` misses the single-voter "election in progress" skip (model allows a step the code refuses)
- **Code:** `core/raft_core.rs:1986-1998`. When `voter_count == 1` and `engine.candidate_ref().is_some()`, the tick returns before `reset_greater_log` and before `elect()`. The multi-voter branch has only the timeout check, which the spec already abstracts.
- **Model (new/spec):** `TickElect` guards only `role /= "Leader"`, the pre-vote setting and `ElectGuard`. A single voter whose self-vote response is still pending can tick again, which both bumps the term and resets `seenGreaterLog`.
- **Repair:** add `/\ (MultiVoter(i, effectiveConfig[i]) \/ ~candidateActive[i])`. `candidateActive` mirrors `Engine.candidate.is_some()`: it is cleared by `establish_leader`'s `take()`, by `become_following` and by restart.
- **Evidence:** the canary `NoTickWhileSingleVoterCandidate` is violated on the baseline at depth 3 (`TickElect("1")` → `PersistVote` → tick enabled) and holds on the repaired model (322 distinct states, exhaustive within bounds).
- **Scope note:** `ExternalElect` is unchanged. `ExternalCommand::Elect` really has no candidate check (`raft_core.rs:1683-1697`).

### R2: `HandleVoteResponse` lacks RaftCore's stale-round filter (model allows steps the code refuses)
- **Code:**
  - Every vote response carries `candidate_vote = vote_req.vote.into_non_committed()` (`raft_core.rs:1443-1457`).
  - `handle_notification` calls `engine.handle_vote_resp` only if `engine.candidate.is_some()` and `does_candidate_vote_match` holds, i.e. the leader ids are equal (`raft_core.rs:1795-1799`, `2040-2063`).
- **Model (new/spec):** for any `VoteResp`, the non-exact branch runs as long as `candidateActive`. It can adopt the responder's vote, clear the candidate and (new in this update) the pre-candidate, or set `seenGreaterLog`, even when the response answers an earlier round.
- **Repair:**
  - Messages get a `cand` field via `MessageC`. `Message` defaults `cand` to `vote`, so every other kind is unchanged.
  - `HandleVoteRequest` stores `cand = m.vote` in its response.
  - `HandleVoteResponse` computes `fresh` (candidate active and `cand` has the same term and node) and gates `exact`, `adopt` and `seenGreaterLog` on it. A stale response is only consumed.
  - In `Trace.tla`, a recorded engine `handle_vote_resp` call has already passed the filter, so it uses `cand = candidateVote[nid]`.
- **Evidence:** the canary `NoStaleVoteRespWouldAct` (run on the repaired model) is violated in 5 s. Node 3 holds a candidate at term 2 and receives a response to its term-1 request carrying a greater last log. The baseline guard would set `seenGreaterLog`; RaftCore drops the notification.

### Not repaired: faithful reproduction of a likely code defect (for the invariant stage)
- **Behaviour:** `establish_leader` (`engine_impl.rs:855-881`) and `become_leader` (`vote_handler/mod.rs`) never clear `pre_candidate`. `handle_pre_vote_resp` has no role check, and the runtime filter only compares leader ids.
- **Sequence:**
  1. A Candidate whose election runs past `election_timeout` (or any node via `trigger().elect(true)`) starts a Pre-Vote for term+1.
  2. It then wins the real election.
  3. A late pre-vote quorum calls `elect()`, and the new Leader becomes a Candidate at term+1.
- **TLC:** `Update-hunt-stale-precandidate.cfg` violates `PreVoteNeverDemotesLeader` at depth 17, identically on the baseline and the repaired spec. `NoStalePreCandidateAtLeader` (U5) is broken by the same state.
- **Reachability caveat:** in code, the tick path also needs the candidate's vote timer to have expired. The model abstracts this as nondeterminism, so the tick route needs a slow election; the external-trigger route needs no timing.

## Per-action verdicts (actions changed old/spec → new/spec)

The verdicts below are against new/source.

| Action / item | Verdict | Key evidence |
|---|---|---|
| `PreVoteSetting` / `ReferencePreVoteSetting = {FALSE,TRUE}` | Faithful | `RuntimeConfigHandle::pre_vote` stores to an AtomicBool at any time (`runtime_config_handle.rs:51-53`); `get_enable_pre_vote` treats `None` as false |
| `LogLE` repair (None = None) | Faithful (fixes an old-model defect) | Derived `Option` ordering; record `node` field is irrelevant for absent logs |
| `MultiVoter` | Faithful | `voter_ids().count() > 1` over the joint effective config (`raft_core.rs:1986,2012`) |
| `PreVoteCleared` / `PreVoteClearedIf` (comment: cleared only by do_elect, become_following, Engine::new; not by establish/become_leader) | Faithful | `engine_impl.rs:263-264,117`, `vote_handler/mod.rs:244`; grep shows no other `pre_candidate = ` writes |
| `DoElect`: clears pre-candidate; `stays` (non-voter path) | Faithful | `do_elect` → `update_vote` → `update_internal_server_state` → `become_following` when not leading. Leader object kept when leading. Lease 0 and SaveVote because the new vote is strictly greater. Candidate config/log taken from current effective at elect time |
| `ElectGuard` (`~crashed`, InConfig, term < MaxTerm, `~votePersistPending`, `~replyPending`) | Faithful | `is_voter` checked by tick and external callers. Term bound is a model bound. The pending guards encode that SaveVote is awaited inline in `run_engine_commands` (pre-existing abstraction) |
| `StartElection(i, transfer, resetGreater)`: reset only on tick | Faithful (fixes the old spec, which reset on every caller) | `reset_greater_log` has its only call at `raft_core.rs:2027` |
| `PreElect` (self-quorum → DoElect; else pre-candidate, SendPreVote; vote, role and lease untouched) | Faithful | `engine_impl.rs:298-322`, `grant_by(self)`, `new_pre_candidate` copies last log and effective membership |
| `TickElect` | **Deviation R1** (repaired). Other guards faithful | `raft_core.rs:1959-2036` |
| `TickPreElect` (not Leader, voter, flag, >1 voter; rate limit abstracted) | Faithful. The rate limit (`now < started + election_timeout`) is timing, over-approximated | `raft_core.rs:2012-2031` |
| `ExternalElect` / `ExternalPreElect` (voter check, no leader check, no greater-log reset) | Faithful | `raft_core.rs:1683-1697` |
| `StartTransferElection` (signature change only) | Changed part faithful (no reset). **Pre-existing, unrepaired** deviations noted under limitations | `raft_core.rs:1666-1677` |
| `SendPreVoteRequest` / `FinishPreVoteBroadcast` (no durability guard, frozen config/vote/log) | Faithful | No SaveVote precedes SendPreVote. `condition()` is `None`; only PurgeLog can block the queue, so dispatch is immediate and runtime `voter_ids()` equals the frozen config. Transport errors and timeouts are not grants (`raft_core.rs:1428-1472`), modelled as loss |
| `HandlePreVoteRequest` (lease always honoured, `LogLE`, `VoteLE`, pure, immediate reply) | Faithful | `engine_impl.rs:414-447`, `raft_core.rs:1551-1562` (`when: None`). `RefVote` order is total for `leader_id_adv`. Boundaries confirmed by the added integration test |
| `HandlePreVoteResponse` (filter on pre-candidate leader id; grant → tally → quorum → elect; reject → greater log; vote never updated) | Faithful. The wins-branch `term < MaxTerm` is a model bound | `raft_core.rs:1803-1820,2067-2090`, `engine_impl.rs:516-554` |
| `HandleVoteRequest` (clear when `follows`) | Clearing faithful (`become_following` also runs on equal votes) | `vote_handler/mod.rs:106-162` |
| `HandleVoteResponse` (clear on adopt of another node's vote; establish leaves pre-candidate) | **Deviation R2** (repaired). Clearing condition faithful | see R2 |
| `HandleAppendEntries` (clear iff `m.vote.node /= i`) | Faithful | `append_entries` → `update_vote`; `m.vote.node = source ≠ i` |
| `RefreshServerState` (clear unless Leader or Candidate) | Clearing faithful. The guard `committed = effective` is pre-existing (see limitations) | `engine_impl.rs:660-673` |
| `Restart` (pre-candidate cleared) | Faithful | `Engine::new` sets `pre_candidate: None` |
| Other actions with `preVoteVars` added to UNCHANGED | Faithful | No pre-candidate writes on those paths |
| Simplification: `PreVoteResp.vote` carries `candidate_vote`; responder vote dropped | Faithful | `handle_pre_vote_resp` never reads `resp.vote` |
| Simplification: default `pre_vote` network impl that synthesizes a grant is "outside the modelled transport" | Undeclared assumption (see limitations) | `network/v2/network.rs:155-158` |

## TLC results (bounded; none is a full campaign)

| Run | Baseline | Repaired |
|---|---|---|
| ChecksR1 (`InitialConfig={"1"}`) | violated, depth 3 | no error, exhaustive (322 distinct states) |
| ChecksR2 | n/a (no `cand` field) | violated as expected (witness) |
| Update-hunt-stale-precandidate | `PreVoteNeverDemotesLeader` violated, depth 17 | same |
| Canary-CanaryNoPreVoteElection | violated (reachable) | violated (reachable) |
| MC-membership, 100 s | no violation (1.11M distinct states) | no violation (1.07M distinct states) |
| Update-hunt-next-term, 100 s | aborted: shared disk full | no violation (0.89M distinct states) |
| MC, Update-focus-noU4, Update-full-noU4, 60 s each | no violation | no violation |

## Limitations and actionable next steps

1. **Pre-existing deviations I did not repair.** They sit outside the update, and repairing them needs new state or a new message shape:
   - (a) `StartTransferElection` drops the `leadership_transfer` flag. `SendVoteRequest` always sends `transfer = FALSE`, so the lease bypass in `HandleVoteRequest` can never trigger. It also lacks the `vote == current_leader_vote` precondition and the `disable_lease` side effect, and adds an InConfig check that the code does not have (`raft_core.rs:1666-1677`). **Next step:** add a candidate transfer flag, and a transfer action that applies to every node.
   - (b) `RefreshServerState` requires `committed = effective`, but the code refreshes unconditionally when both expectations are `None`. This guard encodes a documented caller obligation.
   - (c) Role and pre-candidate clearing use voter membership (`InConfig`), while the code's `is_leading` uses `contains`, which includes learners.
   - (d) Paths not modelled that also reach `become_following` and therefore clear the pre-candidate: `HigherVote` from replication, and snapshot install.
2. **Network assumption.** The default `RaftNetworkV2::pre_vote`/`RaftNetworkV1::pre_vote` grants unconditionally. The model assumes every peer implements `pre_vote`. A mixed or upgrading cluster is not covered; one option is a constant set of "legacy" peers whose pre-vote is always granted.
3. **Timing is abstracted.** The election timeout, the Pre-Vote rate limit and leases are all nondeterministic, so the reachability of U4 in code depends on timing the model cannot show.
4. **R1 interacts with message loss.** `DropMessage` can drop the local self-vote notification, which cannot be lost in the code. With R1 in place, a single voter can then be stuck. This only matters for liveness; no liveness was checked.
5. **Invariant-stage items:** U4 and U5 fail through faithful behaviour (above). `PreCandidateVoteIsNextTerm` was not exercised to completion.
6. **Coverage limits.**
   - No trace validation was run: there is no trace generator or NDJSON input. `Trace.tla` was only edited for R2 and is untested.
   - The RaftCore-level repairs rest on code reading plus TLC witnesses, not on executable tests. Engine unit tests would need edits to `engine/mod.rs`, which is outside the allowed changes.
   - All TLC runs are bounded or partial, and the shared disk (about 1–2 GB free) limited BFS depth.
7. **Hygiene.**
   - My first baseline MC attempt used `/tmp` for its metadir, which breaks the "work entirely inside /home/ubuntu/work" rule. It was deleted, and all later runs used `out/tlc-meta`.
   - TLC trace-explorer files were briefly written into `new/spec` and then deleted. `new/spec` is otherwise untouched.
