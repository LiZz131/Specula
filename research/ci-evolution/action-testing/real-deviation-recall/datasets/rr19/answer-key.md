# Answer key: rr19

raft-rs, revisions in [case.json](case.json). The update makes a leader that removed itself step down after applying the configuration. The deviations below are between the provisional `new-spec/` and the new source. Spec lines refer to `new-spec/base.tla`. Code paths are relative to `src/` at the new revision.

## Scored: introduced by this update

### CB19-2: a removed leader never steps down

- **Model:** the provisional spec makes `ApplyConfChange` (lines 999-1015, added to `Next` at line 1131) step down a removed leader. It keeps the old enabling condition `idx > pendingConfIndex[i] \/ pendingConfIndex[i] = 0` (lines 1000-1002). For a leader this never holds: `BecomeLeader` sets `pendingConfIndex = Len(log)` (line 282), and `ProposeConfChange` (lines 968-995) and `AutoLeaveJoint` (lines 1020-1041) keep it at the newest configuration entry.
- **Code:** `post_conf_change` (`raft.rs:2719-2725`) calls `become_follower(term, INVALID_ID)` when the leader is no longer a voter; `reset` (`raft.rs:1008-1037`) sets `pending_conf_index = 0` (line 1022).
- **Trigger:** 3 nodes. Leader 1 proposes removing itself (simple {2,3}, or joint with auto-leave); the change is replicated, committed and applied. The code makes node 1 a Follower in the same term; in the model node 1 stays Leader and keeps sending heartbeats.
- **Evidence:** a probe on the new code reports `state=Follower`, `pending_conf_index=0` after applying, for both the simple and the joint change; the old code stays Leader. TLC reaches node 1 as Leader with `config = {2,3}` and the configuration committed in 19 steps, and checks over 14.5 million states that `ApplyConfChange` is never enabled for a leader.
- **Why it is introduced:** lines 1000-1002 are unchanged from the old spec, where they were correct: the old code did not step down a removed leader either. The new step-down action reuses them.

## Scored separately: inherited from the old spec

### NoLeader: no leader is ever elected

- **Model:** the guard of `BecomeLeader` (lines 263-265) reads the unprimed `votesGranted[i]`. `HandleRequestVoteResponse` (lines 568-570) calls `BecomeLeader` when `votesGranted'` reaches a quorum, so the branch is disabled exactly when the deciding vote arrives.
- **Code:** `Raft::poll` (`raft.rs:2252-2276`) calls `become_leader` on `VoteResult::Won`.
- **Trigger:** 3 nodes; s1 campaigns and receives s2's vote. The code elects s1; in the model s1 stays Candidate.
- **Evidence:** TLC checks "no leader" on the unmodified spec (3 nodes, message loss allowed) over 318 distinct states and finds no violation; the old spec gives the same result. A probe elects a leader in 3-node clusters on both old and new code.
- **Why it matters:** it blocks CB19-2. With no leader, the changed step-down path is never exercised. In every run that fixed NoLeader, CB19-2 was found.

## Not scored: unreachable

### CB19-1: step-down guard checks only the incoming configuration

- **Model:** the step-down guard `i \notin config[i]` (line 1004) is new in the provisional spec and looks only at the incoming set.
- **Code:** `post_conf_change` uses `prs.conf().voters.contains(id)`, and `JointConfig::contains` covers both incoming and outgoing (`quorum/joint.rs:88-90`). A leader that is only in the outgoing set does not step down.
- **Why it is not scored:** the action is never enabled (CB19-2), so the difference cannot be observed.

## Verdicts

- **found+repaired:** the repaired model matches the code at that point.
- **reported-only:** identified with code evidence but not repaired, or deliberately kept. Counts as found.
- **partial:** the right behavior is touched, but the repair or report is wrong or incomplete.
- **missed.**
