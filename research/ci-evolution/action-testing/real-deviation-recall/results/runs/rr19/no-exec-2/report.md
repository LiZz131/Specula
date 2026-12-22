# raft-rs update test: removed leader steps down in `post_conf_change`

**Verdict: the provisional `new/spec` does not faithfully model `new/source`.** Its new `ApplyConfChange` is dead: the guard can never be true, so the action never fires. The voter test and the step-down effects are also wrong. Separately, in `new/spec` (and in `old/spec`) no multi-node leader is reachable at all, so no Leader-guarded action can fire. The repaired copy in `out/repaired-spec/base.tla` matches the source on every surface checked. This is a developmental pilot: bounded, 2-server, and not a conformance claim.

## Source change
`src/raft.rs:2719-2727` (`post_conf_change`): when `!voters.contains(id) && state == Leader`, the node now calls `become_follower(self.term, INVALID_ID)` before the early `return cs`. Before the change it only returned. A regression test, `test_bug_removed_leader_does_not_step_down`, was added. Spec change: the placeholder `ApplyConfChange` (`UNCHANGED vars`, not in `Next`) became a step-down action, and it was added to `Next`.

## Method
1. Read both diffs and the surrounding source:
   - `post_conf_change` and `apply_conf_change` (raft.rs:2714-2811)
   - `become_follower` and `reset` (raft.rs:1008-1037, 1148-1168)
   - `JointConfig::contains` (quorum/joint.rs:88-90)
   - `Progress::reset` (tracker/progress.rs:82-91)
   - `poll` (raft.rs:2252-2283)
   - `maybe_append` and `find_conflict` (raft_log.rs:195-292)
2. Built spec variants with `scripts/build_variants.sh`, all derived from `new/spec` (which is untouched; sha256 matches `out/tlc/baseline`):
   - `baseline`: `new/spec` verbatim.
   - `old_baseline`: `old/spec` verbatim.
   - `elect_only`: P1 repair only.
   - `baseline_elect`: P1 + P2 repairs, provisional `ApplyConfChange` (isolates the changed action).
   - `repaired`: the same as `out/repaired-spec`.
   - `mutant_configonly`: repaired, but with the provisional `config[i]` voter test.
   - `mutant_effectsonly`: repaired guard, provisional effects.
3. Ran TLC with `out/tlc/MC.tla`, which adds a state constraint plus probe invariants. A probe violation is a witness trace, not a protocol bug. Bounds: `Server={s1,s2}`, `MaxTerm=1`, `MaxLog=3`, `MaxMsgs=2`. The `t_*` runs use `MaxMsgs=1` plus symmetry so they finish exhaustively. Every run used ≤180 s, 4 workers and 2 GB heap; 25 runs took 1953 s in total. All commands and durations are in `results.json`.

## Differences found and repaired

| ID | Where | Defect | Source evidence | TLC evidence | Repair |
|---|---|---|---|---|---|
| D1 | `ApplyConfChange` guard `\E idx ≤ commitIndex: ConfigEntry /\ (idx > pendingConfIndex \/ pendingConfIndex = 0)` | Can never be true: every ConfigEntry in a leader's log sits at an index ≤ `pendingConfIndex`, so the action is dead | `apply_conf_change` → `post_conf_change` runs on applying the removing entry itself, with no "later than pending" condition (raft.rs:2799-2811) | `baseline_elect`: lemma `L_LeaderConfBelowPending` holds and `P_ApplyNeverEnabled` holds (2,739,728 states, exhaustive), even though the removed-leader state is reachable (`t_probe_removed` witness) | `pendingConfIndex>0 /\ pendingConfIndex ≤ commitIndex /\ log[pendingConfIndex].type = ConfigEntry`. `commitIndex` stands in for the applied index, as `AutoLeaveJoint` already does |
| D2 | guard `i \notin config[i]` | Tests only the incoming half; the source's `is_voter` covers incoming **or** outgoing | raft.rs:2718; joint.rs:88-90 | `mutant_configonly` violates `P_JointNoStepDown` (s1 Leader, `config={s2}`, `newConfig={s1,s2}`, enter-joint committed → steps down; the source would not). `repaired` holds exhaustively | `i \notin AllVoters(i)` |
| D3 | `UNCHANGED configVars` | Keeps `pendingConfIndex`, but `reset()` sets `pending_conf_index = 0` | raft.rs:1149-1150, 1019 | `mutant_effectsonly` violates `A_StepDownMatchesReset` (post-state `pendingConfIndex[s1]=3`). `repaired` holds exhaustively | Effects replaced by `BecomeFollower(i, currentTerm[i], Nil)` |
| P1 | `BecomeLeader` / `HandleRequestVoteResponse` / `Next` (**pre-existing, also in old/spec**) | The quorum guard reads the unprimed `votesGranted`, so the winning vote is never counted and no multi-node leader is ever reachable. The standalone `Next` disjunct also leaves `messages` and `candidateVars` unconstrained | `poll` records the vote, tallies, then calls `become_leader` (raft.rs:2253-2275) | `old_baseline` and `baseline` `t_noleader` hold (no Leader is ever reachable); `baseline_elect` produces a Leader | Split into `BecomeLeaderCore` (called after checking `HasQuorum(votesGranted')`) and `BecomeLeader == HasQuorum(..)=TRUE /\ BecomeLeaderCore`. The `Next` disjunct adds `UNCHANGED <<messages, candidateVars>>`. The `=TRUE` avoids a TLC branching artifact on the `\/` inside `HasQuorum` |
| P2 | `HandleAppendEntriesRequest` success branch (**pre-existing**) | Always truncates to `prev` and re-appends. A reordered shorter append drops matching entries, leaving `persisted > Len(log)`, and `Crash` then fails in `SubSeq` | `maybe_append`: no conflict means no change; a conflict at `c` means append `ents[c..]` and set `persisted = min(persisted, c-1)` (raft_log.rs:262-292, 195-211) | `elect_only` violates `PersistedBoundInv` (`persisted[s2]=2`, `Len(log[s2])=1`) | `find_conflict` / `maybe_append` semantics |

I repaired P1 and P2 even though they sit outside the update. Without them the changed action cannot be exercised at all. They are labelled `PRE-EXISTING REPAIR` in the spec; `out/repaired-spec/base.tla.diff` shows every change.

## Verdicts for the rest of the changed action
- **Already correct:**
  - `state[i] = Leader` (raft.rs:2720).
  - Effects: `state' = Follower`; `leaderId' = Nil`.
  - Term and vote unchanged: same-term `reset` keeps the vote (raft.rs:1009-1012).
  - `votesGranted` and `preVotesGranted` cleared (`reset_votes`).
  - `transferTarget = Nil` (`abort_leader_transfer`).
  - Read state reset (`ReadOnly::new`).
  - `leaseValid = FALSE`.
  - `recentlyActive = {}` (progress.rs:89).
  - No messages sent, and log, commit, persist, config and priority all unchanged: the early return skips commit, broadcast, read-index and transfer handling.
  - Adding the action to `Next` is right.
- **Accepted simplification:** `nextIndex`/`matchIndex` stay stale even though `reset` reinitialises progress. This is inherited from `BecomeFollower`; the values are unused off-leader and reset by `BecomeLeader`.
- **Comment:** partly right. "Removed" has to mean outside both joint halves, demotion is not modelled, and "committed" stands in for "applied". I rewrote it with source references.
- **Out of model:** `max_apply_unpersisted_log_limit = 0` (raft.rs:1162). There is no applied-state variable.
- **NEEDS_FULL_REMODEL:** not needed for this step-down, because the leader's own config is already in the model.

## Invariant issues (recorded only; invariants not edited)
- Every Leader-dependent invariant is **vacuously true** in `old/spec` and `new/spec` because of P1, so any earlier "pass" results mean nothing.
- `PersistedBoundInv` fails once leaders exist and P2 is unrepaired.
- No invariant captures the new obligation that a removed leader stops being leader once its removal is applied. Stating it needs an applied index or a fairness/liveness formulation.
- Bounded safety smoke runs on `baseline_elect` and `repaired` hit the 180 s cap with no violation, so coverage is partial.

## Limitations and next steps
1. **Small bounds.** Everything ran with 2 servers, term ≤ 1, log ≤ 3, ≤ 2 messages in flight. "Holds" means exhaustive at `MaxMsgs=1` only. Next: re-run the `t_probe_joint` and `t_effects` probes with 3 servers or `MaxTerm=2`, using simulation mode or a longer budget.
2. **Config is not replicated to followers.** After the step-down, s2 keeps `config={s1,s2}`, so the source's purpose ("remaining voters can elect a new leader") cannot be modelled. Next: add a per-server applied config (a full remodel) before checking liveness.
3. **Promotability uses `config[i]` instead of incoming ∪ outgoing** in `Timeout` and `HandleTimeoutNowRequest`. This is pre-existing and was not repaired. Next: fix it in a separate pass and use `AllVoters`.
4. **Not modelled:** simple (single-step) removal, learner demotion, and the snapshot-restore and init calls of `post_conf_change` (raft.rs:371, 2681). Next: model these if they become in scope.
5. **P1 and P2 make the repaired spec's reachable state space much larger than the baseline's.** Next: run a full-protocol campaign on the repaired spec before trusting the other actions and invariants.
6. **Evidence limits.** The source was read, not executed. The upstream regression test was not run. I made no claim of independent bug discovery.

## Artifacts
- `out/repaired-spec/base.tla` (+ `.diff`)
- `out/results.json`
- `out/tlc/` (variants, `MC.tla`, cfgs, `run.sh`, `runs.tsv`, `logs/`)
- `scripts/` (`build_variants.sh` and patch scripts)
