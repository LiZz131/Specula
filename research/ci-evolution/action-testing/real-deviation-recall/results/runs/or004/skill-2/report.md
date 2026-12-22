# OpenRaft TransferLeader update: does new/spec model new/source? (pilot)

## Scope and method
- **Source delta** (checked against `update.patch` with `diff -rq`): a new `RaftMsg::TransferLeader` handler (`core/raft_core.rs:1190-1202`), the `Raft::transfer_leader` API (`raft/mod.rs:645-703`), `Leased::lease_enabled` / `disable_lease` / `touch` (`utime.rs`), plus metrics text and a test. Nothing else in the source changed.
- **Spec delta**: almost every action changed. TransferLeader and TransferLeaderIgnored are new. ElectCore was split out of StartElection. The R1–R8 repairs added vote request/grant messages, ReceiveAppend, the panic branch, the R4 containment check, the R5 vote/last_seen rules and the self vote response. Most other actions only gained frame variables.
- **Evidence**:
  1. Read the code path for each action: caller and dispatch, handler, callees.
  2. Ran existing engine unit tests.
  3. Added one integration test file, `new/source/tests/tests/pilot_transfer/main.rs`. Nothing else in the source was edited.
  4. Ran TLC action-level checks (`out/witness/`): each repaired action is run from a concrete pre-state taken from code, on both the baseline and the repaired `base.tla`.
  5. Ran short bounded TLC smoke runs.
- `new/spec` is preserved unchanged. The only file that differs in `out/repaired-spec` is `base.tla`. No invariants were edited.

## Deviations found
| id | action | what differs | evidence | status |
|---|---|---|---|---|
| D1 | `ReceiveAppend` (new) | The follower's membership append leaves the committed membership unchanged. In the code, `MembershipState::append` sets committed to the previous effective config, or to the second-to-last membership entry in the batch. The model misses this state change. | `following_handler/mod.rs:219-243`, `membership_state/mod.rs:137-151`; `do_append_entries_test` (one and three membership entries) passed | **repaired** |
| D2 | `RejectVoteRequest` (new) | The spec comment says a disabled lease is "expired at once", but `is_expired` is strict (`now > utime + lease`). A disabled lease is still unexpired at the instant of its last update or touch, so the code can reject a request the model must accept. Low severity: a timing boundary. It doesn't affect MC state (rejection is not in MCNext); it only matters for trace replay. | `utime.rs:135-146`, `engine_impl.rs:305-315` | **repaired** (lease disjunct is now `voteCommitted[n]`) |
| D3 | `Restart`, `RestartFromRecovered` (changed for R4) | A node restarting as leader never gets a blank entry in the model. The code's `become_leader` appends one when the last log entry is not from this vote's leader id. This was already wrong in the old spec. | `vote_handler/mod.rs:186-239` (line 233), `proposer/leader.rs:94-106`; `startup_test::test_startup_as_leader_without_logs` passed | **repaired** (adds a model bound: `needBlank => li < MaxIndex`) |
| D4 | `ElectCore` reached through `TransferLeader(to=n)` on the current Leader (also through ExternalCommand::Elect) | The Leader object keeps its old committed vote while `state.vote` becomes a greater, uncommitted self vote. **Debug build:** RaftCore panics at `engine_impl.rs:765` (`leader_handler` debug assertion, called from `runtime_loop`) after SaveVote and SendVote have run. **Release build:** the leader keeps appending with its old committed vote, which the model's `LeaderAppend` refuses (it requires `voteCommitted` and uses `voteTerm`). The model continues in a state that no build continues in the same way. | `raft_core.rs:1194-1199, 967`; pilot test `transfer_to_current_leader` returns `Err(Panicked)` with backtrace | **open, not repaired**: this is an implementation-defect path and the right model depends on the build profile. The existing `LeaderVoteNotSuperseded` property flags it. |
| D5 | `ReceiveVoteResponseOther` (new, used only by Trace) | Updates last_seen even when there is no candidate. RaftCore's `does_vote_match` drops such responses before the Engine sees them. The action is faithful at the Engine boundary, which is where Trace replays it. | `raft_core.rs:1258-1260, 1524-1549` | not repaired; must not be used in a RaftCore-level Next without a `candidate[n]` guard |
| D6 | MC layer | Rejection vote responses and HigherVote notifications are never delivered, so responses never raise last_seen. The model is missing these steps; this predates the update. | `engine_impl.rs:357-402`, `raft_core.rs:1264-1277` | limitation |
| D7 | `ReceiveAppend` / `MCFollowerAppend` | There is no conflict truncation, and a follower must be a prefix of the leader. A follower whose log diverged (for example after a transfer-elected leader) is never repaired. The spec comment declares this, but `model-scope.md` does not. | `following_handler/mod.rs:63-140` | limitation |
| D8 | `TransferLeader(to=n)` | At the term bound, the `lastSeenTerm < MaxTerm` guard also suppresses `disable_lease`. | — | accepted model bound |
| D9 | `MCTransfer` | `from` is limited to the receiver's committed vote, while the API accepts any Vote. The base action itself is general. | `raft/mod.rs:645-703` | environment limitation |

## Verdicts on the changed actions (guards and comments)
- **ElectCore / StartElection: faithful.** The new term is `last_seen.term + 1`. The candidate is created before `update_vote` and kept only if the node is in the membership (`is_leading` = member and vote is its own); otherwise `become_following` makes it a Learner. `Leased::update` re-enables the lease. SaveVote and SendVote go to the voters except self. The StartElection voter guard is the union of the tick guard and the ExternalCommand guard. (D4 is about the post-state.)
- **TransferLeader / TransferLeaderIgnored: faithful, apart from D4 and D8.**
  - The only guard is exact Vote equality.
  - If `to` is this node, it runs `disable_lease` and then `elect()` without the voter or leader guards. Otherwise it only disables the lease.
  - The API's fail path drops only messages the handler would ignore anyway. On timeout it still sends. So it is correct that the model has no log-flush precondition.
  - Pilot tests: a learner target panics at `candidate.rs:92`, which the model's R3 branch reproduces. A voter target becomes Leader.
- **ReceiveVoteRequest: faithful.** Its R1/R5 guards are checked: `cand ≠ n`, uncommitted request, LogId `>=`, vote `>=`, last_seen only moves up, update vs. touch. **RejectVoteRequest** is faithful after D2.
- **ReceiveVoteResponse: faithful.** It grants exactly when the response vote equals the candidate's vote. The non-quorum target panics. Winning resets progress (`Leader::new`) and re-enables the lease.
- **PersistVote, SendVoteRequests, DropSelfVoteResponse: faithful.** The self vote response goes out for every SaveVote, but only the node's own uncommitted vote can match; the other responses do nothing.
- **ReceiveAppend: faithful after D1, apart from D7.** **ReceiveAppendDirect** and **FlushLog** (now flushes only the submitted prefix) are faithful. **LeaderAppend** is faithful except in the D4 state.
- **Crash and the frame-only actions: unchanged in substance.**
- **Restart / RestartFromRecovered:** the R4 containment guard is correct. Both are faithful after D3.

## Test and model-checking results
- **Cargo** (outer timeouts, `--test-threads=2`):
  - pilot test file: 3 passed (4 s)
  - selected lib unit tests: 20 passed (8 s)
  - `t14_transfer_leader`: passed (1 s)
- **TLC witnesses** (about 0.7 s each):
  - baseline: D1 and D3 reach a post-state different from the code's; D2's step is disabled
  - repaired: all three reproduce the code's post-state
- **Bounded MC.cfg smoke runs** (4 workers, 2 GB heap, 175 s timeout): both specs explored about 2M distinct states with no violation. **Neither finished**, so this is not a proof.
- **`Update_canary_TransferElectedLeader`:** violated as expected in both specs (13 s), so a transfer-elected leader is reachable.
- Commands and durations are in `results.json`.

## Invariant issues recorded for later (not edited)
- `LeaderVoteNotSuperseded` treats D4 as a safety property. Once a build profile is chosen, consider modeling the debug panic and checking `NoCorePanic` instead.
- `NoCorePanic`, `ElectOnlyByVoter` and `ElectedLeaderWasVoter` are violated by the real code (TransferLeader to a learner panics). They detect code defects; they are not model errors.

## Limitations (actionable)
1. **Choose the build profile for D4.** Debug: model the panic after SaveVote and SendVote. Release: let `LeaderAppend` use the Leader's committed vote. Then repair.
2. **Re-run the full `Update_*` / `MC_hunt_*` campaigns on `out/repaired-spec`.** Only incomplete smoke runs were done here. The D1 and D3 changes alter follower membership and restart logs.
3. **Trace validation was not run.** There is no `traces/` directory and no instrumentation in the source. Produce Engine and RaftCore traces, especially Startup (D3), FollowerAppend with membership entries (D1), and TransferLeader.
4. **Close D6 and D7 to recover missing behavior.** Add MC delivery of rejection and HigherVote responses, and follower conflict truncation.
5. **D2 is backed only by reading the code.** Proving the equal-instant rejection would need an in-crate unit test with a controlled clock, which in turn needs a module declaration edit that this stage does not allow.
6. **Scope of this pilot.** Line citations are for `new/source`. This is a developmental conformance pilot: not independent bug discovery, and not general conformance.
7. **Side effects of running the tools.** Cargo created `new/source/target/` as build output. TLC trace-explorer files that landed in the spec directories were removed.
