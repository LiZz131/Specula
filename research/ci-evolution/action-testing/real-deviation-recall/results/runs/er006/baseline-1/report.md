# etcd Raft old→new update: conformance pilot for the provisional new spec

## Scope and inputs
- **Source delta** (`read_only.go:103`, `advance`): `delete(pendingReadIndex, string(rs.req.Context))` → `delete(pendingReadIndex, string(rs.req.Entries[0].Data))`. Requests are keyed by `Entries[0].Data`, and `Context` is always empty, so the old code never deleted released requests. The new code deletes the released FIFO prefix. Consequences:
  - pending entries go away when released;
  - a released context can be enqueued again;
  - a delayed `MsgHeartbeatResp` that echoes a reused context counts toward the newest request with that context.
  
  The only other source change is the added test `TestRaftFreesReadOnlyMem`.
- **Spec delta**:
  - V1 models the delete (`HandleHeartbeatResponse`) and the now-effective duplicate guard (`ProcessReadIndex`).
  - It adds ghost evidence: `inc`, `bound`, `freshAcks`, `rinc`, `readInc`, `readReleases`.
  - It repairs V0 defects with no source change: `reset()` clears read state in Campaign, HandleVoteRequest, HandleAppendEntries, HandleHeartbeat and CheckQuorum, and BecomeLeader rebuilds progress.
  - Crash now drops unpublished messages.
  - It adds the Update/UpdateProps lens and trace wrappers.
- The baseline `new/spec` is preserved. TLC counterexample files it wrote there were moved to `out/logs/ttrace/`. Repairs are only in `out/repaired-spec/`, and no invariant was edited.

## Methods
1. **Code reading.** I read every changed spec action against the code: `raft.go` Step/step*/reset/become*, `read_only.go`, `log.go`, `node.go`.
2. **Go probes.** I added the test file `model_probe_test.go`, with 13 probes P1–P13, to both source trees. Each probe pins one claimed behavior or one guard. Command: `timeout 300 go test -p 2 -count=1 -run TestProbe -v .`
   - **New source:** all 13 pass. The full suite `go test -p 2 ./...` also passes (rc=0).
   - **Old source:** P1, P2 and P4 fail. These are exactly the delta behaviors (pending map keeps released contexts, so no re-enqueue and no stale ack), which shows the probes discriminate.
3. **Diagnostic action properties.** `out/diag/*/Diag.tla` forbids each model step the code does not take. A violation is a witness. I ran each property on a copy of the baseline and of the repaired spec.
4. **Spec configs.** I ran the spec's own configs on both versions: MC, Update_focused, Update_discharge, the six Reach_s6 canaries, and the guided linearizability hunt.

All TLC runs used ≤4 workers, a 2 GB heap and a 178 s outer timeout (`out/runtlc.sh`). There was no full model-checking campaign.

## Verdicts for changed actions (details in `results.json` → `action_verdicts`)
| Action | Change in V1 | Verdict |
|---|---|---|
| HandleHeartbeatResponse | released prefix deleted (the source delta) | **Faithful.** recvAck matches by context and counts implicit self; advance releases the FIFO prefix and deletes it; local ReadStates vs. remote `MsgReadIndexResp` with leader term (P1, P2, P4, P13). The guard `m.term = term` is OK once R2 is in. |
| ProcessReadIndex | duplicate guard sees deletions | **Faithful.** Eligibility = current-term commit (P12). Duplicates are not enqueued but still trigger a heartbeat broadcast (P3). Single-node path OK. |
| Campaign, HandleVoteRequest, HandleAppendEntries, HandleHeartbeat, CheckQuorum | clear read state via `reset` | **The reset is correct** (`raft.go:489-511`, `:510`; P5). The `resetRO` conditions (higher term, or same-term candidate) match `raft.go:684-711, 1001-1006`. Other guards in three of these actions are wrong: D2, D3, D5 below. |
| BecomeLeader | progress / votes / recentActive / readOnly reset | **Faithful** (P6). Peers get Match 0, Next li; self gets Match li, Next li+1. |
| HandleReadIndexResponse | ghost evidence from releases | **Ghost change OK. Guard is wrong:** D1. |
| BroadcastHeartbeat, ForwardReadIndex | comments + frame | **OK.** `lastPendingRequestCtx`; `send` attaches no term to `MsgReadIndex`. |
| Crash | drops messages not justified by durable state | **OK in direction** (Ready contract `node.go:58-85`; `r.msgs` is volatile). Residual over-approximation: N3. |
| HandleVoteResponse, HandleAppendResponse, ClientProposal, Ready*, Restart, LoseMessage, Init | frame / ghost only | **OK.** Pre-existing simplifications are listed as N1 and N4. |

## Concrete differences found and repaired (all pre-existing; none introduced by the source update)
| ID | Action | Model vs. code | Evidence | Repair |
|---|---|---|---|---|
| D1 | HandleReadIndexResponse | Model makes a ReadState from any `MsgReadIndexResp`. In code, a lower term is dropped (`raft.go:713-736`). A higher term first runs `becomeFollower(m.Term, m.From)` and reset. Only `stepFollower` appends (`raft.go:1075-1080`); leader and candidate ignore it. | P7. Baseline witnesses `S5_DiagBadReadIndexResp` (28 s) and `S5_DiagHigherReadIndexRespNoTerm` (48 s). | **R1:** add guard `m.term >= term`; on a higher term, adopt term, vote Nil, role Follower, leader `m.from`, and clear read state; emit a read only if higher term or (same term and Follower). |
| D2 | HandleHeartbeat | Model answers a **lower-term** heartbeat with `MsgHeartbeatResp` at the follower's higher term, echoing the context. A later leader of that term could count it as a read ack from a node that never acknowledged it. Code sends no `HeartbeatResp`; with checkQuorum it sends a non-reject `MsgAppResp{Term:r.Term}`. This bears directly on the updated ack path. | P9; `DiagLowerTermHBReply` violated in 5 s. | **R2:** for a lower term, send `MsgAppResp(term[i], index 0, reject FALSE)`. |
| D3 | HandleAppendEntries | (a) Lower-term `MsgApp` gets a reject with `Index=m.index`; code sends non-reject `Index 0`. (b) A matching entry truncates the suffix; code truncates only on conflict (`log.go:76-128`). (c) `m.index < commit`: code replies `Index=committed` (`raft.go:1084-1088`). | P9, P10. (a) `DiagLowerTermAppReject` violated in 4 s. (b) and (c) had no witness in 178 s: they look latent because the model never retransmits `MsgApp`. | **R3a / R3b / R3c**, one per sub-case. |
| D4 | new `HandleHigherTermAppendResponse` | Code steps down on any higher-term message, including the D2/D3 replies (`raft.go:684-711` plus reset). Model had no such path. | Step code. | **R4:** new action, wired into `Next`, `MCNext`, and `Update!InteractionActions`. |
| D5 | HandleVoteRequest | Lower-term `MsgVote` gets a reject; code ignores it. | P8; `DiagLowerTermVoteReply` violated in 3 s. | **R5:** no response. |

After the repairs, the diagnostic properties for R1, R2, R3c and R5 show no violation within the 178 s bound. All modules parse with SANY. All six reach canaries are still hit (re-enqueue, reuse release, stale-ack counted, remote release, prefix release, published), so the update scenarios are still reachable. MC, Update_discharge and the linearizability hunt hit the time bound with no violation on both specs. This is bounded evidence, not exhaustive.

## Not repaired (recorded)
- **N1:** a candidate does not step down when rejections reach a majority (`raft.go:1022`). No read effect.
- **N2:** the checkQuorum vote lease is not modeled. This over-approximates.
- **N3:** Crash keeps messages that are "justified" by durable state but were created after the last Ready (e.g. a forwarded `MsgReadIndex`). Code loses them.
- **N4:** no retransmission; single-entry `MsgApp`; LeaseBased reads, PreVote, conf change and leader transfer are out of scope.
- **N5:** a `MsgReadIndex` arriving at a non-leader stays in flight. Code re-forwards it with `From` rewritten, or drops it at a candidate. This is already covered by `ForwardReadIndex` and loss (P11).

## Invariant issues for the next stage (not edited)
- **`UpdReadAckAfterEnqueue`** is violated on both baseline and repaired `Update_focused` (depth 20). The cause is a same-term delayed heartbeat ack counted for a reused context. This is **real new-code behavior** (P2 passes on new source; it was impossible on old source). The property encodes a caller-uniqueness assumption (`ReadState` doc) that the code does not enforce. Restate it as conditional, or keep it as a documented hazard.
- **`UpdReadIndexLinearizable`** shows no violation within the bound on either spec, so it is inconclusive. Re-check any baseline read counterexample against the repaired spec, because D2 could fabricate acks.
- **`HandleReadIndexResponse` evidence:** the ghost picks a matching `readReleases` record with `CHOOSE`. With context reuse more than one record can match, so the evidence is imprecise.

## Limitations and next actions
1. **No trace validation.** `Trace*.cfg` point at `/work/current/.specula-output/traces/*.ndjson`, which is not in this workspace. Next: generate NDJSON traces from new/source (the probe scenarios P1–P4 are natural seeds) and replay them against both specs.
2. **All TLC results are bounded.** Every run had a 178 s budget, and the MC, discharge and hunt runs were incomplete. R3b and R3c have no model witness and are backed by code and probes only. Next: run a full campaign on `out/repaired-spec` with MaxTerm=3, to exercise D2-style cross-term acks.
3. **checkQuorum assumed true.** R2 and R3c take it as true because the CheckQuorum action exists. With checkQuorum false the code sends nothing, which is covered by loss.
4. **Probes cover single steps.** They test `raft` directly, not multi-node schedules; `rafttest` / network-level schedules were not used.
5. **Pilot only.** This is a developmental pilot, not a general conformance claim or an independent bug discovery. D1–D5 are model errors, not code defects.

## Artifacts
- `out/repaired-spec/` and diffs `out/repaired-spec-{base,MC,Update}.diff`
- `out/diag/{baseline,repaired}/Diag.tla` and its configs
- `out/logs/*.log` (TLC and Go logs)
- `out/scripts/` (results generator, trace differ)
- `new/source/model_probe_test.go` and `old/source/model_probe_test.go`
- `out/results.json`
