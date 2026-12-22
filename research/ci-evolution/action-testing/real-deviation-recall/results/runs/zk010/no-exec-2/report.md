# ZooKeeper old→new update: conformance test of the provisional new spec (pilot)

## Scope and method
- **Source change** (`update.patch`, matches `diff -r old/source new/source`):
  - `ZooKeeperServer.shutdown(boolean)` now calls `zkDb.clear()` when `!canShutdown() && fullyShutDown` (ZooKeeperServer.java:804-807).
  - `Learner.shutdown` calls `zk.shutdown(syncMode == SNAP)` instead of `zk.shutdown()` (Learner.java:862-864).
  - Test only: `testDiffSyncAfterSnap`.
- **Spec change.** `new/spec/base.tla` (1231 lines) rewrites `old/spec/base.tla` (698 lines). It adds memDb/memInit, the learner sync stages, explicit learner and leader exits, reload, late joiners and snapZ. Every old action changed, at least in its frame, and about 25 actions are new. `MC.tla` and `Update.tla` were rewritten as drivers and lenses.
- **Method.**
  1. Read the source paths behind every changed action: Learner, LearnerHandler, Leader, Follower, FollowerZooKeeperServer, LearnerZooKeeperServer, ZooKeeperServer, ZKDatabase, FileTxnSnapLog, FileTxnLog, SyncRequestProcessor, the processor chains and QuorumPeer.
  2. Repaired only source-backed behavioural errors, in the copy `out/repaired-spec/`. `new/spec` is preserved, and no invariant was edited.
  3. Ran TLC on baseline vs repaired: 54 runs, each ≤180 s, 4 workers, 2 GB heap. Commands and durations are in `results.json`.
  4. Built differential witness checks in `out/checks/RepairChecks.tla`. This is a checking-only module with `Never*` reachability predicates and steering `ACTION_CONSTRAINT`s. Those constraints only disable steps of `FocusNext`.
- Full diff of the repair: `out/repaired-spec.diff` (base.tla; plus UpdateContinueMC1.tla init and a Trace.tla alias field for the new variable).

## Concrete differences and repairs

### R1 — `LearnerShutdown`, running-server branch (the update-affected action)
- **Model before.** At exit, a RUNNING follower drains its SyncRequestProcessor: queued records become durable, then memDb is fast-forwarded over them. The comment cites SyncRequestProcessor.java:254-270.
- **Code.**
  - `Learner.zk` is a `LearnerZooKeeperServer` (Learner.java:87).
  - The new call `zk.shutdown(boolean)` resolves to `ZooKeeperServer.shutdown(boolean)`, because `LearnerZooKeeperServer` overrides only `shutdown()` (LearnerZooKeeperServer.java:155-173).
  - That `shutdown()` override is the follower's only caller of `syncProcessor.shutdown()`. The `firstProcessor` chain (FollowerRequestProcessor→CommitProcessor→FinalRequestProcessor; FollowerZooKeeperServer.java:70-77) does not contain the sync processor.
  - Result under the new code: the sync processor is never drained or stopped, so its thread is orphaned and flushes later. `fastForwardDataBase` (ZooKeeperServer.java:848) sees only records already flushed.
  - Under the old code, `zk.shutdown()` went through the override: fast-forward first, then drain. The spec's exact-old control had this order reversed.
- **Repair.**
  - New branch: `durable` is unchanged. Records already handed to `logRequest` move into `syncQueued` (logRequest is atomic, FollowerZooKeeperServer.java:82-89) and `logPos` becomes `Len(prepared)`. memDb is cleared if full, else fast-forwarded over `durable` only when RUNNING, else unchanged.
  - The orphan's queue is flushed later by `FlushTxnLog`, which already has no running guard.
  - Old-control branch: fast-forward over the pre-drain log, then drain.
- **Evidence.**
  - `rep-chk-r1`: witness in 44 states.
  - `base-chk-r1`: same steering, exhaustive, unreachable in the baseline.
  - Consequence: `rep-inv-r1` violates `ReportedHistoryDurable` (45 states), while `base-inv-r1` completes with no error. The scenario: the follower applies a committed txn before its own flush, exits, and then reports history it has not yet written to disk.
- **Possible code defect.** The update's signature change silently drops the follower sync-processor shutdown, leaving an orphaned writer on the shared txn log. This is a pilot observation, not a confirmed bug.

### R2 — `LearnerSyncSnapshot`: SNAP snapshot zxid
- **Model before.** `z = max(LastOf(memDb[f]), syncCut[leader])`, i.e. at least the leader's epoch base.
- **Code.**
  - The snapshot is named by `dataTree.lastProcessedZxid`. After SNAP that is the SNAP packet zxid (Learner.java:583), raised by in-memory commits (DataTree.java:1126).
  - The packet zxid is the leader's data-tree `lastProcessedZxid` (LearnerHandler.java:563).
  - The leader sets that to the epoch zxid only at the end of `startZkServer` (Leader.java:1492-1531), which runs after `waitForNewLeaderAck` (:663).
  - So for a SNAP sent during establishment, stale follower log records above the leader's last loaded txn survive the snapshot and are replayed by `FileTxnSnapLog.restore`.
- **Repair.**
  - New variable `snapZxidSent` (in `syncVars`), set in `ChooseSyncMode`: `max(cut, syncCut[l])` if the leader is BROADCAST, else `cut`.
  - `z = max(LastOf(memDb[f]), snapZxidSent[f])`.
- **Evidence.** `rep-chk-r2` gives a witness in 43 states: after a SNAP from an establishing empty leader, the snapshot at 0 keeps uncommitted record 1 in `durable`. `base-chk-r2` is exhaustive and unreachable.
- **Caveat.** Unforced code would send TRUNC in that witness (see R3). SNAP there needs `forceSnapSync` or the gap fallback, which the spec deliberately admits.

### R3 — `ChooseSyncMode`: TRUNC guard and its comment
- **Model before.** TRUNC requires `memDb[l] # <<>>`, justified by "an empty committed log uses the new-epoch lastProcessedZxid".
- **Code.** With an empty committed log, min = max = `lastProcessedZxid` (LearnerHandler.java:810-823), and TRUNC is sent if `pl > maxCommittedLog && !isPeerNewEpochZxid` (:853-863). Before `startZkServer` (Leader.java:1531), an empty leader's `lastProcessedZxid` is 0, so a peer with `pl > 0` gets TRUNC 0.
- **Repair.** `(memDb[l] # <<>> \/ phase[l] # "BROADCAST") /\ pl > cut`.
- **Evidence.** `rep-chk-r3` gives a witness in 40 states; `base-chk-r3` is exhaustive and unreachable.

## Verdicts on changed actions
"Faithful" means the guards and simplification comments are consistent with the cited code at this abstraction; caveats are listed in "Not repaired" below.

| Action | Verdict |
|---|---|
| **LearnerShutdown** (new) | `full = (syncMode == SNAP)`: faithful (Learner.java:864). Clear when not running and full, with `memInit := FALSE`: faithful (ZooKeeperServer.java:804-807, ZKDatabase.clear sets initialized=false). `zkRunning == syncComplete`: faithful (canShutdown :784; startServing :677 only after UPTODATE). `syncMode` not reset: faithful (writes only at Learner.java:563/566/589/750). UPTODATE excluded: acceptable (no socket I/O after startServing). Drain: **wrong → R1**. `pending := <<>>`: faithful. |
| ReloadDatabase (new) | Faithful (QuorumPeer.getLastLoggedZxid :1257-1262; loadDataBase re-reads epoch files, which equal the cached values). |
| FollowerExitToLooking / EnterElectionPhase (new) | Faithful (QuorumPeer.java:1476-1478, updateServerState, setPeerState→setZabState). |
| LeaderShutdown (new) | Faithful. LeaderZooKeeperServer.shutdown()→shutdown(false); ProposalRequestProcessor.shutdown drains the sync processor inside the firstProcessor chain, before the fast-forward. Quorum-loss guard is an abstraction of the tick loop. |
| RestartLoadDatabase / GracefulShutdown / Crash | Faithful (restore = durable; crash loses volatile state, files survive). GracefulShutdown does not model the follower's Learner.shutdown memory effect; harmless because restart reloads disk. |
| BeginElectionRound / CastVote / FinishElection / ObserveElectionResult | Faithful at this abstraction (totalOrderPredicate :722; getInitLastLoggedZxid loads a cleared DB :867-875, modelled as reload-before-vote). Server-id tie-break abstracted. |
| ObserveSetZabState / ObserveSetPeerState / PersistAcceptedEpoch / PersistCurrentEpoch | Frame changes only. Unchanged semantics, faithful. |
| EnterDiscovery / FollowerPersistAcceptedEpoch / RecordEpochAck / LeaderPersistEpoch / LeaderProposeEpoch / LeaderEpochQuorum / LeaderStartSync(Core) / EnterFollowerSync | Faithful (Leader.java:591-663, 1391-1471; Learner.java:483-526; Follower.java:86-107). LeaderProposeEpoch's choice of epoch is an MC simplification. FormEpochQuorum was split into these actions. |
| **ChooseSyncMode** | DIFF/SNAP guards acceptable; SNAP always admissible is a stated assumption. TRUNC: **wrong → R3**. `prepared/logPos` reset per new FollowerZooKeeperServer: faithful. Over-approximation N5. |
| LearnerApplySnapshot | Faithful for SNAP replace (ZKDatabase.deserializeSnapshot clears first). Image cut at decision time: N4. |
| LearnerTruncateLog | Log cut and snapshot survival faithful (FileTxnSnapLog.truncateLog cuts log files only). Forced `lastProcessedZxid` not representable: N3. |
| LearnerSyncPacket / LearnerSyncCommit | Faithful (Learner.java:621-669; in-memory processTxn iff `!writeToTxnLog`, i.e. SNAP/TRUNC before NEWLEADER). |
| **LearnerSyncSnapshot** | Snapshot point and merge faithful. SNAP zxid: **wrong → R2**. |
| LearnerPersistCurrentEpoch / LearnerNewLeaderModeNone / LearnerAckNewLeader | Faithful (Learner.java:743-760). The NEWLEADER ACK does not wait for flush, which the code also does not. |
| FormNewLeaderQuorum / ObserveNewLeaderQuorum / LearnerUpToDate / CompleteLearnerSync / Leader- and FollowerEnterBroadcast | Faithful at this abstraction (Leader.java:663-700; LearnerHandler waitForStartup; Learner.java:765-785). |
| LeaderPropose / FollowerPendingProposal / QueueForSync / FlushTxnLog / RecordProposalAck / CommitProposal / FollowerCommit / ApplyTxn | Faithful. Split logRequest and the unguarded flush are justified. Over-approximations N2 and N6. |
| BeginSnapshot / FinishSnapshot | Faithful (fuzzy snapshot; snapZ advances). Omitted from the Update lens and discharged by EnvUpdate. |
| MC / Update wrappers | Pure counters, marks and steering. Steering is restriction-only, verified by reading. |

## TLC results (all in `runs/`)
- **Baseline vs repaired, standard configs** (base.cfg, MC.cfg, Update-focused, Update-discharge, hunt-snap-steered, hunt-snap-only-steered): every run hit the 180 s timeout with no violation. These runs are bounded and incomplete.
- **Simulations** (Update-smoke, depth 150, seeds 11 and 23): no violation in either spec.
- **Update canaries** (snapabort, reload, snaponly-steered reload/snapcommit): witnesses reached in both specs at the same depths ±1, so the repairs did not make the update path vacuous. The deeper canaries (diffabort, truncabort, trunc-steered2, diffwindow-steered2, snapcommit) timed out in both.
- **Old-semantics control** (`hunt-snap-steered-oldcontrol`): `ReportedHistoryDurable` is violated in both specs, at 39 states. The differential power against the defect the update fixes is preserved.
- **Repair witnesses:** `base-chk-r1/r2/r3` are exhaustive with no witness; `rep-chk-r1/r2/r3` reach their witnesses (R1–R3 above).
- **Repair invariant checks:**
  - R1: `rep-inv-r1` violates `ReportedHistoryDurable`; `base-inv-r1` is exhaustive with no error.
  - R2: `rep-inv-r2` is exhaustive with no error.
  - R3: `rep-inv-r3` and `base-inv-r3` timed out.
- **Artifact hygiene:** the first 21 runs used TLC's default trace-explorer generation, which wrote `Update_TTrace_*` files into `new/spec`. They were deleted, and all later runs used `-noGenerateSpecTE`. No source file in `new/spec` was modified.

## Not repaired (recorded)
- **N1.** The orphaned sync processor and the next session's processor are two writers to one txn log. The model serialises them FIFO, so interleaved or out-of-order appends are hidden.
- **N2.** Flushes after an exit add `durabilityEvidence`, so the leader can count an ACK that code cannot deliver.
- **N3.** No representation of `lastProcessedZxid` above `LastOf(memDb)`: forced TRUNC zxid, epoch zxid after SNAP.
- **N4.** The SNAP image is cut at decision time.
- **N5.** DIFF is admitted for `pl = 0` against an established empty leader; code sends SNAP.
- **N6.** An exit is allowed mid-way through logging at the NEWLEADER stage.
- **N7.** Out of scope: observers, the pre-Zab1.0 path, `System.exit`/NPE paths.
- **N8.** Baseline citation offsets.

## Invariant issues for the next stage (not edited)
- `TypeOK` must type `snapZxidSent ∈ [Server → TxnOrNone]`.
- `ReportedHistoryDurable` fails under R1. Decide between reporting a code regression and exempting records still queued in the orphaned processor.
- The new spec's revisions of the old invariants were not reviewed: LeaderUniquenessPerEpoch, relaxed OrderedHistories, MonotoneStep exemptions, and the new DurableHistoryConsistent and LeaderCompleteness.

## Actionable limitations
1. **No trace validation.** `../traces/snap-abort-rejoin-v3.ndjson` is absent, so `Trace.tla` was only parsed. Next step: produce a trace with instrumented runs of `testDiffSyncAfterSnap` and a running-follower exit with a non-empty sync queue, and replay them.
2. **R1 needs runtime confirmation.** It rests on Java overload/override reading and nothing was executed. A unit test should assert whether `syncProcessor` is still alive after `Learner.shutdown()` on a served follower.
3. **Bounded runs only.** Full-model runs are incomplete (180 s), and only steered checks are exhaustive. Next step: a longer campaign over the repaired `Update-focused` and `MC` configs with the invariant fixes above.
4. **R2's witness depends on SNAP being admissible everywhere.** Next step: add a constraint that SNAP occurs only under the gap or cross-epoch conditions, to see whether R2 matters without `forceSnapSync`.
5. **Model N1 and N3.** Add a per-session sync queue (N1) and a `memLast` variable (N3); these are the abstractions most likely to hide the remaining real inconsistencies.
