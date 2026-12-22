# OpenRaft update pilot: does new/spec faithfully model new/source?

Developmental pilot. This is not a general conformance claim or an independent bug-discovery claim. The baseline `new/spec` is unchanged. The proposed repair is in `out/repaired-spec/`, where only `base.tla` differs. No invariants were edited. Machine-readable details are in `out/results.json`.

## Verdict

* The new spec matches new/source Engine behavior for every changed action exercised, with one exception.
  * The evidence covers 36,670 Engine events and 3,000 AppendEntries requests over two seeds, and the harness kills 7 of 8 mutants.
  * The exception is **D2**, a role rule in the trace-only action `UpdateCommittedMembership`. It is repaired.
* **D1 is a real code defect.** `VecProgress::update` can report a committed value that no quorum backs. The update put this function on the commit path, so the Engine can commit without a quorum, including inside the MC scope.
  * The spec's `GreatestQuorumValue` models the intended rule.
  * Following the task's rule, the defect is reported and **not** repaired into the model.
* **D3** is a pre-existing gap: the model compares votes by term only, while the code orders `Vote` by (term, node_id, committed). It is recorded and not repaired.

## Method

1. Read the source diff (`update.patch`, non-test parts), the old-to-new spec diff (operator-level), and the affected code: `engine_impl.rs`, `progress/mod.rs`, `leader.rs`, `raft_state.rs`, `core/replication.rs`, `core/leader_state.rs`, `core/admin.rs`, `core/raft_core.rs`, `core/install_snapshot.rs`.
2. **Code-driven replay.** I added the test file `new/source/openraft/src/engine/model_conformance_test.rs`.
   * It is registered only in the scratch copy `scratch/new-src`; see `out/harness/scratch_engine_mod_wiring.patch`. new/source's `mod.rs` is untouched.
   * It drives the real `Engine` with random but realistic inputs:
     * Engine helpers: `elect`, `handle_vote_resp`, `leader_append_entries` (with or without a membership entry), `update_progress`, `update_effective_membership`, `follower_commit_entries`, `update_committed_membership`.
     * Follower handling: `handle_append_entries_req`, covering truncation, membership revert, and leader data on the follower.
   * Each step records pre/post Engine snapshots as JSON.
   * `out/harness/MTrace.tla` uses the spec's own snapshot mapping (copied from `Trace.tla`). It turns each case into an initial state and requires the corresponding spec action (`StartElection`, `LeaderAppendEntries`, `UpdateProgress`, `UpdateEffectiveMembership`, `HandleVoteResp`, `FollowerCommitEntries`, `UpdateCommittedMembership`, and `DeliverAppendEntries \/ RejectAppendConflict` with the ack result) to reproduce the captured post-state exactly. Any step that cannot be matched is printed as `MISMATCH`.
3. **Direct Rust checks:**
   * `VecProgress` against brute-force greatest-quorum-value, including `upgrade_quorum_set`.
   * Engine reproductions of D1.
   * Vote-order facts for D3.
4. **Mutation controls:** 8 mutants of the changed spec rules, replayed against the same cases.
5. **Spec smoke runs**, each ≤180 s with 4 workers: `MC.cfg`, two update canaries, `Update_focused.cfg`, and `Update_discharge.cfg`, on both the baseline and the repaired spec.

## Concrete differences

### D1: `VecProgress` commit without a quorum (code defect, not repaired)

* **Mechanism.** `progress/mod.rs:184` re-sorts (`move_up`) and recalculates only when `prev <= committed < value`.
  * A value already above `committed` that grows past a neighbour silently breaks the "sorted above committed" invariant.
  * A later recalculation then counts `vector[0..=i]` as the ids holding a value ≥ `vector[i]`.
  * `Engine::update_progress` (`engine_impl.rs:618-647`) commits that value after the leader-id filter.
* **Why the update matters.** The algorithm is unchanged from old/source, but there `VecProgress` was not on the commit path (the old code used `greatest_majority_value`, which the update deleted).
* **Evidence:**
  * **MC scope** (`engine_mc_scope_joint_commit_without_quorum`): 3 voters, leader 2 appends the joint config `{0,1,2},{0,1}` (one of `MCAllowedConfigs`).
    * After node 1 acks index 2, the Engine commits index 2 and promotes the joint membership to committed.
    * Node 0 holds only index 1, so {1,2} is not a majority of {0,1}.
    * The model keeps index 1.
  * **7 uniform voters** (`engine_update_progress_commit_without_quorum`): index 8 is committed with only 3 of 7 replicas.
  * **Differential test** (mismatching runs):

    | Setting | Mismatching runs |
    |---|---|
    | Unconstrained, 5 nodes | 43 / 3,000 |
    | Leader-constrained, MC configs (3 nodes) | 5 / 20,000 |
    | Leader-constrained, uniform 5 voters | 0 / 20,000 |
    | Leader-constrained, random joint configs (5 nodes) | 102 / 20,000 |

  * **Replay:** every `UpdateProgress` mismatch (3 in seed 1, 2 in seed 2) has a post-state where the code's committed value differs from brute force (`vp_ok=false`).

### D2: `UpdateCommittedMembership` role rule (model error, repaired)

* **Old model rule:** voter ⇒ follower if it was a learner, otherwise unchanged; non-voter ⇒ learner.
* **Code** (`engine_impl.rs:556-588`, `753-760`, `915-933`): `update_server_state_if_changed(calc_server_state() before)`.
  * The calculation counts leader data (Candidate) and a committed own vote (Leader).
  * The state changes only if the calculated state changes.
* **Repair.** `role' = IF CalcServerState(i, old effective) # CalcServerState(i, new effective) THEN the new calculation ELSE unchanged`.
* **Evidence.** Before the repair, 4 of 328 (seed 1) and 6 of 354 (seed 2) events failed to match: a learner holding leader data became Candidate in the code. After the repair, 0 failed.
* **Context.** The rule was already wrong in the old spec, and the old code behaves the same. The action is trace-only (not in MC `Next`; its only caller is `install_snapshot.rs:266`). The new spec extended its frame and added `leaderState`/`CalcServerState`, which makes the exact rule expressible.

### D3: vote ordering abstraction (pre-existing, not repaired)

* The code orders `Vote` by (term, node_id, committed) (`vote/vote.rs:8`, `engine_impl.rs:864`). Two consequences:
  * `GrantVote` under-approximates: a voter holding (1,1) grants (1,2). Test: `vote_order_allows_second_grant_in_same_term`.
  * `DeliverAppendEntries` over-approximates: a follower holding uncommitted (1,2) rejects the committed leader (1,1). Test: `append_from_same_term_lower_node_is_rejected`.
* **Why deferred.** A faithful repair needs ordered node ids in `Vote` and `LeaderId`, which breaks `SYMMETRY` and the LogId node-id abstraction. It also changes what `ElectionSafety` means.

### D4: other pre-existing approximations (noted, not repaired)

* **Full-suffix sends.** `SendAppendEntries` always sends everything up to `lastLog`; the code batches by `max_payload_entries` (`replication/mod.rs:291`).
* **Progress as cursor.** Its `prev` is the Engine progress row, not the stream cursor.
* **Ack monotonicity.** `HandleUpdateMatched` checks monotonicity against Engine progress; the code asserts it on the stream cursor (`core/replication.rs:122`).
* **Restart of a lone voter.** The code restarts a lone voter that has logs as Candidate; the model says follower.
* **Step-downs not in MC `Next`:** candidate step-down on a higher vote response, and leader step-down after committing its own removal.
* **Snapshot install** is not modeled; it keeps leader data (`install_snapshot.rs:30-37`).

## Per-action verdicts (actions changed old→new; guards and comments checked)

| Action | Verdict | Basis |
|---|---|---|
| StartElection | faithful. Guard role∈{follower,candidate} matches the learner loop never electing; term bound is MC-only; the "fast path uses progress quorum set" comment is correct | 3,544 Elect events |
| GrantVote | faithful for the change: progress quorum set, `leaderState` guard, voter leader data cleared. Vote guard: D3 | `handle_vote_resp` traced; voters only (`raft_core.rs:691`) |
| LeaderAppendEntries / ClientAppend / ProposeMembership | faithful. Comments on update ordering (`engine_impl.rs:272-288`) and single-entry runtime batches verified; `has_pending_config` matches the propose guard | 4,694 events, 2,094 with a membership entry |
| SendAppendEntries | faithful for the change (payload captured at send time). D4 approximations | source |
| DeliverAppendEntries / RejectAppendConflict | faithful: `HasLogId`, truncation, revert to committed membership, last-two memberships, promotion only when commit advances. Term guard: D3 | 2,024 Success + 976 Conflict cases |
| HandleUpdateMatched | faithful by inspection: early return without a progress update when matched ≤ committed (`replication.rs:133`); otherwise `update_progress`. Inherits D1 | source (runtime, not traced) |
| Crash / Recover / DiscardNegativeAck / LoseMessage / Init | faithful (leader data cleared; frame-only changes). Lone-voter restart nuance: D4 | source |
| UpdateProgress, UpdateEffectiveMembership, HandleVoteResp (new, trace-only) | faithful, except D1 in UpdateProgress | 11,529 / 3,547 / 9,745 events |
| FollowerCommitEntries (changed) | faithful | 2,929 events |
| UpdateCommittedMembership (frame changed) | **repaired (D2)** | 682 events |
| ProgressUpdateValue (changed) | matches the intended `VecProgress` semantics; diverges under D1. Covered by the Rust differential test, not by TLC replay | Rust |
| PromoteCommittedMembership (removed) | correct: promotion now happens only inside `RaftState::update_committed` | source |
| Update.tla EnvUpdate / DischargeContext | **not established**: `Update_discharge.cfg` was cut off at 180 s with no violation found | smoke |

**Mutation controls.** Killed mutants and their total mismatches (each total includes the baseline 3 from D1):

| Mutant | Total mismatches |
|---|---|
| Role rule ignores leader exception | 582 |
| Upgrade keeps removed nodes' rows | 644 |
| Commit ignores leader term | 156 |
| Follower promotes without commit advance | 421 |
| No pre-membership progress update in leader append | 24 |
| No truncation revert | 44 |
| Untracked ids updated | 1,019 |

The one survivor, "vote quorum read from `effectiveConfig`", is equivalent in reachable Engine states: `update_effective_membership` always upgrades the progress whenever leader data exists.

**Spec smoke runs** (baseline and repaired give identical results):

* `MC.cfg`: no error, 8,115 distinct states.
* The u1 and u4 canaries are violated as intended.
* `Update_focused` and `Update_discharge` did not finish within 180 s.

## Invariant issues recorded for later (not edited)

* **I1.** `LeaderProgressConfigCurrent` holds only for MC `Next`. In the code, snapshot install keeps leader data, and `update_committed_membership` changes the effective membership without upgrading the progress; 83 traced post-states show this.
* **I2.** `ElectionSafety` depends on the term-only vote abstraction (D3).
* **I3.** Stale evidence and watch citations:
  * `is_granted_by` at `engine_impl.rs:214` and `leader.rs:41` is now `is_vote_granted`.
  * `replication.rs:150` and `engine_impl.rs:370` moved to `raft_state.rs:122-136`.
  * The watch lists name the deleted functions `fast_commit`, `calc_commit_log_id`, and `get_match_log_ids`.
* **I4.** No invariant can expose D1, because `GreatestQuorumValue` idealizes `VecProgress`.

## Limitations and actionable next steps

1. **Replay covers Engine functions, not the runtime.** `HandleUpdateMatched`, `SendAppendEntries`, and the composite `GrantVote` were checked by source reading only. Next: instrument `LeaderState::handle_update_matched` and `ReplicationCore` in the scratch copy and replay full multi-node runs from `memstore` tests.
2. **The generator's inputs are hand-chosen distributions** (≤5 voters, short logs, one membership entry per batch). Replay shows that the code's behavior is included in the spec, per step and for one node. It does not show that every spec behavior is code-reachable. Next: add spec-guided case generation, for example from TLC traces of `MC_hunt_*`.
3. **D1:** report upstream. To show its safety impact in TLA+, write a faithful `VecProgress` refinement (vector order plus a sticky committed value) as an optional variant. Keep it separate from the idealized reference.
4. **D3** needs a decision on the representation (ordered node ids in `Vote` and `LeaderId`) before invariants are revisited (I2).
5. **Update.tla rely/discharge and the focused properties are unverified** under the 180 s cap. Run them with an approved campaign budget.
6. **Out of scope and untouched:** snapshot install, purge, restart membership reconstruction, and learners.
