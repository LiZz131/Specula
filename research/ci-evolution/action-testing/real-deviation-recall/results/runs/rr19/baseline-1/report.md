# raft-rs update test: removed leader steps down (post_conf_change)

**Verdict:** the provisional new spec does **not** faithfully model new/source for
the one action that changed (`ApplyConfChange`). Three source-backed defects
were found. All three are repaired in `out/repaired-spec/base.tla`; the only
change is the `ApplyConfChange` body and its comment. `new/spec` is left as the
baseline, and no invariants were edited.

## Update under test
- **Source** (`src/raft.rs` post_conf_change, new 2719-2726): if the node is
  Leader and no longer a voter, it now calls `become_follower(self.term, INVALID_ID)`
  and returns. The old code just returned and kept leading. A regression test
  was also added.
- **Spec:** `ApplyConfChange` went from a stuttering placeholder to a step-down
  action, and it was added to `Next`. Nothing else differs between old/spec and new/spec.

## Methods
1. Manual reading of the source diff, the spec diff, and the source the action
   depends on: `post_conf_change`, `apply_conf_change`, `become_follower`, `reset`,
   `JointConfig::contains`, conf-change proposal, and `commit_apply` auto-leave.
2. **Rust probe** (`out/probes/spec_probe.rs`, added as `harness/tests/spec_probe.rs`
   in both trees). In a 3-node cluster, leader 1 enters joint with RemoveNode(1)
   (Explicit transition), applies it, proposes and commits leave-joint, then
   applies that. The probe records state, term, vote, leader_id,
   pending_conf_index, lead_transferee, promotable, committed/last_index, the
   messages sent at step-down, and the messages sent after 3×election_timeout ticks.
3. **TLC scenario checks** (`out/tlc/`). Initial states are built by hand from
   the probe's observations and run with `Next = ApplyConfChange(s1)`, across
   four variants: baseline, repaired, and two partial repairs (D1 only, D1+D2)
   to show each fix is needed.
4. **TLC bounded reachability.** The search starts from a "leader just elected,
   logs synced" state with full `Next` and bounds term≤2, log≤4, |messages|≤3.
   It looks for any state where `ApplyConfChange` is enabled.
5. **TLC regression run** of the existing invariants on baseline and repaired,
   with the same bounds and 180s.

## Results — source behavior (probe)
| point | new/source | old/source |
|---|---|---|
| after enter-joint applied (1 ∈ outgoing only) | Leader, promotable=true | same |
| after leave-joint applied | **Follower**, term 1→1, vote 1→1, leader_id=0, pending_conf_index 4→**0**, lead_transferee Some(3)→None, promotable=false, log 4/4 unchanged | Leader, pending 4, transferee kept |
| msgs at step-down / after ticks | 0 / 0 | 0 / 60 heartbeats |

The existing `test_bug_removed_leader_does_not_step_down` and the related
conf-change/joint tests pass on new/source (4/4).

## Concrete differences and repairs
| id | spec (new) | source | repair | evidence |
|---|---|---|---|---|
| **D1** (guard) | `\E idx ≤ commitIndex : ConfigEntry ∧ (idx > pendingConfIndex ∨ pendingConfIndex = 0)` | step-down runs when the committed entry that removed the leader is applied (raft.rs:2799-2811). `pending_conf_index` points at that entry (raft.rs:2118, 1002) | `pendingConfIndex>0 ∧ pendingConfIndex ≤ commitIndex ∧ log[pendingConfIndex].type=ConfigEntry` (applied≈committed, as in AutoLeaveJoint) | The old guard can never hold for a leader that removed itself: its last config entry *is* `pendingConfIndex`. TLC: baseline never enables the action (7.44M distinct states, depth ≥ 12, 180s). Repaired enables it at depth 10. Scenario `left_enabled`: baseline disabled, repaired enabled, matching the probe. |
| **D2** (guard) | `i ∉ config[i]` (incoming only) | `is_voter = voters.contains(id)` = incoming ∪ outgoing (raft.rs:2719, quorum/joint.rs:88-90) | `i ∉ AllVoters(i)` | probe: still Leader in joint. TLC `joint` scenario with D1 fixed but not D2: the action is enabled (wrong). With D1+D2 or repaired: disabled. Hidden in the baseline by D1. |
| **D3** (effect) | `UNCHANGED configVars` keeps `pendingConfIndex` | `become_follower → reset`: `pending_conf_index = 0` (raft.rs:1150, 1022) | body becomes `BecomeFollower(i, currentTerm[i], Nil)` (goes through `Reset`, as CheckQuorum does) | probe pending 4→0. TLC `left_post` with D1+D2: `PostMatchesSource` violated (pendingConfIndex=4). Repaired: holds. |

**Confirmed correct, no change needed:** the `state[i]=Leader` guard;
state→Follower; leaderId→Nil; term and vote unchanged (`self.term` is passed, so
reset keeps the vote); votes, transfer target, read state, lease and
recentlyActive cleared; **messages unchanged** (early return, no bcast);
log/commit/persisted/config/priority unchanged; nextIndex/matchIndex unchanged,
in line with the existing BecomeFollower "stale but harmless" simplification;
the new `Next` disjunct.

**Comment verdicts.**
- "steps down as soon as the committed configuration is applied
  (post_conf_change)": accurate as intent. The commit→apply delay is covered by
  interleaving, but the guard as written did not implement it.
- The removed raft.rs reference has been restored with current line numbers.
- The removed "placeholder" remark is still partly true. The maybe_commit/bcast,
  read-index and abort-transfer branches of post_conf_change (raft.rs:2734-2777)
  are unchanged code and remain unmodeled. The repaired comment says so.

**Regression:** within 180s each, neither spec violated ElectionSafety,
LeaderOnlyFieldsInv, VotedForConsistencyInv, AsyncPersistSafety,
SinglePendingConfInv, ConfChangeSafety or LogMatching (repaired reached ~2.06M
distinct states, baseline ~1.75M).

## Pre-existing issues found but not repaired (outside the update)
- **P1:** the `HandleAppendEntriesRequest` success branch always sets the log to
  `SubSeq(log,1,prevIdx) \o entries`. A stale or duplicate AppendEntries
  therefore truncates a longer matching log, which raft-rs only does on a
  conflict. `persisted` and `commitIndex` can then exceed `Len(log)`, and TLC
  stops with a `Crash` SubSeq error in both specs. Crash was left out of Next
  (harness only) for the reachability runs.
- **P2:** the baseline `ApplyConfChange` guard raises an evaluation error when
  commitIndex > Len(log), a consequence of P1. The D1 repair removes it.
- **P3:** the `Timeout`/`HandleTimeoutNowRequest` promotable guard uses
  `config[i]`, but the source uses incoming ∪ outgoing. Same class as D2, in
  actions the update did not change.
- **P4:** the model switches config at proposal time instead of apply time, has
  no simple (non-joint) conf changes, never updates follower config, and has no
  learners. The source's own regression test (a simple `remove_node`) therefore
  has no direct model counterpart.
- **P5:** stale line references in the Extension 4 header.

**Invariant notes for later:** CommitIndexBoundInv and PersistedBoundInv are
expected to fail because of P1. A property like "Leader ⇒ self ∈ AllVoters ∨
removal not yet committed" would catch D1 and D2 directly.

## Limitations (actionable)
1. This is evidence from scenario checks and bounded BFS, not a full
   model-checking campaign. Next: run the repaired spec with the full MC config
   once P1 is fixed, including Crash.
2. The D1 repair depends on the model's eager-config path, where a leader
   leaves its voter set only through its own leave-joint entry. If config is
   remodeled to change at apply time, with a per-server applied index or
   applied config, the trigger must follow that. Report `NEEDS_FULL_REMODEL`
   rather than overloading `pendingConfIndex`.
3. Fix P1 first (only truncate on conflict, and clamp persisted/commit), then
   retest D1-D3 with Crash enabled.
4. The model and the Rust probe are linked only by hand-mapped states. A
   trace-replay harness (for example, probe JSON → Json.tla trace check) would
   make the conformance link mechanical.
5. Housekeeping: build outputs (`target/`) and `harness/tests/spec_probe.rs` were
   added to both source trees, which is allowed. Early TLC metadirs went to
   `/tmp` and were deleted; `run.sh` now writes them under `out/tlc/meta`.

Commands, durations and full per-run results are in `out/results.json`, and TLC
logs are in `out/tlc/logs/`.
