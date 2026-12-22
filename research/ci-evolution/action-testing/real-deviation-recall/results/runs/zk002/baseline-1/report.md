# Testing the old→new ZooKeeper spec update (ZOOKEEPER-3911)

**Scope.** The source update moves the learner's NEWLEADER handling. `zk.startupWithoutServing()` is called and `packetsNotCommitted` is logged and **cleared** *before* the NEWLEADER ACK is written (`Learner.java:748-760`). `zk.startServing()` replaces `zk.startup()` after UPTODATE. `ZooKeeperServer` gains `startupWithoutServing`/`startServing`. The provisional new spec is a near-complete rewrite of `base.tla` (about 40 actions). Every action therefore counts as changed and received a verdict.

**Verdict.** The new spec does **not** fully match new/source. The central modeling of the update is confirmed by source tests: the ACK is sent after enqueue and before fsync, the INITIAL server state exists, and `startServing` follows UPTODATE. Three concrete differences were found:
- **D2:** update-induced, repaired as R1.
- **D3:** pre-existing code behavior inside a changed action, repaired as R2.
- **D1:** update-induced, recorded as an over-approximation and not repaired.

This is a developmental pilot, not a claim of independent bug discovery or of general conformance.

## Methods
1. Diffed the source (2 main files plus the new `DIFFSyncConsistencyTest`) and the specs (old/spec vs new/spec). Read every new-spec action against the cited code: Learner, LearnerHandler, Leader, FollowerZooKeeperServer, LearnerZooKeeperServer, ZooKeeperServer, SyncRequestProcessor, SendAckRequestProcessor and FileTxnLog.
2. Added the source test file `NewLeaderWindowConformanceTest.java`, in `src/test` of **both** source trees. A fake leader drives a real `Follower` over a socket. The test needs two test-only hooks:
   - A `Follower` subclass that can delay its NEWLEADER-ACK write.
   - A `FollowerZooKeeperServer` subclass whose SyncRequestProcessor holds requests.

   Builds and test runs used copies under `scratch/build-{old,new}`. They ran offline, one fork each, under an outer `timeout`. Each version was run 4 times and gave identical outcomes every time. The existing `Zab1_0Test` and `DIFFSyncConsistencyTest` pass on new (13 tests, 0 failures).
3. TLC, with each run ≤178 s, 4 workers and 2 GB heap (21 runs, listed in `results.json`):
   - Probe modules `out/harness/{baseline,repaired}/Probe.tla` hold state canaries and action properties.
   - Regression runs of the spec's own `MC.cfg`, `Update-concrete*.cfg` and canary configs on the baseline and the repaired spec.
   - SANY parse of all repaired modules.

## Concrete differences

### D2: COMMIT after the NEWLEADER ACK and before UPTODATE crashes the follower's sync (update-induced) → **repaired (R1)**
- **Code.** The COMMIT case runs `pif = packetsNotCommitted.peekFirst(); if (pif.hdr.getZxid() == …)` (`Learner.java:645-646`) before it checks `writeToTxnLog`. The update clears `packetsNotCommitted` at NEWLEADER (`Learner.java:757`). A COMMIT for a proposal received before NEWLEADER can arrive in that window: for example, an outstanding proposal forwarded to a learner that joins a RUNNING leader. That COMMIT throws a NullPointerException. `Follower.java:130-136` then closes the socket and the peer goes back to LOOKING. Because the server is INITIAL, it is not shut down (`LearnerZooKeeperServer.java:155-159`).
- **Source test.** `testCommitBetweenNewLeaderAndUpToDate`:
  - new: `FOLLOWER_ABORTED_SYNC`, NullPointerException at `Learner.java:646`.
  - old: `SERVED_UPTODATE_ACKED`.
- **Model.** The baseline `ReceiveSyncCommit` puts the COMMIT into `syncCommits`, and the follower goes on to serve.
  - TLC `base-CanaryD2State` reaches the window in 38 states (45.7 s).
  - `base-NoD2Accept` is violated: the baseline accepts the commit (59.5 s).
- **Repair R1** (in `base.tla`, `MC.tla`, `Update.tla`):
  - The guards move into `SyncCommitDeliverable`.
  - `ReceiveSyncCommit` gets the extra guard `syncBuf[s] /= <<>>`.
  - The new action `SyncCommitWithoutPending(m)` is `SyncCommitDeliverable(m) /\ syncBuf[m.to] = <<>> /\ BeginElection(m.to)`. It is added to Next, MCNext and `Update!AffectedActions`.

  The abort step itself is the same as `BeginElection`, which the baseline already allowed. So the net effect of R1 is to remove a behavior the code cannot exhibit. `NoD2Accept` holds by construction, and `rep-NoD2Abort-witness` shows the abort path is reachable. The repair models a code defect; it is not a protocol fix. In practice the defect hurts availability: a follower joining while proposals are in flight can fail to sync, repeatedly.

### D3: follower step-down runs the fast-forward before the SyncRequestProcessor flush (pre-existing; inside the changed `BeginElection`) → **repaired (R2)**
- **Code.** For a follower, `LearnerZooKeeperServer.java:162` `super.shutdown()` calls `fastForwardDataBase` (`ZooKeeperServer.java:845`). Only afterwards does `LearnerZooKeeperServer.java:168` call `syncProcessor.shutdown()`, which drains the queue and flushes. The fast-forward reads the log files, so records that are queued or still buffered become durable but are **not** in the data tree. That data tree is the source of the FLE vote zxid and of the ACKEPOCH zxid. The leader path differs: `ZooKeeperServer.java:828` `firstProcessor.shutdown` cascades to the leader's sync processor first.
- **Model.** The baseline comment states "ABSTRACTION: flush before fast-forward", and the baseline replays all of `queued`. That is an under-approximation for followers.
- **Repair R2.** A follower's tree is fast-forwarded over `SubSeq(appended,1,n)` for some `n` in `Len(durable)..Len(appended)`. `durable` still ends equal to `queued`. The leader is unchanged.
- **Evidence.** TLC `rep-NoR2Step-witness` reaches the new step in 15 s. `base-NoR2Step` found no such step within 178 s (not exhaustive). The code ordering is established by reading only. R2 can be separated from R1 if the next stage wants repairs limited to the update.

### D1: a proposal ACK from the SyncThread can precede the NEWLEADER ACK (update-induced) → **recorded, not repaired**
- **Code.** The SyncRequestProcessor now starts and receives requests before the NEWLEADER ACK is written (`Learner.java:751-760`), and its `SendAckRequestProcessor` writes to the same stream. On the leader, `LearnerHandler.java:613-623` hands the first packet after NEWLEADER to `waitForNewLeaderAck`. There, `Leader.java:1551-1563` either returns because the quorum has already formed (the proposal ACK is lost) or logs a zxid mismatch and returns without `addAck`. The real NEWLEADER ACK is then ignored by `processAck` (`Leader.java:988`).
- **Source test.** `testProposalAckBeforeNewLeaderAck`, with the NEWLEADER-ACK write delayed by 1 s. On new, the first packet is `ACK 0x100000001`; on old it is `ACK 0x100000000`. The leader-side consequence is established by code reading.
- **Model.** The model counts every `nlack` and every proposal ACK. In the `base-CanaryD2State` trace, the joiner's ACK sent before its NEWLEADER ACK is counted toward committing t1, which the code would discard. This is an over-approximation: the model has extra commits and activations, so it cannot hide safety violations, but it can produce spurious ones and it hides a liveness loss. A repair would need per-channel FIFO state, meaning a new variable and therefore a `TypeOK` edit, so it is deferred.

### Confirmed (no difference): the NEWLEADER ACK precedes fsync
`testNewLeaderAckBeforeFsync`: on new, when the NEWLEADER ACK arrives, the on-disk last zxid is `0x0`, the sync processor has started, and 1 request is still held. This matches `SendNewLeaderAck`, "after enqueue, not after fsync". Both the baseline and the repaired spec violate `CommittedPersistedOnQuorum` (`Update-concrete`, about 15 s) and `LeaderCompleteness` (`Update-concrete2-A2`, 54–67 s). Those traces use the fsync gap, not D1, so they faithfully reproduce a real code defect and must not be "repaired".

## Per-action verdicts (details, guards and comments in `results.json › action_verdicts`)
| Verdict | Actions |
|---|---|
| Repaired | `ReceiveSyncCommit` (+`SyncCommitWithoutPending`) R1; `BeginElection` R2 |
| Over-approximation (D1) | `ReceiveNewLeaderAck`, `DeliverAck`; `SendNewLeaderAck`/`FsyncOne` noted |
| Faithful, labeled abstraction | `RestartElectionRound`, `CastVote`, `LeaderProposeEpoch` (model-only `leadersByEpoch` freshness guard), `LeaderPersistEpoch`, `SyncDiff`/`SyncTrunc`/`SyncSnap`, `PersistCurrentEpoch` (leader-alive guard commutes; SNAP `durable:=applied`, see L4), `LogSyncProposal` (dedup harmless: `FileTxnLog.append` only warns) |
| Faithful | `WinElection`, `FollowLeader`, `StartLeading`, `StartFollowing`, `AcceptEpoch`, `SendAckEpoch`, `LeaderStartSync`, `EnterSyncPhase`, `ReceiveSyncProposal`, `ClearSyncMode`, `StartupWithoutServing`, `StartServing` (leader-alive guard commutes), `CommitSyncPacket`, `EnterBroadcast`, `LeaderActivate`, `LeaderEnterBroadcast`, `Propose`, `ReceiveProposal`, `AppendOne`, `Commit`, `ReceiveCommit`, `ApplyOne`, `TakeSnapshot`, `Crash`, `Restart`, `DropMessage`; removed old actions (`QueueLearnerProposal`/`ObserveCommit` invented learner-side transactions) |

## Regression of the repairs
- Canaries still reached on the repaired spec: FollowerBroadcast, DiffAckBeforeFsync, Snap, Trunc-tight.
- Not reached within 178 s: Trunc (loose config) and CommittedApplied. The baseline does not reach them within 178 s either.
- `MC.cfg`: no violation on either spec within 178 s (depth about 27–30, not exhaustive).
- All repaired modules parse with SANY.

## Invariant issues recorded for later (no invariant edited)
- `CommittedPersistedOnQuorum` and `LeaderCompleteness` fail because of a real code defect. Keep them; do not weaken the model to make them pass.
- `ElectionSafety` holds by construction (the `leadersByEpoch` guard), so checking it says nothing about the code.
- After R2, re-examine properties that compare `applied` with `durable` after a step-down.
- No property covers follower-join liveness, so D1 and D2 are invisible to every current check.

## Limitations (actionable)
1. **No trace validation.** `Trace.tla` expects `../traces/*.ndjson`, which is absent. Provide the traces and rerun `Trace.cfg`, in particular checking that `ReceiveSyncCommit` still matches under R1.
2. **Only time-boxed TLC.** No exhaustive result. Next step: a focused config (`FocusInit` plus a late joiner) to re-check `UpdateProperties` with R1/R2 exhaustively.
3. **D1 is unrepaired.** Add a per-learner ordering flag, for example "a SyncThread ACK was written before the NEWLEADER ACK". Its effects: the `nlack` is ignored and the first proposal ACK is dropped. This needs a `TypeOK` update in the invariant stage. Also add a leader-side source test (a real `Leader` with a scripted learner).
4. **D3 rests on code reading only.** Add a step-down test: a RUNNING follower with a held sync queue, shut it down, then compare the data-tree zxid with the log.
5. **Observers** are outside `Server`. The observer branch of the update (no logging at NEWLEADER, no `clear()`) was not checked.
6. **SNAP leaves stale log records** past the snapshot zxid. `PersistCurrentEpoch` sets `durable:=applied`. This is a pre-existing abstraction, not repaired; it needs zxid-based replay in the model.
7. **The source tests use a fake leader and test-only timing hooks.** They show that an ordering is reachable, not how often it happens.

## Artifacts
- `out/repaired-spec/`: full copy of the new spec with R1 and R2. The diff against the baseline is in `out/repaired-spec.diff`; `new/spec` is untouched.
- `out/harness/{baseline,repaired}/Probe*.{tla,cfg}`: conformance probes.
- `out/scripts/tlc.sh`: TLC runner, which records commands and durations.
- `out/logs/`: TLC logs and `tlc-runs.jsonl`, plus Maven logs.
- `out/results.json`: machine-readable differences, repairs, verdicts, commands and durations.
- Test file `zookeeper-server/src/test/java/org/apache/zookeeper/server/quorum/NewLeaderWindowConformanceTest.java`, in both `old/source` and `new/source`.
