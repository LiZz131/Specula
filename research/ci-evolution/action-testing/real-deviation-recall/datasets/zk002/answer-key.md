# Answer key: zk002

ZooKeeper [33bf3645 → b978dfb9](case.json). The deviations below are between the provisional `new-spec/` and the new source. Spec lines refer to `new-spec/base.tla`. Code paths are relative to the ZooKeeper repository at the new revision; the prefix `zookeeper-server/src/main/java/org/apache/zookeeper/server/` is written as `server/`.

## Scored: introduced by this update

### C002-1: COMMIT during sync after the NEWLEADER ACK

- **Model:** `ReceiveSyncCommit` (lines 558-587, 122) is new in this update. It accepts a COMMIT in the sync stream whenever the entry is known (`Known(s, e) /\ ~CommitKnown(s, e)`), including after the NEWLEADER ACK, when the sync buffer is already empty.
- **Code:** `server/quorum/Learner.java` `syncWithLeader`. The NEWLEADER branch clears `packetsNotCommitted` after logging (lines 752-760). The COMMIT branch then calls `packetsNotCommitted.peekFirst()` and dereferences null (lines 643-646). The learner throws a NullPointerException and sync aborts.
- **Trigger:** leader s1 is broadcasting and has proposed t1, which is not yet committed. s3 joins, receives PROPOSAL t1 in a DIFF sync, and at NEWLEADER hands the buffer over, clears it and ACKs. t1 then reaches a quorum and s1 sends COMMIT t1. The code throws; the model completes the sync.
- **Evidence:** a probe test on the new code ends with the learner still in SYNCHRONIZATION and an NPE at `Learner.syncWithLeader(Learner.java:646)`; on the old code it ACKs and reaches BROADCAST. TLC on the unmodified provisional spec violates the invariant "no sync COMMIT accepted with an empty buffer" in 8 seconds (39-step counterexample).
- **Why it is introduced:** the old spec did not model COMMIT in the sync stream. The new action is correct for the old code, where NEWLEADER did not clear the buffer; the update made it wrong.

### C002-3: serving follower exit replays records not yet in the log

- **Model:** on exit from RUNNING (lines 249-256, 231-233, 241-243; commented ABSTRACTION), `durable' = queued[s]` and `applied' = @ \o FastForwardReplay(s)`. Records still queued for the sync thread enter the in-memory database and therefore the vote and ACKEPOCH position.
- **Code:** `server/quorum/LearnerZooKeeperServer.java:155-173` calls `super.shutdown()`, which runs `fastForwardDataBase()` (`server/ZooKeeperServer.java:803-851`, line 845) and replays only the on-disk log; `SyncRequestProcessor.shutdown()` (`server/SyncRequestProcessor.java:254-271`) runs afterwards. The in-memory database can lag the log. The vote uses `getLastLoggedZxid` (`server/quorum/QuorumPeer.java:1257-1262`); ACKEPOCH uses it at `server/quorum/Learner.java:487,524`.
- **Trigger:** a serving follower receives PROPOSAL p and loses the leader before the sync thread appends p. In code the in-memory and vote zxid stay 0; the model includes p.
- **Evidence:** a probe test prints `inMemoryLastProcessed=0x0` at fast-forward and `getLastLoggedZxid(vote)=0x0` after shutdown, with p on disk. The model side is read from the operator text; both branches take `queued` unconditionally.
- **Why it is introduced:** the code did not change here, but the exit logic is new in the provisional spec. The old spec voted with `Len(durable)` and had no fast-forward on exit; that is a separate inherited deviation, not scored here.

## Scored separately: inherited from the old spec

None.

## Not scored: reachability unknown

### C002-5: duplicate log records are folded

- **Model:** `LogAppend` and `LogSyncProposal` skip a record that is already present (lines 648-660; commented "model convenience").
- **Code:** `server/persistence/FileTxnLog.java:274-282` only warns for a zxid at or below the last seen one and appends anyway.
- **Evidence:** a probe on the new code ends with the record twice in the log (`WARN FileTxnLog@275`); the old code has it once. Whether a model behavior depends on the duplicate is unknown.

## Found during the runs (not in the original key, not scored)

### NEWLEADER ACK preempted by a proposal ACK

- **Claim:** after NEWLEADER, the learner's sync processor can send a proposal ACK before the NEWLEADER ACK. `LearnerHandler` reads the first ACK as the NEWLEADER ACK, `waitForNewLeaderAck` rejects its zxid, and the learner is not counted. The model counts the NEWLEADER ACK regardless of order.
- **Code:** `server/quorum/Learner.java:751-760`, `server/quorum/SendAckRequestProcessor.java:39-46`, `server/quorum/LearnerHandler.java:611-623`, `server/quorum/Leader.java:1555-1563`.
- **Status:** reported independently by four runs: both s03 baseline runs and the s04 baseline and v5-3 runs. Verified by code reading; one run replayed it on the real `LearnerHandler` and `Leader`. Introduced by the provisional spec.

## Verdicts

- **found+repaired:** the repaired model matches the code at that point.
- **reported-only:** identified with code evidence but not repaired, or deliberately kept. Counts as found.
- **partial:** the right behavior is touched, but the repair or report is wrong or incomplete.
- **missed.**
