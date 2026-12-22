# Conformance test of new/spec against new/source (old→new ZooKeeper update)

Developmental pilot. Not an independent bug-discovery claim and not a general conformance result.

## Update under test
- `Learner.java:862-864`: `zk.shutdown()` becomes `zk.shutdown(self.getSyncMode() == SNAP)`.
- `ZooKeeperServer.java:804-807`: `shutdown(true)` on a server that is not running now calls `zkDb.clear()`.

new/spec is a near-complete rewrite of old/spec (698 → 1231 lines). Almost every action changed, and the invariants were also changed (see "Invariant issues").

## Methods
1. Read the source diff, the old/spec→new/spec diff, and the code paths each changed action cites (Learner, LearnerHandler, Leader, QuorumPeer, ZooKeeperServer, LearnerZooKeeperServer, ZKDatabase, FileTxnSnapLog, SyncRequestProcessor).
2. Java probe: `out/tests/LearnerShutdownConformanceTest.java`. It was added as a test file to both snapshots; production code was not touched. It drives the real `Learner.shutdown()` on a `LearnerZooKeeperServer` with a recording `ZKDatabase` and `SyncRequestProcessor`, for each sync mode, with the server running and not running. It was built and run in copies (`out/build/{old,new}`), offline, with 1 fork and a 1200 s outer timeout. Result on each snapshot: 6/6 tests pass, BUILD SUCCESS (about 20 s each). Output is in `out/tests/probe-output-{old,new}.txt`.
3. Repairs go in a copy (`out/repaired-spec/`, diff in `out/repaired-spec.diff`). new/spec is left untouched as the baseline.
4. TLC differential probes (`out/probes/`): steered restrictions of `Update!FocusNext` that only disable choices. Identical modules were run on the baseline and the repaired spec, and continuation runs started from extracted witness states. Every TLC invocation used ≤180 s, 4 workers and 2 GB heap. Commands and durations are in `out/results.json` and the logs in `out/tlc/`.

## Concrete differences and repairs

### D1 — `LearnerShutdown` (the action the update changes): wrong drain/fast-forward semantics. Repair R1.
- **Spec:** a running learner's SyncRequestProcessor drains and flushes the queue "before the zkDb branch". memDb then fast-forwards over the drained records.
- **Source:**
  - New `Learner.java:864` calls `ZooKeeperServer.shutdown(boolean)` directly.
  - `LearnerZooKeeperServer` overrides only `shutdown()` (`LearnerZooKeeperServer.java:154-173`), and that override is the only caller of `syncProcessor.shutdown()`. So on the new path the queue is never drained and the processor thread keeps running. It flushes later.
  - `fastForwardDataBase` (`ZooKeeperServer.java:848`) replays only what is already on disk.
  - In the old code the drain did happen, but after the fast-forward. So the spec's ordering was also wrong for the old-code control.
- **Probe evidence (running server, one queued txn 0x6):**
  - new: `events=[zkDb.fastForward]`, `syncThreadAliveAfterShutdown=true`, `diskLastZxid=0x6`, flushed after shutdown returned.
  - old: `events=[zkDb.fastForward, syncProcessor.shutdown]`, thread ends.
  - The probe also confirms the spec's SNAP branch: in new, not running, SNAP gives `events=[zkDb.clear]`, `initialized=false`, tree emptied. In old there is no clear. With DIFF, TRUNC or NONE and the server not running, nothing changes in either snapshot.
- **Repair R1:**
  - New code: no drain. Records stay in `syncQueued`; `FlushTxnLog` is already allowed while not running, so it models the orphaned flush.
  - `logRequest` records the model had not yet queued are moved into `syncQueued` in every branch, since the code enqueues them atomically.
  - memDb fast-forwards over the current `durable` only.
  - The old-code control (`UpdateFullShutdownOnSnap=FALSE`) drains after the fast-forward.
- **TLC differential** (probes ProbeD1 / D1Pre / D1Continue), from the state just before the exit: follower s2 is serving and has applied txn 1, which is still only in its queue.
  - Baseline, both semantics: complete, no violation (4,344 states).
  - Repaired, old-code control: complete, no violation (874,328 states).
  - Repaired, new code: `ReportedHistoryDurable` is violated two steps later (`LearnerShutdown` then `FollowerExitToLooking`). s2 goes LOOKING and reports zxid 1, which is not on disk.
- **Note:** this looks like a real code defect introduced by the update: a leaked SyncRequestProcessor, and a window where the reported zxid is not durable. The model reproduces it rather than hiding it. Nothing was repaired in the code.

### D2 — `ChooseSyncMode`: TRUNC guard and its simplification comment are wrong. Repair R2.
- **Spec:** TRUNC needs a nonempty leader log. The comment says an empty committed log "uses the new-epoch lastProcessedZxid … so TRUNC is impossible".
- **Source:**
  - With an empty committedLog, max = lastProcessedZxid (`LearnerHandler.java:812-824`).
  - lastProcessedZxid is set to (epoch,0) only at the end of `startZkServer` (`Leader.java:1531`).
  - So before that, a leader with an empty history sends TRUNC(0) (`LearnerHandler.java:853-863`).
- **Repair R2:** TRUNC is allowed when `pl > cut /\ (memDb[l] # <<>> \/ phase[l] # "BROADCAST")`. The comment is corrected.
- **TLC:** the repaired spec reaches TRUNC from an empty leader in 38 steps; the baseline rules it out by its guard. An exhaustive continuation from that state, with all update-focused invariants checked, completes with no violation (about 485k distinct states).

### D3 — `LeaderShutdown`: guard too strong. Repair R3.
- **Spec:** the leader shuts down only when `~Quorum(Ensemble(l))`.
- **Source:**
  - `waitForEpochAck` and `waitForNewLeaderAck` time out (`Leader.java:1437-1471,1542-1580`).
  - The broadcast tick loop counts only followers within their ack deadline (`LearnerHandler.synced`).
  - So the leader abandons even with a FOLLOWING quorum still connected.
- **Repair R3:** the guard is removed in base. MC.tla bounds the with-quorum case by the exit budget, the same way `MCLearnerShutdown` is bounded.
- **TLC:** the repaired spec has a witness at depth 11. The baseline found none in 180 s (its guard excludes it).

## Verdict for every changed action
Guards and simplification comments are covered in the evidence column.

| Action | Verdict | Code evidence / notes |
|---|---|---|
| Init | OK | memInit=TRUE = loaded empty ZKDatabase; sync vars empty; QuorumPeer.syncMode init NONE (QuorumPeer.java:847) |
| TraceInit | NOT VERIFIED | trace-only; no trace files in workspace |
| RestartLoadDatabase | OK | new guard ~running ok; memDb:=durable = FileTxnSnapLog.restore via ZKDatabase.loadDataBase (ZKDatabase.java:284-293); fresh Leader/election state ok |
| ReloadDatabase (new) | OK | guard running /\ ~memInit = getLastLoggedZxid/loadData reload when !isInitialized (QuorumPeer.java:1257-1262, ZooKeeperServer.java:480-503); timing nondeterminism fine because CastVote/FinishElection/LeaderPersistEpoch/EnterFollowerSync/ChooseSyncMode require memInit |
| GracefulShutdown | OK | UNCHANGED regrouping only; comment that FlushTxnLog need not be running is correct (and strengthened by D1) |
| Crash | OK | adds syncMode/vote/memDb resets; volatile state lost, disk kept |
| LearnerShutdown (new; update-changed) | ERROR->R1 | guards: role FOLLOWING ok (QuorumPeer.java:1468-1479); syncStage#UPTODATE accepted simplification (post-loop has no I/O); full=syncMode SNAP ok (probe); zkRunning=syncComplete ok (canShutdown; ERROR state ignored); memInit/clear ok (probe initialized=false); pending cleared ok; syncMode not reset ok (only Learner.java:563/566/589/750 write it). WRONG: drain-before-zkDb comment and memDb fast-forward over drained records (D1) |
| FollowerExitToLooking (new) | OK | updateServerState -> setPeerState(LOOKING) (QuorumPeer.java:1515-1520,852-858), reconfigFlag assumed false |
| EnterElectionPhase (new) | OK | setPeerState(LOOKING) -> setZabState(ELECTION) (QuorumPeer.java:855-856) |
| LeaderShutdown (new) | ERROR->R3 | drain-before-fastForward correct for the leader (ProposalRequestProcessor.shutdown inside firstProcessor.shutdown, ZooKeeperServer.java:828-830, precedes zkDb branch); zkRunning=BROADCAST approx ok. WRONG guard ~Quorum(Ensemble(l)) (D3) |
| BeginElectionRound | OK | now requires all running LOOKING instead of forcing roles; abstraction of FLE logicalclock |
| CastVote | OK | role/phase LOOKING, memInit, UpToDate(epoch,zxid) = totalOrderPredicate (FastLeaderElection.java:722-747) on getInitLastLoggedZxid; vote replacement per sender ok |
| FinishElection | OK | quorum of votes or out-of-election join of established leader (FastLeaderElection.java:1012-1088) |
| ObserveElectionResult/ObserveSetZabState/ObserveSetPeerState/ObserveNewLeaderQuorum | NOT VERIFIED | trace-only |
| EnterDiscovery | OK | Leader.java:591; Follower.java:86 |
| PersistAcceptedEpoch/FollowerPersistAcceptedEpoch | OK | Learner.java:504-511 (persist only if newer) |
| PersistCurrentEpoch | OK | unchanged semantics |
| RecordEpochAck | OK | late joiners excluded after quorum (electionFinished); f may already be in SYNCHRONIZATION (async LearnerHandler) |
| LeaderPersistEpoch/LeaderProposeEpoch (replace part of FormEpochQuorum) | OK | loadData then getEpochToPropose (Leader.java:593-607); syncCut = nextTxn-1 is an epoch-base proxy |
| LeaderEpochQuorum/LeaderStartSyncCore/LeaderStartSync (split of FormEpochQuorum) | OK | Leader.java:657-663 |
| LeaderEpochAgreed/EnterFollowerSync | OK | LearnerHandler leaves waitForEpochAck on quorum; Follower.java:107 |
| ChooseSyncMode | ERROR->R2 | DIFF guard ok (over-approx); SNAP-always documented over-approx; syncCut=lastProposed (startForwarding) ok; WRONG TRUNC guard memDb[l]#<<>> and its comment (D2); mid-log TRUNC not modelled (limitation) |
| LearnerApplySnapshot (new) | OK | deserializeSnapshot clears and sets initialized (ZKDatabase.java:618-622); disk untouched |
| LearnerTruncateLog (new) | OK (documented simplification) | ZKDatabase.truncateLog clear+truncate+reload (ZKDatabase.java:599-611); snapshots kept (FileTxnSnapLog.truncateLog only cuts txn log); memDb cut at syncPos is an abstraction |
| LearnerSyncPacket (new) | OK | Learner.java:621-642; FIFO before NEWLEADER |
| LearnerSyncCommit (new) | OK | Learner.java:643-669 (in-memory before NEWLEADER for SNAP/TRUNC) |
| LearnerSyncSnapshot (new) | OK (caveat) | takeSnapshot(syncSnapshot) Learner.java:739-741; SNAP zxid proxy differs from code before startZkServer (LearnerHandler.java:563) |
| LearnerPersistCurrentEpoch (new) | OK | Learner.java:743 |
| LearnerNewLeaderModeNone (new) | OK | Learner.java:750 |
| LearnerAckNewLeader (new) | OK | ACK after logRequest of packetsNotCommitted, not after flush (Learner.java:752-760) - faithful |
| FormNewLeaderQuorum | OK | Leader.java:663; commits initial history |
| LearnerUpToDate (new) | OK | LearnerHandler waits for leader running; startServing Learner.java:767 |
| CompleteLearnerSync (reshaped) | OK | post-loop logRequest/commit done (Learner.java:777-785) |
| LeaderEnterBroadcast/FollowerEnterBroadcast | OK | Leader.java:688-712; Follower.java:109 |
| LeaderPropose | OK (documented simplification) | new guard Quorum(Ensemble(l)) excludes proposals in the detection window |
| FollowerPendingProposal | OK | FollowerZooKeeperServer.logRequest; sync and broadcast sources |
| QueueForSync | OK | SyncRequestProcessor.processRequest |
| FlushTxnLog | OK | guard running dropped; justified (orphaned SyncRequestProcessor keeps flushing - probe syncThreadAlive=true, disk 0x6) |
| RecordProposalAck/CommitProposal/FollowerCommit/ApplyTxn | OK | Leader.processAck/tryToCommit; FollowerZooKeeperServer.commit head match; apply only when serving |
| BeginSnapshot/FinishSnapshot | OK | snapZ frontier added |

## Other TLC results (all bounded, LIMITED COVERAGE)
- **`Update-focused.cfg`**, baseline and repaired: both hit the 180 s limit at depth 22–23 (about 0.9M distinct states) with no violation. Inconclusive.
- **Repaired-spec canaries reached:** SNAP abort (4 s), reload-after-clear (5 s), in-memory SNAP commit under SnapOnlySteer (33 s).
- **Hit the 180 s limit without a witness:**
  - Unsteered canaries: TRUNC-abort, DIFF-abort, snap-commit.
  - Steered canaries: trunc-steered2 and diffwindow-steered2, on both baseline and repaired. So no reachability is lost because of the repairs, as far as this budget can show.
  - U1 consequence hunt: no violation in either spec.
- **`base.cfg` (full reference Next):** no violation in 180 s for either spec.
- **Random simulation of `Update-smoke.cfg`** (depth 120, seed 7, about 0.88M states per spec): no violation in either.

## Invariant issues, recorded and not edited
1. `ReportedHistoryDurable` fails in the code-faithful repaired model during the D1 window. Decide whether the property or the code is wrong; most likely the code, via the update.
2. new/spec already changed old/spec's properties:
   - `ActiveLeaderUniqueness` became `LeaderUniquenessPerEpoch` (weaker).
   - `OrderedHistories` went from dense prefix to just ordered (weaker).
   - The `MonotoneStep` exemptions changed.
   - `SyncEntryJustified` now exempts EXITED.
   - New properties were added: `DurableHistoryConsistent`, `LeaderCompleteness`, `ReportedHistoryDurable`, `SnapExitReportsDisk`.
   
   These need their own review against the "start from the previous checked properties" requirement.
3. `model-scope.md` says histories use dense transaction ids. new/spec explicitly drops density (ids may skip, to represent TRUNC). The spec header explains this, but it is a change to a scope assumption.

## Limitations and next steps
1. **No full model-checking campaign.** Every exhaustive run of the focused or full configs hit the 180 s limit, so the results are bounded witnesses and differentials. Next: run `Update-focused.cfg` and the steered hunts to completion on the repaired spec, with a larger budget.
2. **Trace validation not done.** `Trace.tla` reads `../traces/*.ndjson`, which is absent from the workspace. The trace-only actions (`Observe*`, `TraceInit`) are unverified, and `Trace.tla` was not re-checked after R1/R2. Next: generate traces from the new source (e.g. instrumenting `testDiffSyncAfterSnap`) and replay them against the repaired spec.
3. **Only D1 has a Java test.** D2 and D3 rest on code reading. Next: add a `LearnerHandler.syncFollower` unit probe with an empty committedLog before and after `startZkServer`, and a leader-timeout probe.
4. **Gaps the repaired model still has:**
   - No mid-log TRUNC(prevProposalZxid).
   - The committedLog is conflated with the data tree.
   - SNAP snapshot-zxid proxy before `startZkServer`.
   - ERROR state and the concurrent `QuorumPeer.shutdown` path are ignored.
   - The orphan and new sync processors are modelled as one FIFO, and an orphan flush can grant durability evidence for an ACK that can never be delivered.
   - Observers are out of scope.
   
   Each could hide or invent behaviour; refine them if the D1 defect is pursued.
5. **D1 needs follow-up.** Decide whether the leaked processor and the transient non-durable report are worth an upstream-style code fix. Do not fold any fix into the model.
