# raft-rs update audit: removed leader steps down in `post_conf_change`

## Scope and inputs
- Source change (`update.patch`): `post_conf_change` (new/source/src/raft.rs:2713-2726) now calls
  `become_follower(self.term, INVALID_ID)` when `!is_voter && state == Leader`. The old code returned without
  stepping down. A regression test `test_bug_removed_leader_does_not_step_down` was added.
- Spec change (old/spec → new/spec): the `ApplyConfChange(i)` placeholder (`UNCHANGED vars`) now steps the leader
  down when `i \notin config[i]`, and `ApplyConfChange(i)` is added to `Next`. Nothing else changed.
- Baseline new/spec was left untouched. Repairs are in `out/repaired-spec/base.tla`. No invariants were edited.

## Methods
1. Read both diffs, plus the code `ApplyConfChange` is meant to model: `post_conf_change`, `reset`,
   `become_follower`, `Progress::reset`, `JointConfig::contains`, `poll`/`campaign`, and `maybe_append`/`find_conflict`.
2. Boundary tests in Rust: `out/tests/model_boundary.rs`, copied as a new test target to
   `{old,new}/source/harness/tests/model_boundary.rs`. Nothing else in the sources was modified. Five tests:
   - step-down effects
   - joint config (outgoing-only member)
   - leader still a voter
   - follower removed
   - removal committed but not yet applied

   Results: new/source 5/5 pass. old/source 3/5 fail: `mb_step_down_effects`, `mb_joint_…`, `mb_committed_…`
   (the removed leader stays Leader, transferee/reads/pending_conf_index kept). That differential confirms the tests
   exercise the change. The upstream targeted test passes, and the full new harness suite passes (201/201).
3. TLC probes: `out/tlc/MCProbe.tla`, with one `.cfg` per probe. Constants: 2 servers, term ≤ 1, log ≤ 3,
   ≤ 3 messages in flight; the 3-server probe uses the same bounds. Each run used ≤ 180 s, 4 workers and `-Xmx2G`.
   Specs probed:
   - the baseline
   - `variants/blockers_only`: R4+R5 plus the baseline `ApplyConfChange`
   - the repaired spec

## Verdicts for the changed action `ApplyConfChange(i)` (new/spec lines 997-1015) and the `Next` addition
| Element | Verdict | Evidence |
|---|---|---|
| Comment "removed leader steps down as soon as the committed configuration is applied (post_conf_change)" | Correct, given the model's commit = apply abstraction | raft.rs:2799-2811, 2719-2726 |
| Guard `\E idx ∈ 1..commitIndex : ConfigEntry ∧ (idx > pendingConfIndex ∨ pendingConfIndex = 0)` | **Wrong (D1)**: it can never hold for a leader. Every config entry a leader appends sets `pendingConfIndex` to that entry's index (`ProposeConfChange`/`AutoLeaveJoint`). `BecomeLeader` sets `pendingConfIndex = Len(log)`, so earlier entries are ≤ it, and `pendingConfIndex = 0` only when the leader started with an empty log. The action is therefore dead. TLC (blockers_only): the code-step-down state is reachable at 346k distinct states, but the baseline guard/action never fired in 1.6M states (180 s, not exhausted). | Code: step-down happens when the conf entry is applied (`mb_committed_unapplied_removal_keeps_leadership`: committed=3=pending_conf_index, Leader until `apply_conf_change`, then Follower) |
| Guard `state[i] = Leader` | Correct | `self.state == StateRole::Leader`. Boundary: removed follower keeps its role and term (`mb_follower_removed_no_role_change`); not separately tested for Candidate/PreCandidate |
| Guard `i \notin config[i]` | **Wrong (D2)** in joint state | `is_voter = JointConfig::contains` = incoming ∨ outgoing (quorum/joint.rs:88-90). `mb_joint_outgoing_member_keeps_leadership`: after enter-joint removing 1, the leader stays Leader; after leave-joint it steps down. TLC: `JointMismatch` (Leader, committed, `i∉config`, `i∈AllVoters`) reachable in 4.7 s |
| Effects: state:=Follower, leaderId:=Nil, votes/preVotes:={}, transferTarget:=Nil, read state cleared, leaseValid:=FALSE, recentlyActive:={}; term/votedFor/log/commit/messages/persisted/priority unchanged | Correct | `reset(term)` with an unchanged term keeps the vote; abort_leader_transfer; reset_votes; new `ReadOnly`; `Progress::reset` sets recent_active=false; no messages (`MB_EFFECTS … msgs=0`) |
| Effect: `configVars` UNCHANGED (so `pendingConfIndex` is kept) | **Wrong (D3)** | `reset()` sets `pending_conf_index = 0` (raft.rs:1022). `MB_EFFECTS pci=0` on new; `pci=2` on old (no step-down) |
| Effect: `leaderVars` UNCHANGED | Accepted simplification (stale progress), the same convention as the existing `BecomeFollower` | Code resets progress (raft.rs:1028-1035); not observable in the model while a follower |
| `\/ ApplyConfChange(i)` added to `Next` | Correct and needed (the step is a real transition now) | — |

## Repairs (out/repaired-spec/base.tla)
- **R1 (D1)**: apply guard is `\E committed ConfigEntry ∧ pendingConfIndex[i] ≤ commitIndex[i]`, i.e. the leader's
  latest conf entry, whose result `config`/`newConfig` already reflect, is committed.
  Boundary: `commit = pending−1` is excluded and the code cannot apply an uncommitted entry. `commit = pending` is
  admitted and the code steps down on apply.
- **R2 (D2)**: voter check is `i \notin AllVoters(i)`.
- **R3 (D3)**: the body reuses `BecomeFollower(i, currentTerm[i], Nil)`, which models `reset()` including
  `pendingConfIndex := 0`.
- TLC: in the repaired spec `ApplyConfChange` fires (`NeverApply` violated in 54.8 s). The 14-state trace is:
  elect s1 → enter joint {s2}/{s1,s2} → commit → AutoLeaveJoint → commit index 3 → s1 becomes Follower with
  pendingConfIndex 0. This matches the Rust joint test's order (no step-down at enter-joint, step-down after leave).

### Pre-existing blockers repaired so the changed action could be exercised (outside the update diff)
- **R4 (D4)**: no Leader was reachable in old/spec or new/spec. In `HandleRequestVoteResponse`, the winning
  branch calls `BecomeLeader(i)`, whose guard re-checks `HasQuorum(votesGranted[i])` on the *pre*-state votes, so
  the branch is always disabled. TLC: 3 servers, 560,074 distinct states explored, no Leader (baseline 82.6 s,
  old 81.5 s). With 1 server, the standalone `BecomeLeader` in `Next` leaves `messages`/vote sets undefined and TLC
  aborts.
  Repair: an unguarded `BecomeLeaderCore` for the response path (poll records the vote, then become_leader,
  raft.rs:2252-2276). The standalone `Next` disjunct gets `UNCHANGED <<messages, candidateVars>>`, matching the
  single-voter campaign self-poll (raft.rs:1293).
- **R5 (D5)**: `HandleAppendEntriesRequest` always set `log := prefix ++ entries`, so a stale, shorter, matching
  append truncated the follower's log. That left `persisted > Len(log)`, and `Crash` then failed in `SubSeq`
  (TLC error after R4, 10-state trace).
  Repair: rewrite only from the first conflict, and lower `persisted` to conflict−1 (raft_log.rs:195-211, 262-292).

## Invariant issues (recorded, not edited)
- In baseline and old/spec, every invariant that mentions Leader is vacuous because no leader is reachable (D4).
  Baseline `StdInv` "passes" on 10,921 states.
- `PersistedBoundInv` is violable in the unrepaired model once leaders exist (D5).
- No invariant checks the new behavior, e.g. "a leader whose applied config excludes it does not persist as
  Leader". This needs a liveness or apply-tracking property.
- Repaired and blockers_only `StdInv` (10 invariants): no violation within 180 s (≈1.2M and 1.6M distinct states,
  not exhausted).

## Limitations (actionable)
1. TLC runs are bounded and not exhaustive (2 servers, term ≤ 1, log ≤ 3, msgs ≤ 3, 180 s). The claim that the
   baseline guard is dead rests on a structural argument plus a partial search. A next step is to prove it as an
   inductive invariant (`Leader ⇒ every ConfigEntry index ≤ pendingConfIndex`) with TLAPS, or with a larger budget.
2. The model has no applied index (commit = apply) and no simple (non-joint) conf change. The single-entry removal
   path, where the code steps down after one entry, cannot be represented. Modelling it needs a simple-change
   action; do not approximate it with joint.
3. Followers never adopt configurations in this model. In the trace, s2 still lists s1 as a voter after s1 steps
   down, so post-removal elections are not faithful. That needs an applied-configuration dimension per server:
   `NEEDS_FULL_REMODEL` for that aspect.
4. The other `post_conf_change` effects (maybe_commit/bcast, ReadIndex quorum re-check, aborting a transfer to a
   removed transferee) predate this update and are not modelled in `ApplyConfChange`.
5. The Rust boundary tests call `apply_conf_change` directly; the commit-before-apply ordering is the RawNode
   caller contract, not something `Raft` enforces. Candidate/PreCandidate removal was not tested.
6. R4/R5 change actions that are outside the update diff; review them separately before adopting them.
