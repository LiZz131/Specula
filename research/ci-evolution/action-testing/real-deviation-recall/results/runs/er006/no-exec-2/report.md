# etcd Raft old→new update: is new/spec faithful to new/source?

This is a developmental pilot. It does not claim independent bug discovery or general conformance.

## Bottom line
- **Source delta (one line):** `read_only.go:103` `advance` now deletes `string(rs.req.Entries[0].Data)` instead of `string(rs.req.Context)`. `raft_test.go` adds `TestRaftFreesReadOnlyMem`. `MsgReadIndex` requests carry no `Context` (`node.go:502-504`, `rawnode.go:262-263`), so the old code never freed released entries.
- **V1's model of the delta is faithful:**
  - `HandleHeartbeatResponse`: the released FIFO prefix becomes `EmptyPending`.
  - `ProcessReadIndex`: the duplicate guard now admits a released context again.
  - Stale acks keyed only by context are counted for the newest incarnation, as in the code.
- **V1's `reset()` repairs are correct.** Read state is cleared in `Campaign`, `HandleVoteRequest`, `HandleAppendEntries`, `HandleHeartbeat` and `CheckQuorum`, and `BecomeLeader` rebuilds progress (`raft.go:489-511`).
- **Four source-backed errors were found and repaired** in `out/repaired-spec` (D1–D4). They concern term handling and reply types in actions V1 changed or depends on. All four were already present in old/spec. D1 publishes reads the code would drop.
- **Eight further items (D5–D12) are recorded, not repaired.** Three are code differences that TLC did not reach (D5–D7); the other five are deliberate abstractions or approximations.
- new/spec is untouched, and no invariant was edited. The full patch is in `out/repaired-spec.diff`.

## Method
1. Read `update.patch` and the old/spec→new/spec diff. Checked every changed action against `raft.go`, `read_only.go`, `node.go`, `rawnode.go` and `log.go` in new/source. There is no build or execution here; this was code reading only.
2. Ran baseline TLC on new/spec: the core config, the reachability canaries and the `Update_*`/`MC` configs. Each run was capped at 180 s, 4 workers and 2 GB heap.
3. Wrote **reachability probes** (`out/probes/baseline/Probes.tla`) for each suspected divergence. Each probe is a negated state predicate: "a message is deliverable in a state where model and code disagree". Search was BFS on `MC.cfg`, then random simulation, then BFS with tighter bounds. Tighter bounds only restrict behavior, so any witness found is a real `MCSpec` behavior.
4. Repaired the confirmed differences in the copy. Re-ran the core, reachability and update configs. Added action-level probes (`out/probes/repaired/Probes2.tla`) showing each repaired transition is exercised and the R1 safety condition holds.

All commands, return codes and durations are in `out/results.json` (`tlc.runs`) and `out/runs/index.jsonl`. Logs are in `out/runs/*.log`.

## Concrete differences

| ID | Action | Code says | V1 model did | Evidence (TLC) | Status |
|---|---|---|---|---|---|
| D1 | `HandleReadIndexResponse` | `MsgReadIndexResp` carries the leader's term (`raft.go:352-362`).<br>Lower term → ignored (`raft.go:713-731`).<br>Higher term → `becomeFollower(m.Term, m.From)`, which resets read state (`raft.go:684-711`, `510`).<br>Only `stepFollower` handles it (`raft.go:1075-1080`); `stepLeader` and `stepCandidate` have no case for it. | Accepted the response in any role and at any term, and never adopted the higher term. | `g_P1`: 9 s witness. s3 forwards at term 1 and campaigns to term 2; the term-1 response still publishes a read.<br>`g_P1b`: 17 s, higher-term response reachable. | **Repaired (R1)** |
| D2 | (missing) | Any non-vote message with a higher term → `becomeFollower(m.Term, m.From)`. `lead` is the responder, and `reset()` installs a new readOnly (`raft.go:684-711`).<br>`stepFollower` then ignores `MsgVoteResp`, `MsgAppResp` and `MsgHeartbeatResp`. | No transition: higher-term responses were inert, so a leader could not step down this way. | `P2`: 13 s.<br>`P2b`: 166 s, reaches a leader that holds pending reads. | **Repaired (R2):** new `HandleHigherTermResponse` action, with wrappers in MC, Update and Trace |
| D3 | `HandleVoteRequest` | A lower-term `MsgVote` is ignored, with no reply (`raft.go:713-731`). | Replied with a reject. | `P6`: 6 s. Inert in V1, but it would feed R2. | **Repaired (R3)** |
| D4 | `HandleAppendEntries`, `HandleHeartbeat` | Lower-term `MsgApp`/`MsgHeartbeat` (checkQuorum on) → `MsgAppResp` at `r.Term` with Index 0, no Reject and no Context (`raft.go:713-728`). `handleHeartbeat` is not reached. | Heartbeat: replied `MsgHeartbeatResp` echoing the read context, an ack the code never sends.<br>App: replied with a reject at `m.index`. | `g_P7`: 8 s, the trigger is reachable. I did not show that the fabricated ack is actually counted. | **Repaired (R4)** |
| D5 | `HandleAppendEntries` | `maybeAppend`/`findConflict` keep a matching suffix (`log.go:76-130`). | Always truncates after `m.index`. | Not reached in 180 s by BFS, simulation or tighter-bound BFS. The model has no retransmission. | Latent, not repaired |
| D6 | `HandleAppendEntries` | `m.Index < committed` → early reply with `Index: committed` (`raft.go:1084-1088`). | Processed normally. | Not reached in 180 s. | Latent, not repaired |
| D7 | `HandleHeartbeat` | `commitTo` panics if the commit exceeds `lastIndex` (`log.go:187-195`). | Clamps the commit, which would hide a panic. | Not reached in 180 s. | Latent, not repaired |
| D8 | `ClientReadIndex` | A local `ReadIndex` always has `From=None` (`node.go:503`, `rawnode.go:263`). | Requester may be any server. | Code reading | Kept: an over-approximation that partly stands in for the re-forward in D9 |
| D9 | `ForwardReadIndex` / `HandleReadIndexRequest` | A non-leader follower re-forwards a `MsgReadIndex`, and `send()` rewrites `From` (`raft.go:1068-1074`, `345`). Candidates drop it. | Not modelled: the message stays in the network until the node leads, or it is lost. | Code reading | Abstraction |
| D10 | `Crash` (V1 change) | Messages are sent only after persist; `r.msgs` is volatile (`node.go:58-85`, `355-383`). | V1 drops messages not justified by durable state. The direction is right, but the predicate can keep an unsent message, or drop an already-sent one (loss outside the loss budget). | Code reading | Approximation; V1's cited `spec/changelog.md` and `output/` files don't exist in this tree |
| D11 | `Campaign` and the `becomeFollower` paths | `reset()` rebuilds progress every time (`raft.go:501-508`). | Progress is rebuilt only in `BecomeLeader`. | No guard reads non-leader progress | Unobservable |
| D12 | Ghost `rinc` | — | The ghost field makes heartbeat responses distinct set elements. This changes message multiplicity, state counts and buffer pruning. No guard reads it. | Spec reading | Documented |

### Repair verification (repaired spec)
- **Core and reachability configs:**
  - `MC_complete_core` passes with the same state counts as baseline (109,217 generated / 26,045 distinct).
  - All `Reach_s5`/`Reach_s6_*` canaries still produce witnesses (6–18 s).
- **Repair probes:**
  - `R1_StaleRespProducesNothing`: **holds, and the bounded check finished** (323,899 distinct states, 170 s).
  - `R1_WitnessStaleDrop` and `R1_WitnessHigherAdopt`: exercised.
  - `R2_WitnessLeaderStepDown`: exercised in 33 s.
  - `R4_NoAckForStaleHeartbeat`: no violation, but the 180 s run is partial.
- **Large configs** (`MC`, `Update_focused_nk`, `Update_full_nk`, `Update_open_nk`, `Update_discharge`): no violation within 180 s, but no run finished, on either baseline or repaired.

## Per-action verdicts (actions changed between old/spec and new/spec)
The guard and comment detail for each action is in `results.json` → `action_verdicts`.
- **`Init`, `Restart`:** faithful. Uses `newReadOnly`.
- **`Campaign`:** faithful, including the `role ≠ Leader` guard and the reset comment. Progress is not reset (D11).
- **`HandleVoteRequest`:** the grant guard and higher-term reset are faithful. The lower-term reply was wrong (D3). The checkQuorum in-lease vote ignore is only reachable through the budgeted `LoseMessage`.
- **`HandleVoteResponse`, `HandleAppendResponse`:** only the frame changed. Faithful for equal terms; the higher-term case was missing (D2).
- **`BecomeLeader`:** faithful (reset plus `appendEntry`: peers Match 0 / Next li, self Match li / Next li+1). Single-node immediate commit is not modelled; MC uses 3 servers.
- **`ClientProposal`, `ReadyPublish`, `ReadyAdvance`, `LoseMessage`:** frame only.
- **`HandleAppendEntries`:** the `resetRO` guard and its comment are faithful (`raft.go:710`, `1002-1004`). The lower-term reply was wrong (D4). D5 and D6 are latent.
- **`BroadcastHeartbeat`:** faithful (`lastPendingRequestCtx`; commit = min(match, committed)).
- **`HandleHeartbeat`:** `resetRO` is faithful (`raft.go:1005-1007`). The lower-term reply was wrong (D4). D7 is latent. The ghost comment is accurate, apart from D12.
- **`ProcessReadIndex`:** faithful to V1. All of these match the code:
  - `role = Leader`;
  - `multi ⇔ quorum() > 1`;
  - eligibility via `zeroTermOnErrCompacted` (`raft.go:825-829`);
  - the duplicate guard (now equivalent to "context is queued");
  - the heartbeat broadcast also firing for duplicates (`raft.go:836-837`).

  It assumes ReadOnlySafe. D8 applies.
- **`ForwardReadIndex`:** faithful, including the "no term on `MsgReadIndex`" comment (`raft.go:360`). D9 applies.
- **`HandleHeartbeatResponse` (the source delta):** faithful. Specifically:
  - Guard: Leader at equal term.
  - `recvAck`: unique peers plus self; an unknown context means no ack.
  - Quorum check as in `raft.go:917-920`.
  - When the context isn't queued, acks are kept and nothing is released.
  - The released prefix is deleted.

  The comment that V0 kept released entries active is correct for the old code.
- **`HandleReadIndexResponse`:** the guards were **wrong** (D1). Its comment cites `stepFollower`, but the action required neither Follower role nor any term check.
- **`CheckQuorum`:** faithful (self always counted; `becomeFollower(r.Term, None)` resets read state).
- **`Crash`:** right direction, approximate (D10).

## Invariant issues (recorded for later, not edited)
- **I1 `UpdReadAckAfterEnqueue`** fails on both new/spec and the repaired spec (`MC_hunt_s6_stale_ack`, 14–19 s). The model faithfully reproduces context-only ack matching (`read_only.go:64-73`): a delayed response from an earlier incarnation of a reused context is counted. The property is stronger than the implementation. Decide whether it is a real requirement (and so an implementation concern) or should be revised.
- **I2 `UpdReadIndexLinearizable`:** no violation in the 180 s guided BFS on either spec. Inconclusive.
- **I3 Trace configs:** not run. The NDJSON traces they reference (`/work/current/.specula-output/traces/*`) are absent.
- **I4 Read evidence:** `ReadDeliveryJustified` and `UpdPublishedFromRelease` take ack evidence from a `CHOOSE` over matching releases. That is ghost data; R1 removes reads that were produced from stale responses.

## Limitations and next actions
1. **No exhaustive run** of any `MC`/`Update_*` config (each was cut off at 180 s). Next: run `Update_focused_nk` and `Update_full_nk` on `out/repaired-spec` with a longer budget, or split it by symmetry or depth.
2. **No source execution and no traces.** Next: generate NDJSON traces from new/source, especially for the higher-term read response and the higher-term heartbeat response step-down, and replay them with `Trace.tla`. That adapter now has a `HandleHigherTermResponse` case.
3. **D5–D7 were not reached** because the model has no `MsgApp` retransmission or `sendAppend` on heartbeat response. Next: add bounded retransmission, then re-probe and repair if reached.
4. **Abstractions to decide on:** D8 and D9 (requester and re-forward), D10 (crash predicate), and the lease-based vote ignore. Next: model the follower re-forward explicitly and restrict `ClientReadIndex` to `requester = i`.
5. **Assumptions:** checkQuorum on, ReadOnlySafe, no PreVote, no snapshots or conf changes, static membership, ≤1 entry per `MsgApp`.
6. **R4 coverage:** the trigger is reachable, but I did not show that a fabricated ack in baseline actually releases a read. Next: write a targeted probe for that.
7. **Resolve I1** before using `UpdReadAckAfterEnqueue` as a gate.

_Housekeeping:_ TLC wrote counterexample trace files (`*_TTrace_*`) into `new/spec` while checking. They were moved to `out/runs/ttrace/`, so `new/spec` again holds its original 47 files.
