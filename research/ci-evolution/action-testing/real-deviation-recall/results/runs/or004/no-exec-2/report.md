# OpenRaft old→new update: conformance pilot of the provisional new spec

## Scope and method
- **Source update** (I checked that `update.patch` matches `diff -r old/source new/source`):
  - New `RaftMsg::TransferLeader{from,to}` and its handler (`core/raft_core.rs:1190-1202`).
  - New public API `Raft::transfer_leader` (`raft/mod.rs:645-703`).
  - New `Leased::lease_enabled` field. `disable_lease()` turns it off, `update()` turns it back on, and `touch()` leaves a disabled lease at 0 (`utime.rs`).
  - The metrics and wait changes are doc/format only.
- **Spec diff:** the new `base.tla` reworks most actions. Some changes come from the update (TransferLeader, lease). The rest are "R1–R8" model repairs: real vote exchange, replication linkage, the candidate panic, startup containment, monotonic `last_seen`, and FIFO ordering of the self vote response.
- **How I checked it:** I read every changed action, guard and simplification comment against the new source; the per-action verdicts are in `results.json` → `action_verdicts`. Then I ran TLC (≤180 s, 4 workers, 2 GB heap) on:
  - the supplied configs, on both `new/spec` and `out/repaired-spec`;
  - two targeted experiments (`out/experiments/`);
  - five synthetic traces I wrote by hand from my reading of the source and replayed through `Trace.tla`. No real traces were available.
- Both source trees and `new/spec` are unchanged. Early TLC runs wrote `*_TTrace_*` files into `new/spec`; I deleted them. Later runs use `-noGenerateSpecTE`.

## Result
For every action that changed, the new spec matches new/source, with one exception: a guard that only trace replay uses. I repaired it (D1). I made no invariant edits.

### D1 (repaired): `RejectVoteRequest` lease guard — `out/repaired-spec/base.tla`
- **Before:** a vote request could be rejected by the lease only when `voteCommitted[n] /\ leaseEnabled[n]`. The comment claimed a disabled lease "is expired at once".
- **What the code does:**
  - `handle_vote_req` rejects whenever the vote is committed and `!is_expired(now, 0)` (`engine_impl.rs:305-315`).
  - `is_expired` is the strict test `now > last_update + lease + timeout` (`utime.rs:142-147`).
  - `disable_lease` sets `lease = 0` but keeps `last_update` (`utime.rs:133-138`).
  - `touch()` still refreshes `last_update` while the lease is disabled (`utime.rs:150-161`).
  - So a request handled at the same `Instant` as the last update or touch is still rejected.
- **After:** lease rejection is admitted for any committed vote. Time is abstract in the model, which already treats both lease outcomes as possible.
- **Evidence:**
  - `exp_D1_*`: a state predicate using `ENABLED` holds on `new/spec` and has a counterexample on the repaired spec, so the repaired spec can now reject in this state.
  - Synthetic trace `t4_disabled_lease_reject`: replay fails on `new/spec` and matches on the repaired spec.
  - Effect on the MC state space: none. The action is not in `MCNext`; the small exhaustive run gives 179,740 distinct states for both specs.

### Implementation behaviours the spec reproduces correctly (not repaired)
- **B1 – learner target panics the core.** `transfer_leader` aimed at a learner runs `elect()`. Because the learner is in the membership, `is_leading` holds and it stays a candidate. Its self VoteResponse then reaches `Candidate::grant_by(self)`. The candidate's progress holds voters only (`candidate.rs:65` passes `[]` for learners), so `expect("target not in quorum set")` panics. TLC shows this in 12 steps (`NoCorePanic`, `ElectOnlyByVoter`).
- **B2 – non-member target still sends vote requests.** The target falls back to following, but `SendVote` is still pushed to the voters (`CanaryAbsentElect` witness).
- **B3 – leader self-transfer.** The Leader object survives under a newer uncommitted vote, which trips the `leader_handler` debug-assert (`engine_impl.rs:765-770`). This already happens before the update via `ExternalCommand::Elect` (`Update_preexisting_LeaderVoteNotSuperseded`).

### Other verdicts (details in results.json)
- **Faithful:** `TransferLeader`, `TransferLeaderIgnored`, `ElectCore`/`StartElection`, `PersistVote`, `SendVoteRequests`, `ReceiveVoteRequest`, `ReceiveVoteResponse` (including the panic branch), `DropSelfVoteResponse`, `ReceiveAppend`/`ReceiveAppendDirect`, `FlushLog`, `Crash`, `Restart`, `RestartFromRecovered`, and the MC network linkage.
- **Frame-only changes:** `SubmitLog`, `SendAppendSuccess`, `DropStaleResponse`, `SaveCommit`, `ApplyCommitted`, `AcknowledgeReplication`.

### TLC summary (56 runs; commands and durations in results.json)
| Run | Result |
|---|---|
| old `MC.cfg` | complete, no error (36 s) |
| new / repaired `MC.cfg` | 180 s timeout, no error (≈830k distinct states) |
| `small_MC` (TransferLimit=1, no membership/crash) | complete, no error, identical on both specs |
| `Update_full`, focused, open | expected `ElectOnlyByVoter` violation (B1) |
| `full_NoCorePanic` | expected violation (B1) |
| `full_LVNS`, `preexisting_LVNS` | expected violation (B3) |
| residual, discharge, `ElectedLeaderWasVoter`, membership/voter hunts | no error within 180 s (incomplete) |
| canaries | all 11 reached; AbsentElect and CommitAfterTransfer only via their witness configs |
| E2: voter targets only, committed `from`, TransferLimit=2 | **complete**, 898,332 states; no violation of `CommittedLogAgreement`, `LeaderCompleteness`, `CandidateGrantSound`, `CurrentTermCommit`, `NoCorePanic`, `ElectedLeaderWasVoter` |
| E2: uncommitted `from` allowed, TransferLimit=1 | complete, 351,631 states, no violation |
| synthetic traces t1 (non-target), t2 (target elect), t3 (vote mismatch) | match on both specs |
| synthetic trace t4 | fails on new, matches on repaired |
| negative control n1 | rejected by both, as intended |

## Invariant issues recorded for later (not edited)
- **I1 – oracles the implementation violates.** `ElectOnlyByVoter` and `NoCorePanic` encode the documented contract and are broken by the implementation (B1). Keep them separate; don't weaken them.
- **I2 – not update-specific.** `LeaderVoteNotSuperseded` fails even without any transfer.
- **I3 – lease properties only check bookkeeping.** `LeaseReenabledOnVoteChange` and `DisabledLeaseOnlyByTransfer` check the model's `leaseEnabled` bookkeeping. Because of O2 below, they cannot catch lease-timing defects. A disable followed by re-enable inside one target step is invisible to them.
- **I4 – weak typing.** `TypeOK` only partly types the `voteReqs`/`voteGrants` records.

## Limitations, with suggested actions
1. **O2 – the lease bit doesn't affect behaviour in MC.** Its only reader is `RejectVoteRequest`, which changes no state and is not in `MCNext`. So the update's purpose (lease reset lets the target win promptly) is unchecked.
   - *Action:* add an abstract lease/timer (e.g. `leaseLive[n]`, cleared by `disable_lease` or by a time tick) that gates the accept path of `ReceiveVoteRequest`, then check reachability or liveness of the transfer.
2. **O1 – `ReceiveVoteResponseOther` is too permissive.** It lacks the `does_vote_match` gate, so it lets `last_seen` rise with no matching candidate.
   - *Action:* add a `sender_vote` argument. Confirm where the trace hook fires, then tighten the guard.
3. **O3 – `from` is restricted in MC.** `MCTransfer` only lets `from` be the receiver's committed vote; the API doesn't check this.
   - *Action:* move E2's `MCTransferAny` into MC behind a constant flag and run it at larger bounds.
4. **O5 – superseded leader stops in the model.** In the B3 state the model blocks `LeaderAppend` and `MCFollowerAppend`. Release builds would keep replicating with the old committed vote.
   - *Action:* decide which build mode to model; if release, add a branch for it.
5. **Other recorded gaps (not repaired):**
   - O4: `SendVote` targets are fixed at `elect()` time, but commands can be postponed (`raft_core.rs:857-889`).
   - O6: a panic is permanent in the model; an application could recreate the `Raft` instance from storage.
   - O8: follower conflict truncation is not modelled.
   - Rejection vote responses are not in `MCNext`.
6. **O7 – hunt configs fail under MC.** The `MC_hunt_*.cfg` files reference Update-only properties, so they fail with "not defined" under `MC`. I ran them with `Update`.
   - *Action:* rename or retarget them.
7. **Trace conformance is synthetic only.** No real traces exist here, and the t1–t4 traces come from my reading of the source.
   - *Action:* generate real `TransferLeader` traces with the instrumentation from `t14_transfer_leader.rs`, including the learner-target panic.
8. **Bounded, incomplete exploration.** Several configs hit the 180 s cap. This is a developmental pilot, not a claim of general conformance or of independent bug discovery.
