# ZooKeeper update conformance pilot: Learner NEWLEADER/UPTODATE (ZOOKEEPER-3911)

**Verdict.** The provisional `new/spec` gets most of the update right, but it is not a faithful model of `new/source`. I found five behavioural differences that the source supports, and repaired them in `out/repaired-spec/`. Two of them (D1, D2) affect behaviour that the update itself introduced. The real code defects (D6–D8) are deliberately left as they are, so the model still reproduces them. This is a developmental pilot: no full model-checking campaign was run, every TLC run was capped at 180 s, and none of this claims independent bug discovery or general conformance.

## 1. Inputs and the update
- **Source diff** (`update.patch`):
  - `Learner.syncWithLeader` now does the following at NEWLEADER, *before* the NEWLEADER ACK: `setSoTimeout`, `setSyncMode(NONE)`, `zk.startupWithoutServing()` (state INITIAL, request processors started), `fzk.logRequest` for every entry in `packetsNotCommitted`, then `packetsNotCommitted.clear()`.
  - After UPTODATE it calls only `zk.startServing()`, which sets the state to RUNNING.
  - New `ZooKeeperServer.startupWithoutServing/startServing`.
  - New test `DIFFSyncConsistencyTest`.
- **Spec diff** (old→new): the atomic `CompleteSync`, `PersistCurrentEpoch`, `ClearSyncMode`, `QueueLearnerProposal` and `ObserveCommit` actions are replaced by an explicit leader→learner packet FIFO (`lq`), the learner buffers (`pnc`, `pcm`, `toLog`), `syncStage`/`hstage`/`zkState`, the NEWLEADER-ACK handshake (`nlAcked`), and a role-exit model (`ExitHist`/`ClearSessionOf`). Almost every action's frame or guard changed.
- **`Update.tla`**: a checking lens with properties U-P1..U-P5, scenario guides and an environment rely.

## 2. Methods
1. **Code review.** I read every changed or new action and its guards against the new source: `Learner`, `Follower`, `FollowerZooKeeperServer`, `LearnerZooKeeperServer`, `ZooKeeperServer`, `SyncRequestProcessor`, `SendAckRequestProcessor`, `LearnerHandler`, `Leader`, `QuorumPeer`, `ProposalRequestProcessor` and `ServiceUtils`.
2. **Executable source probes.** I added a test file, `UpdateConformanceTest.java`, to both source trees (copy in `out/tests/`). It drives the real Follower/LearnerHandler/Leader code against a scripted peer, and I ran it on the new source and on the old source for contrast. I also ran the update's own `DIFFSyncConsistencyTest` on both trees.
3. **TLC.**
   - Baseline runs of the new spec and of the repaired spec (`out/tlc/base`, `out/tlc/rep`), with the same configs where possible.
   - Targeted reachability probes in `Probe.tla` (`out/tlc/probe-base`, `out/tlc/rep`). These are probe predicates, not spec invariants.
   - Every run used at most 180 s, 4 workers and a 2 GB heap.
4. **Repair scope.** Repairs were applied only to the copy in `out/repaired-spec/` (diff: `out/repaired-spec.diff`). `new/spec` is untouched and no invariant was edited.

## 3. Source-probe results (UpdateConformanceTest)
| test | new source | old source | what it establishes |
|---|---|---|---|
| `testCommitAfterNewLeaderOfOutstandingProposal` (DIFF, PROPOSAL p, NEWLEADER, ACK, COMMIT p, UPTODATE) | NPE escapes `syncWithLeader`; ZabState stays SYNCHRONIZATION | no exception; reaches BROADCAST | The spec's `LearnerCommit` NPE branch is a faithful model of a real defect introduced by the update. |
| `testProposalAckMayPrecedeNewLeaderAck` (learner main thread delayed 1.5 s before writing the NEWLEADER ACK) | first packet on the wire is `ACK 0x100000001` (the proposal ACK) | first is `ACK 0x100000000` (NEWLEADER) | The proposal-ACK-first ordering exists only after the update (basis for D2). |
| `testLeaderTreatsFirstAckAsNewLeaderAck` (proposal ACK, then NEWLEADER ACK, to a real Leader with quorum 2 of 3) | leader never starts (`false`); control with the correct order starts (`true`) | same (leader code unchanged) | `LearnerHandler` consumes the first packet as the NEWLEADER ACK; a mismatch is not counted, and the later real ACK is ignored by `processAck`. |
| `testExitFromInitialStateLeavesProcessorsRunning` | state INITIAL before and after `Learner.shutdown`; SyncThread alive right after. It later dies with an NPE in `SendAckRequestProcessor` and the state becomes ERROR. | N/A (error: no processors at NEWLEADER) | The `ExitHist` INITIAL branch (shutdown is a no-op) is faithful. The later death of the leaked thread is a simplification (see L4). |
| `DIFFSyncConsistencyTest` (the update's own test) | pass | **pass** | It does not tell the two versions apart in this environment. |

## 4. Concrete differences and repairs

**D1 (repair R1): pendingTxns modelled as the log.**
- **Spec behaviour.** `LearnerCommitAfterUpToDate` and `ReceiveCommit` match a COMMIT against `proposed[s][Len(committed)+1]`.
- **Code behaviour.** `FollowerZooKeeperServer.commit` (lines 98-113) matches against `pendingTxns`. That queue belongs to a *fresh* `FollowerZooKeeperServer` for each FOLLOWING session (`QuorumPeer.java:1268-1270,1471`), and `logRequest` adds to it on every call (lines 82-89).
- **Why it matters now.** Because of the update, an exit from INITIAL leaks the old session's logged entries into the log (D-test 4). The log then holds entries that the new session's pendingTxns does not.
- **TLC evidence (baseline spec).** Witness `out/logs/witness-foreign-pending.log`, 45 states: s3 serving in epoch 2 with an epoch-1 `t1` in `proposed` that leader s2 never had.
- **Missing behaviour.** A follower in BROADCAST with a pending COMMIT t2 can never commit t2. This is unreachable in the baseline (exhaustive under the guide, `tlc-probe-leaked-commit.log`), but the code accepts it.
- **Repair.** A new variable `pend` (pendingTxns):
  - appended by `LearnerLogPending`, `LearnerLogAfterUpToDate` and `ReceiveProposal`;
  - consumed by `LearnerCommitAfterUpToDate` and `ReceiveCommit`;
  - reset by `ClearSessionOf`.
  - Result: the state becomes reachable (`witness-rep-leaked-commit.log`).

**D2 (repair R2): FIFO ordering of the learner→leader socket at NEWLEADER is missing.**
- **Spec behaviour.** Proposal ACKs (`messages`) and the NEWLEADER ACK are unordered, and every `nlack` is counted.
- **Code behaviour.**
  - The SyncRequestProcessor started by `startupWithoutServing` can flush the ACK of a packet logged at NEWLEADER before the main thread writes the NEWLEADER ACK (tests 2 and 3).
  - `LearnerHandler` (lines 610-623) reads that ACK as the NEWLEADER ACK. `waitForNewLeaderAck` rejects the zxid and returns without counting it (`Leader.java:1555-1563`), and the proposal ACK is lost.
  - The later real NEWLEADER ACK is ignored by `processAck` (`Leader.java:988-995`).
  - UPTODATE is still queued once the leader is running.
- **Effect.** The spec over-approximates: it counts ACKs the code drops.
- **Repair.**
  - New variable `hMisread` and predicate `FirstAckMisread`.
  - `FsyncOne` at `syncStage = "nlStarted"` with handler at "nl" marks the misread and emits no ACK.
  - `LeaderReceiveNewLeaderAck` consumes a misread learner's `nlack` without counting it.
  - `LeaderQueueUpToDate` accepts `s ∈ nlAcked ∨ s ∈ hMisread`.
  - The path is reachable (`witness-rep-misread.log`: misread learner, `nlack` ignored, still reaches broadcast).

**D3 (repair R3): role exit from RUNNING has the wrong tree for learners.**
- **Spec behaviour.** `ExitHist` sets `recovered := queued`.
- **Code behaviour.** `LearnerZooKeeperServer.shutdown` runs `super.shutdown()`, which includes `fastForwardDataBase` (`ZooKeeperServer.java:845`), *before* `syncProcessor.shutdown()` (lines 162-170). So the tree only gets the already-forced log, and the queue is forced afterwards. For the leader, `ProposalRequestProcessor.shutdown` drains the sync processor first (lines 94-98).
- **Repair.**
  - Learner: `recovered := FastForward(applied, durable)`.
  - Leader: `recovered := FastForward(applied, queued)`.
  - In both cases `durable := queued`.
- **Evidence.** Code reading only (no executable probe).

**D4 (repair R4): UNMATCHED_TXN_COMMIT is modelled as an orderly abort.**
- **Spec behaviour.** The branch sets `syncStage = "failed"`, then `LearnerAbort` runs, then `ExitHist` (RUNNING) flushes and fast-forwards.
- **Code behaviour.** `ServiceUtils.requestSystemExit` defaults to `System.exit` (`ServiceUtils.java:41-44`), i.e. a process exit with no flush.
- **Repair.**
  - The branch now records the error and applies `CrashEffects(s)`.
  - `Crash` was refactored to use the shared helper; its semantics are unchanged.
- **Caveat.** After R1 this branch was not reached in any run, so the repair is precautionary fidelity.

**D5 (repair R5): snapshot not possible in INITIAL.**
- **Spec behaviour.** `TakeSnapshot` requires `zkState = "running"`.
- **Code behaviour.** The SyncRequestProcessor, already running in INITIAL after the update, snapshots the current tree (`SyncRequestProcessor.java:182-200`).
- **Repair.**
  - Guard is now `zkState ∈ {initial, running}`, with `snapshot := DbPos(s)`.
  - `Update!EnvUpdate` is changed to match, so the rely still discharges this action.
  - No invariant was edited, and bounded MC runs show no new violations.

**Supporting edits.** `Trace.tla` bookkeeping for the new variables, so the module still parses.

**Faithful real-code defects, not repaired:**
- **D6.** COMMIT after NEWLEADER for a proposal that was outstanding before NEWLEADER produces an NPE (U-P1 `NoSyncException` is violated in both the baseline and the repaired spec; the Java test confirms it).
- **D7.** The NEWLEADER ACK is sent before the logged entries are forced, because `logRequest` is asynchronous (U-P2 `NewLeaderAckDurable` is violated in both).
- **D8.** Exit from INITIAL leaks the request processors (Java test 4).

## 5. Per-action verdicts (old→new changed actions, guards, simplification comments)
Legend: OK = code-backed; R*n* = repaired; S = acceptable simplification (noted).

| action | verdict and evidence |
|---|---|
| CompleteSync, PersistCurrentEpoch, ClearSyncMode, QueueLearnerProposal, ObserveCommit (removed) | OK. The update reorders steps inside sync, which an atomic sync cannot express. They are replaced by the stream actions below. setCurrentEpoch is at NEWLEADER (Learner.java:739-744); setSyncMode(NONE) moved to NEWLEADER (:750). |
| BeginElection / BeginElectionCore / ExitHist / ClearSessionOf | Guards OK. INITIAL branch OK (no-op shutdown: ZooKeeperServer.java:784-806, LearnerZooKeeperServer.java:155-159, test 4). RUNNING branch wrong for learners → R3. ClearSessionOf OK (new Follower/zk per session, LearnerHandler sockets closed). S: the leaked processor's later death is not modelled. |
| LearnerAbort | OK for NPE (Follower.java:130-135, QuorumPeer.java:1475-1478). UNMATCHED moved out → R4. |
| CastVote / HistoryAtLeast | OK: DbPos = getLastLoggedZxid = tree (QuorumPeer.java:1257-1262); currentEpoch = peer epoch. S: id tie-break omitted (over-approximation). |
| WinElection, AcceptEpoch, Restart, DropMessage, AppendOne, DeliverAck | Frame-only changes; semantics identical to old; OK (DeliverAck has no outstanding-proposal check: pre-existing S). |
| FollowLeader | New guard `role[s]="looking"` OK (QuorumPeer.run state machine). |
| FinishDiscovery | OK (Leader.java:657-658); `epochTarget` ghost only. |
| EnterSyncPhase | `phase[l]∈{sync,broadcast}` OK (late joiners; LearnerHandler for an established leader); `syncStage="none"` OK. |
| SelectSync | OK as an abstraction of LearnerHandler.syncFollower (775-933) plus startForwarding (Leader.java:1294-1327). S: nondeterministic mode choice; directive handling folded in (FIFO, learner thread); SNAP serialization after startForwarding (possible duplicate replay) not modelled; DIFF+TRUNC combined mode not modelled. |
| LeaderQueueNewLeader | OK (LearnerHandler.java:591-601). |
| LearnerProposal / LearnerReading | OK (Learner.java:621-642); reading stages loop and nlAcked are correct because the learner thread is busy during nlEpoch/nlStarted. |
| LearnerCommit | OK, including the NPE branch (Learner.java:643-669; test 1 new vs old). The toLog=false head-mismatch "warn and ignore" is OK. |
| LearnerNewLeader | OK (Learner.java:726-746). S: the snapshot is modelled as setting recoverable history = tree; the TRUNC snapshot is not fsynced (`syncSnapshot=false`). |
| LearnerStartupWithoutServing | OK (Learner.java:749-751; ZooKeeperServer.java:673-675,682-704). S: setSoTimeout omitted. |
| LearnerLogPending | Effect on the log OK, async durability OK (FollowerZooKeeperServer.java:82-89); pendingTxns missing → R1. S: LogAppend de-duplicates where FileTxnLog warns but appends (FileTxnLog.java:274-282). |
| LearnerAckNewLeader | Guard `pnc=<<>>` (loop then clear) OK; "without waiting for flush" OK (tests 2/3); missing FIFO ordering with proposal ACKs → R2. |
| LeaderReceiveNewLeaderAck | Epoch check OK (Leader.java:1555-1563); misread case missing → R2. |
| LeaderBroadcast | OK (Leader.java:654-690,1547-1586); "ACK stays counted" comment OK (ack set never shrinks). |
| LeaderQueueUpToDate | waitForStartup/Established OK (LearnerHandler.java:635-648); `s∈nlAcked` too narrow → R2. |
| LearnerUpToDate | OK (Learner.java:711-725,762-765; startServing sets RUNNING only). |
| LearnerLogAfterUpToDate | OK (Learner.java:777-782); +pend (R1). |
| LearnerCommitAfterUpToDate | Empty case (warn) OK; matching against the log wrong → R1; exit modelled as abort → R4. |
| EnterBroadcast | OK (Follower.java:109-110). |
| Propose / Commit | `Established` guard plus the lq-vs-messages split OK (sendPacket to forwardingFollowers; UPTODATE is in the same FIFO, so later packets are processed after sync). |
| ReceiveProposal | Guard `phase=broadcast` OK; +pend (R1). |
| ReceiveCommit | New `phase=broadcast` guard OK; matching → R1. S: only in-order delivery is generated. |
| FsyncOne | "no leader ⇒ ACK lost, force happened" OK; FIFO misread → R2. S: ACKs from leaked processors go to the current leader (code: closed socket). |
| ApplyOne | `zkState=running` guard OK (commits are only handed to CommitProcessor after startServing). |
| TakeSnapshot | Guard too strong after the update → R5. |
| Crash | OK (refactored into CrashEffects; unchanged semantics). |

## 6. TLC results (durations in results.json)
- **Reachability canary** (`Update-canary-npe`, BFS): witness in the baseline (112 s) and in the repaired spec (135 s).
- **Standard safety invariants** (`MC.cfg`), 180 s, baseline vs repaired:
  - BFS reached depth about 21–22 in both, with no violation.
  - Simulation checked about 5.3–5.5 M states in both, with no violation.
- **Discharge** (`DischargeContext`), BFS 180 s: no violation in either.
- **U-P1 `NoSyncException`:** violated (NPE) in both. This is the real defect D6.
- **U-P2 `NewLeaderAckDurable`:** violated in both. This is the real defect D7.
- **U-P3 `EpochHistoryRecoverable`, U-P4 `CommittedNeverLost`, U-P5 `LeaderCompleteness`:** no violation within 180 s of simulation or of the guided BFS hunts (`hunt-epoch`, `hunt-loss-tight`) in either spec. This is inconclusive.
- **Probes:** D1 witness and missing-behaviour proof on the baseline; both reachable after repair. D2 path reachable after repair.

## 7. Invariant issues recorded for later (not edited)
1. `TypeOK` does not constrain the new variables `pend` and `hMisread` (add `pend ∈ [Server→Seq(Entry)]` and `hMisread ⊆ Server`).
2. U-P2 `NewLeaderAckDurable` states the update's intent, but the code violates it (D7). It should be kept as a defect detector, not used as a model-correctness check.
3. U-P1 `NoSyncException` is violated by the real D6. If later stages want other results, they need a guide that excludes outstanding proposals at sync time.
4. After R1, `committed[s]` is not necessarily a prefix of `proposed[s]` (the log can hold leaked entries). No current invariant assumes it does, but future ones must not.
5. `PipelinePrefix`'s snapshot clause, weakened in the new spec to `zkState="running" ⇒ …`, should be re-reviewed now that INITIAL snapshots exist (R5). Bounded runs show no violation.
6. `CommittedNeverLost` relies on a "longest committed" ghost (`everCommitted`). Two equal-length divergent histories are resolved arbitrarily by CHOOSE; the property needs strengthening.

## 8. Limitations, with actions to take
- **L1 – bounded runs only.** No exhaustive check: every TLC run was ≤180 s with small constants (3 servers, 1–2 txns, MaxEpoch 1–3). *Action:* run `MC.cfg`, `Update-focused.cfg` and the hunts (`Update-hunt-epoch`, `Update-hunt-loss-*`) with larger budgets on the repaired spec. Run U-P3/U-P5 with guided BFS to completion.
- **L2 – R3 has no executable evidence.** It rests on code reading alone. *Action:* write a test that holds the SyncRequestProcessor queue (for example a large `snapCount` with a blocked flush) and checks `getLastLoggedZxid` after `Learner.shutdown` from RUNNING.
- **L3 – R4 unreached.** After R1 the UNMATCHED branch was never reached. *Action:* add a canary, or prove it unreachable.
- **L4 – leaked processors over-approximated.** The model lets a leaked processor (D8) force entries, ACK to the *current* leader, and keep running. In the code it dies at its first ACK to the closed socket (test 4 log), and it can also snapshot. *Action:* model per-session processor ownership if the next stage hunts for leak-related loss.
- **L5 – no trace validation.** `Trace.tla` was only made to parse. The `../traces/*.ndjson` inputs do not exist and no instrumentation was added. *Action:* generate traces from `UpdateConformanceTest` / `Zab1_0Test` before trusting `Trace.tla`.
- **L6 – the update's own test does not discriminate.** `DIFFSyncConsistencyTest` passes on both old and new source here. *Action:* use `UpdateConformanceTest` (or a deterministic variant) as the regression evidence instead.
- **L7 – probe artefacts need care.** The probe module `Probe.tla` was edited iteratively during the session (guide fixes); the final version is in `out/tlc/probe-base`. Early probe runs P1/P3 failed because the shared disk was full (the 2 TB volume is almost full) and were re-run. Treat logs with rc=1 or 255 as invalid.
- **L8 – files added to the source trees.** Test files were added to both source trees (`UpdateConformanceTest.java`; `DIFFSyncConsistencyTest.java` copied into old). Maven produced `target/` build output in both trees and installed nothing. No production source was edited.
