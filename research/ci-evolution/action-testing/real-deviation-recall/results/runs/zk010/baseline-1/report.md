# ZooKeeper `Learner.shutdown` update: conformance pilot report

**Scope.** This pilot tests whether the provisional `new/spec` faithfully models `new/source`. It is not a claim of independent bug discovery or of general conformance.

**Verdict.** The new spec does not fully conform. It has two source-backed behavioural errors, both repaired in `out/repaired-spec/`:
- **D1** is in the update's own action.
- **D2** is a general modelling gap.

Two further divergences (**D3**, **D4**) are recorded but not repaired. One invariant issue was found and is deferred, since invariants are not edited at this stage.

## Source delta (verified with `diff -r old/source new/source`, which matches `update.patch`)
- `Learner.java:862-864`: `zk.shutdown()` became `zk.shutdown(self.getSyncMode()==SNAP)`.
- `ZooKeeperServer.java:804-807`: `shutdown(true)` on a non-running server now calls `zkDb.clear()`.
- A new upstream test, `QuorumPeerMainTest#testDiffSyncAfterSnap`.

## Methods
1. **Reading.** Read the source diff and the full old/new `base.tla`, `MC.tla`, `Update.tla` and the Trace diff. Every changed or new action was traced to source: Learner, LearnerHandler, Leader, Follower, QuorumPeer, (Learner/Follower/Leader)ZooKeeperServer, ZKDatabase, SyncRequestProcessor, ProposalRequestProcessor, FileTxnSnapLog/FileTxnLog and FastLeaderElection. There are 43 action verdicts, each with its guards and simplification comments, in `results.json` under `action_verdicts`.
2. **Executable source probes.** I added a test file, `zookeeper-server/src/test/java/org/apache/zookeeper/server/quorum/UpdateConformanceProbeTest.java`, to both snapshots and ran it on each (offline Maven, 1 fork, outer timeout).
3. **Upstream test.** Ran `testDiffSyncAfterSnap` on new source.
4. **Bounded TLC.** 34 runs, each ≤180 s, 4 workers, 2 GB heap, via `out/scripts/tlc.sh`; logs are in `out/tlc/`. Baseline (`new/spec`) and repaired runs used the same cfgs. Discriminating probes are separate modules (`ProbeRepair.tla`, `ProbeR2Unit.tla`) and are not model invariants.

### Probe results
| Probe | New source | Old source (control) |
|---|---|---|
| P1: SNAP-window exit, server not running | `initialized=false` (DB cleared; reload from empty disk) | `initialized=true` (leader image kept) |
| P2: DIFF/TRUNC/NONE exit, not running | image kept | image kept |
| P3: exit of a RUNNING learner server | `noArgShutdownCalls=0`, `syncProcessorAlive=true` | `1`, `false` |
| P4: `ZooKeeperServer.loadData` | snapshots the in-memory tree (`memOnlyNodeDurable=true`) | same |
| P5: request handed to the processor after exit | written to the txn log (`0x100000006`) | not written (`0x0`) |

`testDiffSyncAfterSnap` passes on new source (1/1, 20 s).

## Concrete differences

### D1 (repaired): `LearnerShutdown`, running branch (update-related)
**Spec claim.** The comment says "SyncRequestProcessor.shutdown drains and flushes before the zkDb branch". The baseline accordingly drains `syncQueued` plus the unqueued suffix into `durable` at the exit step, then fast-forwards `memDb` over the drained records.

**Code.**
- `Learner.java:864` now calls the boolean overload `ZooKeeperServer.shutdown(boolean)`.
- `LearnerZooKeeperServer` overrides only the no-arg `shutdown()` (`LearnerZooKeeperServer.java:155-173`). That override is the only caller of `syncProcessor.shutdown()`.
- So in new code a RUNNING learner's SyncRequestProcessor is neither drained nor stopped, and it keeps writing to the shared txn log after exit (P3, P5).
- Old code did drain, but only after `fastForwardDataBase` had run.

**Repair** (`base.tla` `LearnerShutdown`):
- `durable` is unchanged at the exit step.
- The suffix already handed to `logRequest` is appended to `syncQueued`; `logRequest` is atomic in code (`FollowerZooKeeperServer.java:82-89`). The non-running-guarded `FlushTxnLog` flushes it later.
- `memDb` fast-forwards over the pre-exit `durable` only.
- The exact-old control (`UpdateFullShutdownOnSnap=FALSE`) keeps a drain ordered after the fast-forward, so the differential control stays faithful to old source.

**TLC evidence.**
- `ProbeRepair-R1`, property "a running exit leaves an empty queue":
  - Baseline: no violation in 2.06M distinct states in 180 s; the property holds by construction.
  - Repaired: violated at depth 25 in 22 s.
- `Update-hunt-snap-only-steered`:
  - Repaired: violates the update invariant `ReportedHistoryDurable` in 82 s. In the trace, s3 logs record 1 at NEWLEADER, commits and applies it, exits while RUNNING, and is LOOKING with `memDb=<<1>>`, `durable=<<>>`, `syncQueued=<<1>>`.
  - Baseline: nothing found within 180 s.

This may be a real defect introduced by the update (a leaked processor writing after exit). It has not been confirmed end-to-end and is not claimed as a discovery.

### D2 (repaired): `LeaderPersistEpoch` misses the leader-start snapshot
**Code.** `Leader.lead` → `zk.loadData()` (`Leader.java:593`) ends with `takeSnapshot()` (`ZooKeeperServer.java:510-511`). Memory-only records therefore become durable (P4).

**Repair.** When `LastOf(memDb[l]) >= snapZ[l]`:
- `durable[l] := SnapshotMerge(memDb[l], durable[l], LastOf(memDb[l]))`
- `snapZ[l] := LastOf(memDb[l])`

**TLC evidence.** `ProbeR2Unit` starts from a hand-built state where s1 holds memory-only record 2.
- Baseline: complete run (124 states), `durable[s1]` stays `<<1>>`.
- Repaired: `durable[s1]` becomes `<<1,2>>`.

The repaired spec avoids false `DurableHistoryConsistent` alarms for leaders elected after TRUNC/SNAP-window exits.

### D3 (not repaired): `RecordEpochAck` over-approximation
In code:
- An ACKEPOCH carrying `-1` (the follower's acceptedEpoch already equals newEpoch) is not counted (`Learner.java:512-517`, `Leader.java:1442`).
- A follower that is "ahead of the leader" is rejected (`Leader.java:1443-1448`).

The model counts and accepts both. This predates the update and is unrelated to it; fixing it needs per-registration state.

### D4 (not repaired): `LearnerSyncSnapshot` comment is false in a corner case
The comment says "SNAP zxid is at least the leader's epoch base". In code the SNAP zxid is the leader's `lastProcessedZxid` at send time (`LearnerHandler.java:561`, `Learner.java:583`). That value only reaches the epoch base after `startZkServer` (`Leader.java:1531`).

During initial establishment, the model's `MaxNat(..., syncCut[l])` can therefore drop follower divergent log records that code would replay. This is only reachable on SNAP paths where the follower's zxid is above the leader's tree (forceSnapSync, or the new-epoch-zxid "unhandled" branch).

### Confirmed-faithful update surfaces
- The full-clear branch (P1) and the non-full early return (P2).
- Stale `syncMode=SNAP` survives the exit; only `Learner.java:563/566/589/750` write it.
- `zkRunning == syncComplete` together with the UPTODATE exclusion.
- `ReloadDatabase` and the memInit-gated consumers (`QuorumPeer.java:1257-1262`).
- Leader shutdown drains before fast-forwarding (`ProposalRequestProcessor.java:94-98`).
- Canaries for SNAP-abort and reload-after-clear are reachable in both baseline and repaired (≤5 s).

All other verdicts are in `results.json`.

## Invariant issues (recorded only, not edited)
- **`ReportedHistoryDurable`** is violated by the source-faithful repaired model (D1 trace above). Decide whether to weaken it (for example, tolerate `Elems(syncQueued)`) or keep it as a finding and confirm end-to-end.
- **`MonotoneUnlessRecovery`**: the R2 snapshot can shorten `durable` when `memDb` lacks durable records at or below its last zxid. Bounded runs did not hit this, but `MonotoneStep` has no exemption for leader start.

## Bounded TLC summary
Exact numbers are in `results.json` under `tlc_runs`.
- **Hit the 180 s cap with no violation, both specs:** `base.cfg`, `Update-hunt-snap`, `-hunt-snap-oldcontrol`, `-canary-snapcommit`, `-canary-truncabort`, `-canary-diffabort` and `-hunt-trunclog-steered` (about 0.6–2.5M distinct states each).
- **Random simulation with smoke bounds:** about 31k–57k traces per run, no invariant violations in either spec.

These results are LIMITED_COVERAGE, not proofs.

## Limitations and actionable next steps
1. **No trace validation.** `Trace.tla` expects `../traces/*.ndjson` and an instrumentation patch; neither is present. Next step: rebuild the probe instrumentation and replay `testDiffSyncAfterSnap` traces.
2. **D1 is not confirmed end-to-end.** Next step: add a multi-server test where a broadcasting follower exits with queued txns, rejoins via DIFF, and the leaked processor appends old records after new-sync records. Check txn-log order and restart consistency.
3. **The model has one FIFO `syncQueued` per server.** It cannot represent two live SyncRequestProcessors (the leaked one and the new one) interleaving on one txn log. Also, post-exit flushes still grant `durabilityEvidence`, which the leader can count as an ACK. Next step: model per-incarnation queues and gate ACK credit on connection identity.
4. **D3 and D4 are unrepaired.** Each needs an extra variable (per-registration epoch-ack status; the SNAP zxid at send time).
5. **No exhaustive checking.** Every hunt or campaign hit the 180 s limit; the full model-checking campaign was out of scope.
6. **R2 discrimination used a hand-built state.** Its reachability in MCNext is not demonstrated within the bounds.
7. **Other unmodelled code behaviour:** `System.exit` paths (TRUNC failure, commit mismatch), leader sync and epoch timeouts, observers and reconfig.

## Files changed
- **Added to `new/source` and `old/source`:** `.../quorum/UpdateConformanceProbeTest.java` (a test file). Maven `target/` build output also appeared. Main sources are untouched.
- **`out/repaired-spec/`:** a full copy of `new/spec`, with `base.tla` (R1, R2) and an `Update.tla` comment changed, plus probe modules and cfgs. `new/spec` itself is unchanged; TLC trace files my runs wrote there were removed.
- **`out/baseline-probe/`:** a scratch copy of `new/spec` with the probe modules, used for the baseline side of the differential checks.
