# Testing the old→new ZooKeeper update against the provisional new spec

This is a developmental pilot. It is not a claim of independent bug discovery or of general conformance.

## 1. What changed

**Source.** `diff -rq old/source new/source` shows two changed files, `ZooKeeperServer.java` and `quorum/Learner.java`, plus one new test (`DIFFSyncConsistencyTest`). The diff matches `update.patch`. The change is ZOOKEEPER-3911:

- `ZooKeeperServer` (ZKS):
  - New `startupWithoutServing()` sets state INITIAL (ZKS:673-675).
  - New `startServing()` sets state RUNNING (ZKS:677-680).
  - Both go through `startupWithServerState` (ZKS:682-704).
- `Learner.syncWithLeader` (L), on NEWLEADER:
  - After `setCurrentEpoch`, it now calls `setSyncMode(NONE)` and `zk.startupWithoutServing()` (L:749-751).
  - It hands every `packetsNotCommitted` record to `fzk.logRequest` (SyncRequestProcessor enqueue only) and clears the list (L:752-758).
  - Only then does it write the NEWLEADER ACK (L:760).
- After UPTODATE, `zk.startup()` is replaced by `zk.startServing()` (L:765-767). Logging after UPTODATE (L:778-785) is unchanged.

**Spec.** `new/spec/base.tla` is a near-complete rewrite of `old/spec/base.tla` (599 → 1129 lines):

- New variables: `epochSet`, `syncBuf`, `syncCommits`, `syncStarted`, `pending`, `nlAckSent`, `nlAcks`, `zkState`. `recovered` is removed.
- `MsgKind` gains `"nlack"`.
- Old `SelectSync` + `CompleteSync` are replaced by `SyncDiff`, `SyncTrunc` and `SyncSnap`.
- Old `FinishDiscovery` and `LeaderBroadcast` are split into several actions.
- `QueueLearnerProposal` and `ObserveCommit` are removed.
- Every action's text changed, so every action got a verdict (section 3).
- `OldBase.tla` is a verbatim copy of the old `base.tla`.

## 2. Method

1. I read the source diff and the surrounding code paths:
   - Learner: `registerWithLeader`, `syncWithLeader`, `shutdown`
   - Follower, FollowerZooKeeperServer (FZK), LearnerZooKeeperServer (LZK)
   - ZKS: `startup*`, `shutdown`, `canShutdown`, `loadData`
   - SyncRequestProcessor (SRP), SendAckRequestProcessor
   - LearnerHandler (LH): `run`, `syncFollower`
   - Leader (Ldr): `lead`, `waitForEpochAck`, `waitForNewLeaderAck`, `startZkServer`, `processAck`
   - QuorumPeer (QP): `getLastLoggedZxid` and the main loop
   - FileTxnLog `append`; FileTxnSnapLog `fastForwardFromEdits`
2. I diffed old/spec against new/spec and checked every new or changed action, guard and comment against that code.
3. I ran TLC on the baseline new spec and on the repaired copy, using its own configs plus a few added ones. Each run was limited to 175 s, 4 workers and 2 GB heap. Commands, exit codes, durations and state counts are in `results.json`; logs are in `out/runs/`.

## 3. Verdicts for every changed action (code-backed)

Legend:
- **OK**: matches the code.
- **ABS**: an accepted abstraction (reason given).
- **ERR**: a source-backed behavioral error.

### Update-affected actions (tagged UPDATE-MAP)

| Action | Verdict |
|---|---|
| `PersistCurrentEpoch` | **OK.** Guards: following/sync; `syncStarted` (a DIFF/TRUNC/SNAP directive was consumed first, L:561-597); `~syncJustified`; the leader is up, leading, and in the same accepted epoch (NEWLEADER is queued by LH only after `waitForEpochAck`/`syncFollower`, LH:545-600). The leader-state guard is ABS, the same as D2. Effects: `currentEpoch := acceptedEpoch` (L:743); `syncJustified` (writeToTxnLog=true, L:744). SNAP/TRUNC snapshot (L:739-741) is OK. Overwriting `durable/queued := applied` is ABS for TRUNC (restore-equivalent) and a **risk for SNAP** (D6, not repaired). The comment "unchanged statements, now followed by L:748-760" is correct. |
| `ClearSyncMode` | **OK.** The comment "L:750 moved from after the loop into NEWLEADER" is correct. `InNewLeaderWindow` is correct: it runs after `setCurrentEpoch` and before the ACK. `syncMode /= NONE` always holds in code at this point, because a directive set it. `zkState = NONE` is correct: it runs before `startupWithoutServing` (L:750→751). |
| `StartupWithoutServing` | **OK.** Window, `syncMode = NONE` and `zkState = NONE` give the order L:750→751. The effect INITIAL matches ZKS:673-675. The implicit start of the SRP (AppendOne/FsyncOne need no zkState) matches FZK `setupRequestProcessors`. The model's "NONE" corresponds to the code's default INITIAL before startup; `canShutdown` is false in both, so they behave the same. |
| `LogSyncProposal` | **OK.** First disjunct (window ∧ INITIAL) matches L:752-757. Second disjunct (`nlAckSent` ∧ RUNNING) matches L:778-782. `role = following` matches `zk instanceof FollowerZooKeeperServer` (observers are out of scope). `pending` append matches FZK `logRequest` (pendingTxns.add). The de-duplication comment ("not appended twice") is **ABS, not code** (D4): code re-appends, and FileTxnLog only warns. |
| `SendNewLeaderAck` | **OK for its own guards:** window, `syncMode = NONE`, INITIAL, `syncBuf = <<>>` (`packetsNotCommitted.clear()`, L:757). The comment "after handed to SRP, not after fsync" is correct and is the root of the CommittedPersistedOnQuorum violation (a real code ordering). **ERR (D1):** the model always emits a countable nlack, but in code an earlier proposal ACK can take the LH's NEWLEADER-ACK slot. Repaired as R1. |
| `StartServing` | **OK:** `nlAckSent`, INITIAL → RUNNING (L:765-767, ZKS:677-680). **ABS (D2):** `UpToDateReady` checks the leader's current RUNNING state rather than an UPTODATE message. In code, UPTODATE is sent only after `waitForStartup` (LH:641-648) but can be read after the leader dies. Argued sound by commutation; not mechanically checked. **ABS (D3):** with `DropMessage`, the learner can serve without its ACK having been read. |
| `BeginElection` (Update `InteractionActions`) | **OK.** The comment "INITIAL ⇒ shutdown skipped, no fast-forward, SRP leaked" is confirmed: `canShutdown` is RUNNING/ERROR only (ZKS:784-786); `LZK.shutdown` returns early (LZK:155-158), so `syncProcessor.shutdown` is skipped; Learner.shutdown calls `zk.shutdown()`. Flush and fast-forward when RUNNING is ABS (ordering noted in its comment). `syncMode` is not reset (only Learner writes it): OK. |

### Other sync, broadcast and leader actions

- **ReceiveNewLeaderAck**: OK. It counts only while the leader is NONE, which is equivalent to `!quorumFormed` because `LeaderActivate` is atomic. The epoch check matches the zxid check at Ldr:1556-1563. ERR (D1): it must not count a slot ACK. Repaired.
- **CommitSyncPacket**: OK (L:783-785 after all logging; FZK.commit head match). ABS (D5): a mismatch exits the process in code; the model blocks.
- **EnterBroadcast**: OK (F:110 after `syncWithLeader` returns).
- **LeaderActivate**: OK. Quorum including self (Ldr:663, 1547-1586); `committed := applied` is the loaded DB (Ldr:593, ZKS `loadData`; `startZkServer` → `startup`, i.e. RUNNING).
- **LeaderEnterBroadcast**: OK (Ldr:712).
- **SyncDiff / SyncTrunc / SyncSnap**: ABS (entry-prefix selection instead of the zxid ranges at LH:841-914; the SNAP guard is the documented prior abstraction). Buffering and writeToTxnLog semantics are OK (L:561-597, 621-669).
- **ReceiveSyncProposal / ReceiveSyncCommit**: OK. `SyncLoopOpen` excludes the NEWLEADER window and RUNNING (same thread, L:726-761). In-memory apply only while SNAP/TRUNC ∧ ¬NEWLEADER (`!writeToTxnLog`). ABS (D5) for mismatched commits.
- **EnterSyncPhase, StartFollowing, StartLeading**: OK (F:86/108; Ldr:591-593 plus the `loadData` snapshot).
- **LeaderProposeEpoch, AcceptEpoch, SendAckEpoch, LeaderPersistEpoch, LeaderStartSync**: OK (Ldr:602, 657-663; L:503-526). ABS: `SendAckEpoch` does not model the -1 "already accepted" reply. It is unreachable because of the `leadersByEpoch` uniqueness guard.
- **CastVote, WinElection, FollowLeader, RestartElectionRound**: OK. The vote uses the data-tree zxid (`QP.getLastLoggedZxid`).
- **Propose, ReceiveProposal, AppendOne, DeliverAck, Commit, ReceiveCommit, ApplyOne, TakeSnapshot, Crash, Restart, DropMessage**: these change only through the new variables (zkState gating, pending, Forwarding). OK against Ldr `propose`/`processAck`/`tryToCommit`, F `processPacket`, SRP, and FileTxnSnapLog `restore`, within the ABS noted in their comments.
- **FsyncOne**: OK (SRP flush → Ack processors). ERR (D1): in the window, the first learner ACK must take the slot. Repaired.

## 4. Concrete differences and repair

**D1 (repaired as R1): a source-backed omission that the update introduced.**

Before the update, no learner SyncRequestProcessor ran before UPTODATE. Now the learner logs its records, and its SRP is running, before it writes the NEWLEADER ACK. This creates a race:

1. The SRP can fsync a record and write its ACK through SendAckRequestProcessor (`learner.writePacket`) before L:760 writes the NEWLEADER ACK.
2. LH:612-623 treats the first ACK after NEWLEADER as the NEWLEADER ACK and calls `waitForNewLeaderAck(sid, proposalZxid)`.
3. That call returns at once if the quorum is already formed. Otherwise it logs "different epoch" and returns without counting (Ldr:1547-1563).
4. The real NEWLEADER ACK is later read by the LH main loop and discarded by `processAck` (Ldr:988-995, zero counter).
5. The LH still sends UPTODATE (LH:641-648).

So that learner never counts toward the NEWLEADER quorum, and its first proposal ACK is lost. The baseline model counted both.

R1 fixes this in `base.tla` (see `out/repaired-spec.diff`):
- New learner flag `nlSlotUsed`.
- `FsyncOne`: when a learner in the window (INITIAL) fsyncs a record from its current `pending` while the slot is free, it emits `nlack` with `id = e.id` and sets the flag.
- `SendNewLeaderAck` emits no countable nlack once the flag is set.
- `ReceiveNewLeaderAck` counts only `id = Nil`.
- The flag is reset in `BeginElection`/`Crash` and set FALSE in `Init` and in the explicit initial states of `Update.tla` and `Trace.tla`.
- No invariant was edited. The R1 checks live in a new module, `RepairChecks.tla`.

**Not repaired** (details and source evidence in `results.json`):
- **D2:** UPTODATE and NEWLEADER are modeled as synchronous checks of leader state.
- **D3:** `DropMessage` lets a learner serve without its NEWLEADER ACK being read.
- **D4:** `LogSyncProposal` de-duplicates records that code would append again.
- **D5:** commit-mismatch exit/skip is modeled as blocking.
- **D6:** SNAP overwrites `durable` at NEWLEADER (restore risk).

**Real code defects the model reproduces** (correctly left in the model):
- **CommittedPersistedOnQuorum** fails because the NEWLEADER ACK is sent before fsync (L:752-760). Trace: `base-update-concrete`, 20 states.
- **LeaderCompleteness** fails along this path: a learner ACKs NEWLEADER while INITIAL; the leader is lost; the learner skips shutdown, so it does no fast-forward and keeps its old data tree with the new epoch; it is elected and activates without the committed txn. Trace: `base-update-concrete2-A2`, 20 states.

Both failures remain after R1 (`rep-update-concrete`, `rep-update-concrete2-A2`).

## 5. TLC results

All runs: 3 servers, 1 txn.

| Run | Spec | Result |
|---|---|---|
| Update-concrete | base / rep | CommittedPersistedOnQuorum violated (7 s / 7 s) |
| Update-concrete2-A2 | base / rep | LeaderCompleteness violated (41 s / 42 s) |
| MC.cfg (core safety + structural) | base / rep | no violation in 175 s (depth 27, ~1.8M distinct each) |
| Core-focus (core safety from FocusInit) | base / rep | no violation in 175 s (depth 25 / 26) |
| reach-focusinit-exact | rep | FocusInit reachable from MCInit (depth 25) |
| RepairChecks: CanaryR1SlotTaken from FocusInit | rep | witness at depth 18 |
| RepairChecks: CanaryR1ServingUncounted from FocusInit, with search-only `WitnessNoStepDown` | rep | witness at depth 36 |
| RepairChecks: CanaryNlackCountedBeforeFsync | rep | witness at depth 25 (the defect path is kept) |
| RepairChecks: guard property `SlotAckNeverCounted` from FocusInit | rep | holds, exhaustive to depth 26 (1.45M distinct, 98 s) |

The R1 canaries timed out from MCInit, and one also timed out under `-simulate`. Those runs are recorded too.

## 6. Limitations and next steps

1. **No conformance against executions.** Traces cannot be produced here, so the `Trace*.cfg` and `TraceUpdateEvidence*` configs were not run. Next: instrument the Learner/LH events used by `Trace.tla` (including SRP ACK writes, so D1 can be observed) and run `DIFFSyncConsistencyTest` plus a forced-race variant.
2. **All checks are bounded.** MC runs are partial BFS (depth ≤27) under the 175 s cap. Run MC.cfg and Update-full with the depth bound and symmetry, with no time cap.
3. **D2 commutation argument.** It is argued by hand. Check it mechanically by adding an `uptodate` message kind and comparing the reachable projections.
4. **D6 restore model.** It is entry-prefix based and SNAP overwrites `durable`. Replace `Persisted()` with zxid-based snapshot-plus-log replay before trusting CommittedPersistedOnQuorum on SNAP paths.
5. **D4 de-duplication and the leaked SRP after an INITIAL shutdown.** Model duplicate log records, or prove them harmless. R1 inherits this gap: a duplicate's ACK cannot take the slot.
6. **D5 commit mismatch.** Model the `System.exit` as a crash so those paths are explored instead of blocked.
7. **Invariant issues recorded, not edited:**
   - TypeOK lacks `nlSlotUsed`.
   - ServingApplyCommitted is weaker than the old ApplyRequiresCommitCertificate, and OneActiveLeaderPerEpoch, SyncCompletionJustified and PipelinePrefix changed meaning. Review whether that was intended.
   - The update properties are not in MC.cfg.
8. **Scope.** Observers, reconfiguration and timeouts (`setSoTimeout`, initLimit/syncLimit) are out of scope.
9. **Hygiene.** TLC wrote `*_TTrace_*` files into the spec directories during runs. They were moved to `out/runs/ttrace/`, and `new/spec` is otherwise untouched. Add `-noGenerateSpecTE` to `out/scripts/tlc.sh` for future runs.
