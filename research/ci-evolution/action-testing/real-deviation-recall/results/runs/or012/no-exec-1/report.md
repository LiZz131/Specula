# OpenRaft old→new update: conformance test of the provisional new spec

Developmental pilot. This is not a claim of independent bug discovery or of general conformance.

## Verdict

I found **no source-backed behavioral error** in how `new/spec` models the update, so I made **no model repair** and did not create `out/repaired-spec/`. Every changed action matches `new/source` at Engine granularity. The differences I did find fall into three groups:

- representation and environment abstractions that `old/spec` already had (D1–D5);
- documentation and citation slips (D6);
- invariant-ledger issues, recorded below for a later stage and not edited.

## What changed in the source

Commit logic moved out of the runtime and into the Engine:

- **Commit logic moved.** It used to live in `LeaderState::handle_update_matched`, `calc_commit_log_id` and `greatest_majority_value`. It now runs through `Engine::update_progress` (`engine_impl.rs:617-647`) over `Leader.progress`. That is a `VecProgress` keyed by an `Arc<EffectiveMembership>` quorum set (`leader.rs`, `progress/mod.rs`).
- **Leader data is created at election.** `RaftState::new_leader` builds it with every progress value set to None (`raft_state.rs:116-118`).
- **Membership changes upgrade the progress.** `update_effective_membership` calls `upgrade_quorum_set` (`engine_impl.rs:592-615`).
- **Votes use the progress quorum set.** They are counted with `Leader::is_vote_granted`.
- **Fast commit was replaced.** `fast_commit` is gone; `leader_append_entries` now calls `update_progress`, once before a membership entry and once at the end (`engine_impl.rs:272-288`).
- **Committed membership is promoted only when the commit advances.** This happens in `RaftState::update_committed` (`raft_state.rs:122-136`), for both leader and follower.
- **Runtime side:** `ReplicateCommitted` and `LeaderCommit{since,upto}` commands; `handle_update_matched` skips the Engine when `matched <= committed` (`core/replication.rs:133-135`).

## Method

1. **Diffs.** I read the source diff (all non-test files plus the changed tests) and the full diff from `old/spec` to `new/spec` (base, MC, Update, Trace, cfgs). I then read the affected new-source surfaces end to end: `engine_impl.rs`, `progress/mod.rs`, `leader.rs`, `raft_state.rs`, `core/replication.rs`, `core/leader_state.rs`, `core/admin.rs`, `raft_core.rs` (startup, candidate loop), `storage/helper.rs`, `vote/vote.rs`, `install_snapshot.rs`.
2. **Per-action review.** For every changed action, guard and simplification comment, I gave a code-backed verdict (table below; full detail in `results.json` under `action_verdicts`).
3. **Executable oracles from the new unit tests** (`out/probes/Probe.tla`, which runs a copy of `new/spec/base.tla`):
   - `vec_progress_update` and `vec_progress_upgrade_quorum_set`, plus the term-first LogId case, as 12 `ASSUME`s over `GreatestQuorumValue` and `UpgradeRow`. All 12 hold.
   - Nine stateful fixtures from `leader_append_entries_test.rs`, `update_progress_test.rs` and `update_effective_membership_test.rs`. Each runs the spec action from the test's pre-state and compares the post-state the test expects. **9/9 pass.**
   - **The probes do catch errors.** Three seeded mutants were each caught:
     - no progress upgrade → 3 probes fail;
     - no current-leader check → 1 probe fails;
     - no update before the membership entry → 1 probe fails.
4. **TLC on the shipped configs plus reduced-bound variants.** Each invocation stayed within 180 s, 4 workers and 2 GB heap. 63 invocations; commands and durations are in `results.json` under `runs`, and logs in `out/runs/`.

## TLC results (new spec, unmodified)

| Check | Result |
|---|---|
| MC.cfg; hunt s1, s2, s3, s4 | complete, no violation (8k–56k distinct states) |
| Reachability canaries (leader, commit, membership, u1 append-commit, u2 re-election, u4 progress upgrade, two leaders, two committed) | violated as designed, so each target state is reachable |
| reach_u3 (covered but unpromoted membership) | 180 s timeout at about 2.4M states, not reached; inconclusive |
| Update_focused / full / open / discharge, hunt u1 / u2 / u3, and 6 reduced-bound variants | 180 s timeout at 0.9M–2.4M distinct states, no violation (bounded, not exhaustive) |
| Unit-test probes | 9/9 pass, 12/12 ASSUMEs hold; mutants detected |

## Verdicts for changed actions

| Action | Verdict and source evidence |
|---|---|
| StartElection | **Conforms.** New leader data uses the effective membership as quorum set, with every progress value None (`raft_state.rs:116-118`). The single-node fast path uses `is_vote_granted` (`engine_impl.rs:101-131`). The guard `role ∈ {follower,candidate}` is unchanged and correct. |
| GrantVote | **Conforms for the update.** The `leaderState[candidate]` guard matches `engine_impl.rs:177-180`. The quorum is counted on `progressConfig` (`leader.rs:50-53`). The voter's leader data is cleared (`engine_impl.rs:897`). The term/voteFor guard has the pre-existing gap D1. |
| LeaderAppendEntries | **Conforms.** The order is update_progress(prev) → update_effective_membership → update_progress(last) (`engine_impl.rs:272-288`). Commit happens only with leader data, and promotion goes through `update_committed`. Probes la_* pass. Its comment's citation `core/client.rs` is a D6 slip. |
| ClientAppend / ProposeMembership | **Guards conform.** `has_pending_config` is at `admin.rs:137-141`. The free choice of `AllowedConfigs` and the missing blank entry (D3) are over-approximations that predate this update. |
| SendAppendEntries | **Conforms.** Entries are captured at send time. Using the progress row as `prev` is a benign abstraction (the row lags the stream cursor; D6 comment). |
| DeliverAppendEntries | **Conforms.** Prev check, first conflict, truncation with membership revert, last two memberships, capped commit, and promotion only on advance (`engine_impl.rs:323-389, 428-488, 676-751`). The V0-defect repairs are code-backed. The `m.term >= currentTerm` guard has gap D1. |
| RejectAppendConflict | **Conforms.** Truncate at prev, revert membership, clear leader data. Gap D1 on the guard. |
| HandleUpdateMatched | **Conforms.** The skip when `matched <= committed` and the delegation to `update_progress` match. The monotonic guard has gap D2. |
| UpdateProgressF / UpdateEffectiveMembershipF / UpdateCommittedF / CalcServerState / GreatestQuorumValue / UpgradeRow | **Conform** (probes, ASSUMEs, mutants). VecProgress's incremental commit equals the greatest quorum value when values only grow. The term-only current-leader check is valid only under D1. |
| HandleVoteResp, ProgressUpdateValue, FollowerCommitEntries (trace-only) | **Conform on reading.** Not exercised: no trace files exist in the workspace. |
| PromoteCommittedMembership (removed) | **Removal is correct.** Unconditional promotion no longer exists in the new code. |
| Crash / Recover | **Conform for the update.** Restart starts with leader None (`raft_core.rs:177-205`). Gap D4 is pre-existing. |
| Frame-only actions, Init | **Unchanged semantics** (consistent). |

## Concrete differences

None of these was repaired. "Behavioral" means the model's possible runs differ from the code's.

- **D1 (behavioral, pre-existing in both specs).** Vote and LeaderId order are reduced to term only; the code orders by (term, node_id, committed) (`vote.rs:8`, `engine_impl.rs:862`; leader check at `:634`).
  - The model accepts a same-term append from a lower-id leader, which the code rejects.
  - The model forbids a second same-term vote for a higher-id candidate, which the code allows. So the code can have two leaders in one term; the model cannot.
  - Not repaired because the update didn't introduce it, and fixing it means breaking SYMMETRY, adding node ids to LogIds, and it would falsify ElectionSafety.
- **D2 (behavioral, environment).** The ack monotonic guard checks the Engine progress row, not `ReplicationState.matched` (`replication.rs:122`). This is a superset only: it admits reordered stale acks that the code's single in-order stream never produces.
- **D3.** The blank entry at leader start is not modeled (`leader_state.rs:90-91`). This is an over-approximation. It matters more now, because the leader's own progress moves only on its own appends.
- **D4.** Crash keeps the committed membership. On restart the code rebuilds it from the log and state machine (`storage/helper.rs:102-130`), so it may be older.
- **D5 (outside the model's scope).** Several RaftCore paths change the vote, role or membership without clearing or upgrading Engine leader data:
  - leader step-down after a uniform config without itself is committed (`admin.rs:303-312`);
  - `handle_revert_to_follower` (`replication.rs:79-90`);
  - `install_snapshot` (`install_snapshot.rs:49-55, 240, 266`);
  - `set_target_state` itself (`raft_core.rs:357-367`).

  So `LeaderProgressConfigCurrent` and the commit gating are only established within MC scope. This is recorded as a code observation for later, not a bug claim.
- **D6 (documentation only).**
  - The comment citing `core/client.rs` should point to `admin.rs:258-273`, called from `leader_state.rs:91,151`.
  - `first_conflicting_index` is cited as `:337-346`; the call is at `:348` and the definition at `:814-834`.
  - "Engine-side copy of the cursor" is imprecise: the row lags the cursor.
  - `spec/changelog.md` and `spec/invariant-evidence.json` are referenced but missing.

## Invariant issues recorded for later (not edited)

- **ElectionSafety** holds only because of D1. Its evidence cites deleted code (`engine_impl.rs:214 is_granted_by`, `leader.rs:41`).
- **CommitWithinLocalLog and CommittedLogAgreement** watch lists name deleted functions (`fast_commit`, `calc_commit_log_id`, `get_match_log_ids`).
- **OneOutstandingMembership** cites old line numbers; the logic now lives in `raft_state.rs:122-136`.
- **MembershipOrder**'s watch list should follow the move to `update_progress` / `update_committed`.
- **LeaderProgressConfigCurrent** is MC-scope only (see D5).
- **CommitWitnessSound_new** replaces the matched-row clause with a clause about the supporters' logs. That intent needs confirming.

## Limitations and next actions

1. **No exhaustive update-property run.** All Update_* and hunt_u* configs, including six reduced-bound variants, hit the 180 s limit at around 1–2.4M states. Next: bound `SendAppendEntries`, or add a send counter, and use a distributed or longer budget.
2. **No trace validation.** `Trace.tla` expects `../traces/*.ndjson`, which isn't present, and the code can't be built here to produce traces. HandleVoteResp, ProgressUpdateValue and FollowerCommitEntries were checked by reading only. Next: generate Engine traces from the new unit tests where a build is possible.
3. **Probes cover only what the model can express.** They don't cover learner sets, command lists, metrics flags or multi-membership batches.
4. **D1 is the most consequential open item.** Next: model `Vote` and `LeaderId` with a total order on node ids (dropping SYMMETRY), then re-examine ElectionSafety at the invariant stage.
5. **D3–D5:** add the blank entry at leader start, restart-time membership reconstruction, and the step-down and revert-to-follower paths, which would test whether leader data is cleared there.
6. **D6:** fix the citations and comments when the spec is next revised, and restore the missing changelog and evidence files.

## Files

- **`out/results.json`** — differences, action verdicts, probes, invariant issues, and all 63 runs with commands and durations.
- **`out/probes/`** — `Probe.tla`, the probe cfgs, and the reduced-bound cfgs in `cfg/`.
- **`out/runs/`** — TLC logs and `index.txt`. `ttrace/` holds the TLC trace-explorer files, moved out of `new/spec` so the baseline is byte-identical.
- **`scripts/`** — `run_tlc.sh`, `run_probes.sh`, `make_results.py`.
