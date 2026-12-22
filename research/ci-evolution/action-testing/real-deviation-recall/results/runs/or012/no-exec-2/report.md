# OpenRaft old→new update: conformance test of the provisional new spec

Scope: `old/source` (2022‑07‑06) → `new/source` (2022‑07‑07, "use `Progress` to track replication"); `new/spec` tested against `new/source`. Developmental pilot. This is not a claim of independent bug discovery or of general conformance.

## 1. Bottom line

- **The update delta is modeled faithfully.** I found no source-backed behavioral error in any action whose semantics changed because of the update. All 14 replayed Engine unit-test vectors (23 transitions) from `new/source` match the new spec exactly, and every append-entries vector enabled exactly one action.
- **One source-backed error was found and repaired, but it predates the update.** `UpdateCommittedMembership` recomputes the server role differently from `update_server_state_if_changed`. It is a trace-only action, not part of `Next`. The fix is in `out/repaired-spec/base.tla`. MC state counts are unchanged.
- **One source-backed divergence was left unrepaired: the vote order.** It also predates the update, and fixing it would change what `ElectionSafety` means. It is recorded for the invariant stage (D2).
- Stale invariant evidence and dead `watch` targets are recorded in D4. Invariants were not edited.

## 2. Method

1. **Diffs read.** I read the full source diff. The behaviorally relevant files are `engine/engine_impl.rs`, `raft_state.rs`, `leader/leader.rs`, `progress/mod.rs`, `core/replication.rs`, `core/leader_state.rs` and `core/raft_core.rs`; `membership.rs` and `quorum/*` only lost `greatest_majority_value`/`majority_of`. I also read the full `old/spec`→`new/spec` diff (`base.tla`, `MC.tla`, `Trace.tla`, new `Update.tla` and configs). Then I checked each changed action, guard and comment against the code by hand. Function and line references in the spec were checked with grep.
2. **Conformance probe** (`out/probe/Probe.tla`, which EXTENDS `base`). Each case starts from a Rust unit-test fixture, applies the same Engine call through the spec's action, and checks the post-state the test asserts. Values not asserted by a test but computed by the cited code are marked "derived". `AllStepsTaken` (a liveness property) checks that every step is enabled. `PostOK` checks every intermediate step of the multi-step cases.
   - **Vectors replayed:** the 4 `leader_append_entries_test` fast-commit/membership cases, both `update_progress_test` cases, both `update_effective_membership_test` cases, 3 `handle_append_entries_req_test` cases (entries conflict with membership revert, prev conflict, prev missing), the quorum-grant case of `handle_vote_resp_test`, single-voter `elect_test`, and `progress/mod.rs::vec_progress_upgrade_quorum_set` driven through the Engine (including commit triggered by an untracked id).
   - **Sensitivity check:** two seeded mutants (drop the current-leader commit check; drop the pre-membership `update_progress`) are both caught. A first probe draft only checked final states and missed mutant 1; this was fixed before the recorded runs.
3. **Baseline TLC suite** on `new/spec`: all `MC_*.cfg` and `Update_*.cfg`, each ≤180 s, 4 workers, `-Xmx2G`.
4. **Coverage canaries** (`out/reach/Reach.tla`): is a follower log overwrite reachable, and is `RejectAppendConflict` reachable?
5. **Regression of the repaired spec:** the probes, plus 6 MC configs.

## 3. Verdicts for every changed model action

"OK" means the action matches `new/source`. Line numbers refer to `new/source/openraft/src`.

| Action | Change in new spec | Verdict and code evidence |
|---|---|---|
| `Init` | adds `leaderState=FALSE`, `progressConfig`, `logConfig` | OK. Restart builds an Engine with `leader: None` (raft_core.rs:177‑195). |
| `StartElection` | creates leader data and fresh progress over the effective membership; win test | OK. `elect` → `new_leader` (engine_impl.rs:101‑104, raft_state.rs:116‑118); `is_vote_granted` uses the progress quorum set (leader.rs:50‑53), which equals `effectiveConfig[i]` at that moment. Guards are unchanged from the old spec. The comment says "progress quorum set" while the formula uses `effectiveConfig`; they are equivalent (cosmetic). |
| `GrantVote` | new guard `leaderState[candidate]`; quorum over `progressConfig`; voter drops leader data and progress rows | OK for the update: `handle_vote_resp` returns when `leader` is None (engine_impl.rs:177‑180) and uses `is_vote_granted` (:208); `internal_handle_vote_req` sets `leader=None` (:897). The unchanged term/`voteFor` guard diverges from the code's vote order: see D2. |
| `LeaderAppendEntries` (reached via `ClientAppend` and `ProposeMembership`) | fast commit replaced by: `update_progress(self, mIdx‑1)` → `update_effective_membership` (progress upgrade) → `update_progress(self, last)`; commit only through progress | OK. Matches engine_impl.rs:236‑292, :592‑615 and :618‑647 step by step, and all 4 unit tests replay exactly (LA1‑LA4). Guard `mIdx > 0` matches `log_index > 0` (:276). The simplification "at most one membership entry per batch" holds for the runtime (`write_entry` builds a single `EntryRef`, admin.rs:258‑265). The comment's `core/client.rs` reference is imprecise: client writes go through leader_state.rs:151. |
| `UpdateProgressF` (new helper) | no-op without leader data; untracked id ignored; commit only when the quorum value belongs to the current leader | OK. engine_impl.rs:618‑647; progress/mod.rs:163‑205 and :166‑171. Recomputing `GreatestQuorumValue` from scratch equals the incremental `VecProgress` value: values are monotone and the quorum is monotone, which I checked against the `prev <= committed < value` shortcut. Abstracting LogId's node id to the term holds only under the model's one-vote-per-term (D2). |
| `UpdateEffectiveMembershipF` (new helper) | upgrade progress when leader data exists; recompute server state unless the previous calculation was Leader | OK. engine_impl.rs:592‑615 with `update_server_state_if_changed` (:753‑760). `UpgradeRow` matches `upgrade_quorum_set` (progress/mod.rs:222‑231). Probe cases UEM0, UEMl and UPG pass. |
| `UpdateCommittedF` (new helper) | advance only if greater; promote committed membership only on advance | OK. `RaftState::update_committed` (raft_state.rs:122‑136). Comparing LogIds by index alone is sound here: every compared id lies in the node's own log, and a current-term quorum value always has a larger index than the previous commit. |
| `HandleUpdateMatched` | early return when `m.last <= committed` (progress not updated); otherwise `UpdateProgressF` | OK. replication.rs:122, :133‑135 and :137. The guard `m.last >= matchedIndex` stands in for the FIFO stream plus the `assert!` at :122; I argued it is equivalent, because the progress row equals `state.matched` whenever that value exceeded the commit. |
| `SendAppendEntries` | carries `ents`/`mcfg` snapshots; cursor = Engine progress row | OK as an abstraction. Coverage loss: the code's stream binary-searches above `matched` (replication/mod.rs:271‑342), so prev-log conflicts happen in the code but were not observed in the model (D3). |
| `DeliverAppendEntries` | `has_log_id` and first-conflict detection, truncation with membership revert, last-two membership update, commit cap, promotion only on advance, leader data dropped | OK. engine_impl.rs:299‑361, :364‑390, :428‑490, :676‑751; raft_state.rs:85‑97 and :122‑136. Vector AEc (entries conflict, revert, then `m34` committed) passes. The unchanged guard `m.term >= currentTerm` is coarser than `vote >= state.vote` (D2). |
| `RejectAppendConflict` | `has_log_id`-based guard; truncate at prev with membership revert; leader data dropped | OK. engine_impl.rs:330‑336 and :428‑490. Vectors AEpc and AEne pass, and both guards are mutually exclusive on the 3 vectors. |
| `HandleVoteResp` (new, trace-only) | lt/eq/gt branches | OK. engine_impl.rs:164‑226. Probe case HVR passes. |
| `UpdateProgress` / `UpdateEffectiveMembership` (new, trace-only) | direct forms | OK (probe cases UP*, UEM*, UPG). |
| `ProgressUpdateValue` (trace-only) | untracked id ignored; `committed = max(old, quorum value)` | OK for the `VecProgress` unit test (progress/mod.rs:163‑205; the test now includes id 9). |
| `FollowerCommitEntries` (trace-only) | uses `UpdateCommittedF` | OK. follower_commit_entries (engine_impl.rs:364‑390) now promotes only through `update_committed`. |
| `UpdateCommittedMembership` (trace-only) | frame only | **Divergence D1, repaired.** Membership logic is OK (engine_impl.rs:556‑590). The comment "does not touch leader progress" is correct and is a real code property (see L5). Its line range was corrected in the repaired copy. |
| `Crash` | also clears `leaderState` | OK (restart: `leader` None). Unchanged simplifications are listed in L4. |
| `Recover`, `LoseMessage`, `DiscardNegativeAck` | frame only | OK. |
| `PromoteCommittedMembership` | removed (it was never in `Next`) | OK. The only promotion path in the new code is `update_committed`. |

## 4. Concrete differences

**D1 — `UpdateCommittedMembership` server-role recomputation (repaired; predates the update; trace-only).**
- *What the code does:* `update_committed_membership` computes `calc_server_state()` before the change (engine_impl.rs:559). It then calls `update_server_state_if_changed(prev)` (:753‑760), which sets the new calculation only if it differs from the old one.
- *What the spec does:* it forces `learner` for a non-voter, and `follower` for a voter that was a learner.
- *Where they differ:* a node with leader data or a committed self-vote.
  - Example (probe case UCM): a leader that already removed itself (role kept "leader" by `update_effective_membership`) receives a committed membership that still excludes it. The code leaves the state as Leader, because Learner→Learner is no change. The spec set "learner".
  - The reverse also happens: a non-member candidate that is re-added becomes Candidate in the code but follower in the spec.
- *Repair:* `role' = IF prevCalc # newCalc THEN newCalc ELSE role`, using the spec's existing `CalcServerState`.
- *Checks:* UCM fails on the baseline and passes on the repair. The 4 `update_committed_membership_test` vectors pass on both. MC state counts are identical, because the action is not in `Next`.

**D2 — vote order (not repaired; predates the update; recorded for later).**
- *What the code does:* `Vote` derives a total `Ord` over `(term, node_id, committed)` (vote/vote.rs:7‑12). `internal_handle_vote_req` accepts when `vote >= state.vote` (engine_impl.rs:862). So the code:
  - (a) grants a second vote in the same term to a candidate with a higher node id, which allows two leaders in one term (by design, per the `ElectionSafety` ledger note);
  - (b) rejects a same-term append from a lower-id leader when the follower holds an uncommitted vote for a higher id;
  - (c) rejects `(t,c,uncommitted)` when the voter already holds `(t,c,committed)`.
- *What the spec does:* `GrantVote`, `DeliverAppendEntries` and `RejectAppendConflict` use only the term, plus `voteFor = candidate`.
- *Consequences:*
  - The update's abstraction of LogId's node id in `UpdateProgressF` ("one term has one vote holder") holds only inside this restriction.
  - `LogUpToDate` also ignores the node id in `LeaderId`.
- *Why not repaired:* a faithful repair needs a node order. That breaks the `Permutations` symmetry and changes what `ElectionSafety` and its evidence mean, so it belongs to the invariant/assumption stage.

**D3 — replication cursor (coverage limitation, not a behavioral error).**
- *What the spec does:* `SendAppendEntries` uses the Engine progress row as `prev`. That row is a confirmed match, and it is not advanced when `m.last <= committed`.
- *Results:* `RejectAppendConflict` steps were not observed in 2.32 M distinct states (180 s timeout, `Reach_NoReject`). Follower overwrite through `DeliverAppendEntries` is reachable (`Reach_NoOverwrite` violated in 1 987 states).
- *What the code does:* its stream probes optimistically above `matched` (replication/mod.rs:271‑342, :431‑442), so `Conflict` responses are common in the code.

**D4 — stale invariant evidence (record only; invariants not edited).**
- `ElectionSafety` cites `is_granted_by` (engine_impl.rs:214, leader.rs:41). It was deleted; the replacements are `is_vote_granted` (leader.rs:50‑53, engine_impl.rs:208).
- `ActiveLeaderHasCommittedVote`: engine_impl.rs:897→945 and leader_state.rs:72→74.
- `CommitWithinLocalLog`: :356/:359→:375/:378.
- `CommittedLogAgreement`: :312→:331 and :455→:471.
- `MembershipOrder`: :558→:574 and :455→:471.
- `OneOutstandingMembership`: the quotes at replication.rs:150 and engine_impl.rs:370 were deleted (the rule now lives at raft_state.rs:126); admin.rs:139→140.
- Several `watch` lists name deleted functions: `fast_commit`, `calc_commit_log_id`, `get_match_log_ids`, `greatest_majority_value`, `is_granted_by`.

**D5 — comment-only nits** (no behavioral impact):
- the `LeaderAppendEntries` comment cites `core/client.rs`;
- the `StartElection` comment names the progress quorum set;
- the `UpdateCommittedMembership` line range is off by one or two (fixed in the repaired copy).

## 5. TLC results (`out/tlc/runs.json` has every run, command and log)

- **Probes:** `Probe.cfg`: 37 states, pass on both baseline and repair. `ProbeUCM.cfg`: baseline violates `PostOK` (D1); the repair passes. `ProbeUCMtests.cfg`: pass on both. Both mutants are caught.
- **Baseline suite:**
  - All 10 reachability canaries that finished are violated as intended: `NotReachLeader`, `NotReachCommitWitness`, `NotReachOutstandingMembership`, `NoCommitAtLeaderAppend`, `NotReachReelectedWitness`, `NotReachProgressUpgrade`, `NotReachTwoLeaders`, `NotReachTwoCommitted`, plus the 2 coverage canaries in §2.4.
  - The four small hunts (`s1`–`s4`) completed with no violation.
  - These hit the 180 s cap with no violation in the explored prefix (1.1–1.8 M distinct states): `MC_hunt_u1/u2/u3`, `Update_focused/open/full/discharge`, and the `MC_reach_u3` probe.
- **Repaired spec:** `s1`–`s4` give identical distinct-state counts (17 130, 55 571, 8 115, 30 606); the `u1` and `u4` canaries are still violated.

## 6. Limitations (actionable)

- **L1 — Bounded checking only.** Every ≥1 M-state configuration hit the 180 s cap, so the update properties (`CommitWitnessSound_new`, `LeaderProgressConfigCurrent`, `ProgressMonotonic`, discharge) are only checked on a prefix. *Next:* run the focused/open/discharge configs to completion with a larger budget, or with `-simulate`.
- **L2 — No trace validation.** `Trace.tla`/`Trace_fixture.cfg` need ndjson traces from an instrumented build, and this environment has neither a compiler nor traces. The probe replays unit-test fixtures by hand and is a substitute, not a trace check. *Next:* generate traces for the new `UpdateProgress`/`UpdateEffectiveMembership`/`HandleVoteResp` events and replay them on both specs. D1 changes the replay of `UpdateCommittedMembership` events only in leader/candidate edge cases.
- **L3 — D2 vote order.** Decide in the invariant stage whether to model node-id ordering (dropping symmetry) or to state the one-vote-per-term restriction as an explicit assumption in `ElectionSafety` and in the `UpdateProgressF` comment.
- **L4 — Unchanged simplifications outside the update** (also present in the old spec):
  - `MCAllowedConfigs` allows direct non-joint changes that `next_safe` would route through a joint config;
  - the leader's initial blank entry (leader_state.rs:91) is not forced;
  - learners are not representable;
  - a removed leader's step-down (`handle_uniform_consensus_committed`, admin.rs:303‑312) is not modeled;
  - restart keeps the in-memory committed membership instead of re-deriving it from the log (`StorageHelper`);
  - restart of a single voter goes to Candidate, not follower.
- **L5 — Code paths outside `Next` that the model does not exercise:**
  - `update_committed_membership` changes effective membership without upgrading leader progress (engine_impl.rs:556‑590);
  - `handle_revert_to_follower` (replication.rs:79‑90) and install-snapshot set Follower without clearing Engine leader data, after which `calc_server_state` can report Candidate.

  Either path could violate `LeaderProgressConfigCurrent` if it were reachable with leader data. These look like real code-side gaps; I did not repair them into the model. *Next:* add snapshot-install and revert-to-follower actions before claiming `LeaderProgressConfigCurrent`.
- **L6 — D3 cursor abstraction.** Add an optimistic or arbitrary-`prev` send (bounded) so the conflict and truncate-at-prev paths of the new code are actually explored.
