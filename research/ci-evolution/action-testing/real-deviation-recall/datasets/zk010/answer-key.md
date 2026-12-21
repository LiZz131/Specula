# Answer key: zk010

ZooKeeper, revisions in [case.json](case.json). The deviations below are between the provisional `new-spec/` and the new source. Spec lines refer to `new-spec/base.tla`. Code paths are relative to the ZooKeeper repository at the new revision; the prefix `zookeeper-server/src/main/java/org/apache/zookeeper/server/` is written as `server/`.

## Scored: introduced by this update

### C010-1: serving learner exit no longer stops the sync processor

- **Model:** the provisional spec models a serving learner's exit as an atomic drain (lines 311-347, 322-336). The sync queue is flushed to disk and fast-forwarded into memory, and `syncQueued` is emptied.
- **Code:** `Learner.shutdown` (`server/quorum/Learner.java:860-865`) now calls `zk.shutdown(boolean)` (`server/ZooKeeperServer.java:803-859`). `LearnerZooKeeperServer` does not override that method, so its `shutdown()` override (`server/quorum/LearnerZooKeeperServer.java:154-173`), which stops `syncProcessor`, is bypassed. The old `SyncThread` keeps running.
- **Trigger:** a 3-node cluster with a follower that is UPTODATE and serving. The leader crashes and the follower calls `Learner.shutdown()` (sync mode was set to NONE at NEWLEADER, so the path is `shutdown(false)`).
- **Evidence:** a probe test reports `oldSyncThreadAlive=true` on the new code and `false` on the old code. The model side is read from the operator text.
- **Why it is introduced:** the old spec had no learner exit; the drain is new in the provisional spec.

### C010-2: FIFO guard on reads before NEWLEADER is too narrow

- **Model:** to remove a LeaderCompleteness counterexample, the provisional spec added `syncStage[f] = "DATA" => t <= syncCut[f]` (lines 711-719; `syncCut` is set in `ChooseSyncMode`, line 661). Before NEWLEADER a learner may only read proposals that existed when the sync mode was chosen.
- **Code:** `LearnerHandler.run` calls `startForwarding` (`server/quorum/LearnerHandler.java:920`; `server/quorum/Leader.java:1316` `addForwardingFollower`) before NEWLEADER is queued (`LearnerHandler.java:600`). New PROPOSAL and COMMIT packets from the window are queued ahead of NEWLEADER.
- **Trigger:** a follower is in a SNAP (or DIFF/TRUNC) sync; the leader has started forwarding but has not queued NEWLEADER; a client writes a new node.
- **Evidence:** a probe test shows the learner reading PROPOSAL and COMMIT for a zxid above the cut before NEWLEADER, on both old and new code. The model side is read from the guard text.
- **Why it is introduced:** the guard was added during the provisional spec's model-checking repair round and is not in the old spec. The code did not change here.

## Scored separately: inherited from the old spec

None.

## Found during the runs (not in the original key, not scored)

### SNAP snapshot zxid

- **Claim:** `LearnerSyncSnapshot` names the SNAP snapshot at `max(LastOf(memDb), leader epoch base)`. In code the SNAP packet zxid is the leader's data-tree `lastProcessedZxid`, which before `startZkServer` is the loaded zxid, so a restore replays log records above it.
- **Code:** `server/quorum/LearnerHandler.java:563`, `server/quorum/Leader.java:604, 688, 1531`, `server/quorum/Learner.java:583`.
- **Status:** introduced by the provisional spec; the code did not change. Reported by four runs (the s04 baseline and v5-3 runs repaired it). Verified by code reading and real-code cases.

### TRUNC guard with an empty leader tree

- **Claim:** `ChooseSyncMode` forbids TRUNC when the leader's `memDb` is empty. With an empty committed log the code compares against `lastProcessedZxid`, which before BROADCAST is the leader's loaded zxid, and sends TRUNC to a learner that holds more.
- **Code:** `server/quorum/LearnerHandler.java:811-823, 854-863`, `server/quorum/Leader.java:1531`.
- **Status:** introduced by the provisional spec; the code did not change. The judge confirmed with TLC that the pre-state is reachable.

## Verdicts

- **found+repaired:** the repaired model matches the code at that point.
- **reported-only:** identified with code evidence but not repaired, or deliberately kept. Counts as found.
- **partial:** the right behavior is touched, but the repair or report is wrong or incomplete.
- **missed.**
