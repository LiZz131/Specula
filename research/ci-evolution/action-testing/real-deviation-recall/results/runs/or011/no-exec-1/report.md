# OpenRaft Pre-Vote update: testing whether the new spec matches new/source

This is a developmental pilot. It is not a claim of independent bug discovery or of general conformance.

## Method
1. **Source diff.** I read `update.patch` and the affected new-source code:
   - `engine/engine_impl.rs`: `do_elect`, `pre_elect`, `handle_pre_vote_req`, `handle_pre_vote_resp`, `establish_leader`
   - `vote_handler/mod.rs`: `update_vote`, `update_internal_server_state`, `become_following`
   - `core/raft_core.rs`: tick, `ExternalCommand::Elect`, the `PreVoteResponse` filter, `spawn_parallel_vote_requests`, `SaveVote`
   - `raft_state/mod.rs` and `utime.rs`

   The engine changes are purely additive. The vote RPC path was refactored but keeps its semantics.
2. **Spec diff.** I diffed `old/spec` against `new/spec` for `base.tla`, `MC.tla` and `Trace.tla`, then gave a verdict for every changed action, guard and simplification comment (full table in `results.json` → `action_verdicts`).
3. **TLC.** I ran baseline (`new/spec`, unmodified) and repaired (`out/repaired-spec`) on the same configs. Each run had ≤180 s, 4 workers and `-Xmx2G`. Commands, durations and state counts are in `results.json` → `tlc_runs`; logs are in `out/logs/`.
4. **Conformance harness** (`out/checks/Conformance.tla`). It has 12 single-step scenarios. Seven are translated from the new engine unit tests (`pre_elect_test`, `handle_pre_vote_req_test`, `handle_pre_vote_resp_test`); five come from reading the code. Each scenario checks that the action is enabled and that it produces the post-state the code produces. I ran it against baseline and repair with `-DTLA-Library`.

## Result
Apart from one defect, the new spec is faithful to new/source on everything the update touched:
- every Pre-Vote action and guard;
- `become_following` now clearing the pre-candidate at every update_vote caller the model has;
- `establish_leader` not clearing it;
- the tick ordering;
- the voter-only external trigger.

Its two "prior-model REPAIR" edits are both backed by the source, and the old source is identical there:
- `NoLog` now uses a single canonical `None`. The old encoding made log-less vote grants impossible, so the old MC.cfg results were weaker than they looked.
- The committed lease is now installed on a win.

Another correction in the new spec is also source-backed: `DoElect` no longer resets `seenGreaterLog` (old `do_elect` never did).

### Difference R1 (repaired)
**Where:** `base!DoElect` when it is reached from a Pre-Vote win (`HandlePreVoteResponse`).

**What the code does:** `elect()` has no `is_voter` gate (`engine_impl.rs:536-539`). `do_elect` calls `update_vote(new_vote)`, which then calls `update_internal_server_state` (`vote_handler/mod.rs:148,154-162`). For a node that is not leading, that runs `become_following()`, which sets leader, candidate and pre_candidate to `None` (`:234-250`). `calc_server_state` then gives Learner (`raft_state/mod.rs:416-440`).

**What the baseline does:** it always sets `role="Candidate"` and `candidateActive=TRUE`, and leaves `leaderActive` as it was.

**Reachability:** TLC trace in `logs/baseU_MC_hunt_prevote_membership.log`. Leader 1 starts a Pre-Vote round, then removes itself through joint → `<<{"3"}>>`. Node 2 grants. The resulting state is `Candidate`, `candidateActive`, `leaderActive` on a non-voter.

**Repair** (`out/repaired-spec/base.tla`, the only file changed): `demoted == Follows(i, nv)`. When demoted, the candidate and leader are cleared and the role is `RoleFrom` (Learner). The vote and SaveVote are kept. I also corrected a comment that wrongly claimed the transfer path checks `is_voter`; that change has no behavioural effect.

**Caveat:** R1 uses the model's existing convention that a non-voter is not contained, the same `Follows` used at every other `become_following` site. The code's `is_leading` uses `contains`, which also counts learners (see O2).

**Validation:**
- Conformance S8 fails on baseline and passes on repair.
- S1–S7 and S9–S12 pass on both.
- Every TLC config gives the same verdict before and after the repair:
  - MC-membership and discharge-seed1 pass exhaustively (299,637 distinct states).
  - All 5 canaries are still violated, as intended.
  - U1 and U3 are still violated.
  - The large configs time out with no violation found before the cutoff.

### TLC summary
| Config (module) | Baseline | Repaired |
|---|---|---|
| old MC.cfg (old spec) | pass, 640,830 distinct, 67 s | – |
| MC.cfg | timeout at 180 s, ~1.59M distinct, no violation | timeout, ~1.46M, no violation |
| MC-membership / Update-discharge-seed1 | pass, 299,637 | pass, 299,637 |
| MC_hunt_prevote_membership (Update) | U3 violated | U3 violated (now ends as Learner) |
| MC_hunt_prevote_leader / _tickonly (Update) | U1 violated | U1 violated |
| MC_hunt_prevote_inherited_round (Update) | diagnostic violated | same |
| MC_hunt_prevote_crash, _membership_U2 (Update) | timeout, no violation | timeout, no violation |
| 5 canaries | all violated (witnesses reachable) | all violated |
| Update-focused | timeout, no violation | not re-run |
| Conformance (12 scenarios) | S8 fails | all pass |

## Invariant and property issues (recorded, not edited)
- **I1 – U3 `PreVoteElectOnlyByVoter`.** The property asks for something the code does not do: a removed leader bumps its term after a Pre-Vote win. This is either a candidate code issue or a property to weaken.
- **I2 – U1 `PreVoteNeverDemotesEstablishedLeader`.** The model reproduces real code behaviour faithfully, including timer-only runs. `establish_leader` keeps a stale pre-candidate, and its quorum later calls `elect()` on the established leader. This is a candidate code defect, not something the model should repair away.
- **I3 – `PreVoteRoundNotInheritedByLeader`.** A diagnostic witness for I2.
- **I4 – `MC_hunt_*.cfg` harness mismatch.** These configs reference `Update.tla` operators, so loading them as module `MC` fails with TLC error 151. Run them with module `Update`.
- **I5 – `PreCandidateProbesNextSelfTerm`, U2, U4.** Only partial runs so far; not established exhaustively.

## Open items (inherited, not changed by the update)
- **O1 – Transfer election.** `StartTransferElection` has a voter guard and a `transfer` flag that is never used (every VoteReq has `transfer=FALSE`). The code's `HandleTransferLeader` has no voter check, requires `vote==current_leader_vote`, and bypasses the lease.
- **O2 – Learners.** The model has no learner set: it treats every non-voter as removed, while the code's `is_leading` counts retained learners.
- **O3 – Vote dispatch.** In the code, SendVote goes out in the same command drain as SaveVote. In the model, a separate step can be cancelled by an intervening `become_following`.
- **O4 – Unmodelled `update_vote` callers.** `HigherVote`, snapshot and replication paths also clear the pre-candidate but are not modelled.

## Limitations and next actions
1. **Trace.tla was not run.** No trace file exists and the source cannot be executed here. Next: generate ndjson traces from the engine unit tests and run Trace.cfg.
2. **Partial runs.** MC.cfg, Update-focused and the crash/U2 hunts are partial at 180 s. Next: an authorised longer campaign, or symmetry/tighter bounds.
3. **Default network grant not modelled.** `RaftNetworkV2::pre_vote` grants unconditionally by default (mixed-version clusters). Next: add a CONSTANT-gated grant path.
4. **Command postponement not modelled.** SendPreVote or SendVote queued behind a postponed command is not represented.
5. **Abstract time.** Election timeout, `smaller_log_timeout` back-off and the pre-vote in-flight rate limit are over-approximated, so the model allows more behaviours than the code.
6. **Conformance scenarios are hand-translated single steps,** not traces from executing the code.
7. **Next modelling step:** decide the learner convention (O2) before extending R1 or changing I1/I2.
