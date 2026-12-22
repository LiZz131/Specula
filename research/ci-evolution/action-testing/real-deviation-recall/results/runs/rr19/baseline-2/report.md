# raft-rs update test: removed leader steps down in `post_conf_change`

**Verdict: the provisional new spec does NOT faithfully model new/source.** Its new
`ApplyConfChange` can never be enabled, so the model still behaves like the *old*
code: a removed leader stays leader and keeps heartbeating. It also has two
guard/effect errors that would show up once it could fire. A minimal repair is in
`out/repaired-spec/base.tla`, which differs from `new/spec/base.tla` in this one
action only. `new/spec` is left unchanged as the baseline, and no invariants were edited.

## Source change (update.patch)
`src/raft.rs` `post_conf_change` (new lines 2713-2727): if
`!prs.conf().voters.contains(id) && state == Leader`, the code now calls
`become_follower(self.term, INVALID_ID)` and returns. The old code returned while
still leader (TODO comments). `voters` is a `JointConfig`, and `contains` checks
incoming || outgoing (`src/quorum/joint.rs:88-90`). `become_follower` → `reset(term)`
(`raft.rs:1008-1037`, `1148-1168`) does the following. With the same term it keeps
the vote. It sets leader_id=INVALID, calls `abort_leader_transfer`, `reset_votes`,
sets `pending_conf_index = 0`, replaces `read_only` with a new one, and calls
`Progress::reset` (matched=0, recent_active=false) for each peer. It then sets
state=Follower. The upstream test `test_bug_removed_leader_does_not_step_down` was
also added.

## Methods
1. **Diffs read:** update.patch and the old→new spec diff. The changed surface is
   `ApplyConfChange` (from a no-op placeholder to a step-down) plus its new disjunct in
   `Next`. I also read the surrounding model surfaces: `Reset`, `BecomeFollower`,
   `ProposeConfChange`, `AutoLeaveJoint`, election handlers, and `Init`/`Next`.
2. **Source conformance probes:** I added a test-only file,
   `harness/tests/conformance_post_conf_change.rs` (copy in `out/tests/`), to both trees:
   - C1: the exact post-state after a leader removes itself.
   - C2: a leader that is only in the outgoing joint set does not step down until leave-joint.
   - C3: a removed follower keeps its role.
   - C4: no heartbeats after step-down.

   Results: new/source passes 4/4. old/source fails C1, C2 and C4 and passes C3,
   which shows the probes detect the change. The upstream regression test passes on new.
3. **TLC (bounded, each run ≤180 s, 4 workers, 2 GB heap):** `out/tlc/MC.tla` per
   variant has a state constraint (2 servers, term≤1, log≤3, ≤3 messages in flight)
   and these probes:
   - `ApplyNeverEnabled`: is `ApplyConfChange` ever enabled?
   - `NoCommittedSelfRemoval`: can the source precondition be reached (leader not a voter, its removal entry committed)?
   - `NoApplyStep`: is `ApplyConfChange` ever taken?
   - `StepDownMatchesSource`: does the post-state match C1?
   - `NoStepDownInJoint`: matches C2.
   - Existing safety/structural invariants.

   I also built an isolation mutant (`mutant_G1_H`) that fixes only the first guard,
   so the other two defects can be tested separately.
4. **Harness overlay (`*_H`, test-only, not a proposed repair):** without it, no
   multi-server leader is reachable in old, new or repaired spec (see pre-existing
   issue P1 below). The `_H` copies remove `BecomeLeader`'s unprimed quorum guard
   (the only caller already checks the primed quorum) and drop the standalone
   `BecomeLeader(i)` disjunct from `Next`. They also prune states where
   `persisted`/`commitIndex` > `Len(log)` (pre-existing issue P2). The overlay is
   applied the same way to baseline, repaired and mutant.

## Verdicts for every changed model item (`new/spec` `ApplyConfChange`, base.tla:997-1015)
| Item | Verdict | Source evidence |
|---|---|---|
| Header comment "removed leader steps down as soon as the committed configuration is applied (post_conf_change)" | Correct in intent, incomplete: it omits demotion, the joint/outgoing nuance and line references | raft.rs:2719-2724 |
| Guard `\E idx \in 1..commitIndex[i]: log[i][idx].type=ConfigEntry /\ (idx > pendingConfIndex[i] \/ pendingConfIndex[i]=0)` (inherited from the old placeholder, but it now gates behaviour) | **WRONG: never satisfiable** (D1) | step-down happens when the committed conf entry is applied: raft.rs:2799-2811 → 2713-2725 |
| Guard `state[i] = Leader` | Correct | raft.rs:2720 |
| Guard `i \notin config[i]` | **WRONG: ignores the outgoing set** (D2) | raft.rs:2718 `voters.contains`; joint.rs:88-90; probe C2 |
| `state'=Follower`, `leaderId'=Nil` | Correct | raft.rs:1150-1153 (INVALID_ID) |
| `currentTerm`, `votedFor` unchanged | Correct | `become_follower(self.term, …)`; reset keeps vote when term unchanged (raft.rs:1009-1012); C1 |
| `votesGranted`/`preVotesGranted` := {} | Correct | `prs.reset_votes()` raft.rs:1019 |
| `transferTarget'=Nil` | Correct | `abort_leader_transfer()` raft.rs:1017; C1 |
| `readRequestPending'=FALSE`, `readIndex'=0`, `leaseValid'=FALSE` | Correct (follows model convention) | `read_only = ReadOnly::new` raft.rs:1022; C1 |
| `recentlyActive'={}` | Correct | `Progress::reset` sets recent_active=false (progress.rs:82-89) |
| `pendingConfIndex` UNCHANGED (inside `configVars`) | **WRONG** (D3) | reset sets `pending_conf_index = 0` (raft.rs:1021); C1 |
| `leaderVars` UNCHANGED (simplification) | Acceptable: same convention as `BecomeFollower` ("stale but harmless"). Source resets progress, but a follower never reads it | raft.rs:1027-1036 |
| `logVars`, `messages`, `persisted`, `priority`, `config`, `newConfig` unchanged | Correct: no append, no message (C1 msgs_delta=0, C4); config already installed | raft.rs:1148-1168 |
| `Next` gains `\/ ApplyConfChange(i)` | Correct and required | the transition exists in source |
| Old comment `Reference: raft.rs:2805-2817` and placeholder comment removed | Fine | — |
| Implicit simplification: config takes effect at proposal (`ProposeConfChange`/`AutoLeaveJoint`), commitIndex stands in for applied index | Pre-existing and reused by the repair (same as `AutoLeaveJoint`). No new dimension needed, so no `NEEDS_FULL_REMODEL` | raft.rs:984-1004 convention |

## Concrete differences and repairs
**D1 — the step-down is unreachable (dead action).** A leader's `pendingConfIndex` is
set to `Len(log)` when it becomes leader, and to the new entry's index whenever it
appends a conf entry (`ProposeConfChange`, `AutoLeaveJoint`). A leader can't receive
entries in its own term, and leaving the Leader role is the only other way these
values change. So, by induction, every ConfigEntry in a leader's log is at index
≤ `pendingConfIndex` > 0, and the guard can't hold.

TLC: baseline_H reaches the source precondition at depth 13 (`NoCommittedSelfRemoval`
violated in 8.3 s). Baseline `ApplyNeverEnabled` finished all BFS levels ≤15
(6.4M distinct states) without the action ever being enabled, so the depth-13 state
was checked too. In that state baseline s1 stays Leader with config {s2} and
`SendHeartbeat` is still enabled, which is the old-source defect that probe C4 shows.

Repair: the guard becomes
`pendingConfIndex[i] > 0 /\ pendingConfIndex[i] <= commitIndex[i] /\ log[i][pendingConfIndex[i]].type = ConfigEntry`.
Result: repaired_H `ApplyNeverEnabled` and `NoApplyStep` are violated, i.e. the
action is reachable. The witness is a 14-state trace that ends in
`ApplyConfChange(s1)`.

**D2 — steps down while still in the outgoing joint set.** Repair: `i \notin AllVoters(i)`.
Evidence: source C2 (passes on new). `mutant_G1_H` violates `NoStepDownInJoint` in
2.5 s: s1 steps down with incoming {s2} and outgoing {s1,s2}. With the repaired guard
there was no violation in 180 s (levels ≤15).

**D3 — `pendingConfIndex` not reset.** Repair: the body is now
`BecomeFollower(i, currentTerm[i], Nil)`, which reuses the model's own `Reset` and
matches `become_follower`. Evidence: C1 (pci=0). `mutant_G1_H` violates
`StepDownMatchesSource` with pci'=2. repaired_H showed no violation of that property,
or of ElectionSafety, LogMatching, SinglePendingConfInv, LeaderOnlyFieldsInv or
VotedForConsistencyInv, within 180 s (levels ≤15, which include the depth-14 step-down).

None of these repairs puts an implementation bug into the model. The new code's
behaviour (step down on removal) is the intended fix.

## Pre-existing issues (same text in old/spec and new/spec; recorded, not repaired)
- **P1:** `BecomeLeader` guards on the unprimed `HasQuorum(i, votesGranted[i])`, but
  `HandleRequestVoteResponse` only calls it when the primed set reaches quorum. With
  ≥2 servers no leader is ever reachable (M1_NoLeader holds at every bound tried).
  The standalone `BecomeLeader(i)` in `Next` leaves `messages`/`votesGranted`/`preVotesGranted`
  unspecified (TLC error with 1 server). Because of this, every leader-dependent
  action is vacuous in unpatched checks.
- **P2:** `HandleAppendEntriesRequest` builds the log as `SubSeq(log,1,prev) \o entries`.
  A reordered, shorter AppendEntries therefore truncates a matching suffix, which
  `raft_log::maybe_append` doesn't do: it truncates only at the first conflict.
  `persisted` and `commitIndex` can then exceed `Len(log)` (PersistedBoundInv
  violated; `Crash` hits SubSeq out of range).
- **P3:** followers never adopt config entries (`config` changes only on the
  proposing leader), and `Timeout`/`ClientRequest` check `config` rather than
  `AllVoters` or the progress map. These affect what removed or demoted nodes can do.
- **Invariant notes for a later stage (not edited):** PersistedBoundInv and
  CommitIndexBoundInv are violated because of P2. That is a model defect, not an
  invariant defect. `SinglePendingConfInv`'s body (`pci ≤ len`) does not match its
  name. No invariant mentions removed-leader step-down or liveness of a new election
  afterwards.

## Limitations (actionable)
1. TLC evidence is bounded (2 servers, term≤1, log≤3, ≤3 messages) and partly relies
   on the test overlay. Several runs hit the 180 s cap: they cover levels ≤15–18,
   not the full state space. Random simulation never reached the removal state, so
   it is not evidence either way. *Next:* fix P1/P2 in a separate pass, then re-run
   with 3 servers and symmetry.
2. The D1 unreachability claim rests on the inductive argument above plus bounded
   BFS. It has not been machine-proved. *Next:* check the auxiliary invariant
   "leader ConfigEntries ≤ pendingConfIndex" (or prove it with TLAPS).
3. Only the removed-leader branch of `post_conf_change` is modeled. These parts are
   absent from the spec in both versions: maybe_commit/bcast after a conf change,
   read-only quorum re-evaluation, and aborting a transfer whose target was removed.
4. Apply is approximated by commit, and config is installed at proposal. Because of
   that, the model cannot express a step-down that lags commit because the
   application delays `apply_conf_change`. It can only omit the step-down, since the
   action is not fair. Demotion to learner isn't representable (no learners).
5. The source probes cover single-node unit paths: the C1–C4 hand-built scenarios
   and the upstream test. There is no trace-level conformance between TLC traces and Rust.
6. This is a developmental pilot. The real behaviour change in the code was already
   documented upstream, so this is not an independent bug discovery.
