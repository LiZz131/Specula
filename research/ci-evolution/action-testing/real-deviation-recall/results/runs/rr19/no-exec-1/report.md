# raft-rs old→new update: spec conformance pilot

**Verdict:** the provisional `new/spec/base.tla` does **not** faithfully model the update. The changed action `ApplyConfChange` has three source-backed errors: a guard that can never be true, a wrong voter-set test, and a missed state reset. All three are repaired in `out/repaired-spec/base.tla`, where only `ApplyConfChange` changed and no invariant was touched. Two older modeling defects, present in the old spec as well, make every leader-only action unreachable unless the model is patched. They are recorded below, not repaired. This is a developmental pilot, not a claim of independent bug discovery or general conformance.

## Update under test
- **Source:** in `src/raft.rs:2719-2726` (`post_conf_change`), a leader that is no longer a voter now calls `become_follower(self.term, INVALID_ID)`. Before, it only set `promotable=false` and stayed leader. The new test `test_bug_removed_leader_does_not_step_down` (`harness/tests/integration_cases/test_raft.rs:5911-5971`) covers this.
- **Spec:** `ApplyConfChange` was a placeholder (`UNCHANGED vars`) and was not in `Next`. It now steps down a leader with `i \notin config[i]`, and is added to `Next`.

## Method
1. I read the source diff and the spec diff, and traced the whole call chain: `RawNode::apply_conf_change` (`raw_node.rs:406`) → `Raft::apply_conf_change` (2799-2811) → `post_conf_change` (2714) → `become_follower` (1148) → `reset` (1008-1037). I also read `JointConfig::contains` (`quorum/joint.rs:88-90`), `Progress::reset`, the `commit_apply` auto-leave logic, and `maybe_append`/`find_conflict`.
2. I ran TLC (2026.12.11) with the harness `out/tlc/mc/MC.tla`, which extends `base` and adds test-only probe invariants and action properties. Bounds: `Server={s1,s2}`, term ≤ 2, log ≤ 3, ≤ 2 messages in flight. Each run was capped at 180 s, 4 workers, 2 GB heap. The spec under test is chosen with `-DTLA-Library`.
3. To isolate each fix I built two test-only variants (`out/tlc/variants/r1`: fix R1 only; `r12`: fixes R1+R2). TLC must show each finding failing before its fix and passing after.
4. Because the raw specs can never elect a leader (P1), I applied the same test-only patch "E" to the baseline, the old spec, both variants and the repaired spec (`out/tlc/E/*`). E checks the vote quorum on the post-vote set and uses `find_conflict` append semantics (P2). E touches no part of `ApplyConfChange`.

## Differences found and repairs
| ID | What the baseline does | What the source does | TLC evidence | Repair |
|---|---|---|---|---|
| **D1** guard / apply eligibility (high) | Needs a committed ConfigEntry at an index **greater than** `pendingConfIndex` (or `pendingConfIndex = 0`). For a leader, `pendingConfIndex` *is* the index of its newest config entry (`ProposeConfChange`, `AutoLeaveJoint`; raft.rs:1002, 2118), and it is > 0 whenever the leader is outside its config. So the guard is never true and the action is dead. | `post_conf_change` runs when the application applies the conf entry, i.e. at that entry's index ≤ applied ≤ committed. | `E_baseline_witness`: TLC reaches a leader outside `AllVoters` whose conf entry is committed (source steps down here). `E_baseline_dead`: `NeverStepDownEnabled` still holds after 180 s (~9.0M distinct states, depth 18), so the action is never enabled. `E_r1_dead`, `E_repaired_dead`: enabled. | **R1:** `pendingConfIndex[i] > 0 /\ pendingConfIndex[i] <= commitIndex[i] /\ log[i][pendingConfIndex[i]].type = ConfigEntry`. Commit stands in for apply, as `AutoLeaveJoint` already does. |
| **D2** guard / joint membership (medium; hidden by D1 in the baseline) | `i \notin config[i]` checks the incoming voter set only. | `voters.contains(id)` on `JointConfig` checks incoming ∪ outgoing (raft.rs:2719, tracker.rs:36, joint.rs:88-90). A leader in the outgoing set stays leader and auto-leaves the joint config (raft.rs:984-1003). | `E_r1_joint`: leader `s1` with config `{s2}` and outgoing `{s1,s2}` (enter-joint committed) steps down, after which the joint config is never left. `E_r12_joint`, `E_repaired_joint`: no violation within 180 s. | **R2:** `i \notin AllVoters(i)` |
| **D3** effect (low; no current invariant observes it) | `UNCHANGED configVars`, so `pendingConfIndex` is kept. | `become_follower` → `reset` sets `pending_conf_index = 0` (raft.rs:1022). | `E_r1_effects`, `E_r12_effects`: `StepDownResetsPending` violated. `E_repaired_effects`: no violation within 180 s. | **R3:** effects are now `BecomeFollower(i, currentTerm[i], Nil)`, the model's existing abstraction of `become_follower`/`reset`. |

In the repaired spec, TLC's step-down trace runs: elect → `ProposeConfChange` removing self (enter joint) → commit → `AutoLeaveJoint` → leave entry committed → `ApplyConfChange` enabled. This is the joint-config version of the new source test.

## Verdicts on the changed action's other guards, effects and comments
- **Correct:**
  - `state[i] = Leader` (raft.rs:2721).
  - `state'=Follower`, `leaderId'=Nil`.
  - `currentTerm`/`votedFor` unchanged: `become_follower(self.term)` keeps the vote when the term doesn't change. The *old* source comment said "stepping down into the next term"; the new code does not do that, and the spec agrees with the code.
  - votes cleared (`reset_votes`), transfer aborted, ReadIndex state dropped (`ReadOnly::new`), `leaseValid`/`recentlyActive` cleared (`Progress::reset` clears `recent_active`).
  - Messages unchanged: no new messages, and queued messages are not dropped.
  - Log, commit, persisted and config unchanged.
  - After step-down, heartbeats stop (`SendHeartbeat` requires Leader) and the node cannot campaign (`Timeout`/`TimeoutNow` require `i \in config[i]`, which mirrors `promotable=false`).
- **`Next` disjunct:** correct. The application may call `apply_conf_change` at any time after commit, so a nondeterministic per-server action fits.
- **Accepted simplifications:**
  - `nextIndex`/`matchIndex` are not reset on step-down (the source does reset progress). This follows the existing `BecomeFollower` convention, and only leader-guarded actions read these values.
  - Not modeled: election timers, `pending_request_snapshot`, `max_apply_unpersisted_log_limit = 0`. These are in `become_follower` already and were not introduced by the update; the model has no timer or apply dimension. This is not a `NEEDS_FULL_REMODEL` case.
- **Comments:**
  - "a removed leader steps down as soon as the committed configuration is applied": the intent is right but the code didn't match it. Reworded to "no longer a voter (removed or demoted)".
  - The deleted reference `raft.rs:2805-2817` was stale. It is restored with the right lines (2799-2811 and 2714-2726).
  - The header comment near line 95 has the same stale line numbers. Cosmetic; left as is.

## Older defects outside the update (recorded, not repaired)
- **P1 — no leader is ever elected with ≥ 2 servers** (old, new and repaired raw specs):
  - `HandleRequestVoteResponse` conjoins `BecomeLeader(i)`, whose guard `HasQuorum(i, votesGranted[i])` reads the vote set from *before* the winning vote. In the source, `poll` counts the vote first, then `become_leader` runs (raft.rs:2269-2276).
  - The standalone `BecomeLeader(i)` in `Next` never specifies `messages'`.
  - TLC: `NoLeader` holds in complete bounded runs with 2 and 3 servers, while candidates are reachable.
  - Consequence: every leader-only action is unreachable, and every leader-related invariant holds vacuously.
- **P2 — appends can wrongly truncate the log:**
  - The `HandleAppendEntriesRequest` success path uses `prefix \o entries`, which cuts off a longer matching log when a stale append arrives late. `maybe_append`/`find_conflict` (raft_log.rs:195-211, 262-291) truncate only from the first conflict.
  - This leaves `persisted > Len(log)`, and `Crash`'s `SubSeq` then fails (11-step trace in the E-v1 logs).
- **P3 — campaign guard ignores the outgoing set:** `Timeout`/`HandleTimeoutNowRequest` check `i \in config[i]`, but the source's `promotable` uses incoming ∪ outgoing.

## Invariant issues for a later stage (no invariants edited)
- No invariant catches a dead action or a removed leader that never steps down. Needed: a reachability/enabledness probe suite, plus a liveness property (with weak fairness on `ApplyConfChange`, a non-voter leader whose conf entry is committed eventually steps down).
- `SinglePendingConfInv`'s name doesn't match its predicate (it checks `pendingConfIndex <= LastLogIndex`).
- With harness E, the standard and structural invariants show no violation within 180 s for both the baseline and the repaired spec. Without E, all three raw specs pass, but vacuously.

## Limitations and next steps
1. **Run the base invariants on a non-vacuous spec.** Fix P1 and P2 in the model; harness E is a ready test-only template. Without that, any base-invariant run on the raw specs proves nothing.
2. **Bounds are small.** Two servers, term ≤ 2, log ≤ 3, ≤ 2 messages. The `joint`/`effects`/`safety` "passes" are bounded and stopped at 180 s, so they are not exhaustive. Rerun with 3 servers and symmetry once P1 is fixed.
3. **Config is adopted at proposal time and every change is joint.** The source changes config on apply, and simple changes are possible (the new test uses a simple `remove_node`). So the simple-removal step-down path, and commit of the leave entry under the joint quorum, are not covered.
4. **Only the removed-leader branch of `post_conf_change` is modeled.** Not modeled: followers adopting config, `maybe_commit`/probing after a config change, aborting a transfer to a removed transferee, and quorum re-evaluation for pending reads.
5. **No apply dimension.** Commit stands in for apply.
6. **Evidence is code reading plus model checking only.** The source was not compiled or run, and source line references are to the given snapshots.

## Artifacts
- `out/repaired-spec/base.tla`: proposed repair.
- `out/results.json`: differences, repairs, evidence, durations and commands.
- `out/tlc/`: `mc/` (MC.tla and cfgs), `variants/`, `E/`, `logs/`, `runs.json`, `run.sh`.
- Totals: 46 TLC runs, ~1534 s of TLC time. Rerun any check with `out/tlc/run.sh <label> <specdir> <cfg>`.
