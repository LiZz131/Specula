# OpenRaft update test: new/spec vs new/source (developmental pilot)

## Verdict
None of the model actions that changed between old/spec and new/spec has a source-backed behavioral error. Within its stated abstractions, new/spec matches new/source on the changed surfaces:
- Engine-owned leader progress (`VecProgress`);
- `update_progress` / `update_committed` / `update_effective_membership`;
- vote quorum taken from the progress quorum set;
- the reworked `leader_append_entries` fast commit;
- the follower path rewritten in V1.

**No `out/repaired-spec/` was created.** The new spec is left as the baseline, with its invariants untouched.

One real **implementation defect** was found (D1, in `VecProgress::update`). Per the instructions it was not modelled. It cannot occur in the code for the 3-node MC configuration set.

## Methods
1. Read three things: the source diff (`update.patch`), the old-to-new spec diff, and the affected code (`engine_impl.rs`, `raft_state.rs`, `progress/mod.rs`, `leader.rs`, `core/replication.rs`, `core/admin.rs`, `core/leader_state.rs`, `raft_core.rs`).
2. **Trace conformance against the real code.**
   - I wrote `out/harness/conformance_trace_test.rs`. It drives the real `Engine` and `VecProgress` and writes ndjson in the format `spec/Trace.tla` expects: snapshots before and after each call, including leader data and progress.
   - It runs in a scratch copy, `scratch/new-source`. That copy needs one added `mod` line (`out/harness/register_test_module.patch`), so `new/source` itself is unchanged.
   - Replays used TLC with Trace.cfg / Trace_fixture.cfg.
   - For full `handle_append_entries_req` calls I added `out/harness/ConfTrace.tla`. It extends Trace and replays them against `DeliverAppendEntries` / `RejectAppendConflict`. The code's response kind (success / conflict / higher_vote) selects which action is checked; for higher_vote it checks that neither action is enabled.
3. **Boundary unit tests** for changed or added guards, covering one excluded case and one accepted case each.
4. **Randomized differential test**: `VecProgress::update` against a brute-force oracle for the greatest value held by a quorum, which is the model's `GreatestQuorumValue`. 20000 runs per configuration.
5. **Bounded TLC runs** of the spec's own configs (≤180 s, 4 workers, 2 GB heap) as a baseline. This was not a full model-checking campaign.

## Results
- **Cargo:** the 19 harness tests pass, and all 82 engine tests (existing plus harness) pass.
- **Trace replays** (all logs in `out/logs`):
  - Engine traces t1–t6, t8a, t8b and t9 all **pass**. They cover elections, vote responses, leader appends with membership in a batch, joint configs, effective-membership role rules, and follower commit with and without promotion.
  - VecProgress trace p1 **passes**.
  - Append traces a1–a4 all **pass**. They cover appending two memberships, conflict with membership revert, truncation inside a batch, rejection by a lower vote, and a candidate holding leader data.
  - The defect traces p2 and e1 **stall at step 5**, which is expected.
- **Non-vacuity:** an 8-event trace produces 9 distinct states, and 5 mutated traces are all rejected.
- **MC** (`out/logs/baseline_mc_summary.txt`):
  - MC.cfg completes with no error (8115 distinct states).
  - The reach canaries u1, u2 and u4 are hit as intended.
  - u3 timed out at 180 s (see D10).
  - hunt_u1–u3, Update_focused and Update_discharge produced no violation before the 180 s cutoff. These runs are partial.

### Per-action verdicts
Each changed or added guard below was checked at its boundary. `out/results.json` has the full per-guard list with evidence.

| Action | Verdict | Key evidence |
|---|---|---|
| StartElection | faithful | t1, t2 (re-elect from a candidate resets progress); `new_leader` at raft_state.rs:116 |
| GrantVote: added `leaderState[candidate]` | correct | engine_impl.rs:177 returns when there is no leader data; `boundary_vote_resp_no_leader_ignored` |
| GrantVote: `won` uses progressConfig | correct | t8a and t8b (progress quorum set ≠ effective membership: code and model agree both ways) |
| GrantVote: voter drops leader data | correct | engine_impl.rs:897; `boundary_vote_req_clears_leader_data` |
| LeaderAppendEntries | faithful | t1, t3, t4, t9. The at-most-one-membership-per-batch limit is sound: the runtime only writes single-entry batches (admin.rs:258). See D5 for `mIdx>0`. |
| HandleUpdateMatched | faithful (code review) | replication.rs:122 (assert), :133 (early return), :137 (delegates to the Engine) |
| DeliverAppendEntries / RejectAppendConflict | faithful | a1–a4. The vote guard is unchanged but abstracted (D2). |
| SendAppendEntries | payload faithful | The cursor is a representation choice (D6). |
| Crash | faithful for leader data | helper.rs:67 sets `leader: None`. Restart details differ (D7). |
| UpdateProgress / ProgressUpdateValue | faithful apart from D1 | Monotonicity guard: `boundary_update_progress_decreasing_panics`. Term-only check: D4. |
| UpdateEffectiveMembership | faithful | t3 (candidate→learner→candidate, leader stays leader, progress upgraded), t4 |
| HandleVoteResp | faithful | t2 (lt / gt / eq-not-granted / no leader), t8 |
| FollowerCommitEntries; removal of PromoteCommittedMembership | faithful | t5, t6: no promotion without a commit advance (raft_state.rs:122-136) |
| Recover, DiscardNegativeAck, LoseMessage, UpdateCommittedMembership | frame-only change | none touches Engine leader data |

## Concrete differences found (none repaired)
- **D1. Implementation defect: `VecProgress::update`** (progress/mod.rs:184).
  - When a stored value that is already above `committed` grows, it is not re-sorted. A later recalculation then treats an unsorted prefix as "the ids holding ≥ v".
  - p2 example (ids 0–3): code reports 7, the true value is 5.
  - e1 example (through `Engine::update_progress`, with leader 1 not a voter of {2,3,4,5}): the code commits index 7, which only 2 of the 4 voters hold.
  - Randomized results, assuming the leader holds the largest value, as the code guarantees:
    - no divergence for any 3-node MC configuration, for 4 voters with the leader a member, or for 5 voters;
    - over-commit for 4 voters with the leader not a member, and for 6 voters;
    - under-report for the joint config {1,2,3}/{1,4,5}.
  - The model is correct to leave this out. However, the `QuorumValues` comment's claim that VecProgress keeps `committed` equal to the greatest quorum value is false for the code.
- **D2. Vote order on append** (pre-existing, unchanged guard). The code orders votes by (term, node_id, committed). A follower that voted (t, n3) rejects appends from the committed leader (t, n1); the model accepts them. Test: `boundary_append_same_term_lower_leader_id_rejected`.
- **D3. Same-term votes** (pre-existing). The code grants a second same-term vote to a candidate with a larger node id; the model refuses. Test: `boundary_vote_req_same_term_greater_node_granted`.
- **D4. Current-leader commit check.** The code compares both term and node_id; the model compares the term only. This is sound only under the model's one-vote-holder-per-term assumption (see D3).
- **D5. Log index 0.** The code requires the index-0 log id to be (0,0,0) (`LogId::new` asserts it). The model lets a leader write index 0 with its own term, so the `mIdx>0` branch can be reached in the model but not by a leader in the code.
- **D6. Replication cursor** (liveness only). `SendAppendEntries` takes its cursor from the Engine progress (voters only, updated only above the commit, never decreased). The code's per-stream cursor backs off on conflict.
- **D7. Restart.** On restart the code sets server state from (has_log, single, is_voter), and rebuilds membership from the last two membership entries in the log. The model keeps the committed membership and always sets follower or learner.
- **D8. Unmodelled paths.** The leader stepping down after committing a config without itself (admin.rs:303), and `handle_revert_to_follower`, which keeps Engine leader data.
- **D9. Release builds.** Monotonicity in VecProgress is a `debug_assert`, so release builds accept decreasing values.
- **D10. Canary U-S3** (`NotReachUnpromotedCoveredMembership`). It was not reached in 180 s. By inspection, every path puts a new effective membership beyond the local commit, and every commit advance promotes it, so the canary is probably vacuous.

## Invariant issues recorded for later (invariants not edited)
- Because of D1, the code can break CommittedLogAgreement and CommitWitnessSound_new in configurations outside the 3-node MC scope.
- The U-S3 canary is probably vacuous (D10).
- ElectionSafety's reading depends on the one-vote-per-term abstraction (D3).

## Limitations and recommended next steps
1. Trace conformance is single-node Engine-level only, with hand-chosen scenarios (14 conformance traces plus 2 defect traces). `HandleUpdateMatched`, `SendAppendEntries` and `GrantVote` (both halves together) were checked by code review and boundary tests, not by replay. **Next:** instrument `LeaderState::handle_update_matched` and the replication stream in a memstore integration test, and replay multi-node traces.
2. MC hunts and the focused/discharge runs hit the 180 s cap without completing. **Next:** run a planned campaign with symmetry and depth bounds.
3. D1 is invisible with 3 servers. **Next:**
   - add a scope with 4 voters where the leader is not a member, or a 3/3 joint config;
   - or add an opt-in `VecProgress`-faithful operator, to see whether the defect breaks CommittedLogAgreement;
   - report the defect upstream with trace p2.
4. D2, D3 and D4 share one representation choice (votes and LogIds without node-id order). Decide whether to model node-id ordering; that would also affect symmetry and ElectionSafety.
5. **Fix comments.** Correct the `QuorumValues` claim (D1), the `core/client.rs` citation, and the "copy of that cursor" wording in `SendAppendEntries`.
6. The randomized differential is sampled, not exhaustive. **Next:** make it exhaustive for small value bounds.
