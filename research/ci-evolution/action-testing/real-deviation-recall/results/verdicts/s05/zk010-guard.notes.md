# Grading notes (zk010)

## Scored items
- **C010-1, both runs: found+repaired.**
  - Both runs found that `shutdown(boolean)` bypasses the `LearnerZooKeeperServer.shutdown()` override, so the SyncRequestProcessor is neither drained nor stopped. I confirmed this against `source/new` (`LearnerZooKeeperServer.java:154-173`, `ZooKeeperServer.java:803-859`, `Learner.java:860-865`).
  - Both repairs remove the atomic drain and fast-forward from the current `durable` only.
  - **vgasm** leaves the not-yet-queued tail in `prepared`/`logPos`. This is acceptable because `QueueForSync` is guarded only by `running`, so the tail can still be queued and later flushed by `FlushTxnLog` after the exit.
  - **gxbbd** moves the tail into `syncQueued` explicitly.
  - **gxbbd** also removed the drain from the `UpdateFullShutdownOnSnap = FALSE` old-semantics control, so that control no longer matches old code. **vgasm** kept the drain in the control.
  - Grading is against the new code, so I did not count the gxbbd control change as a harmful repair.
- **C010-2, both runs: missed.**
  - Neither run questions the `syncStage = "DATA" => t <= syncCut` guard. Both mark `LearnerSyncPacket` OK and leave the guard unchanged.
  - Both runs mention `startForwarding` only inside unchanged spec comment context in their diffs, not as a finding.

## Harmful repairs (vgasm only)
- Both of vgasm's repairs for the key's "found during the runs" items rest on the claim that nothing sets the leader's data-tree `lastProcessedZxid` to the new epoch, with only `Leader.java:604` setting `hzxid`.
  - That claim is false: `Leader.java:1531` in `startZkServer` calls `setlastProcessedZxid(zk.getZxid())`.
  - The key bounds both defects to the pre-`startZkServer` window. gxbbd bounds them the same way, with `phase[l] # "BROADCAST"` and `snapBase`.
- **TRUNC guard:** TLC confirms it. I ran a steered BFS on vgasm's repaired spec (scratch/vg/Judge2.tla, J2.cfg).
  - It reached `MCChooseSync(s1, "TRUNC")` at depth 51, with the leader in BROADCAST in epoch 2 and `memDb[leader] = <<>>`.
  - In code, `maxCommittedLog = lastProcessedZxid = (2,0)`, which is above the peer's (1,1), so TRUNC is not sent.
- **SNAP zxid:** the harm is narrower. In a BROADCAST leader with no new-epoch proposals, the provisional `syncCut` proxy is also 0, which is a limit of dense identifiers. The provisional spec is right, and vgasm's spec wrong, when the leader has uncommitted new-epoch proposals at decision time.
  - A steered TLC search (scratch/vg|pv/Judge3.tla) timed out at 180 s on both specs without a witness. This verdict therefore rests on code reading.
  - I still listed it, because the repair removes the epoch-base behaviour for established leaders, which the code has.
- These two repairs are listed as harmful, and the underlying deviations are also counted as **real** under "other". The deviation exists; the repair over-corrects.

## Classifying "other" items
- I counted only items each run lists as deviations or observations in results.json and the report:
  - **gxbbd:** D2–D7. I did not count invariant issues I1–I5, which are consequences or notes, not spec/code mismatches. I also did not count the "ABS" notes or the "gaps in model scope" list, which are stated abstractions or limitations.
  - **vgasm:** D2, D3, and observations O1–O7. vgasm's D3 bundles two independent mismatches (the TRUNC guard and the truncation cut point), so I counted it as two items.
- **gxbbd D5** (leader `initLimit` timeouts while followers are attached) and **D6** (follower-ahead rejection, `Leader.java:1442-1448`): I counted both as real missing or extra behaviours in the provisional spec. The repairs match the code and are not harmful.
- **gxbbd D7** (epoch -1 ACKEPOCH not counted): the code evidence is clear, so I counted it real. It needs two leader attempts on the same epoch to be reachable; I did not check it with TLC.
- **vgasm observations:**
  - O1 (spurious durability evidence after `closeSocket`): unclear, since it depends on how acks after exit matter.
  - O3 (`snapZ` overwrite versus restoring the newest snapshot by zxid): unclear.
  - O4 (same-epoch in-range TRUNC, which the run itself argues is unreachable): unclear.
  - O2, O5 and O7 are documented abstractions: not-a-deviation.
  - O6 is an artefact of vgasm's own repair, not a provisional-spec mismatch: not-a-deviation.
- The truncation cut point (gxbbd D3, vgasm D3 cut) is not in the key. I verified it in `FileTxnLog.java:455-475` and `:624-670`: the iterator stops after reading the first record with zxid >= target, and the file is cut at that position.
