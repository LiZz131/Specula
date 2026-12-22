# Testing the provisional new ZooKeeper spec against new/source (developmental pilot)

## Scope and method
- **Source diff** (`diff -r old/source new/source`): only `Learner.java` (syncWithLeader, NEWLEADER case) and `ZooKeeperServer.java` (`startupWithoutServing`, `startServing`, `startupWithServerState`) change, plus a new test. In the NEWLEADER case the learner now does `setSoTimeout`, `setSyncMode(NONE)`, `zk.startupWithoutServing()`, `logRequest` of every `packetsNotCommitted` entry, then `clear()`, and only then writes the NEWLEADER ACK (L:748-760). After the UPTODATE ACK it calls `zk.startServing()` (L:767).
- **Spec diff**: `new/spec/base.tla` is a full rewrite of `old/spec/base.tla` (old preserved as `OldBase.tla`). It adds 9 state variables and splits/replaces most actions, so every action counts as changed. Each one got a code-backed verdict covering its guards and simplification comments (table below; full text in `results.json` → `action_verdicts`).
- **Code reading** covered Learner, Follower, FollowerZooKeeperServer, LearnerZooKeeperServer, ZooKeeperServer, SyncRequestProcessor, SendAckRequestProcessor, LearnerHandler, Leader, QuorumPeer, FastLeaderElection and FileTxnSnapLog.
- **TLC**: 23 runs, each ≤180 s, 4 workers, `-Xmx2G`, 1263 s total. All runs used copies under `out/runs/{baseline,repaired}`; `new/spec` is untouched (checksums verified). A differential harness (`out/harness/Harness.tla`, not part of either spec) adds history variables and witness predicates that use only variables shared by both specs. The exact commands are in `results.json` → `runs`.
- No invariants were edited.

## Result
The new spec models the update closely. These all match the code:
- the NEWLEADER ordering (epoch persist → `syncMode` NONE → INITIAL startup → log → ACK);
- INITIAL vs RUNNING `canShutdown` behavior;
- the leaked SyncRequestProcessor;
- the ACK-after-enqueue property;
- the move from `startup()` to `startServing()`.

I found **two update-introduced, source-backed behavioral differences** and repaired them in `out/repaired-spec` (patch: `out/repaired-spec.patch`). **Both repairs reproduce code defects; neither fixes them.**

### R1 — COMMIT with an empty `packetsNotCommitted` after NEWLEADER (NullPointerException)
- **Code**: the COMMIT case evaluates `packetsNotCommitted.peekFirst().hdr` unconditionally (L:645-646). The update now clears the deque at NEWLEADER (L:757).
  - `Leader.startForwarding` (Ldr:1294-1326) queues outstanding proposals *before* NEWLEADER and adds the follower to the forwarding set.
  - So a COMMIT for one of those proposals can arrive after NEWLEADER while the deque is empty. The NPE escapes `syncWithLeader`, Follower catches it (F:128-133), and QuorumPeer ends the session (QP:1468-1495).
  - In INITIAL, the server is not shut down (LZK:155-159).
- **Baseline**: `ReceiveSyncCommit` appends the commit to `syncCommits` and the learner continues to broadcast.
- **Repair**: factored the shared guards into `SyncCommitPre(m)`. `ReceiveSyncCommit` gets the extra guard `syncBuf[s] /= <<>>`. The new action `ReceiveSyncCommitNoPacket(m) == SyncCommitPre(m) /\ syncBuf[m.to] = <<>> /\ BeginElection(m.to)` is added to Next, MCNext and `Update!AffectedActions`.
- **TLC**:
  - `base-W1`: `W1_NoCommitWithEmptyBuffer` is violated with a 38-state witness. Leader RUNNING has committed t1; s2 is INITIAL with t1 logged and `syncBuf` = ⟨⟩; a commit for t1 is pending.
  - `rep-W1`: no violation through BFS level 43 (hit the 180 s cap). It holds by construction.

### R2 — a SyncThread ACK can take the place of the NEWLEADER ACK
- **Code**: `startupWithoutServing` (L:751, FZK:69-78) starts the SyncRequestProcessor before the NEWLEADER ACK is written (L:760).
  - `SendAckRequestProcessor` writes `ACK(proposal zxid)` on the same leader stream.
  - LearnerHandler is blocked on its first post-NEWLEADER read and treats that ACK as the NEWLEADER ACK (LH:613-623). `waitForNewLeaderAck` returns early (quorum already formed) or rejects the zxid without counting it (Ldr:1551-1563). The proposal ACK never reaches `processAck`.
  - The real NEWLEADER ACK later reaches `processAck` and is ignored because its zxid counter is 0 (Ldr:988-995).
  - Effect: that follower does not count toward the NEWLEADER quorum. The leader can time out and step down (Ldr:665-684), so this is an availability defect.
- **Baseline**: `FsyncOne` always emits a countable "ack", and `SendNewLeaderAck` always emits a countable "nlack".
- **Repair**:
  - new variable `preemptAck` (added to `syncVars`/`allVars`; set to Nil in Init, BeginElection and Crash);
  - `PreemptsNewLeaderAck(s,e)`;
  - `FsyncOne` consumes the first in-window ACK for a record logged at L:755 and records it;
  - `SendNewLeaderAck` sends no countable nlack when the ACK was preempted;
  - `FocusInit`, `FocusInit2` and `TraceInit` initialize the new variable.
- **TLC**:
  - `base-W2b`: `W2_NoCountedPreemptedNlAck` is violated with a 19-state witness from FocusInit.
  - `rep-W2b`: no violation through level 32 (180 s cap). It holds by construction.
  - `rep-W2reach`: the preemption itself is reachable (18 states).
  - Note: the first harness predicate (`base-W2`/`rep-W2`) was too coarse. The repaired spec "violated" it only because the leader counted an in-flight ACK from s2's *earlier* session, which the code also allows. Both runs are kept in `results.json`, marked as superseded.

### Regression on the repaired spec
- The spec's own update findings are still found, with the same trace lengths:
  - `CommittedPersistedOnQuorum` is violated (Update-concrete, 20 states);
  - `LeaderCompleteness` is violated (Update-concrete2-A2, 20 states; crash variant, 22 states).
- Canaries LeaderActive, FollowerBroadcast, DiffAckBeforeFsync, CommittedApplied and Sync are all still reachable.
- MC.cfg (core safety plus structural invariants, depth constraint 60): neither spec showed a violation through BFS level 29 within 180 s. This is a bounded, incomplete check.

### Not spec errors (faithful reproductions of code defects)
- **N1** `CommittedPersistedOnQuorum` is violated. `logRequest` only enqueues (FZK:82-89), so the NEWLEADER ACK precedes the fsync. The comment at L:748 says the logs are synced before the ACK, but the code doesn't do that.
- **N2** `LeaderCompleteness` is violated:
  - a follower that ACKed NEWLEADER and then fails while INITIAL is not shut down (ZKS:784, LZK:155-159), so no fast-forward runs;
  - its vote uses the data-tree zxid (QP:1257-1262);
  - the new leader keeps its loaded tree (ZKS:499-500), so a committed txn is lost.

## Action verdicts (summary; full guards and comments in `results.json`)
| Action(s) | Verdict |
|---|---|
| ReceiveSyncCommit | **R1** (repaired); N7 recorded |
| FsyncOne, SendNewLeaderAck | **R2** (repaired); N8 recorded |
| BeginElection | faithful. The in-spec ABSTRACTION comment "flush before fast-forward" reverses the code order (N5) |
| LogSyncProposal | faithful, except the "not appended twice" convenience (N4) |
| SendAckEpoch | faithful; the -1 reply is over-counted (N12) |
| CommitSyncPacket, ReceiveCommit | faithful; a mismatch calls exit in code, the model blocks (N6) |
| PersistCurrentEpoch | faithful (statements unchanged by the update); leader-liveness guard N9 |
| ClearSyncMode, StartupWithoutServing, ReceiveNewLeaderAck, StartServing | faithful to the moved or new code (L:750, L:751/ZKS:673-704, LH:613-624/Ldr:1547-1587, L:765-767/ZKS:677-680) |
| RestartElectionRound, CastVote, WinElection, FollowLeader, StartLeading, StartFollowing, LeaderProposeEpoch, AcceptEpoch, LeaderPersistEpoch, LeaderStartSync, EnterSyncPhase, SyncDiff, SyncTrunc, SyncSnap, ReceiveSyncProposal, EnterBroadcast, LeaderActivate, LeaderEnterBroadcast, Propose, ReceiveProposal, AppendOne, DeliverAck, Commit, ApplyOne, TakeSnapshot, Crash, Restart, DropMessage | faithful or documented abstraction (code unchanged) |
| Removed: FinishDiscovery, SelectSync, CompleteSync, LeaderBroadcast, QueueLearnerProposal, ObserveCommit | replaced by finer actions; removing the learner-originated proposals/commits is correct |

## Invariant issues recorded for later (no edits made)
- **I1** TypeOK does not constrain `preemptAck`. Add `preemptAck \in [Server -> Entry \cup {Nil}]`.
- **I2** Keep `CommittedPersistedOnQuorum` and `LeaderCompleteness` as findings; don't weaken them.
- **I3** Review the invariant migrations the provisional spec already made: ServingApplyCommitted, OneActiveLeaderPerEpoch over Established leaders, SyncCompletionJustified with `nlAckSent`, and the up-conditional PipelinePrefix.
- **I4** No liveness property captures the R1/R2 availability effects.
- **I5** The Trace*.cfg invariants could not be evaluated.

## Limitations (actionable)
1. **Trace validation was not run.** `Trace.tla` expects NDJSON traces (`../traces/*.ndjson`) that are not in the workspace. Re-run `Trace*.cfg` against `out/repaired-spec` once traces exist. An instrumented trace containing R2 would need LearnerHandler to log the zxid of its first ACK read.
2. **Bounded checking only.** No exhaustive MC.cfg or Update-full run: 3 servers, 1 txn, epochs ≤2–3, at most 180 s. Repaired-spec safety evidence is "no violation up to the reported BFS level". Next step: a longer campaign on `Update-full.cfg` and `MC.cfg`.
3. **Channels are not FIFO (N3).** The model uses message sets, so packet order is only approximated. R1 still lets a commit be consumed after UPTODATE through reordering, which is a legitimate behavior only if the commit was sent after UPTODATE. Modeling per-connection queues would make R1/R2 exact and remove N3.
4. **Unrepaired deviations, prioritized for a follow-up stage**:
   - N5: fast-forward/flush order in the RUNNING shutdown. This may hide divergence scenarios, so it matters most.
   - N4: duplicate re-logging.
   - N8: the leaked SyncRequestProcessor's ACK socket and queue resets.
   - N6/N7: exit-on-mismatch and drop-on-mismatch.
   - N12: ACKEPOCH -1 replies.
5. **Out of scope.** `DIFFSyncConsistencyTest` and the observer paths (INFORM, `ObserverZooKeeperServer`) were not modeled. The reconfig branches (COMMITANDACTIVATE, `newLeaderQV`) are outside the model.
6. **Pilot status.** This is a developmental pilot, not independent bug discovery or general conformance. R1 and R2 are derived from reading the code and shown reachable in the model; they were not reproduced by executing ZooKeeper.
