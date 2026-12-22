# Conformance pilot: ZooKeeper old→new update vs. provisional `new/spec`

Scope: developmental pilot. This is not a claim of independent bug discovery or of general conformance.
Baseline `new/spec/` is untouched. Proposed repairs are in `out/repaired-spec/`; only `base.tla` changed. No invariant was edited.

## 1. Source update (from `update.patch`, checked against both trees)
| # | Code change | Effect |
|---|---|---|
| U1 | `Learner.shutdown` (Learner.java:862-864): `zk.shutdown()` → `zk.shutdown(self.getSyncMode().equals(SNAP))` | A learner exit inside a SNAP sync requests a full shutdown. |
| U2 | `ZooKeeperServer.shutdown(boolean)` (ZooKeeperServer.java:804-807): when `!canShutdown()`, `fullyShutDown` now calls `zkDb.clear()` | The cleared DB (`initialized=false`) is reloaded from disk by the next `getLastLoggedZxid` (QuorumPeer.java:1257-1262) or `loadData` (ZooKeeperServer.java:499-503). |
| U1' (side effect) | `LearnerZooKeeperServer` overrides only the no-arg `shutdown()` (LearnerZooKeeperServer.java:155-173). That override is the only place a learner's `syncProcessor.shutdown()` is called. The new call `shutdown(boolean)` goes straight to `ZooKeeperServer.shutdown(boolean)` | The learner's SyncRequestProcessor is never shut down or drained. Its thread keeps flushing queued txns to the txn log after the exit. |

## 2. Methods
1. Read the source diff, the old→new spec diff (`base.tla`: 698→1231 lines; essentially every action was rewritten or split), `Update.tla` and `MC.tla`. Traced each update-relevant step through its callers and callees: `QuorumPeer.run`/`shutdown`, `Follower.followLeader`, `Learner.registerWithLeader`/`syncWithLeader`/`shutdown`, `ZooKeeperServer.shutdown`/`startupWithoutServing`/`startServing`/`loadData`, `LearnerZooKeeperServer.shutdown`, `SyncRequestProcessor.run`/`shutdown`, `ZKDatabase.clear`/`loadDataBase`/`fastForwardDataBase`/`truncateLog`/`deserializeSnapshot`, `LearnerHandler.syncFollower`/`queueCommittedProposals`, `Leader.startForwarding`/`sendPacket`/`waitForEpochAck`, `FileTxnSnapLog.truncateLog`, `FileTxnLog.truncate`.
2. **Differential Java probe.** I added the test file `UpdateShutdownPathTest.java` (copy in `out/tests/`) to both trees and ran it on each with Maven offline, 1 fork, under an outer `timeout`. It calls the real `Follower.shutdown()` on a real `FollowerZooKeeperServer`.
3. **TLC on baseline and repaired, same configs, ≤180 s, 4 workers, 2 GB heap.** I added witness probes (`out/probes/Probe.tla`, a separate module and not part of the spec). The runner is `out/scripts/run_tlc.sh`. Every command, duration and result is in `out/logs/tlc-runs.jsonl` and `results.json`. Counterexample traces are in `out/runs/*/tlc.log`.

### Java probe results (`out/logs/probe-{old,new}.txt`)
| Observation | old | new |
|---|---|---|
| SyncRequestProcessor alive after `Learner.shutdown()` of a RUNNING learner | false | **true** |
| Txn handed to `logRequest` after the shutdown returned is written to the txn log | false | **true** |
| SNAP-mode exit of a non-running server leaves `zkDb.isInitialized()` | true | **false** (U2 works) |
| TRUNC / DIFF / NONE exit leaves the DB initialized | true | true (only `SNAP` clears) |

Caveat: the pom's `argLine` overrode my `-Dexpect.update` flag, so the test's own assertions were skipped. The observations come from the printed `OBSERVED` lines, which are recorded in the surefire output in `out/logs/surefire-*`.

## 3. Concrete differences

### Repaired (source-backed; in `out/repaired-spec/base.tla`)
**R1 — `LearnerShutdown` drains the learner's SyncRequestProcessor; new code does not.**
- **Model (baseline):** if the learner is running, it appends `syncQueued` plus the un-queued `prepared` records to `durable`, empties the queue, and fast-forwards `memDb` over the drained log.
- **Code:** see U1' above. The probe confirms it: thread alive, txn written after the exit.
  - Old code drained too, but only after the fast-forward (LearnerZooKeeperServer.java:162-168 calls `super.shutdown()` first).
- **Repair:**
  - New code: no drain. Queued records stay in `syncQueued` and the existing unguarded `FlushTxnLog` flushes them later.
  - Old control (`UpdateFullShutdownOnSnap=FALSE`): drain after the fast-forward.
  - Both: `memDb` fast-forwards over `durable` as it was before any drain.
  - Records that the model had handed to `logRequest` but not yet queued go into `syncQueued` at exit, because `logRequest` queues atomically (FollowerZooKeeperServer.java:82-89).
- **TLC:** `ProbeNoQueueAtRunningExit` is violated in the repaired spec after 2 s. In the baseline it is structurally impossible (180 s, 2.2 M states, no witness).

**R1b — `LearnerShutdown` allowed an exit from the NEWLEADER window with packets not yet logged.**
- **Model:** the exit was enabled at stage `NEWLEADER` with `syncBuf ≠ <<>>`, and those proposals were dropped.
- **Code:** after `setSyncMode(NONE)` the only I/O in the handler is `writePacket(ACK)` (Learner.java:760). It comes after the `logRequest` loop over `packetsNotCommitted` (:752-758), so every proposal is already queued at any exit.
- **Repair:** added the guard `syncStage = "NEWLEADER" ⇒ syncBuf = <<>>`.
- **TLC:** the baseline reaches such an exit in 6 s; the repaired spec has none in 180 s.

**R3 — `LearnerSyncPacket` capped pre-NEWLEADER proposals at the decision-time `syncCut`.**
- **Model comment claim:** "NEWLEADER is queued right after syncFollower returns".
- **Code:**
  - `startForwarding` adds the handler to `forwardingFollowers` inside `syncFollower` (Leader.java:1315-1316).
  - NEWLEADER is queued only after the SNAP dump or the throttler (LearnerHandler.java:557-600).
  - Live `Leader.sendPacket` traffic (Leader.java:1115-1120) sent in between therefore comes before NEWLEADER.
- **Effect:** the model refused a step the code allows.
- **Repair:** removed the cap. `syncCut` stays as the lower bound for reading NEWLEADER.
- **TLC:** `ProbeNoDataReadBeyondCut` is violated in the repaired spec after 6 s; the baseline cannot reach it.

Comment-only corrections:
- The `GracefulShutdown` comment claimed learners drain their processor; corrected.
- The `LearnerShutdown` comment claimed "UPTODATE post-loop performs no I/O (765-811)". Line 766 `writePacket(ack)` is I/O, but it runs before `startServing`, so it is the ACKED-stage exit. The guard is right; the comment was corrected.

### Open deviations (code-backed, not repaired, with reason)
| ID | Action / guard | Code | Why not repaired |
|---|---|---|---|
| O1 | `RecordEpochAck`: `acceptedEpoch[f] = epochProposal[l]` also counts a follower whose acceptedEpoch already equalled the leader's epoch | Learner.java:514-519 sends currentEpoch −1; Leader.java:1442 does not count it. Reachable in MC by an injected exit followed by a rejoin within the same epoch | Needs a new per-registration flag touching about 25 UNCHANGED lists. Proposed fix: a variable set by `FollowerPersistAcceptedEpoch`, cleared on (re)registration, and required by `RecordEpochAck` for f ≠ l. |
| O2 | `RecordEpochAck`: missing `isMoreRecentThan` rejection | Leader.java:1443-1448 rejects a follower ahead of the leader before `electionFinished` | Unreachable under the model's voting: voters are never ahead and their DBs are frozen while LOOKING. Latent. |
| O3 | `ChooseSyncMode` TRUNC guard `memDb[l] # <<>>` | With an empty committed log and `lastProcessedZxid` = 0, the code sends TRUNC(0) (LearnerHandler.java:810-822, 854-863). The comment's rationale ("new-epoch lastProcessedZxid") is unsupported: Leader.java:604 sets only `hzxid` | TRUNC(0) keeps the first log record (FileTxnLog.truncate :455-475 with FileTxnIterator.init :653-670), and Learner.java:597 then forces `lastProcessedZxid` = 0. Modelling this needs the data-tree contents separated from `lastProcessedZxid`. |
| O4 | `ChooseSyncMode`: mid-range TRUNC to `prevProposalZxid` | LearnerHandler.java:985-1006 (same-epoch case; cross-epoch falls back to SNAP at :994-998) | The model has no epochs inside ids. It allows SNAP instead, so the model refuses a code step. |
| O5 | `LearnerUpToDate` requires the leader's phase to be BROADCAST | `waitForStartup` waits for `zk.isRunning()`, which `startZkServer` sets just before `setZabState(BROADCAST)` (Leader.java:688-712) | Interleaving-only window with no state the model distinguishes. |
| O6 | `FlushTxnLog` adds `durabilityEvidence` for zombie flushes after an exit | The ACK goes through the old learner's closed socket (SendAckRequestProcessor of the discarded Learner) and is lost | R1 makes this path more frequent. Fixing it needs zombie and live queue entries kept apart (a new variable). |
| O7 | `LearnerApplySnapshot`: image = leader tree ≤ decision cut | The leader serializes a fuzzy tree, which may include txns applied after the decision (LearnerHandler.java:563-579) | Abstraction. Under the update, SNAP-window state is cleared on exit; it matters for the old control only. |

## 4. Verdict per changed action
Notation:
- **F** = faithful on the reviewed code path, within the scope abstractions.
- **F-partial** = reviewed at handler level only; callers and callees were not fully traced.
- **R** = repaired. **O** = open deviation.

Every action in `base.tla` changed between old/spec and new/spec, except `PersistAcceptedEpoch`, `PersistCurrentEpoch`, `BeginSnapshot` and the two `Observe*State` actions.

| Action | Verdict | Guards / comments checked (code) |
|---|---|---|
| LearnerShutdown (affected) | **R1, R1b** | `role=FOLLOWING`, with no `running` guard (QuorumPeer.shutdown path :1544-1546): F. `syncStage≠UPTODATE`: F (comment corrected). `full ⇔ syncMode=SNAP`: F at the equality boundary; the probe shows TRUNC/DIFF/NONE do not clear. `zkRunning ⇔ syncComplete`: F (startServing :767 runs after the UPTODATE break). clear / fast-forward / keep branches: F (ZooKeeperServer.java:804-810, 845-849). syncMode not reset: F (only Learner.java:563/566/589/750 write it). `pending` reset: F (new FollowerZooKeeperServer per followLeader, QuorumPeer.java:1268-1270). Drain: **R1**. NEWLEADER window: **R1b**. `UNCHANGED durabilityEvidence`: F for the exit itself; later flushes: O6 |
| ReloadDatabase (new) | F | `running ∧ ¬memInit`; `memDb := durable` (loadDataBase → restore). Free timing over-approximates the first reader. |
| FollowerExitToLooking (new) | F | QuorumPeer.run finally → updateServerState → LOOKING |
| EnterElectionPhase (new) | F-partial | setPeerState(LOOKING) → ELECTION |
| LeaderShutdown (new) | F-partial | Drain-then-fast-forward is correct for the leader: ProposalRequestProcessor.shutdown → syncProcessor.shutdown runs inside `firstProcessor.shutdown`, before the zkDb branch. `¬Quorum(Ensemble)` abstracts the tick loop. |
| RestartLoadDatabase | F | `¬running`, `ce ≤ ae`, `memDb := durable`, sync state reset |
| GracefulShutdown | F (comment fixed) | `FlushTxnLog` unguarded covers both flush-before-exit and loss |
| Crash | F | volatile state lost, files kept |
| BeginElectionRound / CastVote / FinishElection | F-partial | `memInit` guards match getInitLastLoggedZxid → reload. UpToDate = totalOrderPredicate (epoch, then zxid; id tie admitted both ways). The out-of-election join makes no zxid comparison. |
| EnterDiscovery, EnterFollowerSync | F | Follower.java:86, :97-107; the `newEpoch < acceptedEpoch` exit is covered by the stuck-then-exit path |
| FollowerPersistAcceptedEpoch | F | strict `>`; equal means no write; lower means IOException (Learner.java:504-525) |
| RecordEpochAck | **O1, O2** | see above |
| LeaderPersistEpoch / LeaderProposeEpoch / LeaderEpochQuorum / LeaderStartSync(Core) | F-partial | getEpochToPropose: the connecting quorum is abstracted as the voters |
| ChooseSyncMode | F for DIFF (over-approximated) and SNAP (forceSnapSync); **O3, O4** for TRUNC | `pl = LastOf(memDb[f])`: F (ACKEPOCH carries the lastLoggedZxid computed at Learner.java:487; memDb is unchanged until the decision). New FZKS resets `prepared` and `logPos`: F |
| LearnerApplySnapshot | F with O7 | ZKDatabase.deserializeSnapshot clears and replaces the tree; disk untouched |
| LearnerTruncateLog | F-partial | correct for TRUNC to an existing zxid; TRUNC(0) see O3 |
| LearnerSyncPacket | **R3** | |
| LearnerSyncCommit | F | in-memory only for SNAP/TRUNC before NEWLEADER (Learner.java:656-665); the mismatch-drop branch is unreachable given FIFO commits |
| LearnerSyncSnapshot | F | snapshotNeeded only for SNAP/TRUNC; snapshot at lastProcessedZxid |
| LearnerPersistCurrentEpoch | F | `newEpoch == acceptedEpoch` after registerWithLeader |
| LearnerNewLeaderModeNone | F | order snapshot → setCurrentEpoch → setSoTimeout → setSyncMode(NONE). A setSoTimeout failure is an EPOCH-stage exit with SNAP, so full clear. |
| LearnerAckNewLeader | F | logRequest loop then ACK; no flush required (matches code) |
| FormNewLeaderQuorum | F-partial | |
| LearnerUpToDate | F with O5 | |
| CompleteLearnerSync, LeaderEnterBroadcast, FollowerEnterBroadcast | F | |
| LeaderPropose, FollowerPendingProposal, QueueForSync, RecordProposalAck, CommitProposal, FollowerCommit, ApplyTxn | F-partial | head-of-pendingTxns match (FollowerZooKeeperServer.java:97-110); a mismatch is a process exit (not modelled) |
| FlushTxnLog | F with O6 | not guarded by running: confirmed by the probe (zombie thread writes) |
| FinishSnapshot (snapZ) | F-partial | |
| Observe* (trace forms) | not checked | no traces supplied (`../traces/*.ndjson` is missing) |

## 5. TLC results (≤180 s each; all bounded, so these are LIMITED_COVERAGE)
| Config | baseline | repaired |
|---|---|---|
| Update-focused, MC.cfg (full MCNext) | no violation by timeout | no violation by timeout |
| Update-hunt-snap-steered | no violation (180 s) | **ReportedHistoryDurable violated** (98 s, 47-state trace) |
| Update-hunt-snap-only-steered | none (180 s) | **violated** (105 s) |
| Update-hunt-trunclog-steered | none (180 s) | **violated** (162 s, 51-state trace) |
| Update-hunt-diffwindow-steered2, Update-hunt-trunc-steered2 | none (180 s) | none (180 s) |
| Update-hunt-snap-steered-oldcontrol | violated in 6.7 s (intended old defect) | violated in 7.2 s |
| canary-reload (ReloadAfterClear reachable) | witness, 2.1 s | witness, 1.9 s |
| smoke simulation, 2000 traces × depth 120 | no violation | no violation |
| Probe R1 / R3 / R1b | none / none / witness | witness / witness / none |

## 6. Invariant issues for a later stage (not edited)
- **I1. `ReportedHistoryDurable` vs. new-code behavior.**
  - The repaired model violates it through a code-realistic path:
    1. A follower commits and applies txn t before its own SyncRequestProcessor has flushed t. This is normal.
    2. It exits as a running learner. New code does not drain the queue, and the fast-forward sees no t.
    3. It goes LOOKING and reports zxid t, which is only in the zombie queue. A crash at this point loses t locally after it was already reported.
  - The old code, and therefore the baseline, drained before returning.
  - Decide later whether this is a new-code defect to report (introduced by the bypassed `LearnerZooKeeperServer.shutdown()`) or whether the property should exempt queued records. The model must keep reproducing it either way.
- **I2. Ordering.** A zombie queue can flush a record after a later TRUNC cut or a new sync (the code shares one FileTxnSnapLog). `OrderedHistories` / `DurableHistoryConsistent` may then fail in deeper runs. Not observed within the budgets here.

## 7. Limitations and next steps
1. **Coverage is bounded.** Most runs stopped at 180 s; there was no exhaustive check. Next: run Update-focused and MC with larger budgets, or use simulation seeds aimed at R1 paths.
2. **No trace validation.** `Trace.tla` points to `../traces/*.ndjson`, which is absent. Next: instrument `Learner.shutdown` and `syncWithLeader` and replay the update's `testDiffSyncAfterSnap` scenario.
3. **Many actions are F-partial.** Election, epoch and broadcast actions were reviewed at handler level only. Next: trace callers and callees for `LeaderShutdown`, the `CastVote` candidate condition, and `CommitProposal`.
4. **O1, O3, O4 and O6 need new state** (a per-registration ack flag, epochs inside ids, `lastProcessedZxid` separated from tree contents, zombie and live queues kept apart) before they can be repaired.
5. **The Java probe tests only the shutdown path**, with no running leader. It does not exercise the full quorum test (`testDiffSyncAfterSnap`) or timing races. Its assertions were disabled because the pom overrides `argLine`; to make it self-checking, set `-Dexpect.update` through surefire `systemPropertyVariables` (a build-only config change).
6. **Source trees.**
   - I added `UpdateShutdownPathTest.java` to both trees and removed all build output (`target/`).
   - The Maven build regenerated `zookeeper-client-c/generated/zookeeper.jute.{c,h}`. That directory already existed, the regenerated files are identical between old and new, and they are build artifacts.
