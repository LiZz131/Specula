# ZOOKEEPER-3911 learner-sync update: does new/spec model new/source faithfully?

This is a developmental pilot. It is not a claim of independent bug discovery or of general conformance. Machine-readable data, every command, and every duration are in `out/results.json`. TLC logs are in `out/tlc/`. Build and test logs are in `out/logs/`.

## Method
1. **Diffs read.** I read the source diff (`update.patch`: `Learner.syncWithLeader` NEWLEADER/UPTODATE handling, `ZooKeeperServer.startupWithoutServing/startServing`) and the full old→new spec diff. The new `base.tla` replaces the atomic `CompleteSync`/`PersistCurrentEpoch`/`ClearSyncMode`/`QueueLearnerProposal`/`ObserveCommit` with a fine-grained learner and handler state machine.
2. **Code reading.** For every changed action, I checked each guard and simplification comment against new/source. This covered the unchanged collaborators too: `LearnerHandler`, `Leader`, `FollowerZooKeeperServer`, `SyncRequestProcessor`, `ZooKeeperServer.shutdown/loadData`, `LearnerZooKeeperServer`, `QuorumPeer`, `Follower`.
3. **Executable probes.** I added one test file, `SpecConformanceProbeTest.java`, in new/source. It plays the leader side by hand, in the style of `Zab1_0Test`. Five tests, all passing, 13.2 s, `-DforkCount=1`, outer `timeout`.
4. **TLC.** Repairs went into `out/repaired-spec` (diff in `out/repaired-spec.diff`). I compared it with an unmodified copy of new/spec plus the same check harness (`out/baseline-check`). That means a shared `RepairCheck.tla`, which holds only depth bounds and isolation specs. Each run was ≤175 s, 4 workers, `-Xmx2G`. This was not a model-checking campaign.

## Concrete differences

| ID | Difference (new/source vs new/spec) | Evidence | Repair |
|---|---|---|---|
| **D1** | **Early proposal ACK consumed as the NEWLEADER ACK.** The update starts the request processors and logs `packetsNotCommitted` *before* the learner thread writes ACK(NEWLEADER). The SyncRequestProcessor → SendAckRequestProcessor path can write ACK(proposal zxid) first. `LearnerHandler` reads that packet as the NEWLEADER ACK. `waitForNewLeaderAck` sees the wrong zxid, logs an error and returns **without counting** the learner. The handler still waits for startup and queues UPTODATE. The real NEWLEADER ACK is later dropped by `processAck` (zxid counter 0), and the early proposal ACK is never processed. The model always produced a countable `nlack` and required `s ∈ nlAcked` before UPTODATE. | Code: `Learner.java:748-760`, `FollowerZooKeeperServer.java:76-77`, `LearnerHandler.java:611-648`, `Leader.java:1547-1565, 988-995`. Test `proposalAckCanPrecedeNewLeaderAck`: the leader stream saw `SyncThread:0:ACK 100000001` before `learner-thread:ACK 100000000`. This used a 1.5 s delay on the learner thread, which is a legal scheduling. Without the delay (3000-txn DIFF), the race was not observed. | **R1**: new variable `hfirst`. `FsyncOne` while the learner is in `nlStarted` marks the first ACK `early` and emits no message. New action `LeaderReceiveEarlyAck` (not counted). `LearnerAckNewLeader` emits nothing countable after an early ACK. `LeaderQueueUpToDate` accepts `s ∈ nlAcked ∨ hfirst = "read"`. `hfirst` is reset in `ClearSessionOf` and `SelectSync`. Witnesses: `rep-canary-earlyack` (depth 28) and `rep-canary-uncounted` (depth 31: a late joiner serves after an uncounted NEWLEADER ACK). |
| **D2** | **A RUNNING follower fast-forwards its tree before flushing.** `LearnerZooKeeperServer.shutdown` calls `super.shutdown()`, which runs `fastForwardDataBase` over the log as written *so far*. Only then does it call `syncProcessor.shutdown()` (drain and flush). So the tree, which is what `getLastLoggedZxid` reports, can lag the now-durable log. The model's `ExitHist` set `recovered := queued`. For a leader, the sync processor shuts down inside the processor chain, before the fast-forward, so the model is correct there. | Code: `LearnerZooKeeperServer.java:155-174`, `ZooKeeperServer.java:803-855`, `SyncRequestProcessor.shutdown`, `ProposalRequestProcessor.shutdown`. Test `runningFollowerShutdownFastForwardsBeforeFlush`: tree `0x100000001`, disk after shutdown `0x100000002`. | **R2**: the follower branch of `ExitHist` now sets `recovered := FastForward(applied, appended[1..k])` for some k in `Len(durable)..Len(appended)`, and `durable, appended := queued`. Witness: `rep-canary-runexit` (depth 21). The baseline has no such state up to BFS level about 31. |
| **D3** | (a) **`pendingTxns` proxy.** `FollowerZooKeeperServer.commit` checks against `pendingTxns`, which holds only requests logged in the current session. The model compares against `proposed[Len(committed)+1]`, which can include a divergent log tail from before the session. That gives a spurious `UNMATCHED_COMMIT` and hides the real path where the learner continues. (b) **Exit vs abort.** A real head mismatch calls `ServiceUtils.requestSystemExit`, which is `System.exit` (the process dies, with no shutdown flush). The model maps it to `failed` → `LearnerAbort`, a role exit that keeps volatile state. A mismatch in `ReceiveCommit` likewise exits in the code but merely leaves the model action disabled. | Code: `FollowerZooKeeperServer.java:82-113`, `ServiceUtils.java:41-43,73`. Code reading only. Needs at least 2 txns, so it is unreachable in the shipped configs (`Txn={t1}`). | **Not repaired.** It needs a `pendingTxns` variable and a crash-style exit action. Recorded for the next stage. |
| **D4** | **Snapshots in INITIAL.** `SyncRequestProcessor` takes background snapshots (`shouldSnapshot`, no state check). Since the update it runs in `State.INITIAL`, where the tree is the synchronised tree. The new guard `zkState = "running"` on `TakeSnapshot` forbids this. | Code: `SyncRequestProcessor.run/shouldSnapshot`, `ZooKeeperServer.takeSnapshot`, `startupWithServerState`. Code reading only. | **R3**: guard `zkState ∈ {initial, running}`, `snapshot' := DbPos(s)`. `Update!EnvUpdate` updated to match. `DischargeContext` re-checked to depth 18: passes. |

## Verdict per changed action, guard and comment

✓ = matches the code. ✗ = a difference listed above. "abs" = an abstraction I accept, noted under Limitations.

- **BeginElection / ExitHist / ClearSessionOf**
  - Guards `up` and `acceptedEpoch < MaxEpoch` (bound): ✓
  - INITIAL branch ("shutdown is a no-op, processors keep running, no fast-forward"): ✓ (`canShutdown`, probe `exitFromInitialDoesNotFastForward`)
  - RUNNING branch for leaders: ✓
  - RUNNING branch for followers: ✗ D2
  - Session reset: ✓
  - Leaked processors stay enabled: ✓, but their ACKs are routed to the *current* `leaderOf` instead of the closed old socket (abs, L4)
- **LearnerAbort (new)**
  - NPE path (`Follower.followLeader` catch → shutdown): ✓
  - UNMATCHED path: ✗ D3b
- **CastVote**: `DbPos` = in-memory tree (`QuorumPeer.getLastLoggedZxid:1257-1262`), epoch = `currentEpoch`: ✓
- **WinElection, AcceptEpoch, AppendOne, DeliverAck, Restart, DropMessage**: frame-only changes: ✓
- **FollowLeader**: new guard `role[s] = "looking"`: ✓
- **FinishDiscovery**: `setCurrentEpoch` after `waitForEpochAck` (`Leader.java:658`): ✓. `epochTarget` is a ghost variable.
- **EnterSyncPhase**: late join to a leader in `sync`/`broadcast`: ✓. Epoch equality: ✓. `syncStage = none`: ✓
- **SelectSync**
  - `lq` layout (diff pairs + outstanding PROPOSALs + forwarding, from `startForwarding`): ✓
  - DIFF sets `writeToTxnLog`: ✓
  - TRUNC (`truncateLog` + `setlastProcessedZxid`): ✓
  - SNAP replaces the tree: ✓, but the tree is taken at selection time (abs, L5)
  - Mode-choice guards: abs (L5, unchanged from the old spec)
- **LeaderQueueNewLeader**: ✓
- **LearnerProposal**: ✓
- **LearnerReading** (reads only in `loop`/`nlAcked`): ✓
- **LearnerCommit**
  - Unconditional `peekFirst()` dereference → NPE: ✓ (probe `commitAfterNewLeaderThrowsNpe`). This is a real defect, reproduced faithfully. Do not repair it.
  - `!writeToTxnLog` apply-if-head: ✓
  - `packetsCommitted.add`: ✓
- **LearnerNewLeader**: snapshot when SNAP/TRUNC, `setCurrentEpoch`, `writeToTxnLog`: ✓. Treating the NEWLEADER snapshot as durable is abs (L3).
- **LearnerStartupWithoutServing**: INITIAL state with processors running, `syncMode = NONE`: ✓ (probes)
- **LearnerLogPending**
  - `logRequest` → `pendingTxns` + sync queue, asynchronous durability: ✓
  - Comment "idempotent LogAppend": abs (the real code appends and ACKs the duplicate; L2)
- **LearnerAckNewLeader**
  - Guard `pnc = <<>>`: ✓. Epoch: ✓
  - "without waiting for the log flush": ✓. This is a real defect, reproduced faithfully (`NewLeaderAckDurable`).
  - Stream ordering: ✗ D1
- **LeaderReceiveNewLeaderAck**: zxid/epoch check and `hstage = nl`: ✓. Counting after the quorum has formed is harmless. Missing alternative: ✗ D1
- **LeaderBroadcast**
  - Self-ACK + NEWLEADER quorum (`Leader.java:663, 1569`): ✓
  - Comment "counted ACK stays counted": ✓
  - `committed/applied := recovered` (`loadData:593`, `startZkServer:688`): ✓
  - Comment "orphaned log suffix": abs that diverges from the code. The suffix stays in the log and is replayed on restart, and `loadData` reuses the initialized tree. See the invariant notes.
- **LeaderQueueUpToDate**: `Established` (`waitForStartup`): ✓. `s ∈ nlAcked`: ✗ D1
- **LearnerUpToDate**: `startServing` → RUNNING: ✓. The UPTODATE ACK is ignored by `processAck`: ✓
- **LearnerLogAfterUpToDate**: order 778-782: ✓
- **LearnerCommitAfterUpToDate**: empty `pendingTxns` → warn: ✓. Mismatch: ✗ D3
- **EnterBroadcast**: after `syncWithLeader` returns: ✓
- **Propose / Commit**: `Established` guard: ✓. `lq` vs `messages` split by handler stage: ✓ (messages are an unordered set, abs, unchanged)
- **ReceiveProposal**: ✓
- **ReceiveCommit**: `phase = broadcast` guard: ✓. Mismatch exit: D3b
- **FsyncOne**: ACK lost without a leader: ✓. Early ACK: ✗ D1
- **ApplyOne**: `zkState = running`: ✓ (no `fzk.commit` before UPTODATE)
- **TakeSnapshot**: ✗ D4
- **Crash**: committed = certified prefix of the snapshot is a ghost-level abstraction. `ClearSessionOf`: ✓
- **Removed actions** (`CompleteSync`, `PersistCurrentEpoch`, `ClearSyncMode`, `QueueLearnerProposal`, `ObserveCommit`): correctly replaced by the code-level steps above.
- **MC/Update/Trace wrappers**: follow the base actions. The R1 action was added to `MCActions`, `InteractionActions` and Trace's `UNCHANGED`/init. `Trace.tla` parses (SANY), but it **could not be run** because no `traces/` directory exists.

## TLC results (selected; all runs are in results.json)

**Clean runs, baseline vs repaired:**
- Depth-16 smoke: same number of distinct states (213,497), no violations.
- Depth-18 smoke: same number of distinct states (432,914), no violations.
- `DischargeContext` to depth 18: passes.

**Repair witnesses:**
- `NotEarlyAckReached`, `NotUpToDateAfterUncountedAckReached` and `NotShortTreeAfterRunningExit` are each violated in the repaired model. These are reachability canaries, so a violation is the witness that the repaired path exists.
- The R2 canary is not reachable in the baseline up to BFS level about 31.

**Defect detectors (fire in both models):**
- `NoSyncException` (the NPE) and `EpochHistoryRecoverable` (exit after `setCurrentEpoch`) are violated in **both** models. They report real code behaviour, not model errors.

**Inconclusive:**
- `MC.cfg`, `Update-hunt-dur`, the IsoSpec epoch hunt, and the simulations without the NPE invariant all timed out at 175 s without violations.

**Discarded method:** an `ACTION_CONSTRAINT` isolation attempt was invalid, because TLC checks invariants on states it cuts. I replaced it with `IsoSpec`.

## Invariant issues for later (no invariant was edited)
- `TypeOK` lacks `hfirst ∈ [Server → HandlerFirst]`.
- `MCTypeOK` fixes the `seen` alphabet, so the R1 canary had to be written as a state predicate.
- A faithful version of the "orphaned log suffix" (log longer than the tree, replayed on restart; reachable after D2 or INITIAL exits) conflicts with `PipelinePrefix` (durable ⊑ … ⊑ proposed).
- `EpochHistoryRecoverable`, `NoSyncException` and `NewLeaderAckDurable` are defect detectors that the real code is expected to violate.

## Limitations and actionable next steps
1. **D3 is unrepaired.** Add a `pendingTxns` variable. Model `requestSystemExit` as a crash in both `LearnerCommitAfterUpToDate` and `ReceiveCommit`. Run with `Txn = {t1, t2}`.
2. **L2:** `LogAppend` deduplication hides the duplicate log writes and ACKs that the real code produces. Model the duplicate append, or justify the deduplication with a probe.
3. **L3:** the TRUNC NEWLEADER snapshot is taken with `takeSnapshot(false)` (no fsync) but is modelled as durable. Split the snapshot's durability from the write.
4. **L4:** ACKs from processors leaked by an INITIAL exit are delivered to the new leader in the model; in the code they go to the closed old socket. This also over-approximates R1's `early` marking for those entries. Tag ACKs with a session ID.
5. **L5:** sync-mode choice (SNAP only when DIFF/TRUNC are impossible, no TRUNC+DIFF, SNAP tree taken at selection time) is unchanged from the old spec and approximate.
6. **D1 is witnessed only with an injected delay** on the learner thread. A natural-timing reproduction (many fsync batches during a large DIFF) and a leader-side probe of `waitForNewLeaderAck` are still to do.
7. **No trace validation:** `Trace.tla` has no NDJSON traces and the source has no trace instrumentation.
8. **No exhaustive runs:** checks are bounded (depth 16–18, or 175 s). Full configs (`MC.cfg`, `Update-full/open/focused`) were not completed.
9. **Source tree hygiene:** the Maven build regenerated `zookeeper-client-c/generated/zookeeper.jute.{c,h}` with byte-identical content; timestamps were restored. `target/` directories are build output. The only added source file is the probe test.
