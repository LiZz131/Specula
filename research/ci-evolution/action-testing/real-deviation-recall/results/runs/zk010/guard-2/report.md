# ZooKeeper old→new update: conformance test of the provisional new spec

Developmental pilot. This is not a claim of independent bug discovery or of general conformance.

## 1. What changed in the code

`diff -ru old/source new/source` touches two main files and adds one test:

| File | Change |
|---|---|
| `quorum/Learner.java:862-864` | `zk.shutdown()` became `zk.shutdown(self.getSyncMode().equals(SyncMode.SNAP))` |
| `ZooKeeperServer.java:804-807` | when `!canShutdown()` and `fullyShutDown`, call `zkDb.clear()` before the early return |
| `QuorumPeerMainTest.testDiffSyncAfterSnap` | new integration test (exception at NEWLEADER after a forced SNAP) |

The new spec rewrites most of `base.tla`. It adds memDb/memInit, a staged `syncWithLeader`, an explicit `LearnerShutdown`, and `ReloadDatabase`. It also adds `Update.tla` as a focused lens on the change. `UpdateFullShutdownOnSnap = FALSE` gives an "exact-old" control.

## 2. Method

1. **Reading the code.** I read the source diff and the old/spec→new/spec diff. For every action in the new `base.tla` (all of them changed, or are new, relative to old/spec), I traced the cited code paths. Those were: `Learner.syncWithLeader/shutdown`, `ZooKeeperServer.shutdown(boolean)/startServing/canShutdown/takeSnapshot/loadData`, `LearnerZooKeeperServer.shutdown()`, `FollowerZooKeeperServer.setupRequestProcessors/logRequest`, `SyncRequestProcessor.shutdown`, `QuorumPeer.run/getLastLoggedZxid/setPeerState/setSyncMode`, `ZKDatabase.clear/loadDataBase/truncateLog/deserializeSnapshot`, `LearnerHandler.run/syncFollower/queueCommittedProposals`, `Leader.lead`, `FileTxnSnapLog.save/restore/fastForwardFromEdits/truncateLog`, `FileTxnLog.append/truncate/FileTxnIterator`, and `ProposalRequestProcessor.shutdown`.
2. **Boundary probes in Java.** I added one new test file, `UpdateConformanceTest.java`, identical in both trees; a copy is in `out/tests/`. It runs the real classes at the guard boundaries and prints `PROBE` lines. The same file was compiled and run against old/source and new/source to get a differential. Results are in `out/runs/probes-{old,new}.txt` (about 30 s per tree).
3. **TLC.** Every run was ≤180 s, 4 workers, `-Xmx2G`.
   - Differential witness properties (`out/witness/Witness.tla`, `WitnessFrom39.tla`), each checked against the baseline new/spec and against `out/repaired-spec`.
   - Regression runs of the existing canary, hunt and focused configs on both.
   - No full model-checking campaign.

## 3. Concrete differences (code-backed) and repairs

All repairs are confined to `out/repaired-spec/base.tla`. Each one is marked `REPAIR R1/R2/R3` in the file. new/spec is preserved untouched, and no invariant was edited.

### D1 / R1: `LearnerShutdown` drains the SyncRequestProcessor; the updated code does not

- **Code.** Only `LearnerZooKeeperServer.shutdown()` (no-arg, `LearnerZooKeeperServer.java:155-173`) calls `syncProcessor.shutdown()`. That call drains the queue and flushes it (`SyncRequestProcessor.java:254-270`).
  - Old `Learner.java:862` called `zk.shutdown()`, which reached that override.
  - New `Learner.java:864` calls `zk.shutdown(boolean)`. No class overrides that method (`grep "void shutdown(boolean"` finds only `ZooKeeperServer.java:803`).
  - So in the updated code, a learner exiting with its server RUNNING never stops or drains its SyncRequestProcessor. The processor is not on the `firstProcessor` chain (`FollowerZooKeeperServer.java:70-78`). It keeps running and flushes queued records *after* the exit. Its ACKs fail on the closed socket.
  - Also, even in the old code the drain ran *after* `super.shutdown()`, i.e. after `fastForwardDataBase` (`ZooKeeperServer.java:846-848`).
- **Probe.** `learnerShutdownMatrix`, server RUNNING, all four sync modes: `syncProcessorShutdownCalls` was 1 on old/source and **0 on new/source**.
- **Spec error.** On the RUNNING branch the spec flushed all queued and logged records into `durable` before the exit, then fast-forwarded memDb over them. Its comment said "SyncRequestProcessor.shutdown drains and flushes … before the zkDb branch". That comment is false for the new code and mis-ordered for the old code.
- **Repair.**
  - The drain happens only when `zkRunning /\ ~UpdateFullShutdownOnSnap`, i.e. in the old control.
  - The fast-forward always reads the pre-drain `durable[f]`.
  - Records left queued are flushed later by the existing `FlushTxnLog`, which is deliberately not guarded by running/role.
- **TLC.** 2 servers, MaxTxn=1, MaxEpoch=1, MaxExits=1.
  - `RunningExitDrains` holds exhaustively on the baseline (8,034 states) and is violated on the repaired spec.
  - `NoLaggingTreeAfterRunningExit` gives the same split. In the repaired trace the follower exits from BROADCAST with record 1 queued, the leaked processor flushes it, and the LOOKING peer holds 1 on disk that is not in its data tree. It therefore under-reports its zxid.
- **Scope.** This is a side effect of the update. The model now reproduces it; whether it is a code defect is for the source owners.

### D2 / R2: the SNAP snapshot zxid in `LearnerSyncSnapshot`

- **Code.**
  - The SNAP packet carries the leader's data-tree `lastProcessedZxid` (`LearnerHandler.java:563`), and the learner sets it (`Learner.java:583`).
  - In-memory COMMITs only raise it.
  - `takeSnapshot` names the file by `dataTree.lastProcessedZxid` (`FileTxnSnapLog.java:464-472`).
  - `restore` replays every log record above that zxid (`FileTxnSnapLog.java:243-330`).
  - Nothing in this source sets a leader's data-tree zxid to a new-epoch base; `Leader.java:604` sets only `hzxid`.
- **Spec error.** The spec used `z = MaxNat(LastOf(memDb[f]), syncCut[leader])`, justified as "at least the leader's epoch base". That silently dropped on-disk records above the real snapshot zxid.
- **Probe.** `snapSnapshotZxidAndRestore`, same result on old and new: follower log holds (1,1) and (1,2); leader image is (1,1). The snapshot was written at 0x100000001. Restore returned 0x100000002 and the stale node (1,2) exists.
- **Repair.** `z = LastOf(memDb[f])` for both SNAP and TRUNC.
- **TLC.** Started from a reachable state (state 39 of the R3 witness) and explored exhaustively.
  - `SnapKeepsHigherLogRecords` is violated by the baseline and holds on the repaired spec (1,236 states).
  - `NoForeignDurableAfterNewLeader` holds on the baseline (844 states) and is violated on the repaired spec. In that trace the learner ACKs NEWLEADER while still holding an uncommitted earlier-epoch record its leader never had.

### D3 / R3: `ChooseSyncMode` TRUNC guard and `LearnerTruncateLog` cut

- **Code (guard).** When the committed log is empty, `syncFollower` uses the leader's `lastProcessedZxid` (`LearnerHandler.java:810-823`). For an empty leader that is 0, so `peerLastZxid > maxCommittedLog && !isPeerNewEpochZxid` (`:854-863`) sends **TRUNC(0)**. The spec guard `memDb[l] # <<>>` refused this; its comment claimed "TRUNC is impossible".
- **Code (truncation).** `FileTxnLog.truncate(zxid)` (`:455-475`) cuts right after the first record with zxid ≥ target, because the `FileTxnIterator` is positioned there (`:624-670`).
- **Probe.** `truncateBoundary`:
  - `truncateLog(0x100000002)` keeps {1,2}, which is correct.
  - `truncateLog(0)` keeps {(1,1)}: the first record survives a truncation to 0.
- **Repair.**
  - TRUNC guard is now `pl > cut`.
  - `kept` keeps records up to the first record ≥ target, as well as snapshot-covered records.
  - A record that survives above an absent target is also put back into memDb, because the code reloads it.
- **TLC.**
  - Steered search (`w-r3`): `NoTruncFromEmptyLeader` is violated on the repaired spec. The trace is 40 states: PA logs 1 alone and crashes, PB leads epoch 2 with an empty tree, PA rejoins and gets TRUNC. The baseline excludes this step by its guard.
  - From state 39 with SNAP disabled: the repaired spec reaches TRUNC → truncate → snapshot → ACK with the uncommitted record 1 still on disk. The baseline holds (98 states).

### Not repaired (observations; see §6)

O1–O7 are model simplifications or deeper code effects that need more state than this stage allows.

## 4. Per-action verdicts (changed actions, guards, simplification comments)

Legend: **OK** = code-backed match; **SIMPL** = acceptable documented abstraction; **ERR→R#** = repaired.

| Action | Verdict | Code evidence / notes |
|---|---|---|
| `Init`, `TraceBaseInit` | OK | memInit=TRUE after QuorumPeer.start/loadDataBase; trace init unread (FALSE) |
| `RestartLoadDatabase` | OK | guard `~running` = process start; `memDb := durable` = restore; syncMode NONE (`QuorumPeer.java:847`); new election/Leader objects |
| `ReloadDatabase` (new) | OK; guard checked at boundary | `getLastLoggedZxid` reloads iff `!isInitialized()` (`QuorumPeer.java:1257-1262`); probe: only SNAP exits leave `isInitialized=false`. SIMPL: any reload time admitted (JMX/FLE/registerWithLeader callers) |
| `GracefulShutdown` | OK (frame only) | QuorumPeer.shutdown running=false then follower.shutdown, which is `LearnerShutdown` (no running guard, correct) |
| `Crash` | OK | volatile state lost, files kept |
| `LearnerShutdown` (affected) | guards OK, effect **ERR→R1** | `role=FOLLOWING`: `QuorumPeer.java:1468-1479`. `full ⇔ syncMode=SNAP`: probe matrix (cleared iff SNAP, RUNNING or not). `zkRunning ⇔ syncComplete`: RUNNING only after `startServing` (`Learner.java:767`, `ZooKeeperServer.java:677-680`); `syncStage≠UPTODATE` SIMPL (post-loop does no reads; a failed final ACK write before `startServing` is the same as an ACKED-stage exit). "syncMode NOT reset": probe `syncModeAfter=SNAP`. `pending:=<<>>`, no ACK evidence (closeSocket first): OK. Drain comment: **wrong** (R1). |
| `FollowerExitToLooking`, `EnterElectionPhase` | OK | `updateServerState` / `setPeerState(LOOKING)→setZabState(ELECTION)` (`QuorumPeer.java:853-858`) |
| `LeaderShutdown` | OK / SIMPL | `zk.shutdown()` non-full (`Leader.java:809`); the leader's sync processor *is* drained via `firstProcessor` (`ProposalRequestProcessor.java:94-98`) before fast-forward, matching the model; trigger `~Quorum(Ensemble)` approximates the tick-loop and NEWLEADER-timeout checks |
| `BeginElectionRound` | OK | no syncMode reset: the code writes syncMode only at `Learner.java:563/566/589/750` (old spec reset it, wrongly) |
| `CastVote` | OK | `memInit` guards = `getInitLastLoggedZxid` reload; `UpToDate` = totalOrderPredicate (epoch, zxid, sid by symmetry) |
| `FinishElection` | OK / SIMPL | established-leader path has no zxid check (FLE out-of-election) |
| `Observe*` (trace) | NOT TESTED | trace files `../traces/*.ndjson` absent from workspace |
| `EnterDiscovery`, `PersistAcceptedEpoch`, `FollowerPersistAcceptedEpoch`, `PersistCurrentEpoch` | OK | `Learner.java:504-511` (only newer epoch persisted; lower → exception → exit, covered by `LearnerShutdown` at IDLE) |
| `RecordEpochAck`, `LeaderPersistEpoch`, `LeaderProposeEpoch`, `LeaderEpochQuorum`, `LeaderStartSync(Core)`, `LeaderEpochAgreed` | OK / SIMPL | `getEpochToPropose` strictly increases (`Leader.java:1391-1419`); `prepared := memDb` (loadData); epoch choice = max+1 |
| `EnterFollowerSync` | OK | `registerWithLeader` calls `getLastLoggedZxid` (memInit) |
| `ChooseSyncMode` | DIFF OK, SNAP OK, **TRUNC ERR→R3** | DIFF: `lastProcessed==pl`, found in committed log/txnlog, or pl=0 (new-epoch-style, `queueCommittedProposals`). SNAP always (forceSnapSync/gaps). `syncPos`/`syncCut` OK; leaked `syncQueued` kept (consistent with R1). Omitted: in-range same-epoch TRUNC from `queueCommittedProposals:989-1006` (O4) |
| `LearnerApplySnapshot` | OK / SIMPL | `deserializeSnapshot` + `setlastProcessedZxid` (`Learner.java:565-583`); exact (not fuzzy) image |
| `LearnerTruncateLog` | **ERR→R3** (cut point) | "only records above the cut are removed" is false when the target is absent; snapshot-covered records SIMPL |
| `LearnerSyncPacket`, `LearnerSyncCommit` | OK | `packetsNotCommitted`; in-memory `processTxn` iff `!writeToTxnLog` (SNAP/TRUNC before NEWLEADER) |
| `LearnerSyncSnapshot` | **ERR→R2** | epoch-base comment contradicted by `LearnerHandler.java:563`, `Learner.java:583` |
| `LearnerPersistCurrentEpoch`, `LearnerNewLeaderModeNone`, `LearnerAckNewLeader` | OK | `Learner.java:739-760`: setCurrentEpoch → `setSyncMode(NONE)` → `startupWithoutServing` → logRequest → ACK; the ACK does not wait for the flush, and the model does not require one |
| `FormNewLeaderQuorum`, `LearnerUpToDate`, `CompleteLearnerSync`, `Leader/FollowerEnterBroadcast` | OK | `Leader.java:663-700`, `LearnerHandler` waits for the leader's server (`:641-648`) |
| `LeaderPropose` | SIMPL | quorum-held abstraction (documented) |
| `FollowerPendingProposal`, `QueueForSync`, `FollowerCommit`, `ApplyTxn` | OK | `FollowerZooKeeperServer.java:82-110`; apply only while serving |
| `FlushTxnLog` | OK; guard removal needed | no `running` guard matches the leaked processor (more important after R1). SIMPL O1/O2 |
| `RecordProposalAck`, `CommitProposal` | OK | `t > syncCut`: earlier-epoch records are committed by the NEWLEADER quorum |
| `BeginSnapshot`, `FinishSnapshot` | OK / SIMPL | `snapZ` = newest snapshot (O3) |
| `Update.tla` (AffectedActions = LearnerShutdown, lenses, steering) | OK | correct owner and code lines; steering only disables steps |

## 5. TLC results (≤180 s each; see results.json for all commands)

- **Differential witnesses.** All behaved as intended. See §3, and `out/runs/w-*.log` and `w39-*.log`.
- **Regression of existing configs.** Baseline vs repaired, 12 configs each, same caps; table in `results.json` (`tlc.runs`, labels `reg-base-*` / `reg-rep-*`).
  - Reachability canaries `CanaryNoSnapAbort` and `CanaryNoReloadAfterClear` give a witness on both (about 7 s).
  - `diffabort`, `truncabort` and `snapcommit` time out at 180 s without a witness on **both**. That is incomplete coverage, not a regression.
  - The old-semantics control `Update-hunt-snap-steered-oldcontrol` violates `ReportedHistoryDurable` on both (35 s). This is the intended non-vacuity evidence: the old exit really reports a discarded leader image.
  - `MC.cfg`, `Update-focused.cfg` and the updated-semantics hunts (`snap-steered`, `trunc-steered2`, `diffwindow-steered2`, `trunclog-steered`) found no violation within 180 s on either; all are incomplete.
- **R1 witness (exhaustive).** At the 2-server bounds the baseline is complete (8,034 states) and the repaired spec violates.

## 6. Limitations and actionable follow-ups

1. **Trace validation not run.** `Trace.tla` needs `../traces/snap-abort-rejoin-v3.ndjson`, which is not in the workspace. Action: regenerate the traces with the schema-v3 probe. Add a probe field for `LearnerZooKeeperServer.syncProcessor` liveness, so R1 becomes visible in traces.
2. **No end-to-end test run.** `QuorumPeerMainTest.testDiffSyncAfterSnap` was not run. Action: run it, plus a new integration test that puts a record in a running follower's SyncRequestProcessor queue, kills the leader, and checks for a leaked `SyncThread` and log/data-tree lag (R1).
3. **Unrepaired observations** (need more state or a design decision):
   - O1: `FlushTxnLog` adds ACK evidence even after `closeSocket`. Spurious ACKs are possible in the model (over-approximation).
   - O2: duplicate log appends are deduplicated; the code appends with a warning (`FileTxnLog.java:274-282`).
   - O3: restore uses the newest snapshot *by zxid*, but `LearnerSyncSnapshot` overwrites `snapZ` even when an older, higher-zxid snapshot exists. The leader's own `loadData` snapshot (`ZooKeeperServer.java:511`) is not modelled.
   - O4: same-epoch in-range TRUNC (`LearnerHandler.java:989-1006`) is omitted; I argued it is unreachable but did not check it.
   - O5: fuzzy SNAP serialization is not modelled.
   - O6: after TRUNC to an absent target, the model reports the surviving record's id where the code reports the target.
   - O7: process shutdown during the UPTODATE window is modelled only through `GracefulShutdown`.
4. **Invariant issues recorded, not edited:**
   - I1: `OrderedHistories.Ordered(durable)` can be violated by faithful behaviour, because leaked-processor flushes can append below the log tail after TRUNC/SNAP.
   - I2: `DurableHistoryConsistent` and `LeaderCompleteness` may now flag faithful code effects (the stale record after SNAP or TRUNC(0)), so the expected-result labels of existing hunts need review.
   - I3: no property covers the reverse lag that R1 introduces (disk ahead of the reported data tree).
   - I4: `NormalAckHasDurabilityEvidence` is weakened by O1.
5. **Witnesses are model-level plus unit-level probes.** Whether D2/D3 lead to a real inconsistency end-to-end (e.g. TRUNC(0) leaving an uncommitted txn on disk) has not been shown in a running ensemble.
6. **Coverage is limited.** All TLC runs were bounded and time-capped (3 servers, MaxTxn ≤ 3, MaxEpoch ≤ 3), and several canaries did not reach their witness within 180 s. Next stage: a properly budgeted campaign, with `-simulate` for the deep canaries.
7. **Line citations.** Line numbers were spot-checked for the cited update paths, not for every comment in the spec.
8. **Build side effects.** Building wrote `target/` directories into both source trees. Source files were not modified; the only addition is the one new test file.
