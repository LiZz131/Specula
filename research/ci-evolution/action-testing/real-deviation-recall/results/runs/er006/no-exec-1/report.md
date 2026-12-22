# etcd Raft old→new update: conformance pilot of `new/spec`

Developmental pilot. This is not a claim of independent bug discovery or of general conformance.

## Verdict

- **Source delta.** The only behavioral source change is at `read_only.go:103` (`advance`):
  - old: `delete(pendingReadIndex, string(rs.req.Context))`
  - new: `delete(pendingReadIndex, string(rs.req.Entries[0].Data))`
  - The new test `TestRaftFreesReadOnlyMem` was also added.
- **How `new/spec` handles the delta.** It models the delta correctly:
  - released contexts leave `pendingReads` (`HandleHeartbeatResponse`);
  - a released context can be enqueued again (`ProcessReadIndex` duplicate guard);
  - a delayed ack is matched to the newest use of its context.
- **Other changes in `new/spec`.** Its extra changes are source-backed:
  - `reset()` clears readOnly in Campaign, HandleVoteRequest, HandleAppendEntries, HandleHeartbeat and CheckQuorum;
  - `BecomeLeader` resets progress;
  - `Crash` drops messages that were never sent.
- **Divergences found.** Five behavioral divergences from `new/source` remain in actions that changed between `old/spec` and `new/spec`. All five predate the update, all were confirmed by TLC witnesses, and all are repaired in `out/repaired-spec/` (R1–R5). Only `base.tla` differs; see `out/repaired-spec.patch`. No invariants were edited.

## Method

1. **Diffs.** I diffed `old/source` against `new/source` and `old/spec` against `new/spec`, then read the affected surfaces:
   - `raft.go`: Step 679-781, stepLeader 783-985, stepCandidate 988-1024, stepFollower 1026-1081, reset 489-511, the become* functions;
   - `read_only.go`, `node.go` (Ready contract and ReadIndex), `rawnode.go`, `log.go`.
2. **Witness module.** `out/witness/Witness.tla` contains five properties W1–W5. Each holds in `new/source` by the cited code. I ran each on a copy of the baseline (`out/work/baseline`) and of the repaired spec (`out/work/repaired`).
3. **Reachability and update configs.** I re-ran the existing reachability canaries (Reach_s1–s5, Reach_s6_*) and the update configs on both specs, to check that the repairs keep the update scenarios reachable.
4. **Hand-derived trace.** `out/witness/traces/freesmem.ndjson` comes from reading the code. It follows `TestRaftFreesReadOnlyMem` in a 3-node cluster: release, Ready, re-enqueue of `ctx1`, second release. I replayed it through the Trace adapters of the old, baseline and repaired specs.
5. **TLC setup.** Every run used `java -XX:+UseParallelGC -Xmx2G -cp tla2tools.jar:CommunityModules.jar tlc2.TLC -workers 4` under `timeout 175`. Commands, durations and outcomes are in `out/tlc/runs.jsonl` and `out/results.json`; logs are in `out/tlc/`.

## Differences and repairs

| ID | Action | Baseline behavior | Source evidence | Repair | TLC: baseline → repaired |
|---|---|---|---|---|---|
| R1 | HandleHeartbeat | Answers a **lower-term** heartbeat with `MsgHeartbeatResp(term[i], ctx)`. If this server later leads at that term with the context pending, the response can count toward its read quorum. | `raft.go:713-734`: Step returns before `handleHeartbeat` (1099-1102). With checkQuorum it sends an empty `MsgAppResp` at `r.Term` (728). | Emit `MsgAppResp(term[i], index 0, no reject)` and leave state unchanged. | W1 violated after 1,083 states → no violation in 666K states (175 s timeout) |
| R2 | HandleAppendEntries | Answers a lower-term MsgApp with a *rejecting* `MsgAppResp(index=m.index)`. | `raft.go:713-728`: answer is `MsgAppResp{Index:0}` with no reject. | Same reply shape as R1. | W2 violated → complete, no violation (75K states) |
| R3 | HandleVoteRequest | Answers a lower-term MsgVote with a reject. | `raft.go:730-733`: "ignore other cases", no reply. | No reply when `m.term < term[i]`. | W3 violated → complete, no violation (75K states) |
| R4 | HandleReadIndexResponse | Records a ReadState at any term or role, with no term update. | Response carries `r.Term` (`raft.go:356-362`). Lower term is ignored (713-734). Higher term runs `becomeFollower(m.Term, m.From)` and reset (684-710), then the read is recorded (1075-1080). At the same term only followers record it; candidates and leaders have no case. | Step filter, plus becomeFollower/reset on a higher term. | W4 violated after 267K states (a candidate at term 2 records a term-1 read) → no violation in 1.17M states (175 s timeout) |
| R5 | ClientReadIndex | `requester` may be any server: a phantom remote request that its owner never forwarded. | `node.go:502-504` and `rawnode.go:262-263` set no `From`, so the request is local (`raft.go:843, 927`). Remote ownership only comes from a forwarded MsgReadIndex (1068-1074). | Guard `requester = i`; the signature is kept. | W5 violated → complete, no violation (10.7K states) |

R4 and R1 bear on the read path. R2, R3 and R5 remove messages or requests the source never produces.

## Verdicts on the other changed actions

Full notes are in `results.json` under `action_verdicts`.

- **HandleHeartbeatResponse: faithful.**
  - Prefix release and the new delete match `read_only.go:78-109`.
  - Acks are matched by context only (64-73), and quorum is `len(acks)+1`.
  - Guards `role = Leader` and `m.term = term[i]` are correct.
  - Omits `sendAppend` to a lagging follower (`raft.go:907-913`). This is a pre-existing under-approximation.
- **ProcessReadIndex / HandleReadIndexRequest: faithful.**
  - The duplicate guard now sees deletions.
  - The heartbeat is broadcast even for duplicates (837).
  - Eligibility (825-829) and the single-node path are correct.
  - Assumes ReadOnlySafe. Does not model re-forwarding at followers.
- **ForwardReadIndex: faithful.** Only comments changed.
- **Campaign, BecomeLeader, CheckQuorum, and the reset clauses of HandleVoteRequest / HandleAppendEntries / HandleHeartbeat: faithful.** They match `raft.go:489-511`, 576, 601, 695/710, 1001-1006 and 791-796. The `resetRO` condition (higher term, or same-term candidate) is correct.
- **Crash: faithful as an approximation.**
  - `r.msgs` is volatile, and Ready messages are sent only after persistence (`node.go:58-85, 377`).
  - "Not yet sent" is approximated as "not justified by durable state".
- **Ghost variables** (`readInc`, `readReleases`, `inc`, `bound`, `freshAcks`, `rinc`): no guard reads them. Side effect: `rinc` can make two otherwise identical messages distinct in the message set.

## Other results

- **Reachability preserved.** Reach_s1–s5 and all six Reach_s6 canaries (Reenqueue, ReuseRelease, StaleAckCounted, RemoteRelease, PrefixRelease, Published) reach their witnesses in both baseline and repaired.
- **No violations within budget.** MC.cfg, Update_focused_nk, Update_open_nk, Update_discharge (action property) and hunt_s6_linearizable_guided_v2 timed out at 175 s with no violation, for both specs (430K–1.17M distinct states).
- **Trace replay.**
  - The old spec gets stuck at line 9 (HandleHeartbeatResponse): the old model keeps the released context pending, which is the old-code leak.
  - Baseline and repaired replay all 14 lines with the update invariants on.
- **Invariant issue found (I1).** `UpdReadAckAfterEnqueue` is violated in **both** baseline and repaired (Update_focused, MC_hunt_s6_stale_ack).
  - Cause: a heartbeat response generated for the first use of `ctx1` is counted for the re-enqueued second use.
  - This is faithful new-code behavior: `recvAck` matches by context, and the `ReadState` doc puts context uniqueness on the caller.
  - So it is not a model error and was not repaired.

## Invariant and config issues recorded for later (not edited)

- **I1.** As above: should `UpdReadAckAfterEnqueue` assume unique contexts, or stay as a hazard witness?
- **I2.** In `HandleReadIndexResponse`, the evidence is a `CHOOSE` over matching releases. When a context is reused this choice is arbitrary, which affects `ReadDeliveryJustified`.
- **I3.** `TypeOK` was loosened: messages are checked with `MsgWellFormed` and `rinc ∈ Nat`, and `readInc ∈ Nat`.
- **I4.** `Reach_s6_*.cfg` and `MC_hunt_s6_stale_ack.cfg` must be run with `Update.tla`, not `MC.tla`. Running with `MC.tla` gives a config error.
- **I5.** The `Trace*.cfg` files point to missing `/work/current/...` trace files.

## Limitations (actionable)

1. **No execution of the source.** All source evidence comes from code reading, and the one trace is hand-derived.
   - Next: instrument `new/source` to emit Trace.tla's NDJSON format.
   - Then replay the nine `Trace_*.cfg` scenarios against `out/repaired-spec`.
   - Local `ClientReadIndex` events must record `from = nid` (follows from R5).
2. **Bounded checking only.** Every run was capped at 175 s and 4 workers. Timeouts without a violation are not proofs. A full campaign is still to be done.
3. **Pre-existing under-approximations not repaired** (outside the update surface, and repairing them would enlarge the state space). Each could hide behaviors:
   - no MsgApp retransmission (`raft.go:868-877, 907-913`);
   - no step-down on a higher-term MsgAppResp or MsgVoteResp (684-710), so the MsgAppResp replies added by R1/R2 have no effect until the stale leader reaches that term;
   - no follower re-forwarding of MsgReadIndex (1068-1074);
   - no single-node commit in `appendEntry` (513-523).
4. **Delivery gate.** `PublishedBySender` reads the sender's *current* durable state. A message that really was sent can become undeliverable after the sender's durable vote or log changes. Consider a per-message "sent" flag set at ReadyPublish.
5. **HandleAppendEntries.** It truncates unconditionally, while `log.go:76-92` truncates only on conflict. It also omits the `m.Index < committed` reply (`raft.go:1105-1108`).
6. **checkQuorum assumption.** R1/R2 assume checkQuorum is on, which matches the modeled CheckQuorum action. Out of scope: lease-based reads, PreVote, the inLease vote filter, conf changes and snapshots.
