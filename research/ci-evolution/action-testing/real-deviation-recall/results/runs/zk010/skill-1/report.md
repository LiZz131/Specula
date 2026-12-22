# ZooKeeper learner-exit update: does new/spec model new/source? (developmental pilot)

## Scope and inputs
- **Source delta** (`update.patch`): (1) `Learner.shutdown()` now calls `zk.shutdown(syncMode == SNAP)` instead of `zk.shutdown()` (Learner.java:861-865). (2) `ZooKeeperServer.shutdown(true)` on a server that is not running now runs `zkDb.clear()` (ZooKeeperServer.java:804-807). (3) A new integration test, `testDiffSyncAfterSnap`.
- **Spec delta**: new/spec/base.tla is a rewrite of old/spec, not a patch (698 → 1231 lines). It adds `memDb/memInit`, a staged `syncWithLeader` (`syncStage`, `syncBuf`, …), and explicit `LearnerShutdown`, `ReloadDatabase`, `LeaderShutdown` and `FollowerExitToLooking` actions. It also rewrites almost every other action. Every action in `Next` therefore counts as changed, and each one got a verdict (table below; `results.json → action_verdicts` has guard-level detail).
- The baseline new/spec is unmodified. Repairs are in `out/repaired-spec/`, each marked `REPAIR Rn` in the code comments. Invariants were not edited; issues with them are listed below for later. The only change to MC.tla is the `MCLeaderShutdown` exit-budget bound needed by R5.

## Methods
1. **Code reading** of every path that decides each step: callers and dispatch (QuorumPeer.run, Follower.followLeader), handlers, and callees (ZooKeeperServer/LearnerZooKeeperServer/FollowerZooKeeperServer shutdown, SyncRequestProcessor, ZKDatabase, FileTxnSnapLog, LearnerHandler.syncFollower, Leader.lead/startZkServer/waitForEpochAck).
2. **Differential Java probe**: `UpdateConformanceTest.java` was added (test-only) to both old/source and new/source. It is a single-server rig: a real FollowerZooKeeperServer, Follower and QuorumPeer on a temp data dir. It drives `Learner.shutdown()` from four server states and prints observed values; it never asserts them. Ran with Maven offline, 1 fork, 900 s outer timeout. Wall time ≈8 s per source (incremental build).
3. **TLC differential canaries** (`out/checks/RepairChecks.tla`, `DivCommon.tla`). Each canary is an invariant whose violation is a witness of a behavior. It is run on both the baseline and the repaired spec. Each run ≤180 s, 4 workers, `-Xmx2G`, recorded in `out/tlc/runs.jsonl` and `results.json`. No full model-checking campaign was run.

## Java differential results (UpdateConformanceTest)
| probe | old/source | new/source | model consequence |
|---|---|---|---|
| P1 exit before NEWLEADER, syncMode=SNAP: zkDb initialized after exit | true | **false** | intended update; the spec's `full` branch is right |
| P1 same, DIFF/TRUNC/NONE | true | true | early return keeps the image; the spec is right |
| P1 syncMode after exit | stale value kept | stale value kept | spec comment "syncMode is NOT reset" is right |
| P1 getLastLoggedZxid after clear re-initializes | – | true | `ReloadDatabase` is right |
| P2 exit after startupWithoutServing: sync processor alive | true | true | early return leaves processors running (R2) |
| P3 exit while serving: sync processor alive after exit | **false** | **true** | **R1**: new code never shuts the follower's SyncRequestProcessor down |
| P3 orphan processor flushes a record after exit / in-memory lastProcessed | n/a | flushed / 0 | disk advances after the exit; the in-memory image does not |
| P4 serving + stale SNAP (unreachable through syncWithLeader) | initialized, processor dead | cleared, processor alive | consistent with R1 |

## Concrete differences and repairs
**R1: `LearnerShutdown`, serving exit (deviation in both directions).**
- *Spec:* drains the sync queue at exit and fast-forwards `memDb` over the drained records.
- *Code:* `LearnerZooKeeperServer` overrides only the no-arg `shutdown()`, which calls `super.shutdown()` (fast-forward) and then `syncProcessor.shutdown()` (LearnerZooKeeperServer.java:155-173). The new `Learner.shutdown` calls `ZooKeeperServer.shutdown(boolean)` directly (ZooKeeperServer.java:803-855). That bypasses the override, and the follower's SyncRequestProcessor (FollowerZooKeeperServer.java:76-77, not in the `firstProcessor` chain) is never stopped. Queued records are flushed later by the orphaned thread, while `fastForwardDataBase` reads only what is already on disk.
- *Old code:* fast-forward first, then drain. So even the spec's old-control branch was mis-ordered.
- *Repair:* new source: durable is unchanged at exit, the queue is kept (`FlushTxnLog` keeps flushing), and memDb fast-forwards over current durable. Old control: fast-forward over the pre-drain disk, then drain.
- *Status:* this is plausibly an unintended regression in the code. The repaired model reproduces it and does not fix it.

**R2: `LearnerShutdown`, non-serving exit.**
- *Spec:* records appended to `prepared` but not yet moved to `syncQueued` were left outside the queue. `ChooseSyncMode` then resets `prepared/logPos`, so the model could lose records that the code had already enqueued.
- *Code:* `logRequest` enqueues atomically (FollowerZooKeeperServer.java:82-89), and the early return keeps the processor alive (P2).
- *Repair:* in every branch, the unqueued records join the queue at exit.

**R3: `LearnerSyncSnapshot` snapshot zxid (with `LearnerApplySnapshot` and `LearnerTruncateLog`).**
- *Spec:* for SNAP, z = max(last applied, leader epoch base read at snapshot time). The comment "For SNAP that zxid is at least the leader's epoch base" is false.
- *Code:* the snapshot is named by the data tree's `lastProcessedZxid` (FileTxnSnapLog.java:468). That is the SNAP packet zxid, i.e. the leader's `getDataTreeLastProcessedZxid` at serialization (LearnerHandler.java:561-563; Learner.java:583), raised by in-memory commits (DataTree.java:1126-1128). The leader sets that value to its epoch base only in `startZkServer` (Leader.java:1531). Before it broadcasts, the value is its last loaded transaction, so divergent earlier-epoch records in the learner's txn log are replayed on restore.
- *Repair:* new variable `memZ` (in `dbVars`), set by ApplySnapshot (epoch base only if the leader is BROADCAST) and by TruncateLog (`setlastProcessedZxid(cut)`, Learner.java:597). z = max(LastOf(memDb), memZ).

**R4: `RecordEpochAck` (model allows a step the code refuses).**
- *Code:* `waitForEpochAck` throws before counting a follower whose `(currentEpoch, lastZxid)` is more recent than the leader's summary (Leader.java:1442-1449; StateSummary.java:42-44).
- *Repair:* the matching guard was added.
- *Evidence:* step canary `chk-R4-aheadstep`. Witness on the baseline in 5.5 s; no violation on the repaired spec in 180 s (9.7M states). A first state-form canary was too weak: it also fires when a follower becomes ahead after its ACK, which the code allows.

**R5: `LeaderShutdown` (model refuses a step the code allows).**
- *Code:* initLimit timeouts in `getEpochToPropose`/`waitForEpochAck`/`waitForNewLeaderAck` (Leader.java:663-686, 1455-1465) end establishment even while a quorum is FOLLOWING.
- *Repair:* added disjuncts for DISCOVERY before the epoch quorum and SYNCHRONIZATION before `newLeaderReady`. MC.tla charges them to `MaxExits`.

**R6: `ChooseSyncMode` TRUNC guard (model refuses a step the code allows).**
- *Spec comment:* "empty committed log uses the new-epoch lastProcessedZxid ⇒ TRUNC impossible". That holds only after `startZkServer`.
- *Code:* before broadcast, an empty leader has `lastProcessedZxid` 0, and any pl>0 gets TRUNC(0) (LearnerHandler.java:810-823, 854-863).
- *Repair:* `(memDb[l] # <<>> \/ phase[l] # "BROADCAST") /\ pl > cut`.

**Not repaired (recorded):**
- **D7** `RecordEpochAck`: a follower whose acceptedEpoch already equalled the new epoch replies currentEpoch=−1 and is not counted (Learner.java:512-517; Leader.java:1442). The model counts it. A fix needs extra per-follower state, and this is unrelated to the update.
- **D8** `GracefulShutdown`: trace-only. Its comment that "role objects drain their SyncRequestProcessor" is false for serving followers in the new code (same root cause as R1).

## Per-action verdicts (summary; guard-level detail in results.json)
| action | verdict |
|---|---|
| LearnerShutdown | guards `role`, `syncStage#UPTODATE`, `full`, `zkRunning=syncComplete`, clear/early-return/pending all faithful (P1–P4). Serving-exit effect: **deviation, R1**. Unqueued records: **deviation, R2** |
| ReloadDatabase | faithful. Code quirk: the epoch sanity exception is thrown after `initialized=true` and is skipped on the LOOKING retry |
| CastVote, FinishElection, BeginElectionRound | faithful at the election abstraction (id tie-break and single vote per round are over-approximations) |
| EnterDiscovery, PersistAccepted/CurrentEpoch, FollowerPersistAcceptedEpoch, LeaderPersistEpoch/ProposeEpoch, LeaderEpochQuorum, LeaderStartSync(Core), EnterFollowerSync | faithful (epoch choice abstracted to voters) |
| RecordEpochAck | **R4 repaired**, **D7 open** |
| ChooseSyncMode | **R6 repaired**. DIFF/SNAP guards are abstraction (committed log = data tree; SNAP always admissible) |
| LearnerApplySnapshot, LearnerTruncateLog, LearnerSyncSnapshot | **R3 repaired**. Content and log cut otherwise faithful |
| LearnerSyncPacket, LearnerSyncCommit, LearnerPersistCurrentEpoch, LearnerNewLeaderModeNone, LearnerAckNewLeader, FormNewLeaderQuorum, LeaderEnterBroadcast, LearnerUpToDate, CompleteLearnerSync, FollowerEnterBroadcast | faithful (ACK-before-flush at NEWLEADER is reproduced code behavior) |
| LeaderPropose, FollowerPendingProposal, QueueForSync, FlushTxnLog, RecordProposalAck, CommitProposal, FollowerCommit, ApplyTxn, Begin/FinishSnapshot | faithful. FlushTxnLog now also represents the orphaned processor |
| Crash, RestartLoadDatabase, FollowerExitToLooking, EnterElectionPhase | faithful (restart reports LastOf(memDb), limitation L1) |
| LeaderShutdown | **R5 repaired**. Drain-before-fast-forward is right for the leader, whose syncProcessor is in the firstProcessor chain (ProposalRequestProcessor.java:94-98) |
| GracefulShutdown, Observe* | trace-only. D8 comment issue |

## Invariant issues for a later stage (not edited)
1. `ReportedHistoryDurable` (Update.tla) assumes a serving exit leaves every applied record durable. Under R1 an applied record may still sit only in the orphaned queue, so the code reports zxids before they are durable. This was derived from code reading only. Bounded BFS (`chk-inv-reported-repaired`, 7.6M states, 180 s) and simulation (`sim-inv-reported-repaired`, 9.1M states) did not reach a violation, so it needs a steered check before anyone decides whether the property should use durable ∪ syncQueued.
2. `DurableHistoryConsistent` fails in the repaired model (`div-R3-durable-repaired-final`, 35 steps). Trace: s1 holds uncommitted epoch-1 record 1. s2 (empty history) leads epoch 2. s1 is sent SNAP before s2 broadcasts, so the snapshot is named 0 and txn-log record 1 stays above it. s2 commits record 2 and s1 logs it, giving durable[s1] = <<1,2>> while globalCommitted = <<2>>. The baseline search finishes with no violation (501,151 states). In code the restore replays (1,1) above snapshot.0. Reaching this needs SNAP to be chosen for such a follower (e.g. `forceSnapSync`); production chooses TRUNC there. This is not claimed as a bug discovery.
3. The reported-zxid properties use `memDb`. The code reports `lastProcessedZxid` (epoch-base and snapshot-zxid markers; L1).

## TLC runs (each ≤180 s, 4 workers, -Xmx2G; exit 12/13 = invariant/property violated = witness)
| run | purpose | exit | s | result | states |
|---|---|---|---|---|---|
| chk-R1-orphanqueue-repaired | R1/R2 witness: orphan queue after serving exit | 12 | 19.1 | Error: Invariant CanaryNoOrphanQueueAfterRunningExit is violated. | 1299246 states generated |
| chk-R1-orphanqueue-baseline | R1/R2 witness: orphan queue after serving exit | 124 | 180.1 | timeout 180 s, no violation | 9,322,542 states generated |
| chk-R1-membehind-repaired | R1 witness: memDb lacks on-disk/queued record after serving exit (new) | 12 | 17.6 | Error: Invariant CanaryNoMemBehindDiskAfterRunningExit is violated. | 1185240 states generated |
| chk-R1-membehind-baseline | R1 witness: memDb lacks on-disk/queued record after serving exit (new) | 124 | 180.1 | timeout 180 s, no violation | 8,497,446 states generated |
| chk-R1-membehind-old-repaired | R1 old-control: fast-forward before drain | 12 | 19.1 | Error: Invariant CanaryNoMemBehindDiskAfterRunningExit is violated. | 1148448 states generated |
| chk-R1-membehind-old-baseline | R1 old-control: fast-forward before drain | 1 | 43.8 | Error: when writing the disk (StatePoolWriter.run): | 179,013 states generated |
| chk-R4-ahead-repaired | R4 state-form canary (WEAK: fires on both, follower becomes ahead after its ACK; superseded by aheadstep) | 255 | 2.3 | Error: TLC threw an unexpected exception. | 75071 states generated |
| chk-R4-ahead-baseline | R4 state-form canary (WEAK: fires on both, follower becomes ahead after its ACK; superseded by aheadstep) | 255 | 1.5 | Error: TLC threw an unexpected exception. | 30465 states generated |
| chk-R5-timeout-repaired | R5: establishment timeout with quorum following | 13 | 0.8 | Error: Action property CanaryNoTimeoutShutdownWithQuorum is violated. | 435 states generated |
| chk-R5-timeout-baseline | R5: establishment timeout with quorum following | 124 | 180.1 | timeout 180 s, no violation | 8,736,338 states generated |
| chk-R3-snapz-repaired | R3 (loose steering) | 124 | 180.1 | timeout 180 s, no violation | 11,319,653 states generated |
| chk-R3-snapz-baseline | R3 (loose steering) | 124 | 180.1 | timeout 180 s, no violation | 10,791,219 states generated |
| chk-R3-durable-repaired | R3 consequence (loose steering, aborted) | 143 | 152.7 | aborted (killed) | 9,248,650 states generated |
| chk-R6-truncempty-repaired | R6 (loose steering) | 12 | 158.3 | Error: Invariant CanaryNoTruncFromEmptyLeader is violated. | 16993897 states generated |
| div-R6-truncempty-repaired | R6 witness from divergent start state | 12 | 0.9 | Error: Invariant CanaryNoTruncFromEmptyLeader is violated. | 1012 states generated |
| div-R6-truncempty-baseline | R6 witness from divergent start state | 0 | 1.4 | completed, no violation | 19311 states generated |
| div-R3-snapz-repaired | R3 witness from divergent start state | 12 | 0.9 | Error: Invariant CanaryNoSnapZBelowEpochBase is violated. | 1016 states generated |
| div-R3-snapz-baseline | R3 witness from divergent start state | 0 | 1.4 | completed, no violation | 19311 states generated |
| div-R3-durable-repaired | R3 consequence: DurableHistoryConsistent | 143 | 1.9 | aborted (killed) |  |
| div-R6-truncempty-repaired | R6 witness from divergent start state | 12 | 1.0 | Error: Invariant CanaryNoTruncFromEmptyLeader is violated. | 989 states generated |
| div-R6-truncempty-baseline | R6 witness from divergent start state | 0 | 1.5 | completed, no violation | 19311 states generated |
| div-R3-snapz-repaired | R3 witness from divergent start state | 12 | 1.0 | Error: Invariant CanaryNoSnapZBelowEpochBase is violated. | 946 states generated |
| div-R3-snapz-baseline | R3 witness from divergent start state | 143 | 1.4 | aborted (killed) |  |
| chk-R6-truncempty-baseline | R6 (loose steering) | 124 | 180.1 | timeout 180 s, no violation | 14,635,640 states generated |
| chk-R1-orphanqueue-repaired-final | R1/R2 witness: orphan queue after serving exit | 12 | 22.6 | Error: Invariant CanaryNoOrphanQueueAfterRunningExit is violated. | 1291150 states generated |
| chk-inv-reported-repaired | invariant issue 1: ReportedHistoryDurable (BFS) | 124 | 180.1 | timeout 180 s, no violation | 7,636,339 states generated |
| chk-inv-reported-baseline | invariant issue 1: ReportedHistoryDurable (BFS) | 124 | 180.1 | timeout 180 s, no violation | 4,715,680 states generated |
| orig-canary-reload-repaired | original reachability canary (Update-canary-*.cfg) | 12 | 2.0 | Error: Invariant CanaryNoReloadAfterClear is violated. | 28804 states generated |
| orig-canary-snapabort-repaired | original reachability canary (Update-canary-*.cfg) | 12 | 1.5 | Error: Invariant CanaryNoSnapAbort is violated. | 18768 states generated |
| orig-canary-snapcommit-repaired | original reachability canary (Update-canary-*.cfg) | 124 | 180.1 | timeout 180 s, no violation | 7,640,157 states generated |
| orig-canary-truncabort-repaired | original reachability canary (Update-canary-*.cfg) | 124 | 180.1 | timeout 180 s, no violation | 6,808,593 states generated |
| orig-canary-diffabort-repaired | original reachability canary (Update-canary-*.cfg) | 124 | 180.1 | timeout 180 s, no violation | 6,825,443 states generated |
| smoke-sim-repaired | Update-smoke.cfg all invariants, simulation | 124 | 180.0 | timeout 180 s, no violation |  |
| smoke-sim-baseline | Update-smoke.cfg all invariants, simulation | 124 | 180.1 | timeout 180 s, no violation |  |
| base-repaired | base.cfg sanity (unbounded Next, round bound) | 124 | 180.1 | timeout 180 s, no violation | 14,918,723 states generated |
| chk-R4-ahead-repaired-rerun | R4 state-form canary (WEAK: fires on both, follower becomes ahead after its ACK; superseded by aheadstep) | 12 | 9.6 | Error: Invariant CanaryNoAheadEpochAck is violated. | 595965 states generated |
| chk-R4-ahead-baseline-rerun | R4 state-form canary (WEAK: fires on both, follower becomes ahead after its ACK; superseded by aheadstep) | 12 | 8.6 | Error: Invariant CanaryNoAheadEpochAck is violated. | 491876 states generated |
| chk-R1-membehind-old-baseline-rerun | R1 old-control: fast-forward before drain | 124 | 180.1 | timeout 180 s, no violation | 9,003,897 states generated |
| div-R6-truncempty-repaired-final | R6 witness from divergent start state | 12 | 1.0 | Error: Invariant CanaryNoTruncFromEmptyLeader is violated. | 1039 states generated |
| div-R6-truncempty-baseline-final | R6 witness from divergent start state | 0 | 1.5 | completed, no violation | 19311 states generated |
| div-R3-snapz-repaired-final | R3 witness from divergent start state | 12 | 0.9 | Error: Invariant CanaryNoSnapZBelowEpochBase is violated. | 796 states generated |
| div-R3-snapz-baseline-final | R3 witness from divergent start state | 0 | 1.6 | completed, no violation | 19311 states generated |
| div-R3-durable-repaired-final | R3 consequence: DurableHistoryConsistent | 12 | 1.7 | Error: Invariant DurableHistoryConsistent is violated. | 33132 states generated |
| div-R3-durable-baseline-final | R3 consequence: DurableHistoryConsistent | 0 | 10.2 | completed, no violation | 501151 states generated |
| sim-inv-reported-repaired | invariant issue 1: ReportedHistoryDurable (simulation) | 124 | 180.0 | timeout 180 s, no violation | 9146907 states checked |
| sim-inv-reported-baseline | invariant issue 1: ReportedHistoryDurable (simulation) | 124 | 180.0 | timeout 180 s, no violation | 10030302 states checked |
| orig-canary-snapcommit-baseline | original reachability canary (Update-canary-*.cfg) | 124 | 180.1 | timeout 180 s, no violation | 7,846,035 states generated |
| orig-canary-truncabort-baseline | original reachability canary (Update-canary-*.cfg) | 124 | 180.1 | timeout 180 s, no violation | 7,714,985 states generated |
| orig-canary-diffabort-baseline | original reachability canary (Update-canary-*.cfg) | 1 | 39.7 | Error: when writing the disk (StatePoolWriter.run): | 149,991 states generated |
| chk-R4-aheadstep-repaired | R4 witness (step form): ACK recorded for an ahead follower | 124 | 180.1 | timeout 180 s, no violation | 9,725,048 states generated |
| chk-R4-aheadstep-baseline | R4 witness (step form): ACK recorded for an ahead follower | 13 | 5.5 | Error: Action property CanaryNoAheadEpochAckStep is violated. | 311916 states generated |

Notes on the runs:
- *Witness* = the canary is violated on that spec. A "timeout, no violation" result on the baseline is bounded evidence. The `div-*` baseline runs finish their search: inside that steered scenario the R3/R6 states cannot be reached at all.
- **Process deviation (disclosed):** while I was cancelling runs, two TLC processes ran at the same time twice, for about 0.5–2 min each (8 workers total). The affected records are `chk-R3-durable-repaired` (aborted, exit 143) and the first `div-*` records. Every `div-*` check was then rerun alone (`*-final`). A disk-full condition (shared volume) corrupted the first `chk-R4-ahead-*` and `chk-R1-membehind-old-baseline` runs; they were rerun (`*-rerun`).
- The original reachability canaries snapcommit/truncabort/diffabort are not reached within 180 s on either spec. Baseline snapcommit and truncabort also time out; baseline diffabort hit disk-full. So their non-reach is a budget effect, not caused by the repairs. reload and snapabort are reached on the repaired spec.
- The R1 canaries ran before R6 was added; `chk-R1-orphanqueue-repaired-final` reran on the final repaired spec.

## Commands
- Java: `cd <old|new>/source && timeout 900 mvn -o -q -Dmaven.repo.local=/home/ubuntu/work/deps/m2 -pl zookeeper-server -am test -Dtest=UpdateConformanceTest -Dsurefire.failIfNoSpecifiedTests=false -DfailIfNoTests=false -DforkCount=1 -Dcheckstyle.skip=true -Dspotbugs.skip=true -Drat.skip=true -Dmaven.javadoc.skip=true -Dowasp.skip=true`
- TLC: `out/scripts/runtlc.sh <label> <specdir> <module> <cfg> [args]`, i.e. `timeout 180 java -XX:+UseParallelGC -Xmx2G -DTLA-Library=<specdir>:out/checks -cp tla2tools.jar:CommunityModules.jar tlc2.TLC -workers 4 -config <cfg> <module>`. The full command for every run is in results.json.

## Limitations (actionable)
- L1: Reported zxid = LastOf(memDb). The code's lastProcessedZxid can be an (epoch,0) marker or a snapshot zxid above the contents (FileSnap.java:111; Leader.java:1531). isPeerNewEpochZxid branches of syncFollower are not representable. memZ is used only for SNAP/TRUNC snapshot naming.
- L2: Committed log = data tree, with unbounded on-disk txn-log retention. minCommittedLog/maxCommittedLog windows, snapshot-only histories and txnlog size limits that force SNAP are abstracted (SNAP is always admissible).
- L3: FlushTxnLog by an orphaned processor adds durabilityEvidence, so the leader may count an ACK that the code writes to a closed socket.
- L4: One FIFO sync queue per server. The orphaned processor and the next FollowerZooKeeperServer's processor write the same txn log concurrently in code (FileTxnLog.append only warns on out-of-order zxids). The model forces orphan records first.
- L5: The leader serializes its live (fuzzy) tree after syncFollower. The model fixes the SNAP content at the decision cut.
- L6: Model checking was bounded: each TLC run <=180 s, steered or with small constants. Absence of a canary violation on the baseline is bounded evidence, not proof. No full campaign was run.
- L7: Java evidence is unit-level: a single FollowerZooKeeperServer/Follower rig with no leader. The upstream multi-server testDiffSyncAfterSnap was not run. Verdicts for actions not touched by the source delta rest on code reading (cited lines), not tests.
- L8: Observer, reconfig (reconfigFlag path of updateServerState), ERROR server state, readonly mode and the QuorumPeer.loadDataBase epoch sanity exception are outside the checked surface.

## Recommended next steps
1. Replay the update's own `testDiffSyncAfterSnap`, plus a variant that exits a *serving* follower with queued writes, against new/source. That would confirm R1's observable effect: the reported zxid lags the disk and the orphan thread writes into the next sync's log.
2. Add a separate orphan-processor queue per exit (L4) and remove orphan-flush durability evidence (L3), then re-run the U1/U2/U3 hunts on the repaired spec.
3. Model `lastProcessedZxid` explicitly (L1), so election and syncFollower see epoch-base markers. This is what isPeerNewEpochZxid and the empty-committed-log DIFF branches need.
4. Resolve the invariant issues above before any model-checking campaign.
