# OpenRaft old→new update: conformance test of the provisional new spec (developmental pilot)

## Scope and methods
- **Inputs read:** `update.patch` (non-test source diff), `diff -r old/spec new/spec`, and new/source at every place the changed actions cite: `engine/engine_impl.rs`, `progress/mod.rs`, `leader/leader.rs`, `raft_state.rs`, `core/replication.rs`, `core/leader_state.rs`, `core/admin.rs`, `storage/helper.rs`, `vote/*.rs`, `quorum/*`.
- **Existing unit tests:** in new/source, `cargo test -p openraft --lib --offline -- --test-threads=2 engine:: progress::` passed 66/66 (`out/logs/new_lib_tests.log`).
- **Differential probe at the VecProgress level** (`out/probes/vecprogress`): compiles the *unmodified* `new/source/openraft/src/progress/mod.rs` and `quorum/quorum_set*.rs` via `#[path]` in a standalone crate. It compares `VecProgress::committed` against the exact greatest-quorum value that the spec's `GreatestQuorumValue` assumes, on random monotone update sequences. It also has an Engine-constrained fuzzer: the leader's value is the maximum, `next_safe` membership steps, `handle_update_matched` skips values ≤ commit.
- **Engine-level reproduction** (`out/scratch/new-source-probe`, a copy of new/source; the original is untouched). It adds `engine/probe_overcommit_test.rs`, which drives only the real `Engine::leader_append_entries` and `Engine::update_progress`. Command: `CARGO_TARGET_DIR=out/scratch/target timeout 900 cargo test -p openraft --lib --offline -- --test-threads=2 probe_`.
- **TLC:** every MC/Update cfg on the baseline (new/spec) and the repaired spec. Each run used ≤180 s, 4 workers and a 2 GB heap, through `out/scripts/run_tlc.sh`, which copies the spec into `out/runs/<label>/`. Raw lines are in `out/runs/runs.ndjson`.
- **Not available:** trace validation. No `.ndjson` traces exist and the source carries no trace instrumentation, so `Trace.tla` was only parsed with SANY.

## Result
The provisional spec is faithful for every changed action except **one source-backed behavioural error (D1)**. That error hides a real safety-relevant defect in new/source. It is repaired in `out/repaired-spec` (diff: `out/repaired-spec.diff`).

### D1: VecProgress `committed` is idealised (REPAIRED as R1)
- **Spec claim** (`base.tla`, comment above `QuorumValues`): "VecProgress keeps `committed` equal to the greatest stored value v such that the ids whose value is >= v form a quorum." `UpdateProgressF` used that exact value (`GreatestQuorumValue`), and `UpdateEffectiveMembershipF` used `UpgradeRow`.
- **Source** (`progress/mod.rs:163-205`):
  - `update` calls `move_up` and recomputes only when `prev <= committed < value`.
  - A value that is already above `committed` and grows is stored without re-sorting, so `vector` becomes unsorted.
  - The next prefix scan (`vector[0..=i]` taken as the "ids ≥ vector[i]") then accepts a value that has no quorum.
  - `Engine::update_progress` (`engine_impl.rs:618-647`) adopts that value whenever its LeaderId is the current vote's.
  - After `upgrade_quorum_set` (`progress/mod.rs:222-232`) the committed value starts at None, so a leader's own later append leaves the vector unsorted.
- **Evidence:**
  - *Rust probe:* divergent cases for maj5, maj6, maj7 and the 3-node joint sets, both over- and under-commit (`out/logs/vecprogress_probe.log`). Uniform maj2 and maj3 never diverged.
  - *Engine-level test:* `probe_overcommit_test.rs`, see `out/logs/probe_engine.log`.
    1. Voters {1,2,3}, leader 3, term 1.
    2. Blank entry at index 1, then node 1 acks index 1, so committed = 1.
    3. Leader appends a `next_safe` joint membership [{1,2,3},{1,2}] at index 2.
    4. Node 2 reports matched = 2.
    5. Result: `committed=Some(1-3-2)` while the holders of index 2 are only `[2,3]`, which is not a quorum because group {1,2} lacks a majority. `probe_overcommit_observed` passes; `probe_commit_requires_joint_quorum` (the Raft rule) FAILS.
  - *Regression:* old/source computed the commit exactly (`greatest_majority_value`, deleted by the patch), so the update introduced this.
- **Repair R1** (`out/repaired-spec/base.tla`):
  - New variables `progOrder` (VecProgress.vector order) and `progCommitted` (VecProgress.committed).
  - `VPNew`, `VPUpdate` and `VPUpgrade` transcribe `new`, `update`/`move_up` and `upgrade_quorum_set` line by line.
  - Ids use one fixed global order `IdSeq`, standing for BTreeSet order.
  - `UpdateProgressF`, `UpdateEffectiveMembershipF`, `ProgressUpdateValue` and `StartElection` now use these operators. Every leader-data reset also resets the two variables.
  - Frames are updated in `Update.tla` (EnvDrop/EnvNode) and `Trace.tla` (init from a snapshot assumes a sorted vector).
  - `SYMMETRY` is removed from the repaired cfgs, because the order breaks permutation symmetry.
  - New cfg `MC_hunt_r1_vecprogress.cfg`.
  - No invariant was edited.
- **Validation:**
  - *Repaired spec:* `MC_hunt_r1_vecprogress.cfg` violates `CommitWitnessSound_new` at depth 11 (7.4 s / 9.7 s on final files). Leader n2 commits index 1 with supporters {n2,n3} under {{n1,n3},{n1,n2,n3}}, the same shape as the Engine test. `MC_hunt_u1`, `MC_hunt_u3`, `Update_focused`, `Update_full` and `Update_open` also violate it.
  - *Baseline spec, same cfg:* no violation through complete depth 14 (timed out at 180 s, depth 15).
  - *Scratch sanity check* (`out/scratch/tlc-sanity/San.tla`): repaired `progCommitted` equals the exact value whenever the quorum set is uniform (no violation through depth 14), and differs within 6 s for joint sets. So R1 changes behaviour only where the source differs.
- **Status:** this is an implementation defect that the repaired model now faithfully reproduces. It is not to be "fixed" in the model.

### Other differences (not repaired)
| id | difference | verdict / why not repaired |
|---|---|---|
| D2 | `Crash` comment says restart "preserves … membership". In the source, restart rebuilds `membership_state` from the log and the state machine's last applied membership (`storage/helper.rs:103-125`), and `committed` is volatile (`raft_core.rs:193-195`). | Source-backed but needs `last_applied`/state-machine state, which is outside the model's scope. Comment annotated in the repaired spec. See invariant issue I1. |
| D3 | `HandleUpdateMatched` guard `m.last >= matchedIndex[to][from]` reads Engine progress, not `ReplicationState.matched` (`replication.rs:122`). | Harmless: they differ only when stream matched ≤ commit, and then the early return (`replication.rs:133`) makes the step a no-op. |
| D4 | `SendAppendEntries` uses Engine progress as `prev`, while the source stream uses its own cursor. | Over-approximation (a lower `prev` is still a valid request). Acceptable. |
| D5 | `LidGeq` drops LeaderId.node_id. That is sound only because `GrantVote` allows one vote per term, whereas the source's derived `Vote` Ord (`vote.rs:8`, `engine_impl.rs:866`) lets a voter re-vote in the same term for a higher node_id. | Pre-existing abstraction, not part of the update. Limitation. |
| D6 | The model lets index 0 be a normal entry of term ≥1. The source reserves index 0 as LogId (0,0,0) (`raft_types.rs:51-70`); found while writing the probe. | Pre-existing. Limitation. |
| D7 | `ProposeMembership` allows any `AllowedConfigs` target, not the `next_safe` step from the current config. There is also no forced blank entry after election (`leader_state.rs:91`). | Pre-existing over-approximation. The R1 counterexample uses a legal `next_safe` step. |

## Verdicts for changed actions (code-backed; ✓ = faithful)
- **StartElection** ✓. `elect` creates `new_leader()` from the effective membership (`raft_state.rs:116-118`), with fresh all-None progress. The fast path uses `is_vote_granted`, which equals the effective set at that moment. Guards `role∈{follower,candidate}`, `currentTerm<MaxTerm` and `∉crashed` are unchanged and acceptable. With R1 it also initialises `progOrder`/`progCommitted`.
- **GrantVote** ✓. The new guard `leaderState[candidate]` matches `handle_vote_resp` returning when `leader` is None (`engine_impl.rs:176`). Quorum on `progressConfig` matches `is_vote_granted` (`leader.rs:50-53`). The voter drops leader data (`engine_impl.rs:897`). Other guards are unchanged (see D5).
- **LeaderAppendEntries** ✗→repaired (D1 inside `UpdateProgressF`/`UpdateEffectiveMembershipF`). The step order matches `engine_impl.rs:271-288`: progress(prev), then effective membership + upgrade, then progress(last). `mIdx>0` matches `log_index > 0`. The single-membership-per-batch simplification is confirmed by `write_entry` (`admin.rs:258-265`, one `EntryRef`). The role rule matches `update_effective_membership` (leader is kept, `engine_impl.rs:609-613`). "Commit only via update_progress" ✓.
- **ClientAppend / ProposeMembership:** text unchanged. Guards unchanged and ✓ (`admin.rs` pending-config check uses LogId; the index comparison is fine in the leader's own log).
- **SendAppendEntries:** carries `ents`/`mcfg` as sent ✓ (pre-existing V0 repair), D4.
- **DeliverAppendEntries** ✓. Each part maps to source:
  - prev check via `has_log_id` (committed prefix counts as present, `raft_state.rs:85-97`);
  - `first_conflicting_index` = `SetMin(missing)`;
  - truncation only if present (`truncate_logs` returns on an absent entry), with revert to committed membership when `since <= effective.index`;
  - `last_two_memberships`/`update_membership_state` give c1/e1;
  - the cap is `min(leader_committed, max(last, prev))`;
  - promotion only when the commit advances (`update_committed`, `raft_state.rs:122-136`), which is new in V1 and correct;
  - leader data dropped.
- **RejectAppendConflict** ✓. Truncation at prev when present, membership revert, leader data dropped, committed unchanged.
- **HandleUpdateMatched** ✗→repaired via `UpdateProgressF` (D1). The early return when `m.last <= committed` matches `replication.rs:133-135`. Guards are acceptable (D3). Comment line citations are correct.
- **Crash** ✓ for the new part (leader data cleared, `RaftState.leader: None` at restart, `helper.rs:65`). D2 applies to its comment.
- **Recover / DiscardNegativeAck / LoseMessage / UpdateCommittedMembership:** frame-only changes ✓. `update_committed_membership` does not upgrade leader progress, and the model keeps `progressConfig` (faithful).
- **FollowerCommitEntries** (trace-only) ✓. Promotion only on advance via `UpdateCommittedF`.
- **ProgressUpdateValue** (trace-only): exact-value idealisation → repaired (R1). The guard `tracked =>` monotone matches `debug_assert!(value > prev)` and unknown ids being ignored (`progress/mod.rs:166-180`).
- **New trace-only UpdateProgress / UpdateEffectiveMembership / HandleVoteResp:** ✓ against `engine_impl.rs:618-647`, `592-615` and `164-226` (the lt/gt/eq branches and the role choice by voter status), apart from D1 inside UpdateProgress.
- **Helpers:**
  - `UpdateCommittedF` ✓. The index-for-LogId comparison holds because compared ids lie in the node's own log.
  - `CalcServerState` ✓ (`engine_impl.rs:915-947`, `membership_state.rs:38-40`).
  - `UpgradeRow` ✓ for values, but omits order and committed (superseded by `VPUpgrade`).
  - Removed `PromoteCommittedMembership`: no V1 code path; it was not in V0 `Next` either ✓.
- **Update.tla** `EnvDrop`/`EnvNode`: consistent with Crash/Lose ✓ (frames extended for R1).

## Invariant issues recorded for a later stage (no invariant was edited)
- **I1 `OneOutstandingMembership`.** Violated by `base.cfg` on the repaired spec in 3.2 s, via Crash with `committed := Nil` while the committed-membership index stays. The trace does not involve R1 state: Crash is the old V0 crash semantics. The same holds in source after a restart, because `committed` is reset (`raft_core.rs:193-195`) while committed membership is restored from the state machine. The invariant needs a restart-aware form. The baseline `base.cfg` also violates it (2.5 s), so the issue is pre-existing and independent of R1.
- **I2 `CommitWitnessSound_new`.** Its violations under R1 are the D1 code defect, not an invariant error.
- **I3.** Stale evidence and watch entries in V1:
  - `ElectionSafety` cites `is_granted_by`/`engine_impl.rs:214`.
  - `CommitWithinLocalLog`, `CommitWitnessSound` and `OneOutstandingMembership` cite the deleted `fast_commit`, `calc_commit_log_id` and `get_match_log_ids`, plus pre-update line numbers.
  - The spec refers to `spec/changelog.md` and `spec/invariant-evidence.json`, which are absent.
- **I4 `LeaderProgressConfigCurrent`.** Can be broken by `update_committed_membership` on a node holding leader data (code-faithful; outside MC `Next`).

## Limitations (actionable)
1. **No trace validation.** Add `serde_json` snapshot instrumentation (has_leader, progress with vector order and committed) to new/source unit tests, so `Trace.tla` and R1's order state can be replayed.
2. **Several baseline and repaired runs hit the 180 s cap:** u1/u2/u3 hunts, scale, discharge, focused, full and open. The repaired spec has no SYMMETRY (about 6× more states). These are bounded, partial searches, not proofs.
3. **R1 uses one fixed CHOOSE-based id order.** The counterexample needs the leader to come after another node in that order, which holds for some node in any order. A per-cluster permutation constant would make this explicit.
4. **D2 and I1 need a model of state-machine `last_applied`/membership** before restart semantics can be judged.
5. **D5, D6 and D7 are pre-existing abstractions** that may hide other behaviours: multiple votes per term, the reserved index 0, and non-`next_safe` transitions.
6. **The Engine-level reproduction is a unit-level state scenario**, not an end-to-end cluster run. Whether committed data is actually lost after D1 was not analysed. In the 3-node witness the over-committed entry happens to remain electable-safe.
7. **Build artefacts:** `new/source/target` was created by `cargo test`. No source file was modified.
