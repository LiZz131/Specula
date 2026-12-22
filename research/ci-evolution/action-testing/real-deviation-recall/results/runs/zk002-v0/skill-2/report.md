# ZooKeeper update conformance pilot: ZOOKEEPER-3911 learner sync (old → new)

**Scope of claim.** This is a developmental pilot. It checks whether `new/spec` faithfully models `new/source` on the surfaces the update touches. It does not claim independent bug discovery or general conformance. The baseline `new/spec` is unchanged. Proposed repairs are in `out/repaired-spec/` (diffs: `out/repaired-spec.*.diff`). No invariant was edited.

## 1. What changed

**Source** (`update.patch`):
- `Learner.syncWithLeader`, case NEWLEADER (`Learner.java:726-761`): now does `setSoTimeout`, `setSyncMode(NONE)` and `zk.startupWithoutServing()` (request processors start, state INITIAL). It calls `fzk.logRequest` for every `packetsNotCommitted` entry, clears the buffer, and only then writes the NEWLEADER ACK.
- After UPTODATE: `zk.startServing()` (only `setState(RUNNING)`).
- `ZooKeeperServer.java:669-704`: new `startupWithoutServing` and `startServing`.
- New test: `DIFFSyncConsistencyTest`.

**Spec**: the old atomic `CompleteSync` / `PersistCurrentEpoch` / `ClearSyncMode` / `QueueLearnerProposal` / `ObserveCommit` actions were replaced by an explicit packet stream `lq` and the learner buffers `pnc`, `pcm`, `toLog`, plus `syncStage`, `hstage`, `nlAcked`, `zkState`, and 12 new sync actions. Every remaining action changed at least in its frame.

## 2. Method

1. Read the patch and diffed old/new spec definitions (script: 5 removed, 30 changed, 46 added). For each action I traced the code that decides the step: dispatch and caller filters (`LearnerHandler.run`, `Follower.followLeader`, `QuorumPeer` loop), the handler, and its callees (`FollowerZooKeeperServer.logRequest/commit`, `SyncRequestProcessor.run/shutdown`, `SendAckRequestProcessor`, `ZooKeeperServer.shutdown/canShutdown/takeSnapshot`, `LearnerZooKeeperServer.shutdown`, `ZKDatabase.truncateLog/fastForwardDataBase`, `FileTxnLog.append`, `Leader.waitForNewLeaderAck/processAck/waitForStartup`, `ServiceUtils.requestSystemExit`).
2. **Executable source probe** (new test file only): `new/source/.../quorum/SpecProbeNewLeaderAckOrderTest.java`.
3. **Regression**: existing `Zab1_0Test` and `DIFFSyncConsistencyTest` on new/source.
4. **TLC** (each run ≤180 s, ≤4 workers, 2 GB heap): smoke runs of baseline and repaired `MC.cfg` and `Update-focused.cfg`, plus `Update-discharge` simulation. Witness canaries (`Witness.tla`, a new module, not invariants) check that each repair adds or removes the intended behaviour. The same canaries were run on a baseline copy (`out/baseline-copy/`).

## 3. Concrete differences, repairs, evidence

| ID | Model action(s) | Direction | Source evidence | Repair |
|---|---|---|---|---|
| **R1 / D1** (update-introduced) | `FsyncOne`, `LearnerAckNewLeader`, `LeaderQueueUpToDate` (+`LeaderReceiveNewLeaderAck`) | The model always counts the learner's NEWLEADER ACK and every proposal ACK (it allows steps the code refuses). It never lets UPTODATE go to a learner that was not counted (it refuses steps the code allows). | Logging now happens before the NEWLEADER ACK (`Learner.java:752-760`), so `SyncRequestProcessor → SendAckRequestProcessor.processRequest` can write `ACK(proposal zxid)` first. `LearnerHandler.java:613-623` treats the first ACK it reads as the NEWLEADER ACK. `Leader.waitForNewLeaderAck` (`Leader.java:1555-1563`) returns on zxid mismatch without counting and without waiting. The handler still runs `waitForStartup` and queues UPTODATE (`:641-648`). The real NEWLEADER ACK later reaches `processAck`, which drops it (`(zxid & 0xffffffff)==0`, `Leader.java:988-995`). The swallowed proposal ACK is never processed. **Probe P1** (forces the learner thread to pause before the NEWLEADER-ACK write): packets after NEWLEADER = `[ACK:0x100000001, ACK:0x100000000]`. **Probe P2**: mismatched first ACK `counted=false returnedAfterMs=0`. | New state `preNlAck`. The first non-stale ACK written while `syncStage="nlStarted"` and the handler is at `"nl"` is swallowed and sets `preNlAck`. The later NEWLEADER ACK is then not sent as `nlack`. `LeaderQueueUpToDate` guard becomes `s ∈ nlAcked[l] ∨ preNlAck[s]`. Reset on new session. **Witness**: W1/W1b violated in the repaired model in 3 s (late joiner s1 gets UPTODATE with `preNlAck=TRUE`, s1 ∉ nlAcked). Baseline: W1 not violated in a 60 s simulation (the guard rules it out structurally). |
| **R2 / D6** | `ExitHist` (inside `BeginElection`/`LearnerAbort`) | The model sets a follower's tree to the whole queue on exit from RUNNING. The code's tree can be shorter (the model refuses code behaviours, e.g. a lower vote zxid). | `LearnerZooKeeperServer.shutdown` (`:155-174`) runs `super.shutdown()` first, which calls `zkDb.fastForwardDataBase()` (`ZooKeeperServer.java:836-848`) over the readable log. Only after that does `syncProcessor.shutdown()` drain and flush (`SyncRequestProcessor.java:254-271`). The leader drains first, via `ProposalRequestProcessor.shutdown` (`:94-97`). | Follower: `recovered' = L`, where L is any prefix of `queued` of length ≥ `Len(durable)` (falling back to `applied` if `applied` is not a prefix of L). The log is still flushed to `queued`. Leader unchanged. **Witness**: W2 violated in the repaired model (s2 exits with t1 queued: durable=[t1], tree=<<>>). Baseline: W2 holds in an **exhaustive** guided search (1,486,184 states, depth 98). |
| **R3 / D5** | `LearnerCommitAfterUpToDate` (and `LearnerAbort` for that error) | The model treats `UNMATCHED_TXN_COMMIT` as a role exit that flushes the queue and fast-forwards. The code exits the process (no flush). | `FollowerZooKeeperServer.commit:104-108` calls `ServiceUtils.requestSystemExit`, i.e. `System.exit` (`ServiceUtils.java:41-50`). There is no server shutdown hook (grep: no `addShutdownHook`). | The mismatch branch applies new `CrashEffects(s)` (factored from `Crash`) and records `syncError`. Not witnessed by TLC (see Limitations). |
| **R4 / D4** | `LearnerLogPending`, `LearnerLogAfterUpToDate`, `LearnerCommitAfterUpToDate`, `ReceiveProposal`, `ReceiveCommit` | The model uses the persistent log `proposed[Len(committed)+1]` as the pendingTxns head. When the log holds entries from an earlier session that are not in the tree (possible since the update: see the INITIAL no-op shutdown), the model raises a spurious `UNMATCHED_COMMIT` or blocks a commit the code performs. | `pendingTxns` is a field of `FollowerZooKeeperServer` (`:80`). A new object is created per `followLeader` (`QuorumPeer.makeFollower`). `logRequest` always appends (`:82-89`, no de-duplication, unlike the model's `LogAppend`). `commit`: empty → warn and return; head ≠ zxid → exit. | New state `pend` (per-session pendingTxns), reset at `SelectSync` and on session end. It is appended by every logRequest site and consumed by `fzk.commit` sites. Not witnessed by TLC (deep scenario; 150 s guided simulation found none in either model). |
| **R5 / D2** | `FsyncOne` (+`BeginElectionCore`, `Crash`) | After a session ends in INITIAL, the model routes ACKs from the still-running old SyncRequestProcessor to the *current* leader (it allows steps the code refuses). | Shutdown from INITIAL is a no-op (`canShutdown`, `ZooKeeperServer.java:784-786`; `LearnerZooKeeperServer.java:156`), so the old processor keeps running. Its `SendAckRequestProcessor.learner` is the old `Follower`, whose socket `Learner.shutdown` closed (`Learner.java:850-866`). The write fails and the ACK is lost (`SendAckRequestProcessor.java:40-56`). | New state `staleLen`: queue positions owned by processors of ended sessions. Their fsync emits no ACK. Cleared by crash, TRUNC, and the NEWLEADER snapshot. **Witness**: W5 (a stale tail exists) violated in the repaired model in 5 s. |
| **R6 / D8** | `SelectSync` (TRUNC) | The model sets the tree to the leader history H even when the on-disk history lacks part of H. | `ZKDatabase.truncateLog` (`:599-611`) runs `clear()`, truncates the log, then `loadDataBase()`, which rebuilds the tree from disk. | `recovered' =` the truncated durable history (equal to H whenever H is a prefix of `durable`). Not witnessed (W6 found nothing in 90 s of simulation). |
| **R7 / D9** | `TakeSnapshot` (+ `Update!EnvUpdate` rely) | The model forbids background snapshots in INITIAL (it refuses a code behaviour). | `SyncRequestProcessor.run`: `shouldSnapshot → zks.takeSnapshot()` runs whenever the processor runs, including INITIAL. `takeSnapshot` saves the current tree (`ZooKeeperServer.java:518-531`), which is `recovered` in INITIAL. | Guard `zkState ∈ {initial, running}`, `snapshot' = DbPos(s)`. `EnvUpdate` updated to match. **Witness**: W7 violated in the repaired model at depth 33. Baseline: none through depth 38 (170 s). |

Unrepaired source-backed deviation: **D3.** `LogAppend` de-duplicates a re-logged entry, so the model never re-ACKs it. The code appends a duplicate (`FileTxnLog.append:274-282` only warns) and ACKs it. A faithful repair needs duplicate log entries, which conflicts with the history-as-sequence abstraction used by invariants. This is deferred.

## 4. Verdict per changed action, guard, and comment

Abbreviations: **F** = faithful, with evidence covering caller, handler and callees. **R#** = repaired. **A** = declared or standing abstraction, no repair. **CD** = faithfully reproduces a code defect.

| Action | Verdict and guard/comment notes |
|---|---|
| Removed `CompleteSync`, `PersistCurrentEpoch`, `ClearSyncMode`, `QueueLearnerProposal`, `ObserveCommit` | **F**. Replaced by the fine-grained actions below. `ClearSyncMode` is now inside `LearnerStartupWithoutServing`, matching the moved `setSyncMode(NONE)`. |
| `BeginElection` | **F** except `ExitHist` (**R2**). Guard `acceptedEpoch<MaxEpoch` is a model bound. |
| `LearnerAbort` | **F** for NPE: `Follower.followLeader` catches `Exception` (`:130-135`) and the role exits. The UNMATCHED case is now a crash (**R3**). |
| `ExitHist` | Comment "from INITIAL nothing is shut down; processors keep running; tree not fast-forwarded": **F, CD** (`canShutdown`). RUNNING branch: **R2**. ACK routing of the surviving processors: **R5**. |
| `ClearSessionOf` | **F**. Socket close ends the handler sessions (`LearnerHandler` dies on read error). |
| `HistoryAtLeast` / `CastVote` | **F**. FLE `totalOrderPredicate` uses `getCurrentEpoch` and `getLastLoggedZxid`, which returns the tree's `lastProcessedZxid` (`QuorumPeer.java:1257-1262`). That is `DbPos`. Id tie-break: **A**. |
| `WinElection`, `AcceptEpoch`, `FinishDiscovery` | **F** (frame and ghost changes only; `Leader.lead:654-658`). |
| `FollowLeader` | **F**. New guard `role[s]="looking"` matches the QuorumPeer LOOKING→FOLLOWING transition. |
| `EnterSyncPhase` | **F**. `phase[l] ∈ {sync, broadcast}` allows late joiners (the LearnerHandler accepts after the leader is established). Guard `syncStage="none"`: **F**. |
| `DiffAllowed` / `TruncAllowed` / `SelectSync` | **F** on DIFF/SNAP: `writeToTxnLog = !snapshotNeeded` (`Learner.java:556-611`), with `startForwarding` order (toBeApplied pairs, then outstanding PROPOSALs; `Leader.java:1294-1330`). TRUNC tree: **R6**. Choosing the mode by prefix relation rather than zxid ranges or log retention: **A**. |
| `LeaderQueueNewLeader` | **F** (`LearnerHandler.java:591-601`, queued after the sync stream). |
| `LearnerReading` / `LearnerProposal` | **F**. Stages `loop` and `nlAcked` are the only points where the learner thread reads packets. Reconfig handling: **A**. |
| `LearnerCommit` | Comment "pif dereferenced unconditionally, empty buffer → NPE": **F, CD** (`Learner.java:645-646`, `pif.hdr` is evaluated first). Non-log branch head-match/warn and log branch `packetsCommitted.add`: **F**. |
| `LearnerNewLeader` | **F**: snapshot when SNAP/TRUNC (`snapshotNeeded`), `setCurrentEpoch`, `writeToTxnLog=true`. Atomic merge of takeSnapshot and setCurrentEpoch: **A** (see Limitations). |
| `LearnerStartupWithoutServing` | **F** (`Learner.java:749-751`; `startupWithServerState(INITIAL)` starts the processors). |
| `LearnerLogPending` | **F** for `logRequest`. Comment "durability is asynchronous": **F**. pendingTxns: **R4**. Duplicates: **D3** (unrepaired). |
| `LearnerAckNewLeader` | Guard `pnc=<<>>` (after `clear()`): **F**. ACK "without waiting for the log flush": **F, CD** relative to the update's own comment "make sure sync the uncommitted logs before commit". `logRequest` only enqueues. Ordering against proposal ACKs: **R1**. |
| `LeaderReceiveNewLeaderAck` | **F** for the epoch/zxid filter (`Leader.java:1556`). It never counts a swallowed ACK (**R1**). `quorumFormed` early return: **A**, with the same effect on UPTODATE. |
| `LeaderBroadcast` | **F**. Comment "ACK stays counted even if the learner fails": **F** (`newLeaderProposal.addAck` persists). Orphaned-suffix comment: **A**. |
| `LeaderQueueUpToDate` | `Established(l)` = `waitForStartup` (`zk.isRunning`): **F**. Guard `s ∈ nlAcked`: **R1**. |
| `LearnerUpToDate` | **F** (`break outerLoop`; ACK is ignored by `processAck`; `startServing → RUNNING`; tree = `recovered`). |
| `LearnerLogAfterUpToDate` | **F** (`Learner.java:778-782`). pendingTxns: **R4**. |
| `LearnerCommitAfterUpToDate` | Empty case warns and returns: **F** under **R4**. Mismatch: **R3**. Guard `pnc=<<>>` (all logs before commits): **F**. |
| `EnterBroadcast` | **F** (`setZabState(BROADCAST)` after `syncWithLeader` returns). |
| `StreamFollowers` / `BcastFollowers` / `Propose` / `Commit` | **F**. Packets from `startForwarding` up to UPTODATE go into the same `queuedPackets` (`lq`). Later packets are `messages`; their unordered delivery: **A**. |
| `ReceiveProposal` / `ReceiveCommit` | **F** for logRequest and commit. The head check now uses pendingTxns (**R4**). A mismatched commit waits instead of exiting: **A** (unordered `messages`). |
| `AppendOne` | **F** (processors run in INITIAL and RUNNING, and also after an INITIAL exit). |
| `FsyncOne` | **F**: fsync without a leader loses the ACK (`SendAck` catches IOException). Repaired by **R1** and **R5**. |
| `DeliverAck` | **A** (the `processAck` filters `allowedToCommit`, `lastCommitted`, and outstanding are abstracted because txn ids are unique). |
| `ApplyOne` | Guard `zkState="running"`: **F**. Nothing commits in INITIAL; commits start only after `startServing`. |
| `TakeSnapshot` | **R7**. |
| `Crash` / `Restart` | **F** (restore = snapshot plus forced log). Factored into `CrashEffects` for **R3**. |
| `DropMessage` | **A** (frame only). |

## 5. Results summary

- **Source probe**: `SpecProbeNewLeaderAckOrderTest`, 2/2 pass (11 s). **Regression**: `Zab1_0Test` (12) plus `DIFFSyncConsistencyTest` (1): 13/13 pass (31 s).
- **TLC, 180 s smoke, no violations**:
  - baseline `MC.cfg`: depth 23, 1.47M distinct states at 120 s;
  - repaired `MC.cfg`: depth 22, 1.38M at 120 s;
  - `Update-focused` (2 workers, 170 s): both reached depth 21;
  - `Update-discharge` (90 s simulation): both clean.
- **Witnesses**: W1, W1b, W2, W5 and W7 were reached in the repaired model. W2 is absent from the baseline exhaustively under its guide; W1 and W7 are absent within budget. W4 and W6 were not reached in either model within budget.

## 6. Invariant issues recorded for later (not edited)

- `PipelinePrefix`: the snapshot clause was weakened to RUNNING servers. It still holds with R7, because at UPTODATE `applied = recovered` = an INITIAL snapshot. It should be re-derived for zombie processors.
- `SyncCompletionJustified` now requires `zkState="running"`. That is fine, but it does not cover INITIAL servers.
- `TypeOK` does not constrain the new variables `preNlAck`, `pend`, `staleLen`. Add them when invariants are revisited.
- `Update!NoSyncException` and `NewLeaderAckDurable` are expected to fail on the faithful model: the NPE, and the ACK sent before fsync, are code defects. Treat them as defect detectors, not regressions.

## 7. Limitations (actionable)

1. **R3, R4 and R6 have no TLC witness.** The scenarios need two or three epochs plus an INITIAL exit. Next step: write scenario guidance (SA leads epoch 2 with an uncommitted epoch-1 entry, SB exits in INITIAL, SC leads epoch 3) and a bounded BFS, then a Java probe that injects an exception after NEWLEADER and re-syncs by DIFF.
2. **D3 is unrepaired.** It needs a decision on modelling duplicate log entries (for example a separate ACK obligation per `logRequest`).
3. **No full model-checking campaign.** All runs were 180 s smoke or witness runs. Safety of the repaired model under the update properties (e.g. `CommittedNeverLost`, `LeaderCompleteness`) is untested beyond depth ≈21.
4. **Not modelled.** These still collapse code interleavings:
   - the atomic `takeSnapshot` + `setCurrentEpoch` step;
   - session-tracker and local-session activity in INITIAL (which could send REQUEST packets before the NEWLEADER ACK);
   - snapshots by zombie processors after the session's `zkState` reset to `none`;
   - TRUNC's flush-on-close of appended but unforced entries;
   - zxid-based (rather than prefix-based) fast-forward of divergent logs.
5. **Trace validation (`Trace.tla`) not run**: no trace files were supplied (`../traces`). It was only updated so that it parses with the new variables.
6. **Probe P1 forces the race with an injected 1.5 s pause.** It shows the ordering is possible, not how often it happens in production.

Artifacts:
- `out/repaired-spec/` (including `Witness.tla`)
- `out/baseline-copy/` (the baseline plus `Witness.tla`)
- `out/witness-cfg/`
- `out/scripts/{repair.py,tlc.sh}`
- `out/logs/` (all TLC and Maven logs, `durations.txt`)
- `out/results.json`
