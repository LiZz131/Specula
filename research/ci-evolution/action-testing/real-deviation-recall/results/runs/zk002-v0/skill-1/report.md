# ZooKeeper old→new update: conformance pilot of `new/spec` against `new/source`

This is a developmental pilot. It does not claim independent bug discovery or general conformance.

## Update under test
ZOOKEEPER-3911 changes `Learner.syncWithLeader` (`quorum/Learner.java:739-767`). On NEWLEADER the learner now does the following before writing the NEWLEADER ACK:
- `setSoTimeout`;
- `setSyncMode(NONE)`;
- `zk.startupWithoutServing()`, which starts the request processors in `State.INITIAL` (`ZooKeeperServer.java:669-704`);
- `fzk.logRequest` for every entry in `packetsNotCommitted`, followed by `packetsNotCommitted.clear()`.

After UPTODATE it now calls only `zk.startServing()`, which sets RUNNING.

The new spec reshapes the sync model accordingly. The old atomic `CompleteSync` is replaced by a FIFO leader→learner stream and explicit learner buffers. The new spec also adds `ExitHist`, `zkState`, `DbPos`, and other new parts.

## Method
1. I read the source diff and the full old→new spec diff. Every new or changed action was traced through its callers, its callees, and the side effects of those callees. This covered `Learner`, `Follower`, `FollowerZooKeeperServer`, `LearnerZooKeeperServer`, `ZooKeeperServer`, `SyncRequestProcessor`, `SendAckRequestProcessor`, `LearnerHandler`, `Leader`, `QuorumPeer` and `ServiceUtils`.
2. **Exact-step TLC witnesses** (`out/witness/W_*.tla`) fix one action instance per TLC level. Each witness runs unchanged against the baseline and the repaired spec through `-DTLA-Library`. It either executes completely (the `NotDone` invariant fires) or deadlocks at the first step the spec refuses. Each run takes about 1 s.
3. **Java probe** `Pilot3911AckOrderTest` (an added test file) plays the leader side of the wire, in the same style as `Zab1_0Test`.
4. **Bounded TLC smoke runs and hunts** on the baseline and the repaired spec. Each used 4 workers, `-Xmx2G` and at most 175 s.
5. The update's own `DIFFSyncConsistencyTest` was run once as a baseline sanity check, and it passes.

Afterwards I removed the Maven `target/` directories from `new/source`. The only addition left in the source tree is the test file.

## Concrete differences (all repaired in `out/repaired-spec/`, tagged `REPAIR-Dn`)

| id | action(s) | deviation | source evidence | evidence in the model | repair |
|---|---|---|---|---|---|
| D1 | `LearnerCommitAfterUpToDate` → `LearnerAbort` | On a commit mismatch the code exits the JVM. The model aborts in-process, so `ExitHist(RUNNING)` makes queued entries durable and keeps memory. | `FollowerZooKeeperServer.java:98-113` (106 `requestSystemExit`); `ServiceUtils.java:41-44,73-75` | `W_D2_abort` baseline: s3's durable log goes from `<<>>` to `<<t1,t2>>` with no fsync, and s3 stays up. | The mismatch branch applies `CrashEffects(s)` (factored out of `Crash`) and records `syncError`. |
| D2 | `LearnerLogPending`, `LearnerLogAfterUpToDate`, `LearnerCommitAfterUpToDate`, `ReceiveProposal`, `ReceiveCommit` | The model uses the persistent log suffix `proposed[s][Len(committed)+1]` in place of `pendingTxns`. `pendingTxns` belongs to the per-session `FollowerZooKeeperServer` and holds only requests logged in that session. After an INITIAL exit (no fast-forward), a stale uncommitted log entry makes the next DIFF session fail spuriously. | `FollowerZooKeeperServer.java:80-89,98-113`; `QuorumPeer.java:1268-1270`; `QuorumPeer.java:1257-1262`; `ZooKeeperServer.java:784-807` | `W_D2` (67 steps): the baseline raises `UNMATCHED_COMMIT` at s3 even though `pendingTxns` would be `[(t2,2)]`. The repaired spec commits `(t2,2)` with no error. | New variable `pend`: cleared per session, appended on `logRequest`, consumed by the commit actions. A mismatch during sync triggers D1. A mismatch during broadcast is refused (FIFO emulation, see L-RC). |
| D3 | `FsyncOne`, `LearnerAckNewLeader`, `LeaderQueueUpToDate` | The learner's processors now run before the NEWLEADER ACK. The handler takes the **first** ACK as the NEWLEADER ACK. If a proposal ACK comes first, `waitForNewLeaderAck` returns without counting it and UPTODATE is still sent. The real NEWLEADER ACK is then ignored by `processAck` (zero counter), and the proposal ACK is never processed. The model counts both ACKs and requires `s ∈ nlAcked` before UPTODATE. | `Learner.java:749-760`; `LearnerHandler.java:610-623,645-648`; `Leader.java:1547-1563,988-995`; `SyncRequestProcessor.java:165-170` | `W_D3a`: the baseline commits t1 using s3's consumed ACK; the repaired spec refuses (deadlock at step 28). `W_D3b`: the baseline refuses UPTODATE; the repaired spec reaches broadcast. Java: with the learner thread delayed 1 s after `logRequest`, the first ACK read is `0x100000001` (PASS). | New variable `ackSlot ∈ {open,nl,other}`. A proposal fsync in stage `nlStarted` fills the slot and is consumed. `nlack` is sent only while the slot is open. UPTODATE requires `nlAcked` or slot `other`. |
| D5 | `BeginElection`/`LearnerAbort` (`ExitHist`, RUNNING) | The model sets the tree to `queued` on exit. A follower fast-forwards the tree *before* draining its `SyncRequestProcessor`, so its tree is the applied tree plus the forced log. A leader drains first, so its tree is `queued`. This affects votes and the DIFF start point. | `LearnerZooKeeperServer.java:150-174`; `ZooKeeperServer.java:803-845`; `ProposalRequestProcessor.java:94-98`; `SyncRequestProcessor.java:254-271` | `W_D5`: baseline `recovered[s2]=<<t1>>`; repaired `<<>>`, with durable `<<t1>>` in both. | `ExitTree(s)`: leader → `queued`; follower → `durable` if applied is a prefix of it, otherwise `applied`. |
| D6 | `TakeSnapshot` | The new guard `zkState="running"` has no code basis. The snapshot thread of `SyncRequestProcessor` has no state check, and since the update it already runs in INITIAL. | `SyncRequestProcessor.java:181-201`; `ZooKeeperServer.java:669-704` | Guard comparison only (no trace witness). | Guard `zkState ∈ {initial,running}`, `snapshot' = DbPos(s)`. The `Update.tla` `EnvUpdate` rely is adjusted to match. |

**Not repaired:**
- **D4:** after an INITIAL exit the old `SyncRequestProcessor` keeps running. Its ACKs go to the old, closed Learner socket and are lost, but the model sends them to the current `leaderOf[s]`. A fix needs processor-instance identity.

**Faithful reproductions of code defects (no repair):**
- **NPE:** `NoSyncException` is violated because a COMMIT arriving after NEWLEADER for a cleared entry dereferences a null `pif` (`Learner.java:645`).
- **ACK before durability:** `NewLeaderAckDurable` is violated because the NEWLEADER ACK is sent before the logged entries are forced (`Learner.java:752-760`).

TLC simulation finds both violations in the baseline (NPE trace: 49 states, about 2 s) and in the repaired spec.

## Per-action verdicts (all actions that changed old→new)
The full list, with code lines, is in `results.json` under `action_verdicts`. Summary:
- **Faithful:** `LearnerAbort` (NPE path), `CastVote`/`HistoryAtLeast` (tie on id abstracted to ≥), `FollowLeader` (new `role=looking` guard), `FinishDiscovery`, `EnterSyncPhase` (late join), `LeaderQueueNewLeader`, `LearnerProposal`, `LearnerCommit` (including the NPE boundary at an empty buffer), `LearnerNewLeader`, `LearnerStartupWithoutServing`, `LearnerUpToDate`, `EnterBroadcast`, `Propose`/`Commit` (stream vs. broadcast split), `ApplyOne` (running guard), `LeaderBroadcast` (quorum).
- **Frame-only changes:** `WinElection`, `AcceptEpoch`, `AppendOne`, `DeliverAck`, `Restart`, `DropMessage`.
- **Deviations:** D1–D6 as in the table.
- **Inherited abstractions, recorded but not repaired:**
  - nondeterministic DIFF/TRUNC/SNAP choice;
  - durable := recovered for the NEWLEADER snapshot under SNAP/TRUNC;
  - `CertifiedPrefix` ghost in `Crash`;
  - unordered broadcast messages.
- **Removed actions:** `CompleteSync`, `PersistCurrentEpoch`, `ClearSyncMode`, `QueueLearnerProposal`, `ObserveCommit`. They are superseded by the fine-grained actions, so their removal is justified.

## Runs (durations in `results.json` → `runs`)
- **Witnesses:** 10 runs, about 1 s each; results as in the table.
- **BFS:** `Update-hunt-npe`, `-dur`, `-discharge`, `-canary-npe` and `-hunt-epoch` on both specs, plus `MC.cfg` on both. Every run hit the 150–175 s timeout without a violation, so these are smoke checks, not proofs.
  - Repaired-spec `Update-*` BFS logs are prefixed `prefix-`: they ran before a one-line fix in `ReceiveCommit`. TLC splits `\/` inside an action and evaluated `Head(<<>>)`; I replaced the disjunction with `IF`. `MC.cfg` BFS and simulation were rerun after the fix with no errors.
- **Maven:** `Pilot3911AckOrderTest` passes (2 tests). `DIFFSyncConsistencyTest` passes (13 s).

## Limitations (actionable)
1. **D3 is a race.** Without an injected delay, 0/20 trials (1 entry) and 0/5 trials (500 entries) showed the reordering on this machine. The Java probe only establishes that the interleaving is legal. Next step: an end-to-end test with a real `Leader`/`LearnerHandler` to show the uncounted-ACK path.
2. **D4 (zombie processor after an INITIAL exit) is not modelled.** Concurrent old and new `SyncRequestProcessor`s writing one txn log are also not modelled. Next step: add a processor-epoch tag to `queued` entries and ACKs.
3. **L-RC:** a commit mismatch during broadcast (`ReceiveCommit`) is refused rather than modelled as a JVM exit, because the message set is unordered. Next step: give broadcast a per-connection FIFO instead of `messages`.
4. **Abstractions in `SelectSync`.** It does not model forced or size-limited SNAP. A TRUNC whose `truncateLog` fails (`System.exit`) is not modelled either.
5. **`DeliverAck` has no `processAck` filters** (outstanding proposals, `lastCommitted`, `allowedToCommit`). This was inherited unchanged.
6. **`Trace.tla` was not run**, because the `../traces` NDJSON inputs are absent. It was patched only so it still parses with the new variables.
7. **No exhaustive model checking.** Every BFS run was bounded by time. Larger finite-model runs of the repaired spec are needed before trusting its invariants.
8. **Invariant issues recorded for later; no invariants were edited:**
   - `TypeOK` lacks `pend` and `ackSlot`.
   - `NoSyncException` and `NewLeaderAckDurable` act as defect detectors and fail on faithful code behaviour.
   - After D2, `committed` is no longer necessarily a prefix of `proposed`, because a stale log entry from an INITIAL exit can remain.
   - `PipelinePrefix` / `EpochHistoryRecoverable` should be rechecked under D6.

## Files
- **Repaired spec:** `out/repaired-spec/`, a full copy. `base.tla`, `Update.tla` and `Trace.tla` were changed; the diffs are in `out/diffs/`. The baseline `new/spec/` is unchanged: TLC wrote `*_TTrace_*` files into it during the runs, and I deleted them, leaving the original 26 files.
- **Witnesses and scripts:** `out/witness/`.
- **Logs:** `out/logs/` (TLC, Maven, surefire output, `pilot3911-results.txt`, `witness-summary.txt`, `durations.txt`).
- **Added test:** `new/source/zookeeper-server/src/test/java/org/apache/zookeeper/server/quorum/Pilot3911AckOrderTest.java`.
