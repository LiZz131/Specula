# ZooKeeper old→new update: conformance test of `new/spec` against `new/source`

Developmental pilot. This is not a claim of independent bug discovery or of general conformance.

## Verdict

**The update-specific behavior is faithful.** The six actions that encode the source change match `new/source` (`Learner.syncWithLeader` NEWLEADER handling, `ZooKeeperServer.startupWithoutServing/startServing`). Those actions are `PersistCurrentEpoch`, `ClearSyncMode`, `StartupWithoutServing`, `LogSyncProposal`, `SendNewLeaderAck` and `StartServing`. The INITIAL-state shutdown path in `BeginElection` also matches. One point to note: the model reproduces a real gap in the code. The NEWLEADER ACK goes out after `packetsNotCommitted` are *enqueued* to the SyncRequestProcessor, not after they are fsynced (L:752-760, FZK:82-89, SRP:291-297). That is correct modeling, so it was not repaired.

**Three source-backed behavioral errors were found in rewritten actions and repaired** in `out/repaired-spec/base.tla`. None of them is in the update diff itself. Separately, three divergences are recorded but not repaired, because fixing them needs a change of representation.

## Method
1. Diffed the sources: 2 main files changed plus 1 new test (`update.patch`, the same as `diff -r`). Diffed `old/spec` against `new/spec`: `base.tla` was rewritten (599→1129 lines, 25→41 actions), `OldBase.tla` is identical to the old `base.tla`, and new MC/Update/Trace modules were added.
2. Read the code for every changed or added model action, with its guards and comments. The verdict table is below; full per-guard data is in `results.json`.
3. Ran tests against the source in a scratch copy (`scratch/new-source`; `new/source` was not modified). The only addition was the test file `out/tests/SpecProbeTest.java`. Maven ran offline with `-Dsurefire-forkcount=1` under an outer `timeout`.
   * The upstream `DIFFSyncConsistencyTest` **passed** (1 test, 12.4 s).
   * `SpecProbeTest` **passed** (3 tests):
     - **P1**: `startupWithoutServing()` → INITIAL with processors. `shutdown()` is then a no-op (state stays INITIAL) and the `SyncThread` is still alive.
     - **P2**: `fastForwardDataBase()` returns 0 before `commit()` and 1 after it, so it only sees flushed log records.
     - **P3**: with a snapshot at zxid 3, `truncateLog(1)` reloads the data tree with `lastProcessedZxid=3` and `/n3` still present.
4. TLC. Every run was ≤180 s, used 4 workers and a 2 GB heap, and ran in a copy under `out/runs/<label>`. Probe module `out/checks/Checks.tla` (it extends `Update`; it is not a spec invariant) states, as action properties, the baseline behavior each repair changes. Each probe was run on the baseline and on the repaired spec. Bounded no-regression runs used the existing `MC.cfg`, `Update-full.cfg` and `MC-hunt-sync.cfg`, plus a simulation from `FocusInit` with the core invariants.

## Concrete differences and repairs

| ID | Action | Model (baseline) | Code (new/source) | Repair | Evidence |
|---|---|---|---|---|---|
| R1 | `BeginElection` (RUNNING **follower**) | Flushes the SRP queue, then fast-forwards the data tree over the whole queue (comment admits "ABSTRACTION") | `LearnerZooKeeperServer.shutdown` (LZK:159-172) runs `super.shutdown()`, whose ZKS:845 `fastForwardDataBase` reads only log records already written, **before** `syncProcessor.shutdown()` (SRP:254-259) flushes. The follower processor chain (FRP:171-177 → CommitProcessor) does not include the SRP. For the leader the SRP *is* in the chain (PRP:94-97), so the baseline is right for leaders | Follower: the replay covers a log prefix of length k ∈ [len durable, len appended], and durable/appended := queued afterwards. Leader is unchanged | Code reading + probe P2. TLC: `W1` holds on baseline (exhaustive, depth 6, 496 states) and is violated on repaired (depth 5) |
| R2 | `CastVote` | `HistoryAtLeast(candidate, voter)` is required even when the candidate is already LEADING | FLE `lookForLeader`, FOLLOWING/LEADING notifications: the `recvset`+`termPredicate`+`checkLeader` path and the `outofelection`+`checkLeader` path never call `totalOrderPredicate` | History check applies only to LOOKING candidates | Code reading. TLC: `W2` holds on baseline (exhaustive, depth 14) and is violated on repaired (depth 6) |
| R3 | `SyncTrunc` | `applied := tgt`, `snapshot := CommonPrefix(snapshot, tgt)` | `ZKDatabase.truncateLog` (ZKD:599-611) → `FileTxnSnapLog.truncateLog` (FTSL:502-524) truncates only the txn log; snapshots are kept and `loadDataBase()` restores the **newest** one, then L:597 only resets `lastProcessedZxid` | `applied := IF snapshot ⊑ tgt THEN tgt ELSE snapshot`; snapshot unchanged | Probe P3. TLC: `W3` holds on baseline (exhaustive, depth 22, 179,714 states) and is violated on repaired (depth 19). It is also reached **without R2** (variant `out/variants/R3only`, simulation, 35-step trace via a higher-currentEpoch leader) |

R1 and R3 add code behaviors that the baseline cannot reach: a data tree that lags its log, and a data tree reloaded from a snapshot that is newer than the TRUNC target. R2 adds election outcomes. These are faithful reproductions of code behavior, including possible code defects. No invariant was edited.

### Recorded divergences, not repaired (need a change of representation)
* **N1. Leaked-SRP queue is dropped** (update-induced). After an INITIAL-state shutdown the old FollowerZooKeeperServer's SyncRequestProcessor keeps running (P1). `SyncTrunc` (`queued/proposed := tgt`) and `PersistCurrentEpoch` SNAP/TRUNC (`… := applied`) discard its not-yet-written queue. In the code those requests are still appended to the re-opened `FileTxnLog` afterwards. Modeling this needs a log representation that tolerates duplicate records.
* **N2. `PersistCurrentEpoch` SNAP sets `durable := applied`.** `takeSnapshot` does not touch the txn log, and restore replays log records with zxid > snapshot zxid. The model erases the log tail, which matters for log records newer than the snapshot. That case becomes reachable once a data tree lags its log (INITIAL shutdown, or R1). Needs a restore (`Persisted`) indexed by zxid.
* **N3. R3 residual.** After TRUNC the code's `lastProcessedZxid` is the TRUNC target, not the reloaded snapshot's zxid, until the next commit. The model derives zxids from `applied`, so it cannot represent this.

### Approximations accepted (benign or documented)
* **Over-approximations:** `TakeSnapshot` at any time; `DropMessage`; NEWLEADER may overtake proposals that were queued between `startForwarding` and NEWLEADER.
* **Blocking instead of exit/skip:** `CommitSyncPacket` and `ReceiveCommit` block where the code exits or skips (`System.exit` on a pendingTxns mismatch). Crash remains available.
* **Election:** `LeaderProposeEpoch` keeps the prior `leadersByEpoch` freshness guard (this makes `ElectionSafety` structural). `SendAckEpoch` approximates the ACKEPOCH(-1) and sticky-`electingFollowers` semantics.
* **Learner duplicates and stray ACKs:** `LogSyncProposal` deduplicates records the code would append twice, with a warning. ACKs from a leaked SRP are addressed to the current leader and are inert.
* **First-ACK race (update-enabled):** an SRP proposal ACK can reach the LearnerHandler before the NEWLEADER ACK (LH:612-624). The code then never counts that learner's NEWLEADER ACK. The model covers this only through `DropMessage`, within `MaxDrop`.

## Per-action verdicts (all actions changed between old/spec and new/spec)
Key: OK = faithful; REPAIRED = fixed in repaired-spec; APPROX = documented or benign abstraction; GAP = divergence not repaired. Per-guard detail and evidence are in `results.json` → `action_verdicts`.

| Action | Source | Guards/comments verdict |
|---|---|---|
| BeginElection | QP:1468-1495; L:850-863; LZK:159-172; ZKS:784-851; FRP:171-177; SRP:254-259 | OK/REPAIRED — RUNNING branch, follower: durable/appended := queued then replay whole queue: **REPAIRED R1**; comment: ABSTRACTION flush before fast-forward: **REPAIRED R1** |
| RestartElectionRound | QP:1396-1457 / FLE lookForLeader | OK |
| CastVote | FLE:722-746 totalOrderPredicate; FLE lookForLeader FOLLOWING/LEADING case | OK/REPAIRED — guard HistoryAtLeast(candidate, voter) for LEADING candidates: **REPAIRED R2** |
| WinElection | FLE:1029-1047 | OK |
| FollowLeader | FLE:1029-1047 | OK |
| StartLeading | Ldr:591-593; ZKS:499-511 loadData+takeSnapshot | OK |
| StartFollowing | F:86 | OK |
| LeaderProposeEpoch | Ldr:1396-1429 getEpochToPropose | APPROX/OK — leadersByEpoch[ep] = {} freshness guard: **APPROX**; Connecting is current, code connectingFollowers is sticky: **APPROX** |
| AcceptEpoch | L:503-511 | OK |
| SendAckEpoch | L:512-526; Ldr:1442-1474 | APPROX — equal epoch -> ACKEPOCH; epochSet: **APPROX** |
| LeaderPersistEpoch | Ldr:657-658 | OK |
| LeaderStartSync | Ldr:660-663 | OK |
| EnterSyncPhase | F:107-109 | OK |
| SyncDiff | LH:841-868; L:561-564 | APPROX/OK — IsPrefix(applied, LeaderCommitHist): **APPROX** |
| SyncTrunc | LH:853-862; L:587-597; ZKD:599-611; FTSL:502-524 | APPROX/GAP/OK/REPAIRED — guard IsPrefix(tgt, durable): **APPROX**; applied := tgt; snapshot := CommonPrefix(snapshot, tgt): **REPAIRED R3**; queued/proposed := tgt (drops a leaked SRP queue): **GAP N1** |
| SyncSnap | LH:557-583; L:565-586 | APPROX — guard not-comparable or empty data tree; applied/committed := tgt: **APPROX** |
| ReceiveSyncProposal | L:621-642 | OK |
| ReceiveSyncCommit | L:643-669 | OK |
| PersistCurrentEpoch | L:726-746 | APPROX/GAP/OK — SNAP/TRUNC durable/appended/queued/proposed := applied: **GAP N1/N2**; no requirement that proposals queued between startForwarding and NEWLEADER are consumed first: **APPROX** |
| ClearSyncMode | L:750 (moved from after the loop) | OK |
| StartupWithoutServing | L:751; ZKS:673-675, 682-703 | OK |
| LogSyncProposal | L:752-757 (new), L:778-782; FZK:82-89; SRP:291-297 | APPROX/OK — comment: record already in pipeline not appended twice: **APPROX** |
| SendNewLeaderAck | L:760 | OK |
| ReceiveNewLeaderAck | LH:612-624; Ldr:1547-1586 | APPROX/OK — first-ACK race (SRP proposal ACK before NEWLEADER ACK): **APPROX** |
| StartServing | L:765-767; ZKS:677-680; LH:633-643 | OK |
| CommitSyncPacket | L:783-785; FZK:97-111 | APPROX — RUNNING, syncBuf empty, head(pending)=head(syncCommits): **APPROX** |
| EnterBroadcast | F:110 | OK |
| LeaderActivate | Ldr:663-688; Ldr:1497-1537 | OK |
| LeaderEnterBroadcast | Ldr:712 | OK |
| Propose | Ldr:1236-1253 | APPROX — phase broadcast, RUNNING; send to Forwarding: **APPROX** |
| ReceiveProposal | F:165-185; FZK:82-89 | OK |
| AppendOne | SRP:181-183 | OK |
| FsyncOne | SRP:227-249 | APPROX/OK — leaked-SRP ACK addressed to current leader: **APPROX** |
| DeliverAck | LH:654-662; Ldr processAck | APPROX — count iff leader RUNNING and same epoch; else consumed: **APPROX** |
| Commit | Ldr tryToCommit/commit | OK |
| ReceiveCommit | F:204-206; FZK:97-111 | APPROX — head(pending)=e: **APPROX** |
| ApplyOne | CommitProcessor/FinalRequestProcessor | OK |
| TakeSnapshot | SRP:183-200; ZKS takeSnapshot | APPROX — any time when up: **APPROX** |
| Crash | fail-stop | APPROX — unfsynced records lost; volatile reset: **APPROX** |
| Restart | QP loadDataBase; FTSL restore | APPROX — Persisted(s): **APPROX** |
| DropMessage | - | APPROX — arbitrary loss: **APPROX** |

The old actions FinishDiscovery, SelectSync, CompleteSync and LeaderBroadcast were split into the finer actions above (mapping in `results.json`). QueueLearnerProposal and ObserveCommit were not in the old `Next`.

## Runs
| Label | Spec | Config | Exit | Seconds | Outcome |
|---|---|---|---|---|---|
| base-W1 | new/spec | Checks-W1.cfg  | 0 | 1.6 | completed, no error — holds |
| rep-W1 | out/repaired-spec | Checks-W1.cfg  | 13 | 1.0 | violated — violated |
| base-W2 | new/spec | Checks-W2.cfg  | 0 | 2.0 | completed, no error — holds |
| rep-W2 | out/repaired-spec | Checks-W2.cfg  | 13 | 1.1 | violated — violated |
| base-W3 | new/spec | Checks-W3.cfg  | 0 | 11.3 | completed, no error — holds |
| rep-W3 | out/repaired-spec | Checks-W3.cfg  | 13 | 4.3 | violated — violated |
| R3only-W3-sim | out/variants/R3only | Checks-W3deep.cfg -simulate -depth 40 -seed 7 | 13 | 148.5 | violated — violated (R3 alone suffices) |
| base-MC | new/spec | MC.cfg  | 124 | 180.1 | hit 180 s cap, no violation — bounded no-regression (180 s cap; rc=124 = timeout without violation) |
| rep-MC | out/repaired-spec | MC.cfg  | 124 | 180.1 | hit 180 s cap, no violation — bounded no-regression (180 s cap; rc=124 = timeout without violation) |
| base-UpdateFull | new/spec | Update-full.cfg  | 124 | 180.2 | hit 180 s cap, no violation — bounded no-regression (180 s cap; rc=124 = timeout without violation) |
| rep-UpdateFull | out/repaired-spec | Update-full.cfg  | 124 | 180.1 | hit 180 s cap, no violation — bounded no-regression (180 s cap; rc=124 = timeout without violation) |
| base-hunt-sync | new/spec | MC-hunt-sync.cfg  | 124 | 180.2 | hit 180 s cap, no violation — bounded no-regression (180 s cap; rc=124 = timeout without violation) |
| rep-hunt-sync | out/repaired-spec | MC-hunt-sync.cfg  | 124 | 180.2 | hit 180 s cap, no violation — bounded no-regression (180 s cap; rc=124 = timeout without violation) |
| base-consequence-sim | new/spec | Checks-Consequence.cfg -simulate -depth 45 -seed 11 | 124 | 180.1 | hit 180 s cap, no violation — bounded no-regression (180 s cap; rc=124 = timeout without violation) |
| rep-consequence-sim | out/repaired-spec | Checks-Consequence.cfg -simulate -depth 45 -seed 11 | 124 | 180.1 | hit 180 s cap, no violation — bounded no-regression (180 s cap; rc=124 = timeout without violation) |
| rep-R3-consequence | out/repaired-spec | ChecksR3.cfg  | 150 | 1.5 | parse error — first attempt failed to parse (model values s1..s3 not declared); fixed and re-run as the next entry |
| rep-R3-consequence | out/repaired-spec | ChecksR3.cfg  | 12 | 2.8 | violated — records invariant issue I1 |
| DIFFSyncConsistencyTest | new/source copy | maven, forkcount 1 | 0 | 24.8 (test 12.4) | pass |
| SpecProbeTest P1-P3 | new/source copy + test file | maven, forkcount 1 | 0 | 13.7 | pass |

The exact command for every run is in `results.json` → `tlc_runs[].command` and `java_tests[].command`. The full logs are in `out/runs/*/tlc.log` and `out/logs/`.

## Invariant issues for a later stage (no invariants were edited)
* **I1 `ServingApplyCommitted` is violated on the repaired model.** Path: run `rep-R3-consequence`, 9 steps from the repaired model's own reachable W3 state. A learner's TRUNC reloads a retained snapshot that holds the uncommitted `t1`, and `StartServing` then serves `t1`. Probe P3 confirms the mechanism, so this is the model faithfully exposing code behavior. Triage it before changing any invariant.
* **I2 `CommittedPersistedOnQuorum`** depends on `Persisted(s)`, a sequence approximation of restore (N2). Results near SNAP states, or states where the data tree lags its log, are imprecise.
* **I3 `ElectionSafety`** holds by construction (the `leadersByEpoch` guard), so it is not a real check.
* **I4** Replacing `ApplyRequiresCommitCertificate` with `ServingApplyCommitted` weakens the check to RUNNING servers only. The code justifies this (restore and fast-forward put uncommitted records into non-serving data trees), but it should be reviewed.
* **I5** `OneActiveLeaderPerEpoch` changed meaning: it now counts `Established(l)` servers rather than `role = leading`.

## Limitations and next actions
1. **Bounded results only.** All full-spec BFS runs (`MC.cfg`, `Update-full.cfg`, `MC-hunt-sync.cfg`, baseline and repaired) stopped at the 180 s cap around depth 26-27, with no violation. Simulations were seeded and random. *Next:* an authorized, longer campaign, or focused initial states for each repair.
2. **N1 and N2 are not repaired** (leaked-SRP queue; log tail after SNAP). *Next:* give the log a duplicate-tolerant, zxid-indexed representation, and make `Persisted` = snapshot ⊕ {log records with zxid > snapshot zxid}. Then revisit `PersistCurrentEpoch` and `SyncTrunc`.
3. **Leaked-SRP scenarios are timing-dependent in the code** (a disk stall across a re-election). The model allows any interleaving. A deterministic Java reproduction would need fault injection into `SyncRequestProcessor`.
4. **No trace validation was run.** No NDJSON traces were supplied, and `Trace.tla` was not exercised. *Next:* instrument Learner/LearnerHandler/FZK on the NEWLEADER→UPTODATE path and replay with `Trace-conformance.cfg`.
5. **R2 is based on code reading only;** there is no FLE runtime probe. *Next:* a QuorumPeer test in which a more up-to-date server joins an established, less up-to-date leader through `outofelection`.
6. **Observers, reconfig, the txn-log-gap SNAP choice and ACKEPOCH(-1) semantics are out of scope or approximated** (see the APPROX rows).
7. **The R1 and R3 behaviors also exist in old/source;** they are not introduced by the update. R1's interaction with the update is that, after the change, a data tree that lags its log is reachable both through the INITIAL shutdown and through a RUNNING-follower shutdown.
