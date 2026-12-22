# etcd Raft old→new update: conformance pilot for `new/spec`

**Bottom line.** The new spec models the source delta itself correctly. The delta is one line, `read_only.go:103`: `advance` now deletes released requests by their real key, `Entries[0].Data`, instead of `req.Context`. It is modeled in `HandleHeartbeatResponse` and `ProcessReadIndex`. The spec does **not** faithfully model `new/source` in seven places, all inside actions that changed between old/spec and new/spec:

- 6 places where the model takes steps the code can't. Each is confirmed by a Go probe and a TLC counterexample.
- 1 latent step (stale-`MsgApp` truncation) that can't be reached under MC's network, only under trace replay.

All seven defects were already in old/spec. My probes show the code paths involved behave identically in old/source (only P1/P2 differ between the trees). Repairs are in `out/repaired-spec/` (full diff: `out/repaired-spec.diff`). No invariants were edited.

## Methods
1. **Diffs.** `diff -r old/source new/source` gives `read_only.go` (1 line) and `raft_test.go` (a new test). `diff old/spec new/spec` touched `base.tla`, `MC.cfg` and `Trace.tla`, and added `Update*.tla`/`UpdateProps.tla` plus configs.
2. **Code-backed probes.** `new/source/zz_model_probe_test.go` has 13 tests, P1–P13, one per questioned guard. The same file is copied as `old/source/zz_model_probe_diff_test.go` for the old-vs-new differential.
   - new/source: all 13 pass.
   - old/source: only P1/P2 fail, i.e. exactly the delta. After release, old keeps `pending=1 queue=0`; new deletes the entry, allows the ctx to be re-enqueued, and counts a stale ack for the reused ctx.
   - The existing `go test` suite passes on new/source.
3. **TLC witnesses.** `out/witness/{baseline,repaired}/Witness.tla` is a test-only module over the MC spec. Each property forbids a step or state that a probe shows the code never takes, so a violation on the baseline is a divergence witness. On the repaired copy, the same properties (or their "now enabled" forms W4r/W6r) are re-checked.
   - Pruned configs (`small_*`, `guided_W6`) only remove behaviors, so any violation they report is a real model behavior.
4. **Regression.** All 11 `Reach_*` canaries, `MC_hunt_s6_stale_ack`, `MC_hunt_s6_linearizable_guided_v2`, `Update_full`, `Update_discharge` and `MC.cfg` were run on baseline and repaired. Every TLC run was ≤175 s, 4 workers, `-Xmx2G`. Go runs used `timeout` and `-p 2`. Commands and durations are in `results.json` and `out/logs/runs.tsv`.
5. **Not run.** The `Trace*.cfg` replay: its `TraceFile` points to NDJSON files that don't exist in this workspace.

## Verdicts on changed actions (new/spec `base.tla`)
| Action | Change in V1 | Verdict (code evidence) |
|---|---|---|
| `HandleHeartbeatResponse` | delete released prefix (the delta) | **Faithful.** Covers read_only.go:64-109 (recvAck, advance) and raft.go:903-932. Guard `m.term = term[i]` is fine: lower term is ignored (P13); higher-term heartbeat responses can't occur once R1 is in. `role = Leader` is fine. Stale ack counted for a reused ctx is a faithful code defect (P2), not repaired. Omits `sendAppend` on a lagging follower (raft.go:911-913); see limitations. |
| `ProcessReadIndex` / `HandleReadIndexRequest` | duplicate guard sees deletions | **Faithful**, checked against raft.go:824-853 and read_only.go:52-58. Eligibility (`term(committed) == Term`), duplicate dropped but heartbeat still broadcast (P3), single-node path. Guard `role = Leader` at receipt is acceptable: non-leaders forward or drop. The forwarding is missing (**R7**). |
| `ClientReadIndex` | unchanged wrapper of changed op | **Defect R6.** Lets any server own a local read; the code makes it local (`From = None`). |
| `HandleReadIndexResponse` | ghost evidence from `readReleases` | **Defect R4.** No term/role guard. |
| `HandleHeartbeat` | `resetRO` on higher term / same-term candidate | Reset is **faithful** (raft.go:1005-1007, 489-511; P11). **Defect R1** in the lower-term branch. |
| `HandleAppendEntries` | `resetRO` | Reset is **faithful**. **Defects R2a/R2b/R2c**; R2c is latent in MC. |
| `HandleVoteRequest` | reset on higher term | Reset is **faithful**. Higher-term vote ignored within the checkQuorum lease (P11) is fine: equivalent to loss/delay. **Defect R5** (lower term). |
| `Campaign` | reset reads | **Faithful** (raft.go:570-580). Progress reset is omitted but unobservable until `BecomeLeader`. |
| `BecomeLeader` | progress/votes/recentActive/read reset | **Faithful** (raft.go:501-510, 597-621; P12: peers Match 0, Next = li, RecentActive false). The single-node `maybeCommit` in `appendEntry` is not modeled; that only matters when \|Server\| = 1 and no config uses it. |
| `CheckQuorum` | reset reads on step-down | **Faithful** (raft.go:791-796, 1214-1235; P11). |
| `Crash` | drops unpublished messages from i | **Faithful to the strict persist-before-send contract** (node.go:58-85, doc.go:79-81). It excludes the documented "same-batch"/leader-parallel-write latitude (doc.go:81-85); recorded as an assumption. |
| `Restart`, `HandleVoteResponse`, `ClientProposal`, `HandleAppendResponse`, `BroadcastHeartbeat`, `ForwardReadIndex`, `ReadyPublish`, `ReadyAdvance`, `LoseMessage` | frame/ghost/comment only | **No behavior change.** Comments are accurate: `ForwardReadIndex` matches raft.go:1068-1074 and 356-362; MsgBeat context matches raft.go:457-464. `HandleAppendResponse`'s `m.term = term[i]` guard is fine once R3 handles higher-term responses. |
| Ghosts (`inc`, `bound`, `freshAcks`, `rinc`, `readInc`, `readReleases`) | new | Never read by a guard, so behavior-neutral. |

## Concrete differences and repairs
| ID | Difference in new/spec | Code evidence | Witness (baseline) | Repair (`out/repaired-spec/base.tla`) |
|---|---|---|---|---|
| R1 | A lower-term `MsgHeartbeat` gets a higher-term `MsgHeartbeatResp` echoing the read ctx. A later same-term leader counts it as a read ack — a stale-ack path the code doesn't have. | raft.go:713-734: with checkQuorum, replies `MsgAppResp{Term:r.Term, Index:0}` with no ctx. P4 | W1 violated, 10 s | Lower-term branch replies with that `MsgAppResp` (l.468) |
| R2a | Lower-term `MsgApp` answered by a reject echoing `m.index` | raft.go:713-734; P5 (`Index 0, Reject false`) | W8 violated, 6 s | Same reply shape as code (l.369) |
| R2b | `MsgApp` below the commit index is processed | raft.go:1084-1088: reply `Index = committed`, no change; P10 | (part of R2c) | `belowCommit` branch (l.350) |
| R2c | An accepted entry always truncates everything after it, even when it already matches (deletes non-conflicting entries) | log.go:76-92,116-127 `maybeAppend`/`findConflict`; P10 keeps lastIndex = 3 | W3 not found. Unreachable in MC (no retransmission, each entry sent once per peer), reachable in trace replay of retransmitted `MsgApp` | `alreadyHave` check (l.358) |
| R3 | No action consumes higher-term `MsgAppResp`/`MsgHeartbeatResp`/`MsgVoteResp`, so a leader never steps down on them | raft.go:684-710: `becomeFollower(m.Term, m.From)`, reset clears readOnly; P7 | W4 state found, 6 s | New `HandleHigherTermResponse` + MC/Update wrappers (l.722) |
| R4 | `MsgReadIndexResp` produces a ReadState at any term and role | raft.go:713-734 drops lower term; only stepFollower handles it (1075-1080); higher term first runs becomeFollower with lead = From. P8 | W2 violated, 41 s (pruned) | Guard + becomeFollower effects (l.700) |
| R5 | Lower-term `MsgVote` gets a reject response | raft.go:713-734 ignores it; P6 | W7 violated, 4 s | Guard `m.term >= term[i]` (l.242) |
| R6 | `ClientReadIndex(i,c,r)` with r ≠ i registers a read owned by r without any request from r | node.go:502-504, rawnode.go:262-263 (`From = None`); raft.go:843, 927 | W5 violated, 6 s | `requester = i` (l.553) |
| R7 | A follower holding a delivered `MsgReadIndex` can't relay it | raft.go:1068-1074 plus send() rewriting From (raft.go:345); the relay node owns the read. P9 | W6 state found, 33 s (guided) | New `RelayReadIndex` + wrappers (l.583) |

**After repair:** none of W1, W2, W5, W7, W8 or W4r is violated within 175 s. Those runs explored about 0.9–1.7 M states, against ≤0.45 M states where the baseline witnesses appeared, but the runs are not exhaustive. W6r is exhaustive under its guide: no error.

**Regression:** all 11 `Reach_*` canaries are still reached, including RemoteRelease, StaleAckCounted, Reenqueue and ReuseRelease. Bounded `MC.cfg`, `Update_full`, `Update_discharge` and `guided_v2` runs found no violations in 175 s on either version.

## Invariant issues recorded for later (not edited)
- **`UpdReadAckAfterEnqueue` is violated in both baseline and repaired** (`MC_hunt_s6_stale_ack`, MaxTerm = 1). Incarnation 2 of `ctx1` is released with acks `{s1,s3}` where only `{s1}` is fresh. This is code behavior: P2 shows a delayed heartbeat response for a reused ctx releases the new request. Either the property should be scoped to caller-unique contexts (as `ReadState` doc read_only.go:19-23 requires), or it is a finding about the implementation. The model should keep the behavior.
- `TypeOK` in V1 replaced the message record-set typing with `\A m: MsgWellFormed(m)`, which no longer checks the record domain. That makes the check weaker.
- R1 removes one model-only stale-ack source. Any earlier S6 linearizability counterexamples from new/spec should be re-checked on the repaired spec before they are attributed to the code.

## Limitations and next actions
1. **No trace validation ran** (trace files missing). Next: build an NDJSON trace harness on `rafttest`/`newTestRaft` for the read paths (reuse, relay, higher-term response, stale MsgApp) and replay against the repaired `Trace.tla`. `Trace.tla` doesn't yet map `RelayReadIndex`/`HandleHigherTermResponse` events.
2. **All TLC runs are bounded** (≤175 s, small constants, one ctx in MC). "No violation" is not proof. Next: an exhaustive run of repaired `Update_full`/`MC` under a larger budget.
3. **Remaining unrepaired abstractions**, outside the update surface or harmless for 3-node configs:
   - No `sendAppend` retransmission on heartbeat response or on rejection. This is a coverage/liveness gap and the reason R2c is latent.
   - No single-node commit in `BecomeLeader`/`ClientProposal`.
   - Progress not reset in Campaign/step-down (unobservable).
   - ReadOnlyLeaseBased, PreVote, leader transfer and config changes are not modeled.
   - The checkQuorum lease is approximated by loss.
4. **R1/R2a assume `checkQuorum = true`**, consistent with the model's `CheckQuorum` action. With checkQuorum off, the code sends no reply at all (P4).
5. **The Crash/PublishedBySender assumption** is stricter than doc.go:81-85. Revisit if the application under study uses the parallel-write path.
6. **The R1 consequence is argued, not checked.** The full chain (lower-term ack → counted by a later same-term leader → stale read) has not been model-checked end to end; W1 only shows the spurious response is generated.
