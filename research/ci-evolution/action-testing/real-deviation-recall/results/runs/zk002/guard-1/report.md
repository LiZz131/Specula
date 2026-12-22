# ZooKeeper old→new update: conformance pilot of the provisional new spec

Scope: `update.patch` (ZOOKEEPER-3911 shape). At NEWLEADER, `Learner.syncWithLeader` now calls `setSyncMode(NONE)`, then `zk.startupWithoutServing()` (ZKS state INITIAL), then `fzk.logRequest` for every packet in `packetsNotCommitted`, and only then ACKs NEWLEADER (L:743-760). After UPTODATE it calls `zk.startServing()` (RUNNING) instead of `zk.startup()` (L:767). The baseline `new/spec` is preserved unchanged. The proposed repair is in `out/repaired-spec/` (only `base.tla` differs; see `REPAIR.diff`). No invariant was edited.

Line references point into `new/source/zookeeper-server/src/main/java/org/apache/zookeeper/server/`: L = quorum/Learner.java, LH = quorum/LearnerHandler.java, Ldr = quorum/Leader.java, ZKS = ZooKeeperServer.java, LZK = quorum/LearnerZooKeeperServer.java, FZK = quorum/FollowerZooKeeperServer.java, PRP = quorum/ProposalRequestProcessor.java.

## Methods
1. **Diff and code reading.** I read the source diff, the old→new spec diff (`base.tla` is essentially a rewrite: 41 actions in `Next`, 6 old actions removed), `MC.tla`, `Update.tla` and `UpdateProps.tla`, and the affected code paths: Learner sync loop, ZKS startup/shutdown, LZK/FZK, LH sync/NEWLEADER, and Leader lead/epoch/NEWLEADER/processAck.
2. **Source probes.** I wrote one new test file, `UpdateBoundaryProbeTest.java` (copied into both source trees; master copy in `out/runs/`). A scripted fake leader socket drives the real `Follower`. A gated `SyncRequestProcessor` separates "enqueued" from "appended/fsynced". The same file runs on old and new source, and assertions are selected by detecting `startupWithoutServing`. Command: `out/runs/mvn-probe.sh {new,old} UpdateBoundaryProbeTest` (offline Maven, 900 s outer timeout, `surefire-forkcount=1`). Result: 4/4 pass on both sources. Observations are in `out/runs/probe-{new,old}.txt`.
3. **TLC.** Each run used ≤180 s, 4 workers and a 2 GB heap, on copies of the specs (`out/runs/tlc.sh`). I compared the baseline and repaired specs on the existing configs, plus a pilot-only action-property witness for the repair (`out/runs/r1check/R1Witness.tla`) and a FocusInit2 safety config (`out/runs/focus2-safety.cfg`).

## Probe results (new vs old source)
| Probe | New source | Old source |
|---|---|---|
| A: DIFF, P1 committed, P2 uncommitted, NEWLEADER; inspect state when the ACK arrives | ACK(0x100000000) arrives first. syncMode=NONE, currentEpoch=1, ZKS state INITIAL, processors exist, pendingTxns=[P1,P2], both held in the SRP queue, **txn log on disk empty** | ACK first, syncMode still DIFF, no processors, nothing pending |
| A (cont.): leader link fails, `follower.shutdown()` | State stays INITIAL (canShutdown false, ZKS:784-786). Data tree zxid 0 (no fast-forward). **SRP thread still alive**; after release it logs P1 and P2. Its ACK target is the old Learner object (closed socket) | Nothing started or logged: P1/P2 lost (the pre-3911 defect) |
| B: as A plus P3 and COMMIT P2 after NEWLEADER, then UPTODATE | Post-NEWLEADER: INITIAL, pending=[P1,P2] (P3 buffered). After UPTODATE: RUNNING, processors set up once, data tree at P2, pending=[P3], log [P1,P2,P3]; COMMIT P3 in broadcast is applied | Same final state |
| C: no gate; learner thread delayed 1 s after `logRequest` (a legal interleaving) | **First reply is ACK(0x100000001), the proposal ACK; second is ACK(0x100000000)** | NEWLEADER ACK first |
| D: RUNNING follower, broadcast P1 still in the SRP queue, steps down | Data tree zxid 0 but log=[P1]: ZKS.shutdown fast-forwards (ZKS:845) **before** LZK:168 `syncProcessor.shutdown()` flushes | Same (code unchanged) |

## Concrete differences
**D1: repaired (R1).** In `BeginElection`'s RUNNING branch, the model replays the whole flushed queue into the data tree. The comment marks this "ABSTRACTION: flush before fast-forward". For a follower the code does the opposite: LZK:162 `super.shutdown()` → ZKS:845 `fastForwardDataBase` runs before LZK:168 `syncProcessor.shutdown()`, while the SyncThread runs concurrently. Probe D shows a data tree that misses a record which ends up fsynced. For a leader, PRP:94-98 flushes the SRP inside `firstProcessor.shutdown()` before fast-forward, so the leader branch was already exact.
- *Repair:* for `role = "following"`, replay a nondeterministic prefix `n ∈ Len(durable)..Len(queued)` (lower bound: fsynced records are readable). The leader still replays the full queue. This adds `FastForwardReplayUpTo` and `FastForwardPrefixes` and changes 1 line in `BeginElection` plus its comment.
- *Evidence:* the R1 witness is violated on the repaired spec at depth 25 (57 s). On the baseline it is not violated: BFS reached depth 32 when TLC hit the 180 s limit, so the search was incomplete.
- *Consequence (model level):* the repaired spec finds a **crash-free** `LeaderCompleteness` counterexample (`rep-UC2crash`, 21 states). Follower s2 is RUNNING with t1 committed but still pending. It steps down before the flush, so its data tree lacks t1 while its log has it. It wins FLE, because the vote uses the data-tree zxid (QP:1257-1262). As leader, `loadData` does not reload an initialized DB (ZKS:499-503). The baseline only finds this violation through `Crash`.
- The code facts behind each step were checked separately (probe D and code reading). The end-to-end multi-server scenario was **not** reproduced in Java.

**D2: not repaired; model ⊇ code; implementation defect worth reporting.** Probe C shows that a SyncRequestProcessor proposal ACK can precede the NEWLEADER ACK. LH:611-622 accepts any ACK as "the NEWLEADER ACK". Ldr:1555-1563 drops it on zxid mismatch without calling `addAck`. The real NEWLEADER ACK then reaches `processAck`, which ignores counter-0 zxids (Ldr:988). So this learner is never counted, and its proposal ACK is swallowed. The race only exists since the update. The model sends a separate `nlack` and always counts it. The code outcome is reachable in the model only through `DropMessage` (budget `MaxDrop`), and `UpToDateReady` still lets the follower start serving. The model therefore over-approximates and no safety behavior is lost. The effect is on liveness: a leader may fail to activate and time out waiting for its NEWLEADER quorum.

**D3: not repaired; compensating simplifications.** These relate to the processor leaked in INITIAL (probe A):
- In the code, the leaked SRP's ACKs go to the old Learner's closed socket. The model's `FsyncOne` sends them to the current `leaderOf`.
- `LogSyncProposal` skips records already in `proposed`. The code re-appends duplicates (FileTxnLog.append:274-282 only warns) and the new SRP ACKs them.

Together, the model's misrouted leaked ACK stands in for the code's duplicate-record ACK. Duplicate zxids in the log, and their effect on restore, are not modeled. A precise repair needs new per-session state, which means a TypeOK change. That counts as an invariant edit, so it is deferred.

**D4: not repaired; minor, pre-existing.** The code skips or terminates on mismatched commits: FZK.commit exits the process on a pendingTxns mismatch (FZK:106) and warns and skips when pendingTxns is empty (FZK:99); the Learner warns and ignores a mismatched COMMIT in SNAP/TRUNC (L:656-664). The model blocks the step instead (`ReceiveCommit`, `CommitSyncPacket`, `ReceiveSyncCommit`). I did not check whether this is reachable.

## Verdicts per changed action (old→new)
Status key: **OK** = consistent with code; **OK\*** = consistent with a documented over-approximation; **FIXED** = repaired. Every action in `Next` changed at least in its UNCHANGED list. ⊕ marks guards I checked at their boundary with a probe.

| Action | Verdict | Guards / comments – code evidence |
|---|---|---|
| PersistCurrentEpoch | OK | NEWLEADER: snapshot if SNAP/TRUNC (L:739-741), then `setCurrentEpoch` (L:743), then writeToTxnLog. ⊕ currentEpoch=1 at ACK, 0 before (probe A). `syncStarted ∧ ¬syncJustified` = one NEWLEADER per session. The leader-epoch-equality guard models LH sending NEWLEADER after waitForEpochAck. Setting durable:=applied for SNAP/TRUNC is a representation (restore = snapshot) shared with the old model. Snapshot and epoch writes are atomic in the model (a crash between them is not modeled). |
| ClearSyncMode | OK | Moved to L:750 inside NEWLEADER. ⊕ syncMode=DIFF before NEWLEADER, NONE when the ACK arrives (new); old: still DIFF. Guards `InNewLeaderWindow`, `zkState=NONE` match the order L:743→750→751. Not reset in BeginElection: only Learner writes syncMode (grep: L:563/566/589/750). |
| StartupWithoutServing | OK | L:751 → ZKS:673-704 sets INITIAL after `setupRequestProcessors`. ⊕ processors exist and the state is INITIAL when the ACK arrives. Guard `syncMode=NONE` follows L:750→751. `zkState=NONE`: only one NEWLEADER per sync. Clients cannot be served: `setZooKeeperServer` only happens at UPTODATE (L:723) and submitRequest blocks while INITIAL (ZKS:1099). |
| LogSyncProposal | OK\* | Two call sites: L:752-757 (before the ACK, INITIAL) and L:778-782 (after UPTODATE, RUNNING). ⊕ pending=[P1,P2] when the ACK arrives (A). ⊕ P3 is logged only after UPTODATE and pending=[P3] (B). `pending` append matches FZK:82-89. The dedupe comment is a simplification → D3. |
| SendNewLeaderAck | OK (faithfully reproduces a code defect) | L:760 runs after the handoff to the SRP, **not** after fsync. ⊕ The guard requires `syncBuf=<<>>` but no durability, and the code ACKs with an empty on-disk log (A). The model's separate `nlack` channel → D2. |
| StartServing | OK | L:765-767 after UPTODATE. ⊕ RUNNING, setup count 1 (B). `UpToDateReady` matches LH:635-643 (UPTODATE after waitForNewLeaderAck and waitForStartup). Admitting UPTODATE after a dropped nlack is an over-approximation (D2). |
| BeginElection | **FIXED (R1)** | `role≠looking`; the RUNNING/non-RUNNING split matches canShutdown (ZKS:784-786). ⊕ INITIAL: no shutdown, no fast-forward, SRP leaked (A). RUNNING: fast-forward ordering → D1. Epoch, sync and message resets OK; `messages' = DropTo(s)` reflects connection close. |
| Crash / Restart | OK | Volatile state lost; restore = snapshot + log (FileTxnSnapLog.restore). `Persisted` is consistent with durable:=snapshot for SNAP/TRUNC. |
| RestartElectionRound, CastVote, WinElection, FollowLeader, StartFollowing | OK\* | FLE order (FLE:722-746): peer epoch = currentEpoch, then data-tree zxid (QP:1257-1262), with sid nondeterministic. Allowing a vote for several candidates is an over-approximation. `role[c]∈{looking,leading}` covers the outofelection join. |
| StartLeading, LeaderProposeEpoch, LeaderPersistEpoch, LeaderStartSync | OK\* | Ldr:591-663: `loadData` without reload when initialized (ZKS:499-503), `getEpochToPropose` = max+1 with a quorum including self (Ldr:1396-1429), `setCurrentEpoch` after waitForEpochAck (Ldr:659). `leadersByEpoch[ep]={}` is a carried-over abstraction the code lacks (see L4). |
| AcceptEpoch, SendAckEpoch, EnterSyncPhase | OK | L:503-526 registerWithLeader; F:108 SYNCHRONIZATION. |
| SyncDiff / SyncTrunc / SyncSnap | OK\* | LH:775-933. TRUNC when peer > maxCommittedLog, DIFF inside the committed log; history prefix by content stands in for zxid comparison. SNAP whenever not comparable or empty (comment "ABSTRACTION"; the txn-log-gap choice is not modeled). DIFF keeps the data tree with writeToTxnLog = !snapshotNeeded (L:561-564, 615). |
| ReceiveSyncProposal / ReceiveSyncCommit | OK\* | L:621-669. `SyncLoopOpen` (not RUNNING, not inside the atomic NEWLEADER handler) matches the single learner thread. SNAP/TRUNC before NEWLEADER apply directly (L:656-664). ⊕ After NEWLEADER, commits go to packetsCommitted (B). Mismatch handling → D4. |
| ReceiveNewLeaderAck | OK\* | LH:611-624 + Ldr:1547-1587. Counting until activation rather than until `quorumFormed` is a harmless over-approximation. The misread-first-ACK race → D2. |
| CommitSyncPacket | OK | L:783-785 after all `logRequest`s (`syncBuf=<<>>`); head match per FZK:97-111. ⊕ (B). |
| EnterBroadcast / LeaderEnterBroadcast | OK | F:110 / Ldr:712 BROADCAST after sync / startZkServer. |
| LeaderActivate | OK | Ldr:663-676, 1497-1537: after a NEWLEADER quorum, the loaded data tree is served and the leader goes RUNNING. |
| Propose, ReceiveProposal, Commit, ReceiveCommit, DeliverAck | OK\* | Ldr:1236-1253 propose to forwarding followers; F:165-206. DeliverAck counts only current-epoch ACKs at a RUNNING leader, approximating the outstanding-proposal check (Ldr:988-1012). ⊕ Broadcast COMMIT is applied (B). |
| AppendOne / FsyncOne | OK\* | SRP:181-249: append, then fsync, then ACK. Staying enabled after an INITIAL step-down is confirmed (A); leaked-ACK routing → D3. |
| ApplyOne | OK | Needs processors (`zkState≠NONE`), in-order and certified. |
| TakeSnapshot / DropMessage | OK | Only the vars and the prefix guard changed. |
| Removed: FinishDiscovery, SelectSync, CompleteSync, LeaderBroadcast | OK | Replaced by finer actions above. CompleteSync copied the leader's durable log wholesale, which the code never does. |
| Removed: QueueLearnerProposal, ObserveCommit | OK | Learners never originate proposals (they forward requests to the leader), so the old action was spurious. Commits arrive only from the leader. |

## TLC summary (all ≤180 s; `rc=124` means stopped by the time limit with no violation up to the depth reached)
| Run | Baseline | Repaired |
|---|---|---|
| MC.cfg (base safety, MaxDepth 60) | no violation, 530k distinct, depth ~23 (124) | no violation, 562k distinct (124) |
| Update-full.cfg | no violation, 757k distinct (124) | no violation, 726k distinct (124) |
| Update-full-focusinit.cfg | CommittedPersistedOnQuorum violated, depth 20 (31 s) | same (28 s) |
| Update-concrete2-A2-crash.cfg | LeaderCompleteness violated via Crash, 21 states, BFS depth 23 (119 s) | violated **without crash** via R1, 21 states (95 s) |
| focus2-safety.cfg (pilot) | no violation, depth ~21 (124) | no violation, depth ~20 (124) |
| R1Witness (pilot action property) | not violated, BFS reached depth 32 (124, incomplete) | violated at depth 25 (57 s) |
| MC-canary-CanaryDiffAckBeforeFsync (baseline only) | reachable (expected), 82 s | – |

The violations of `CommittedPersistedOnQuorum` and `LeaderCompleteness` are the model faithfully reproducing the NEWLEADER-ACK-before-fsync code defect, which probe A confirms. They are not model errors. All repaired modules parse with SANY.

## Invariant / config issues recorded for later (not edited)
- I1: `NoInitialStateFailure` contains primes but is listed under INVARIANTS in `Update-concrete2-A2*.cfg`. This TLC accepted it; it should be an ACTION_CONSTRAINT or an action property.
- I2: `CommittedPersistedOnQuorum` and `LeaderCompleteness` fail on both specs, because the code violates them. Keep them as defect detectors rather than expected-to-hold properties. After R1, the crash-free path should be reviewed against the hunt restriction's intent ("force loss through a crash").
- I3: The new spec replaced `ApplyRequiresCommitCertificate` with the weaker `ServingApplyCommitted`. That is justified, because a non-serving data tree can hold restored or fast-forwarded uncommitted records (ZKS:845), and it remains so after R1.
- I4: Repairing D3 precisely would need a per-session variable, and hence a TypeOK change.

## Limitations and next actions
- L1: TLC runs are bounded and incomplete. "No violation" only means none up to the depth reached in 180 s (about 20-32). **Next:** a scoped campaign on the repaired spec focused on R1 consequences (CommittedHistoriesPrefix/ServingApplyCommitted after a lagging-data-tree leader).
- L2: D1's end-to-end consequence (a committed txn missing from a new leader) is model-level only. **Next:** a 3-server QuorumPeer test that gates the follower SRP across step-down, then forces that follower to win election.
- L3: There are no trace files (`../traces/*.ndjson`), so `Trace*.cfg` trace validation could not run. **Next:** generate traces from the probe scenarios.
- L4: Carried-over abstractions not examined in depth: the `leadersByEpoch` freshness guard (the code does not prevent two leaders from computing the same epoch), content-prefix sync selection instead of zxid comparison, SNAP over-approximation, and durable:=snapshot on SNAP (a divergent on-disk log after a SNAP is not modeled).
- L5: D2 (liveness) and D4 are covered only by over-approximation. If liveness is checked later, add an explicit "NEWLEADER ACK swallowed when pending≠⟨⟩" variant.
- L6: Observers, reconfig (COMMITANDACTIVATE/INFORM) and pre-Zab1.0 UPTODATE-without-NEWLEADER are outside the model. In the new code, the pre-Zab1.0 path would call `startServing()` on an unstarted server; it is unreachable with this version's leaders.
- L7: Probes use test-only timing control (a gated SRP, a sleep after `logRequest`). They show that the interleavings are possible, not how often they happen.
- Source trees: only the probe test file was added (plus Maven `target/` build output). The baseline spec is unchanged.
