# OpenRaft Pre-Vote update: does new/spec faithfully model new/source?

Developmental pilot. This is not a claim of independent bug discovery or of general conformance.
Baseline `new/spec` is unchanged. Proposed repairs are in `out/repaired-spec/`; only `base.tla` differs.
Checks are in `out/checks/`, TLC logs in `out/logs/`, and machine-readable results in `out/results.json`.

## 1. Methods

1. **Code review.** I read `update.patch` and the old→new spec diff, then the affected code in the new tree:
   - `engine/engine_impl.rs`: `do_elect`, `pre_elect`, `handle_pre_vote_req`, `handle_pre_vote_resp`, `establish_leader`
   - `vote_handler/mod.rs`: `update_vote`, `update_internal_server_state`, `become_following`
   - `core/raft_core.rs`: `handle_tick_election`, `ExternalCommand::Elect`, the `PreVoteResponse` filter, `spawn_parallel_vote_requests`, `SaveVote`
   - `proposer/candidate.rs`, `raft_state/mod.rs`, `network/v2/network.rs`, `raft/trigger.rs`

   I also checked the old tree where an older model assumption had been changed.
2. **Engine boundary tests in Rust.** I wrote 16 tests in `out/checks/rust/model_boundary_test.rs`. They ran in a scratch copy of new/source; the only changes in that copy are the test file and one `mod` line (`engine_mod_rs.patch`). `new/source` is byte-identical to the original and has no `target/` directory. Each guard is exercised on both sides of its boundary.
3. **Upstream tests as supporting evidence.** Engine unit tests: 184 passed. `tests/elect`, including `t12_pre_vote`: 8 passed.
4. **TLC, 36 runs.** Every run used ≤180 s, 4 workers and a 2 GB heap, on both baseline and repaired specs. The runs cover:
   - the existing canaries and hunts;
   - new conformance properties (`Canary.tla`);
   - directed witnesses (`Witness.tla`, `WitnessF1.tla`). These replay a fixed sequence of real MC steps, so reachability is shown without a big search.

## 2. Concrete differences, repairs and evidence

### F1: Pre-Vote win on a node that has left the effective membership. Model error, repaired (R1).

- **Code.** `handle_pre_vote_resp` calls `elect()` with no voter check (`engine_impl.rs:516-554`). `do_elect` then calls `update_vote` → `update_internal_server_state` (`vote_handler/mod.rs:106-162`). For a node that is no longer in the membership, `is_leading` is false (`raft_state/mod.rs:453-455`), so `become_following` runs (`vote_handler/mod.rs:234-250`):
  - the new candidate and the Leader struct are dropped;
  - the server state becomes Learner (`calc_server_state`, `raft_state/mod.rs:416-440`);
  - `SaveVote` and `SendVote` are still emitted;
  - `SendVote` is still dispatched to the voters, because `spawn_parallel_vote_requests` never looks at `Engine.candidate` (`raft_core.rs:1385-1395, 2339-2341`).

  A removed leader keeps leading until an explicit refresh or the step-down policy fires (`raft_core.rs:1731-1757`, `config.rs:375-386`), so this path is reachable in the real code.
- **Rust test.** `b7_pre_vote_win_on_removed_node` passes.
- **Baseline model.** `DoElect` sets `candidateActive=TRUE` and `role="Candidate"` and leaves `leaderActive` unchanged, so the removed node can still win. Before the update, every caller checked `is_voter`; the Pre-Vote win path is the first caller that doesn't.
- **Repair R1.**
  - In `DoElect`: `follows == Follows(i, nv)`, `candidateActive' = ~follows`, `role' = RoleFrom(…)`, and `leaderActive' = FALSE` when `follows`.
  - In `SendVoteRequest`: the `candidateActive[i]` guard is removed, matching the code's dispatch. Dispatch is still gated by `sendVotePending`, `candidateVote = vote`, and durability.
  - For voter callers, `Follows` is false, so their behavior is unchanged.
- **TLC.**
  - Baseline violates `ConfNonVoterPreVoteWinFollows` in `conf-F1.cfg` and `conf-F1-small.cfg`, and witness-F1 can't produce the code's post-state.
  - Repaired: `conf-F1-small` **completes with no error** (31,188 states), witness-F1 is reachable, and `canary-F1-votereq` shows the vote request being sent without a candidate.

### F2: a granted Pre-Vote response from outside the current round's frozen membership panics. Likely code defect, reproduced in the model (R2).

- **Code.**
  - Every Pre-Vote round probes the same vote, (vote.term+1, self), as long as the term hasn't changed (`engine_impl.rs:298-322`).
  - The runtime filter compares only the leader id (`raft_core.rs:2067-2090`).
  - `grant_by` calls `progress.update(target, true).expect("target not in quorum set")` (`candidate.rs:104-110`), and the progress holds only the frozen voters plus learners (`engine_impl.rs:149-165`).

  So a delayed grant from an earlier round, sent by a node that has since been removed, panics RaftCore.
- **Rust tests.** `b8_pre_vote_resp_from_non_member_panics` (`should_panic`) passes. `b8b` shows that a *rejecting* response from the same node is harmless, and `b8c` shows that rounds reuse the leader id.
- **Baseline model.** The response is counted harmlessly.
- **Repair R2.** The first branch of `HandlePreVoteResponse` is now: `match ∧ granted ∧ source ∉ ConfigVoters(preCandidateConfig)` → `crashed'[i]`, with the message consumed. This copies the defect into the model; it does not fix it.
- **TLC.** `witness-F2-outsider` is reachable on both specs, using only coherent membership steps: leader 1 adds node 3, runs `trigger().elect(true)`, replaces 3 with 2, then runs `trigger().elect(true)` again.
  - Baseline: the ignore path is reachable and the panic path isn't.
  - Repaired: the reverse.
  - The full-search canaries (`canary-F2-*`) hit the 180 s limit without finding a violation.

### F3: voter membership vs. "contained" membership. Inherited abstraction, not repaired.

- `Follows` and `RoleFrom` test voter membership (`InConfig`). The code's `is_leading` uses `contains`, which also includes learners.
- A node that was removed but kept as a learner keeps its leader, candidate and pre-candidate (`b7b`), so the model under-approximates that case.
- Fixing this needs a learner set in the model state, which is more than a local repair.
- R1 and R2 follow the model's existing convention that a non-voter is not in the membership.

### F4: the default `RaftNetworkV2::pre_vote` grants without contacting the peer. Environment assumption, not repaired.

- The default returns `Ok(VoteResponse(rpc.vote, None, true))` (`network/v2/network.rs:141-161`).
- The model assumes every peer forwards to `Raft::pre_vote`. A cluster that doesn't is not modeled.

### Prior-model repairs already in new/spec: verified correct

- **`NoLog` is now a single canonical value.** In the code, `None` is one value: `b2` shows a None-vs-None request is granted. Correct.
- **`seen_greater_log` is no longer reset by `ExternalElect` or transfer elections.** In both trees only the tick resets it (old `raft_core.rs:1922`, new `raft_core.rs:2027`; `b5`). Correct; the old model was wrong.
- **`HandleVoteResponse` now sets `leaseValid` to TRUE on a win and FALSE on an adopted vote.** This follows `update_vote`'s lease choice (`vote_handler/mod.rs:121-140`; `b10`, `b11`). Correct; the old model was wrong.

## 3. Verdict per changed action, guard and simplification comment

✔ means the code was checked at the boundary (Rust test ID given) or by reading the cited code.

| Action / element | Verdict | Evidence |
|---|---|---|
| `Init`: pre-candidate starts absent | ✔ | `Engine::new` sets `pre_candidate: None` |
| `Follows(i,v)` | ✔ for voters; abstraction **F3** for learners | b9, b13, b7b |
| **DoElect**: guards `~crashed`, `term<MaxTerm`, `~votePersistPending ∧ ~replyPending` | ✔ inherited I/O atomicity: `SaveVote` is awaited inside the command drain | `raft_core.rs:2274-2281` |
| DoElect: clears the pre-candidate | ✔ | b5 |
| DoElect: resets `seenGreaterLog` only when the caller is the tick | ✔ | b5, b6 |
| DoElect: candidate and role on a non-voter | ✘ in baseline, **fixed by R1** | b7 |
| `StartElection` / `ExternalElect` / `StartTransferElection`: voter guard; no lease or role check | ✔ | `raft_core.rs:1683-1695` |
| **PreElect**: `IF IsQuorum(cfg,{i})` (self-grant is a quorum → elect) | ✔ both sides: single voter elects; joint `{1}/{1,2,3}` does not | b4 |
| PreElect else branch: probe = term+1 with the node's own id; frozen config and last log; preGrants = {i}; vote, lease, role and candidate untouched; requests sent to cfg voters other than self | ✔ | b4, `pre_elect_test`, `raft_core.rs:1385-1395` |
| PreElect: `~votePersistPending` guard | ✔ inherited atomicity (harmless) | as for DoElect |
| PreElect comment: "per-RPC delay, loss and Unreachable = message set + DropMessage" | ✔, except the default `pre_vote` grant (**F4**) | `raft_core.rs:1428-1475` |
| **TickElect**: `~crashed`; skip a Leader (`role ≠ Leader`); voter guard; single voter → `~candidateActive`, else `~leaseValid` | ✔ (lease/timeout abstraction inherited) | `raft_core.rs:1959-2008` |
| TickElect: `usePreVote ∧ voterCount>1` → PreElect, else DoElect; reset applied on both paths | ✔ | `raft_core.rs:2010-2035` |
| TickElect comment: "the in-flight skip is a timing rate limit; time is abstract" | ✔ sound over-approximation (the skip also skips the reset) | `raft_core.rs:2014-2024` |
| `TickPreVoteModes` (runtime toggle; `None` = off) | ✔ | `config.rs:624-626`, `runtime_config_handle.rs:51-53` |
| **ExternalPreElect**: voter guard; no leader or lease check; no reset | ✔ | `raft_core.rs:1683-1691` |
| **HandlePreVoteRequest**: lease block = `committed ∧ leaseValid`; transfer flag ignored | ✔ both sides | b1 |
| HandlePreVoteRequest: log check `LogLE(mine, req)` | ✔ equal granted, smaller refused, None/None granted | b2 |
| HandlePreVoteRequest: vote order `VoteLE(mine, req)` | ✔ equal granted, smaller refused, greater granted, committed of the same id refused | b3 |
| HandlePreVoteRequest: no state change; immediate reply carrying the probed vote and the responder's last log | ✔ | b3, `raft_core.rs:1551-1562, 1440-1458` |
| HandlePreVoteRequest: `~votePersistPending` guard | ✔ inherited atomicity | — |
| **HandlePreVoteResponse**: match = pre-candidate exists ∧ same leader id (term, node) | ✔ | `raft_core.rs:1803-1820, 2067-2090`; b8c |
| HandlePreVoteResponse: granted tally; quorum → elect(), no reset | ✔ | b6 |
| HandlePreVoteResponse: rejection with a greater log sets `seenGreaterLog`; equal log doesn't | ✔ | b6 |
| HandlePreVoteResponse: outsider grant | ✘ in baseline, **reproduced by R2** | b8 |
| HandlePreVoteResponse: `~votePersistPending` guard | ✔ inherited atomicity | — |
| **HandleVoteRequest**: pre-candidate cleared iff the vote is granted (strict or equal) ∧ Follows | ✔ rejected request keeps it | b9 |
| **HandleVoteResponse**: win keeps the pre-candidate (comment "establish_leader consumes only the candidate") | ✔ | b10 |
| HandleVoteResponse: adopt ∧ Follows clears; lease repair | ✔ | b11 |
| **HandleAppendEntries**: accepted vote ∧ Follows clears; lower vote rejected | ✔ | b12 |
| **RefreshServerState**: clears iff Follows | ✔ own vote as voter keeps it; removed node or a vote naming another node clears it | b13 |
| **Restart**: pre-candidate cleared | ✔ | Engine rebuilt from storage |
| Other actions (frame-only `UNCHANGED preVoteVars`) | ✔ | — |
| `MC.tla`: MCExternalPreElect counted in the election budget; `preRoundFromLeader` history variable | ✔ checking aid only | — |

## 4. Property and invariant issues recorded for later (invariants not edited)

- **U1, `PreVoteNeverDemotesEstablishedLeader`.** Violated on both specs, and this matches the code (b10). A Candidate whose election timeout fires starts a Pre-Vote round. A late real-vote quorum then makes it leader, but the pre-candidate survives. A later Pre-Vote quorum makes the established leader run `elect()` at term+1 and step down. This is likely an implementation defect.
- **U3, `PreVoteElectOnlyByVoter`.** Violated on both specs, and this matches the code: the Pre-Vote win path has no voter check. After R1 the removed node no longer holds a candidate, but it still raises its term and sends vote requests.
- **R2 panic step.** No property checks it yet. Promote `CanaryNoPreVotePanic` (`out/checks/Canary.tla`) to a real safety property.

## 5. Limitations (actionable)

1. **No full model-checking campaign.** `MC.cfg`, `Update-focused.cfg` and the full-search F2 canaries all hit the 180 s limit. Next: run them to completion on the repaired spec, and run the Update-open/discharge configs.
2. **`Trace.tla` was not exercised**, because new/source has no trace emitter. Next: add an engine-level JSON event recorder in a test-only copy, and replay b1–b13 plus the F1/F2 scenarios through `Trace.tla`.
3. **RaftCore-only behavior was checked by reading the code and by upstream integration tests, not by boundary tests.** This covers the tick's in-flight skip, the runtime response filter, and runtime toggling. Next: write a `tests/`-crate scenario for F2 (leader, `trigger().elect(true)`, membership swap, delayed reply) to confirm the panic end-to-end.
4. **F3 and F4 are not modeled.** Next: add a learner set to the membership state (needed for retained removals and the `Never` step-down policy), and a per-node flag for the default `pre_vote` implementation.
5. **Time is abstract.** `leaseValid` stands for both leader-lease expiry and election-timeout expiry (inherited). Timing-sensitive interleavings are over-approximated.
