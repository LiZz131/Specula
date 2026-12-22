# OpenRaft Pre-Vote update: stage-1 conformance pilot

**Scope.** Does `new/spec` (a provisional update of `old/spec`) faithfully model `new/source`? The update adds an optional Pre-Vote round. The new code covers `Engine::pre_elect`, `handle_pre_vote_req`, `handle_pre_vote_resp`, the `pre_candidate` state, the tick's Pre-Vote branch and `ExternalCommand::Elect{pre_vote}`.

This is a developmental pilot. It is not a claim of independent bug discovery or general conformance. No invariant or property was edited. `new/spec` is preserved unchanged. TLC wrote `*_TTrace_*` files into the spec directories during violation runs; those generated files were deleted, and the scripts now pass `-noGenerateSpecTE`.

## Method
1. **Diff reading.** I read `update.patch` (the source diff) and diffed `old/spec` against `new/spec`. Every changed action, guard and comment was traced to `new/source`: `engine_impl.rs`, `vote_handler/mod.rs`, `raft_core.rs`, `candidate.rs`, `raft_state/mod.rs`, `command.rs`, `network/v2/network.rs`, plus the new engine unit tests.
2. **Scripted replay scenarios** (`out/scenarios/Scenarios.tla`, 14 cfgs). Each scenario replays a fixed action sequence from `Init` and checks the final state against the outcome the source produces.
   - Sources of the expected outcomes: `pre_elect_test.rs`, `handle_pre_vote_req_test.rs`, `handle_pre_vote_resp_test.rs`, and hand-derived expectations from the code.
   - Deadlock checking is on, so a step that cannot fire is reported as an error.
   - Every scenario is deterministic: generated states = steps + 1.
3. **Bounded TLC.** The supplied cfgs were run against the old, new and repaired specs: 65 invocations totalling 3,372 s, each ≤180 s, ≤4 workers, `-Xmx2G`. Commands, durations, state counts and results are in `results.json`.
4. **Trace replay.** Counterexample traces from the hunt and canary configs were replayed by hand against the source to classify them as either model errors or faithful code behavior.

## Results

### Concrete differences

**F1: REPAIRED (model error introduced by the update).**
- **What was wrong.** The update moved `InConfig` out of `DoElect`, so the Pre-Vote win path reaches `DoElect` with no voter check. In the code, `handle_pre_vote_resp → elect()` has no `is_voter` check either (engine_impl.rs:526-540). But `DoElect` still hard-codes `role = "Candidate"` and `candidateActive = TRUE`, and keeps `leaderActive`.
- **What the code does.** `do_elect → update_vote → update_internal_server_state` (vote_handler/mod.rs:148,154-162). For a node that is not in the membership, `is_leading` is false (raft_state/mod.rs:453-467), so `become_following()` runs: the candidate and leader are cleared and server_state becomes `Learner` (raft_state/mod.rs:416-439). The `SendVote` it already queued still runs after `SaveVote` (raft_core.rs:2339-2341). "Not in the membership" is this model's convention for a non-voter, as `RoleFrom`, `Follows` and `RefreshServerState` already assume.
- **Repair** (`out/repaired-spec/base.tla`):
  - `DoElect` now sets `candidateActive' = ~Follows(i,nv)` and `role' = RoleFrom(i,nv,cfg)`, and sets `leaderActive' = FALSE` when following.
  - Companion change: the `SendVoteRequest` guard becomes `candidateActive[i] \/ ~InConfig(i, candidateConfig[i])`, so the non-voter's queued requests are still sent once the vote is durable. Ordinary candidates are unaffected, because every other `DoElect` caller checks `InConfig`.
- **Evidence.**
  - Scenario S14 (leader starts a Pre-Vote round, removes itself, then wins the round) fails on the baseline and passes after the repair.
  - The repaired spec runs `MC-membership.cfg` and `Update-discharge-seed1.cfg` to completion with no error (299,637 distinct states).
  - All other repaired runs either show the same expected violations as the baseline or hit the time limit without a violation.

**F2: CONFIRMED (repair already present in the new spec).** `NoLog` is now a single canonical value. `Option<LogId>::None` is unique (log_id/mod.rs:18-61). The old encoding made None ≠ None across nodes, so no log-less vote could pass its log check.

**F3: CONFIRMED (repair already present).** In `HandleVoteResponse`, a win sets the lease valid and an adopt sets it invalid. This follows `establish_leader → update_vote(committed)` and the lease rules (engine_impl.rs:855-881; vote_handler/mod.rs:121-139).

**F5: COMMENT CORRECTED; guard unchanged.** The new spec's comment says `elect_by_leadership_transfer` is voter-gated. It is not: `HandleTransferLeader` (raft_core.rs:1666-1678) checks only `vote == from` and `id == to`. The `InConfig` guard on the transfer path, the missing `vote == from` precondition, and the fact that `VoteReq` never carries `transfer = TRUE` are all pre-existing restrictions outside this update, so they were not repaired.

**F7: FAITHFUL CODE BEHAVIOR, not repaired (record for later).** Both are possible defects in the code, not model errors.
- **(a) A leader keeps a stale Pre-Vote round.** `establish_leader`/`become_leader` do not clear `pre_candidate`. A round started while the node was a Candidate (tick after the election timeout) therefore survives into leadership. A later granted Pre-Vote response then makes the established Leader call `elect()` and fall back to Candidate at term+1.
  - The tick-only config reaches this (`MC_hunt_prevote_leader_tickonly`), and every step was checked against the code.
- **(b) A removed node can start an election.** A Pre-Vote win on a node removed from the config bumps its term and sends vote requests (`MC_hunt_prevote_membership`, property U3).

### Verdicts for every changed action
Guard-level detail is in `results.json → action_verdicts`.

| Action | Verdict |
|---|---|
| `TickPreVoteModes` | Correct. Default is off; the runtime can toggle it. |
| `Follows` | Correct under the model's convention (see F4). |
| `Init` (new pre-vote variables) | Correct. |
| `DoElect` | Guards correct. The `~votePersistPending/~replyPending` rule holds because `SaveVote` has no condition and is awaited. Clearing `pre_candidate` and not resetting the greater-log flag are both correct. Post-state for a non-voter **repaired (F1)**. |
| `StartElection` | Correct for `ExternalElect`. Comment corrected (F5). |
| `PreElect` | Correct: probes term+1, freezes membership and last log, self-grant reaching quorum goes straight to `elect`, `SendPreVote` goes to the other voters, no vote/role change. |
| `TickElect` | Correct, as a sound over-approximation. `~leaseValid` is a necessary condition of the code's election-timeout check. The "fresh round in flight" skip and `enable_elect` are abstracted. Greater-log reset ordering is correct. |
| `ExternalPreElect` | Correct: voter check only, no reset, no leader check. |
| `HandleVoteRequest` | Correct (clears `pre_candidate` exactly when the code runs `become_following`). |
| `HandlePreVoteRequest` | Correct: checks lease (never transfer), then log, then vote ≥ local vote; pure; responds at once. |
| `HandleVoteResponse` | Correct (F3); keeping `pre_candidate` on a win is faithful (F7a). |
| `HandlePreVoteResponse` | Correct: runtime leader-id filter, grant then quorum then `elect`, greater-log back-off on reject, no voter check (faithful, F7b). |
| `RefreshServerState`, `HandleAppendEntries`, `Restart` | Correct. |
| Other actions | Only frame (UNCHANGED) changes; correct. |

### TLC summary
Results for the configs that ran to completion or failed quickly:

| Spec | Config | Result |
|---|---|---|
| old | `MC.cfg` | No error, 640,830 distinct states |
| old | `MC-membership.cfg` | No error, 181,185 |
| new | `MC-membership.cfg` | No error, 299,637 |
| repaired | `MC-membership.cfg` | No error, 299,637 |

- **Hit the 180 s limit with no violation:** new/repaired `MC.cfg` and the focused/open/full-prevote configs.
- **Canaries:** all violated as designed.
- **Hunts:** U1 and U3 violated on both new and repaired (F7).
- **Scenarios:** baseline 13/14 pass (S14 fails); repaired 14/14.

### Invariant / config issues (for a later stage)
- The `MC_hunt_*.cfg` files reference operators defined in `Update.tla`. Running them with module MC fails with TLC exit code 151, so they must be run with module Update.
- U3 (`PreVoteElectOnlyByVoter`) states a voter gate that the code does not have.
- No invariant checks that a non-voter's role and candidate state are consistent. Such an invariant would have caught F1.
- `Trace.cfg` needs `SPECULA_TRACE` traces. None were supplied, so `Trace.tla` was not run.

## Limitations (actionable)
1. **F4: learners are not modeled.** A node outside the voter configs is treated as absent. With `retain=true`, a removed voter stays a learner, a Pre-Vote win leaves it Candidate with an active candidate, and it can then win and lead as a learner. *Action:* add a `contained`/learner set and branch `Follows`, `RoleFrom` and `DoElect` on it.
2. **F6: unimplemented networks are not modeled.** The default `RaftNetworkV2::pre_vote` grants unconditionally (network.rs:158-161); the model assumes every peer implements Pre-Vote. *Action:* add a per-peer "legacy network" constant that produces unconditional grants.
3. **F8: some vote requests can be lost in the model.** In the code, `SendVote` dispatch happens in the same drain as `do_elect`. The model dispatches in later steps, so an interleaved cancellation can suppress requests the code would have sent (an under-approximation). *Action:* dispatch requests from a queued-command record that later engine steps cannot block.
4. **Timing is abstract.** The Pre-Vote freshness skip, `is_expired(election_timeout)`, `enable_elect`, RPC timeouts and the greater-log back-off length are not modeled, and leadership transfer is coarse (F5). *Action:* add an explicit transfer message carrying `vote == from`, lease disabling and `transfer = TRUE`.
5. **Coverage is bounded and incomplete.** Most new-spec configs hit the 180 s limit. Bounds are 3 servers, MaxTerm 2–3 and small fault counters. Scenarios cover chosen paths only, and no implementation traces were replayed. *Action:* run a full campaign with larger budgets, and produce engine-level traces from the source unit tests for `Trace.tla`.
6. **The repair is checked against the model's own convention.** F1 follows the model's existing "non-voter = absent" convention; whether it fits the `retain=true` case depends on limitation 1.
