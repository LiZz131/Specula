# ZooKeeper update pilot: does new/spec faithfully model new/source?

**Bottom line:** The new spec gets the intended semantics of the update right: a SNAP-window exit clears memDb, and the peer reloads from disk before it next reports. It misses a side effect of the same change in `LearnerShutdown`: in new/source the follower's `SyncRequestProcessor` is no longer drained or stopped when it exits. I made 4 source-backed repairs (R1–R4) in `out/repaired-spec/`. With R1, the model reproduces what looks like a real new-code defect: `ReportedHistoryDurable` is violated. Invariants were not edited. This is a developmental pilot, not a conformance claim.

## Method
- Source diff (`diff -rq old/source new/source`): only `ZooKeeperServer.java` (lines 804-807: `shutdown(true)` on a non-running server now calls `zkDb.clear()`), `Learner.java` (line 864: `zk.shutdown(syncMode==SNAP)`) and a test changed.
- I read the old/new spec diff (base.tla 698→1231 lines; Update.tla and UpdateContinueMC1.tla are new). Then I checked every changed action against the new source, including unchanged call sites: Learner.syncWithLeader, LearnerHandler.syncFollower, Leader.lead/startZkServer, QuorumPeer.run/shutdown/getLastLoggedZxid, ZKDatabase, FileTxnSnapLog, SyncRequestProcessor, and the Follower/Learner/Leader ZooKeeperServer subclasses.
- TLC ran on the unmodified new/spec (baseline) and on out/repaired-spec. Limits: each run ≤180 s, 4 workers, `-Xmx2G`. I used:
  - small purpose-built probes (`out/checks/{baseline,repaired}`): action properties, and a hand-built start state (`R1Init.tla`);
  - every existing canary/hunt config on both specs.
- Scripts: `out/scripts/tlc.sh`, `suite.sh`, `suite2.sh`, `verdicts.py`. Logs: `out/runs/`. Full spec diff: `out/repaired-spec.diff`.

## Concrete differences and repairs

### R1: LearnerShutdown on a running follower (high, update-related)
- **Spec says:** the follower's `SyncRequestProcessor` "drains and flushes" atomically when it exits, and the fast-forward covers the drained records.
- **Code does:** the new `Learner.shutdown` calls `zk.shutdown(boolean)`.
  - `LearnerZooKeeperServer` overrides only `shutdown()`, which is the only place `syncProcessor.shutdown()` is called (LearnerZooKeeperServer.java:155-173).
  - `ZooKeeperServer.shutdown(boolean)` therefore runs directly (ZooKeeperServer.java:803-855). It stops the firstProcessor chain and fast-forwards. The follower's `SyncRequestProcessor`, which sits outside that chain (FollowerZooKeeperServer.java:70-77), keeps running and flushes later.
  - In the old code, the drain ran too, but *after* the fast-forward.
- **Repair:**
  - Updated branch: no drain. Records already handed to `logRequest` are enqueued atomically, and they reach disk later via the unguarded `FlushTxnLog`, or are lost on Crash.
  - Both versions: memDb fast-forwards over what is durable at exit time.
  - The old-control branch keeps the drain, after the fast-forward.
  - The GracefulShutdown comment is corrected (no behaviour change).
- **TLC evidence:**
  - From `R1Init`, baseline: the exit makes txn 1 durable in the same step (`probe-R1-baseline-ExitMadeDurable`, violated at state 2).
  - Repaired: txn 1 stays queued after the exit (`ExitLeftQueued` witness), and a leaked flush follows later.
  - Consequence: `probe-R1-repaired-consequence` violates `ReportedHistoryDurable` in 2.8 s. The same 180 s BFS on baseline found no violation.
  - The repaired runs of `Update-hunt-snap-steered`, `-snap-only-steered` and `-mc1-deterministic` hit the same trace pattern: CompleteSync → Apply(1) → LearnerShutdown → ExitToLooking. Baseline finds nothing in 180 s on any of them; for mc1-deterministic that run timed out, so it is no proof.

### R2: SNAP snapshot zxid in LearnerSyncSnapshot (medium)
- **Spec says:** the zxid is "at least the leader's epoch base" (`syncCut[leader]`).
- **Code does:**
  - The SNAP packet zxid is the leader's data-tree `lastProcessedZxid` at send time (LearnerHandler.java:563 → Learner.java:583).
  - That value becomes the epoch base only in `startZkServer` (Leader.java:1531). Before then it is the loaded zxid (Leader.java:593).
  - Restore replays log records above the snapshot zxid.
- **Repair:**
  - New variable `syncSnapBase`, set in ChooseSyncMode: `syncCut[l]` only if the leader has started (`LeaderServerStarted`, using phase BROADCAST as a proxy), else 0.
  - The snapshot zxid becomes `MaxNat(LastOf(memDb[f]), syncSnapBase[f])`.
  - Every UNCHANGED list, `Init`, `TraceBaseInit`, `ContinueInit` and the trace alias were updated for the new variable.
- **TLC evidence:**
  - Baseline witness (`probe-D1-baseline-sim`): durable <<1,2>> holding uncommitted epoch-1 records goes to <<>> on a SNAP from an empty epoch-2 leader that hasn't started. The code would keep and replay those records.
  - Repaired: the records are kept (`probe-D1-repaired-retain-witness`).
  - 180 s of simulation (27k traces) found no hidden drop.

### R3: ChooseSyncMode TRUNC guard (low-medium)
- **Spec says:** with an empty leader history, TRUNC is impossible.
- **Code does:** with an empty `committedLog`, max = `lastProcessedZxid` (LearnerHandler.java:802-815). Before the leader starts that is 0, so a peer reporting pl>0 gets `TRUNC(0)`.
- **Repair:** the TRUNC guard becomes `pl>cut /\ (memDb[l]#<<>> \/ ~LeaderServerStarted(l))`.
- **TLC evidence:** witness `probe-D2-repaired-truncempty-witness`.

### R4: Old-control SNAP exit in stage MODE (low; old-control only)
- **Code does:** leaving MODE means an exception inside `deserializeSnapshot`, which starts with `clear()` (ZKDatabase.java:618-622). So the tree is empty and uninitialized even under the old early return.
- **Repair:** memDb:=<<>> and memInit:=FALSE for that case. There is no effect when `UpdateFullShutdownOnSnap=TRUE`, because the full branch already clears.

## Verdict for each changed action (guards and simplification comments)
| Action | Verdict | Source | Guards / simplification comments |
|---|---|---|---|
| LearnerShutdown | ERROR->repaired (R1,R4) | Learner.java:850-866; ZooKeeperServer.java:784-786,803-855; LearnerZooKeeperServer.java:155-173; FollowerZooKeeperServer.java:70-90; SyncRequestProcessor.java:156-270; ZKDatabase.java:171-188,618-622 | role=FOLLOWING ok (QuorumPeer.java:1468-1479); syncStage#UPTODATE acceptable simplification (post-loop has no socket I/O; zk is RUNNING there, QuorumPeer.shutdown modeled by GracefulShutdown); full==(syncMode=SNAP) ok; zkRunning==syncComplete ok (startupWithoutServing=INITIAL at NEWLEADER, RUNNING only after startServing; ERROR state not modeled); 'drains and flushes' comment WRONG for new code (R1); 'old early return keeps image' wrong for SNAP/MODE (R4); syncMode not reset: correct (only Learner.java:563/566/589/750 write it); closeSocket-before-shutdown/no-ACK: correct; pending cleared: correct. |
| ReloadDatabase (new) | CONSISTENT | QuorumPeer.java:1101-1150,1257-1262; ZKDatabase.java:284-293 | guards running,~memInit ok; epochs unchanged ok because setCurrent/AcceptedEpoch write file before field (QuorumPeer.java:2164-2173). |
| FollowerExitToLooking (new) | CONSISTENT | QuorumPeer.java:1474-1479,1505-1520,852-858 | reconfigFlag path not modeled (out of scope). |
| EnterElectionPhase (new) | CONSISTENT | QuorumPeer.java:852-858 | split of nested setZabState(ELECTION) is a sound interleaving refinement. |
| LeaderShutdown (new) | CONSISTENT (simplified guard) | Leader.java:788-812; LeaderZooKeeperServer.java:150-155; ProposalRequestProcessor.java:94-98; ZooKeeperServer.java:828-850 | leader drains via firstProcessor chain before fast-forward: correct; guard ~Quorum(Ensemble) omits exception/timeout exits (under-approximation, noted). |
| RestartLoadDatabase | CONSISTENT | QuorumPeer.java:1086-1150, :847 syncMode init NONE | new resets (votedFor, epochAcks, newLeaderAcks, memDb:=durable, memInit) match a fresh process. |
| GracefulShutdown | CONSISTENT behavior; comment corrected | QuorumPeer.java:1538-1546; Learner.java:864 | follower no longer drains in new code; FlushTxnLog nondeterminism already covers it. |
| Crash | CONSISTENT | process loss | memDb/memInit/sync buffers volatile; durable/epochs survive. |
| BeginElectionRound | CONSISTENT (abstraction) | FastLeaderElection.lookForLeader | guard changed to 'all running peers LOOKING'; logical-clock abstraction. |
| CastVote | CONSISTENT | FastLeaderElection.java:722-747,867-875 | memInit guard reflects getInitLastLoggedZxid reload; replacing votes per sender ok. |
| FinishElection | CONSISTENT (abstraction) | FastLeaderElection.java:1012-1088 | out-of-election join without zxid check: matches code. |
| ObserveElectionResult / ObserveNewLeaderQuorum / ObserveSetZabState / ObserveSetPeerState | NOT VERIFIED (trace-only) | Trace.tla | trace NDJSON (../traces) not present; cannot replay. |
| EnterDiscovery (new) | CONSISTENT | Leader.java:591; Follower.java:86 |  |
| PersistAcceptedEpoch / PersistCurrentEpoch | CONSISTENT (unchanged semantics) | QuorumPeer.java:2164-2173 |  |
| FollowerPersistAcceptedEpoch (new) | CONSISTENT | Learner.java:483-526 |  |
| RecordEpochAck | CONSISTENT | Leader.java:1430-1471; LearnerHandler.java:530-547 | late ACKEPOCH from SYNCHRONIZATION peers allowed: ok. |
| LeaderPersistEpoch / LeaderProposeEpoch (new) | CONSISTENT (abstraction) | Leader.java:593-607,1391-1419 | syncCut[l]=nextTxn-1 as epoch base is an id abstraction of makeZxid(epoch,0). |
| LeaderEpochQuorum (was FormEpochQuorum) | CONSISTENT | Leader.java:657-658 |  |
| LeaderStartSync(Core) (new) | CONSISTENT | Leader.java:660-663 |  |
| EnterFollowerSync (new) | CONSISTENT | Follower.java:107 |  |
| ChooseSyncMode | ERROR->repaired (R3; records syncSnapBase for R2) | LearnerHandler.java:775-932; Leader.java:593,1531 | DIFF guard over-approximates (pl=0 always DIFF; code may SNAP) - acceptable; TRUNC comment WRONG before leader start (R3); SNAP always admissible = forceSnapSync abstraction; committed log == memDb[l] is a simplification (snapshot-loaded txns are not in committedLog); new-epoch peer zxids not representable. |
| LearnerApplySnapshot (new) | CONSISTENT (simplified image) | Learner.java:565-586; LearnerHandler.java:558-588; ZKDatabase.java:618-622 | exact image at cut vs fuzzy serialization: simplification. |
| LearnerTruncateLog (new) | CONSISTENT (simplified) | Learner.java:587-598; ZKDatabase.java:599-611; FileTxnSnapLog.java:502-524 | memDb drops snapshot contents above cut although code keeps them in the tree with lastProcessedZxid=cut; acknowledged in comment. |
| LearnerSyncPacket (new) | CONSISTENT | Learner.java:621-642; LearnerHandler.java:551-600 |  |
| LearnerSyncCommit (new) | CONSISTENT (blocking instead of warn/skip) | Learner.java:643-669 | code logs warning on mismatch; model blocks. |
| LearnerSyncSnapshot (new) | ERROR->repaired (R2) | Learner.java:583,739-741; LearnerHandler.java:563; Leader.java:1531; FileTxnSnapLog.java:243-303 | comment 'at least epoch base' WRONG when leader not started. |
| LearnerPersistCurrentEpoch (new) | CONSISTENT | Learner.java:743 |  |
| LearnerNewLeaderModeNone (new) | CONSISTENT | Learner.java:744-751 | ordering takeSnapshot -> setCurrentEpoch -> setSyncMode(NONE) -> startupWithoutServing -> logRequest -> ACK matches. |
| LearnerAckNewLeader (new) | CONSISTENT | Learner.java:752-760; LearnerHandler.java:603-627 |  |
| FormNewLeaderQuorum | CONSISTENT (Zab abstraction) | Leader.java:663 | initial history committed by NEWLEADER quorum. |
| LearnerUpToDate (new) | CONSISTENT | Learner.java:711-725,765-767; LearnerHandler.java:641-648 |  |
| CompleteLearnerSync | CONSISTENT | Follower.java:108-109; Learner.java:777-785 |  |
| LeaderEnterBroadcast / FollowerEnterBroadcast (new) | CONSISTENT | Leader.java:688-700; Follower.java:109 |  |
| LeaderPropose | CONSISTENT (abstraction) | Leader.java:1215-1256,739-780 | Quorum(Ensemble) guard removes detection-window proposals (stated abstraction). |
| FollowerPendingProposal | CONSISTENT | FollowerZooKeeperServer.java:82-89; Follower.java:165-203; Learner.java:752-757,778-782 | split from QueueForSync; R1 repair restores atomicity at exit. |
| QueueForSync | CONSISTENT | SyncRequestProcessor.java:273-279 | skip re-append of durable records is a model simplification. |
| FlushTxnLog | CONSISTENT (now also models leaked follower processor) | SyncRequestProcessor.java:156-250 | unguarded by running/role: matches leaked thread in new code. |
| RecordProposalAck | CONSISTENT (over-approx) | Leader.java:974-1041; SendAckRequestProcessor.java:40-60 | evidence from a leaked post-exit flush may be counted although the ACK goes to a closed socket (over-approximation). |
| CommitProposal | CONSISTENT | Leader.java:890-962 |  |
| FollowerCommit | CONSISTENT (blocking instead of exit/ignore) | FollowerZooKeeperServer.java:97-110; Follower.java:204-212 | code System.exit on mismatch / ignores empty queue. |
| ApplyTxn | CONSISTENT | FinalRequestProcessor.java:111-113; Learner.java:767 |  |
| BeginSnapshot / FinishSnapshot | CONSISTENT | ZooKeeperServer.java:517-536; SyncRequestProcessor.java:180-201 | snapZ advance new. |

**Update-focused conclusions:**
- The fullyShutDown branch is correctly modelled: `full == syncMode=SNAP`, the clear only when the server is not running, and the stale SNAP surviving into the next role (`QuorumPeer.syncMode` is written only in Learner).
- The reload is correctly gated on `memInit`, matching the lazy `getLastLoggedZxid` / `loadData` reload.
- Canaries for the SNAP abort and for reload-after-clear give witnesses in both specs within 2 s.

## TLC results summary (see results.json for all 85 runs)
- **Reachability canaries / MC hunts:** the same witnesses appear in baseline and repaired. One exception: `Update-canary-diffabort` found its witness at 157 s on baseline but timed out at 180 s on repaired. The same window is reachable in repaired via `Update-canary-diffwindow-steered2`, so I read this as timing, not a lost behaviour.
- **Violations in both specs (pre-existing, not caused by the update):**
  - `Update-continue-mc1-consequence` violates `DurableHistoryConsistent`: a TRUNC sync exits with a commit that exists only in memory.
  - The old-control `Update-hunt-snap-steered-oldcontrol` violates `ReportedHistoryDurable`. This is the differential control showing the pre-update bug.
- **Violations only in repaired:** `ReportedHistoryDurable`, all from the R1 undrained-exit pattern.
- **Inconclusive:** `Update-full`, `MC`-style, `base.cfg` and most hunt runs hit the 180 s limit without a violation. That is not a proof of anything.

## Invariant issues recorded for later (no invariants edited)
1. **I1:** `ReportedHistoryDurable` now flags the leaked, undrained follower `SyncRequestProcessor` in new code. Decide whether this is a defect witness (likely a real defect) or whether the property should treat queued records differently.
2. **I2:** The pre-existing MC-1 `DurableHistoryConsistent` violation (TRUNC in-memory-commit window).
3. **I3:** The expected old-control violation.
4. **I4:** `TypeOK`/`MCTypeOK` do not constrain `syncSnapBase`. Add `syncSnapBase \in [Server -> TxnOrNone]`.
5. **I5:** With R2, a forced SNAP from a leader that hasn't started keeps a divergent durable suffix, which may violate `DurableHistoryConsistent` with more transactions. `forceSnapSync` is test-only, so decide whether SNAP should stay "always admissible".
6. **I6:** Reported zxid = `LastOf(memDb)` cannot represent epoch-base zxids that carry no txn, so the `isPeerNewEpochZxid` paths aren't modelled.

## Limitations and next steps
- **Nothing was compiled or executed.** Every source claim comes from reading the code. The Java-dispatch conclusion in R1 (`shutdown(boolean)` not overridden) is the key fact. Confirm it with a unit test that checks the follower's `SyncRequestProcessor` thread is still alive after `Learner.shutdown` (new) versus joined (old).
- **Trace validation was not run:** `Trace.tla` reads `../traces/*.ndjson`, which isn't in the workspace. Rerun the trace cfgs once traces exist; they also need `syncSnapBase` in their state comparison.
- **Model checking was bounded and partial** (≤180 s per run, small constants; most full configs timed out). Run the planned full campaign on out/repaired-spec with larger budgets. Prioritise `Update-full`, `Update-open` and `Update-discharge` (the discharge obligation is unaffected because the new variable is in `syncVars`, but recheck).
- **`LeaderServerStarted`** uses phase BROADCAST as a proxy for "startZkServer has run" (a tiny window in the code).
- **Model abstractions that limit fidelity:**
  - Committed log == memDb.
  - Exact snapshot images rather than fuzzy ones.
  - Model blocks where code warns, skips or exits: commit mismatch, empty pending.
  - The server ERROR state is not modelled.
  - Observers are not modelled.
  - Leader exits only on loss of quorum.
  - Evidence from a leaked flush may be counted as an ACK although the ACK goes to a closed socket.
- **Verdicts marked CONSISTENT** were checked against the cited code but not exhaustively for every interleaving. The trace-only Observe* actions are unverified.
