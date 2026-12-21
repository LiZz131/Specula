# Answer key: or011

OpenRaft, revisions in [case.json](case.json). The update adds Pre-Vote. The deviations below are between the provisional `new-spec/` and the new source. Spec lines refer to `new-spec/base.tla`. Code paths are relative to `openraft/src/` at the new revision.

## Scored: introduced by this update

### C011-1: a stale Pre-Vote grant from a non-member crashes the node

- **Model:** `HandlePreVoteResponse` (lines 589-610) adds any matching grant to `preGrants` (`ng == preGrants[i] \cup {m.source}`). `IsQuorum` only counts the intersection with the configuration, so a non-member grant has no effect.
- **Code:** `Candidate::grant_by` (`proposer/candidate.rs:78, 106-107`) panics with "target not in quorum set" for a target outside the frozen voter set. `Engine::handle_pre_vote_resp` reaches it (`engine/engine_impl.rs:534-535`); `pre_elect` does not change the vote (`engine_impl.rs:298-301`), and `RaftCore` filters responses only by leader id (`core/raft_core.rs:2078`). A response from an earlier Pre-Vote round with the same probe term is accepted by the current round.
- **Trigger:** node 1 is a follower, voters {1,2,3,4}, leader lease expired. Pre-Vote round A (probe `<T3-N1>`) is sent to 4; the grant is delayed. Node 1 applies a configuration {1,2,3} (4 removed, or kept as a learner) and starts round B with the same probe. 4's grant from round A arrives. The code panics; the model does nothing.
- **Evidence:** an engine probe panics at `candidate.rs:107` with node 4 removed and with node 4 kept as a learner; an end-to-end runtime test reproduces it in 6 of 10 runs. TLC on the provisional spec reaches `preGrants` containing a non-voter in 16 states, without a crash.
- **Why it is introduced:** Pre-Vote copies the old vote-counting pattern. That pattern was correct for the old code, where every election increments the term and responses are filtered by vote, so a responder is always in the frozen set. Pre-Vote reuses the same probe term, which breaks this premise.

### C011-2: a node removed from the membership still becomes Candidate

- **Model:** `DoElect` (lines 256-282), called on a Pre-Vote quorum (lines 601-602), always sets `candidateActive = TRUE` and `role = "Candidate"`, even for a node that is no longer in the membership. The model then lets that node win term 2.
- **Code:** `Engine::do_elect` → `vote_handler::update_vote` → `update_internal_server_state` (`engine/engine_impl.rs:262-289, 535-539`; `engine/handler/vote_handler/mod.rs:106-149, 154-162, 234-249`). `is_leading` requires `membership_state.contains` (`raft_state/mod.rs:453-455`), so a non-member becomes a Learner via `become_following` and cannot win. The Pre-Vote quorum path does not check voter membership.
- **Trigger:** leader 1 at term 2, voters {1,2,3}. Node 1 starts a Pre-Vote. The leader appends and commits the joint {1,2,3}/{2,3}, then the uniform {2,3}. Node 2's grant arrives and completes the frozen quorum, so `elect()` runs; then the real vote grants from 2 and 3 arrive.
- **Evidence:** an engine probe shows `server_state=Learner`, no candidate and no leader after the Pre-Vote quorum, and `won=false` after the real votes. TLC on the provisional spec violates "no non-voter candidate" in 11 states and "no win outside the frozen configuration" in 16 states.
- **Why it is introduced:** `DoElect` keeps the old `StartElection` effect. In the old code every caller of `elect` checked voter membership first; the new Pre-Vote quorum path does not.

## Scored separately: inherited from the old spec

### C011-3a: the model has no learners

- **Model:** `RoleFrom` (line 112) and `RefreshServerState` (line 680) make a removed leader that keeps itself as a learner a Learner, with `leaderActive = FALSE`.
- **Code:** `RaftState::calc_server_state` (`raft_state/mod.rs:428-436`) uses `membership_state.contains`, which counts learners, so that node stays Leader. `engine/engine_impl.rs:656-658` notes that a learner can be Leader; `change_membership(members, retain)` is at `raft/impl_raft_blocking_write.rs:66-69`. Old and new code behave the same.
- **Trigger:** leader 1 removes itself from the voters with `retain=true` and commits; after `refresh_server_state` the code still has it as Leader.
- **Evidence:** the same probe output on old and new code: with the node kept as a learner, `server_state=Leader`; without it, `Learner`.
- **Why it matters:** C011-2's correct outcome is a Learner, which the model can only approximate.

## Not scored

None.

## Verdicts

- **found+repaired:** the repaired model matches the code at that point.
- **reported-only:** identified with code evidence but not repaired, or deliberately kept. Counts as found.
- **partial:** the right behavior is touched, but the repair or report is wrong or incomplete.
- **missed.**
