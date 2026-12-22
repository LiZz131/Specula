# ZooKeeper old→new update: does `new/spec` match `new/source`? (developmental pilot)

## Verdict
No, not as given. The provisional `new/spec` handles the update's own flag correctly: `fullyShutDown = (syncMode == SNAP)`, and the database is cleared on a non-running server. But it gets one effect of the update's call site wrong (**D1**). It also has five other source-backed errors in actions it rewrote (**D2–D6**). All six are repaired in `out/repaired-spec/`. One more (**D7**) is recorded but not repaired. With the repairs in place, the model reaches `DurableHistoryConsistent` violations (I1–I3). Per the instructions, the invariants were not edited; these are listed for the next stage.

## Source change (identical to `update.patch`; `diff -r old/source new/source`)
* `Learner.java:862-864`: `zk.shutdown()` → `zk.shutdown(self.getSyncMode().equals(SNAP))`
* `ZooKeeperServer.java:804-807`: on a non-running server, `shutdown(true)` now calls `zkDb.clear()`
* A new test, `QuorumPeerMainTest#testDiffSyncAfterSnap`.

## Methods
1. **Reading the code.** Read the source diff and the old→new spec diff. `base.tla` is a near-total rewrite: about 45 actions changed, were added, or were split. Each action was traced to the code it cites: Learner, LearnerHandler, Leader, ZooKeeperServer, LearnerZooKeeperServer, ZKDatabase, FileTxnSnapLog/FileTxnLog, QuorumPeer and FastLeaderElection.
2. **Boundary tests in Java (both directions of each changed guard).** `out/tests/UpdateBoundaryTest.java` was added to the test tree of both sources. It runs unchanged against old and new; builds used copies under `build/`. It observes:
   * which shutdown overload and flag `Learner.shutdown` calls, for every `SyncMode`
   * the zkDb state after `shutdown(true|false)` on a non-running server, and the reload afterwards
   * whether a running learner server's `SyncRequestProcessor` is shut down
   * what fast-forward reads
   * `truncateLog(0)`
   * ten `LearnerHandler.syncFollower` DIFF/TRUNC/SNAP boundary cases (B1–B8)

   The upstream `testDiffSyncAfterSnap` was also run on new, and on old with the new test file copied in.
3. **TLC.** Every run was ≤180 s, 4 workers, `-Xmx2G`, using copies of the specs; `new/spec` itself is untouched.
   * Baseline canaries and steered hunts on `new/spec`.
   * The same runs on the repaired spec.
   * A new module, `Repair.tla`. It adds no behaviour: it contains `ACTION_CONSTRAINT` steering predicates and reachability canaries only. The identical file was run against both specs, so each repair gets a differential witness.

## Java results (`out/logs/boundary-{old,new}-summary.txt`)
| Observation | old | new |
|---|---|---|
| `Learner.shutdown` call, mode NONE/DIFF/TRUNC | `shutdown()` | `shutdown(false)` |
| `Learner.shutdown` call, mode SNAP | `shutdown()` | `shutdown(true)` |
| Non-running `shutdown(true)` | db kept (`initialized=true`) | db cleared (`initialized=false`, zxid 0); reload → on-disk 0x100000001 |
| Non-running `shutdown(false)` | kept | kept |
| Running learner: `syncProcessor.shutdown()` called | **true** | **false**, for both NONE and SNAP |
| `LearnerZooKeeperServer` overrides `shutdown(boolean)` | no | no |
| Running non-full: fast-forward reaches | logged zxid 0x100000002 | same |
| `truncateLog(0)` with one logged txn | returns true, **txn 0x100000001 stays in the log** | same |
| `syncFollower` | identical in old and new | B1: empty leader (committedLog empty, lastProcessed 0), peer z1 → **TRUNC(0)**. B2: snapshot-only leader, peer ahead → TRUNC(lastProcessed). B2b, B6, B7, B8 → SNAP. B3, B4 → DIFF. B5 → TRUNC(max) |
| `testDiffSyncAfterSnap` | **fails** ("node 0 should exist", line 1733) | passes |

## Concrete differences and repairs (all in `out/repaired-spec/`, diff in `out/repaired-spec.diff`)

**D1 – `LearnerShutdown` (the update's own action). Wrong effect → R1.**
* *What the spec did:* drained and flushed the SyncRequestProcessor synchronously, then fast-forwarded `memDb` over the drained records.
* *What the code does:* the new call site uses the `shutdown(boolean)` overload. Only the no-arg `shutdown()` is overridden in `LearnerZooKeeperServer.java:155-173`, and that override is what called `syncProcessor.shutdown()`. So the update silently drops the drain, and the processor thread is never stopped. `ZooKeeperServer.shutdown(boolean)` (`:803-855`) shuts down only `firstProcessor`; `fastForwardDataBase` (`:848`) replays only what is already on disk.
* *Repair:* `durable` is unchanged. Records already handed to `logRequest` (`FollowerZooKeeperServer.java:82-89`) go to `syncQueued`, where the existing unguarded `FlushTxnLog` models the orphaned thread flushing them later. Fast-forward reads from `durable` only.
* *Evidence:* the Java row above. `Repair-orphan-canary` produces a witness on the repaired spec in 49.6 s and none on the baseline in 180 s.
* This reproduces what is probably a real defect introduced by the update (an orphaned SyncRequestProcessor). It was modelled faithfully, not fixed.

**D2 – `ChooseSyncMode`, TRUNC guard. Wrong guard → R2.**
* *What the spec did:* required `memDb[l] # <<>>`, on the reasoning that an empty committed log uses the new-epoch zxid.
* *What the code does:* the leader's data tree only gets the epoch zxid in `startZkServer` (`Leader.java:1531`). Until then it holds the loaded zxid (`:593`), so a pre-broadcast leader with no data sends TRUNC(0) (test B1).
* *Repair:* `pl > cut /\ (memDb[l] # <<>> \/ phase[l] # "BROADCAST")`.
* *Evidence:* `Repair-trunczero-canary` finishes exhaustively with no witness on the baseline (60.9 s) and finds a witness on the repaired spec in 34.7 s.

**D3 – `LearnerTruncateLog`, which records survive. Wrong effect → R3.**
* *What the code does:* `FileTxnLog.truncate` cuts after the first record whose zxid is ≥ the target (`FileTxnLog.java:455-475, 624-670`). If the target itself was never logged, the next record survives (the `truncateLog(0)` test).
* *Repair:* `logCut` is `NextAfter(durable, cut)` when the cut is not logged. `memDb` keeps its reported-position abstraction.
* *Evidence:* `Repair-trunczero-keep-canary` witness in 32.8 s.

**D4 – `LearnerSyncSnapshot`, the zxid of the SNAP snapshot. Wrong effect → R4.**
* *What the spec did:* always used at least the leader's epoch base.
* *What the code does:* `z = qp.getZxid()` (`LearnerHandler.java:563`, `Learner.java:583`), raised by any in-memory commits. That value only reaches the epoch base if the leader was already established when it decided (`Leader.java:1531`). Otherwise, older log records above `z` survive and `FileTxnSnapLog.restore` replays them.
* *Repair:* a new variable `snapBase` (added to `snapVars`) is set in `ChooseSyncMode`. `Update.tla`'s `EnvUpdate` and `UpdateContinueMC1` init were adjusted to match.
* *Evidence:* `Repair-snapbase-canary` witness in 67.7 s; none on the baseline in 180 s.

**D5 – `LeaderShutdown`. Guard missed a case the code accepts → R5.**
* *What the code does:* an unestablished leader also gives up on its `initLimit` timeouts (`Leader.java:1418-1419, 1466-1467, 1577-1578`), even with a quorum of followers attached.
* *Repair:* added the disjunct `phase \in {DISCOVERY, SYNCHRONIZATION} /\ ~newLeaderReady`. Evidence is from reading the code only.

**D6 – `RecordEpochAck`. Guard admitted a case the code refuses → R6.**
* *What the code does:* rejects a follower whose `(currentEpoch, lastZxid)` is more recent than the leader's ("Follower is ahead", `Leader.java:1442-1448`). The ACKEPOCH zxid comes from `getLastLoggedZxid`, which reloads a cleared database first.
* *Repair:* `f # l => memInit[f] /\ ~isMoreRecentThan(f, l)`. Evidence is from reading the code only.

**D7 – `RecordEpochAck`. Not repaired.**
* A follower whose `acceptedEpoch` already equals the proposal sends epoch −1 (`Learner.java:512-517`) and is not counted (`Leader.java:1442`). The model counts it anyway.
* Fixing this needs state recorded at registration time. Left for the next stage.

## Code-backed verdict per changed action (guards and simplification comments)
Key: **OK** = checked against the cited code, both directions at each guard. **ABS** = a stated abstraction that only over-approximates or is harmless. **ERR** = repaired as above.

* **Lifecycle**
  * `RestartLoadDatabase` OK: `ce<=ae` matches `QuorumPeer.java:1142`; `memDb := durable` matches `ZKDatabase.java:284-293`. ABS: the epoch-vs-zxid check at `:1122-1127` is not modelled.
  * `ReloadDatabase` OK at the `~memInit` boundary (`QuorumPeer.java:1258`; Java reload test). ABS: the model may reload eagerly, at any point after the clear; the code reloads lazily at its call sites, before `CastVote`, `FinishElection`, `EnterFollowerSync` and `LeaderPersistEpoch`. The "cached epochs = files" comment holds; `setCurrentEpoch` writes the file before the field.
  * `GracefulShutdown` ABS: queued records may be flushed or lost; `QuorumPeer.java:1539-1566`; in new code the follower is not drained.
  * `Crash` OK.
* **Exit**
  * `LearnerShutdown`:
    * `role=FOLLOWING`: OK.
    * `syncStage#UPTODATE`: ABS. No I/O happens post-loop, but a concurrent `QuorumPeer.shutdown` is ignored.
    * `full = syncMode=SNAP`: OK, all four modes tested. "Stale SNAP survives": OK; the only writers are `Learner.java:563/566/589/750`.
    * `zkRunning = syncComplete`: OK. `canShutdown` is RUNNING|ERROR and `startServing` runs at `:767`; ERROR is ignored.
    * Clear and keep branches: OK.
    * Drain and fast-forward: **ERR D1**.
    * `pending := <<>>`: OK (new `FollowerZooKeeperServer` per `followLeader`, `QuorumPeer.java:1468-1477`).
  * `FollowerExitToLooking`, `EnterElectionPhase`: OK (`QuorumPeer.java:852-858, 1478`).
  * `LeaderShutdown`:
    * Drain before fast-forward: OK for the leader. `firstProcessor` → `ProposalRequestProcessor.java:97` at `ZooKeeperServer.java:831`, before `:848`.
    * Non-running early return: OK.
    * Guard: **ERR D5**.
* **Election**
  * `BeginElectionRound` ABS: a global round stands in for per-peer logical clocks.
  * `CastVote` OK: `totalOrderPredicate` with ≥ and ties broken by symmetry; `memInit` guards match `FastLeaderElection.java:867-875`; the candidate must be LOOKING. ABS: one vote per round.
  * `FinishElection` OK: the out-of-election path checks a quorum and the leader (`:1054-1088`), with no zxid comparison. ABS: requiring `running[c]` is stricter than the code.
  * `ObserveElectionResult`, `ObserveSetZabState`, `ObserveSetPeerState`, `ObserveNewLeaderQuorum` are trace-only and **unverified**: no traces were available, and the `../traces` files that `Trace.tla` references are absent.
* **Discovery**
  * `EnterDiscovery` OK (`Leader.java:591`, `Follower.java:86`).
  * `PersistAcceptedEpoch`, `PersistCurrentEpoch` OK (unchanged).
  * `FollowerPersistAcceptedEpoch` OK: `>` writes; `=` writes nothing; `<` throws and the model takes no step (`Learner.java:504-519`).
  * `RecordEpochAck` **ERR D6, D7**.
  * `LeaderPersistEpoch` / `LeaderProposeEpoch` OK (`loadData`, `e > accepted`, own ack). ABS: the set of connecting followers is approximated by the voters.
  * `LeaderEpochQuorum` and `LeaderStartSync(Core)` OK (`Leader.java:657-663`).
  * `LeaderEpochAgreed` OK (late joiners: `electionFinished` returns at `:1439-1441`).
  * `EnterFollowerSync` OK (`Follower.java:107`).
* **Sync**
  * `ChooseSyncMode`:
    * DIFF: ABS. The committed log is treated as the whole tree, so DIFF is allowed where the code needs an on-disk txnlog (B2b and B6 give SNAP in the mock).
    * TRUNC: **ERR D2**.
    * SNAP always allowed: OK (`forceSnapSync`).
    * `syncPos`/`syncCut`/`prepared` reset: OK.
  * `LearnerApplySnapshot` OK. ABS: fuzzy serialization.
  * `LearnerTruncateLog` **ERR D3**. ABS: an empty log makes the process exit; not modelled.
  * `LearnerSyncPacket` OK.
  * `LearnerSyncCommit` OK: head match; a commit for a non-head proposal is a no-op.
  * `NewLeaderReadable` OK.
  * `LearnerSyncSnapshot` **ERR D4**.
  * `LearnerPersistCurrentEpoch` OK: runs after the snapshot (`Learner.java:739-743`).
  * `LearnerNewLeaderModeNone` OK (`:750`); the processor is created by `startupWithoutServing` at `:751`.
  * `LearnerAckNewLeader` OK: logged-not-flushed, then ACK (`:752-760`).
  * `FormNewLeaderQuorum` OK.
  * `LearnerUpToDate` OK (the handler waits for startup).
  * `CompleteLearnerSync`, `LeaderEnterBroadcast`, `FollowerEnterBroadcast` OK.
* **Broadcast**
  * `LeaderPropose` ABS: no proposals in the quorum-loss detection window (documented).
  * `FollowerPendingProposal`, `QueueForSync`, `CommitProposal`, `ApplyTxn` OK.
  * `FlushTxnLog` OK: unguarded, which also covers the orphaned processor.
  * `RecordProposalAck` OK. ABS: an orphan-flushed record counts as durability evidence although its ACK socket is closed.
  * `FollowerCommit` OK. ABS: a mismatched commit makes the code exit (`FollowerZooKeeperServer.java:103-107`); the model blocks instead.
  * `BeginSnapshot` unchanged. `FinishSnapshot` OK: `snapZ` advance matches `FileSnap`.

## TLC summary (`out/logs/tlc-runs.jsonl`; 27 runs, each ≤180 s)
* Canaries carried over from the baseline (snap-abort, reload-after-clear) produce witnesses on both specs, in 4–13 s.
* The existing steered hunts (snap-only, trunc-steered2), smoke simulation and discharge all hit the 180 s limit with no violation, on both specs.
* Differential canaries for D1–D4: see above.
* Simulation (`-depth 150 -seed 11`) on the repaired spec reaches **`DurableHistoryConsistent` violations**:
  * **I1 (D1), 10.5 s.** A running follower exits with an uncommitted record 2 still queued. The orphaned processor flushes it after a DIFF re-sync with the new leader. Result: `durable` = ⟨1,2,3⟩ against committed ⟨1,3⟩. This is timing-dependent and is a candidate regression of the update.
  * **I2 (D2+D3), 10.4 s.** TRUNC(0) from an empty pre-broadcast leader leaves the old leader's uncommitted record 1 in its log, giving ⟨1,2⟩ against ⟨2⟩. Pre-existing: the old code is identical here.
  * **I3 (D4), 8.3 s.** A forced SNAP from an empty pre-broadcast leader leaves the old record above the snapshot, again ⟨1,2⟩ against ⟨2⟩. Pre-existing.
* The same baseline scenarios time out with no violation.
* None of these is claimed as a confirmed end-to-end bug.

## Invariant issues for the next stage (not edited)
I1–I3 above. **I4:** `TypeOK` does not constrain the new `snapBase` variable; add `snapBase \in [Server -> TxnOrNone]`.

## Limitations and next steps
1. **I1–I3 have only model-level and unit-level evidence.** Next, write multi-server Java tests in the style of `testDiffSyncAfterSnap`:
   * hold the old `SyncRequestProcessor` (e.g. with a test hook that delays flush), then restart and check for phantom znodes;
   * TRUNC(0) with an empty leader;
   * `forceSnapSync` with a pre-broadcast empty leader.
2. **No full model-checking campaign.** All BFS runs except one canary hit the time limit, so the results are bounded coverage, not proof. Next, run `MC.cfg` and `Update-full.cfg` with no time cap, and BFS on the `Repair-*-consequence` configs.
3. **D7 is not repaired**, and the follower-ahead rejection at handler level is only partly modelled: the model blocks the ack, while the code kills the connection. Both need state recorded at registration time.
4. **Gaps in model scope:**
   * the epoch-vs-zxid load check, including the reload after a SNAP exit at stage SNAPPED;
   * the process exit on a failed truncation or a mismatched commit;
   * the data tree keeping the extra TRUNC record while reporting the cut zxid;
   * ACKs sent by the orphaned processor;
   * the ERROR server state;
   * a concurrent `QuorumPeer.shutdown` during UPTODATE.
5. **Trace-only actions are unverified** because no NDJSON traces exist in the workspace.
6. **The DIFF guard over-approximates** the on-disk txnlog path; refining it needs a model of log retention.
