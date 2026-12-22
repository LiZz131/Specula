# Tokio broadcast: old→new update, spec conformance pilot

**Verdict: no source-backed behavioral discrepancy found.** For every action that changed between old/spec and new/spec, `new/spec` matches `new/source`. I made no repairs, so `out/repaired-spec/` intentionally does not exist. `new/spec` is preserved unchanged.

## Update under test
- **Source** (`update.patch`, `broadcast.rs:569`): `Tail.closed` now starts as `receiver_count == 0`. So `Sender::new` creates a channel that is already closed, while `channel()` still starts open. Upstream also added the test `broadcast_sender_new_must_be_closed`.
- **Spec** (`base.tla` diff):
  - `Init` now chooses between `Sender::new` (0 receivers) and `channel()` (1 receiver at position 0), with `closed = (rxCnt = 0)`.
  - New action `SenderClosed`. It changes no state and only matters through `ENABLED`.
  - `RecvClosed` added to `Next`. It also changes no state.
  - The simplification comment in `ReceiverDrop` was reworded. Its formula did not change.
  - New module `Update.tla` adds 5 invariants. Per the instructions, I did not edit them.

## Methods
1. **Reading the code** for every changed action, guard and comment. All citations are to `new/source/tokio/src/sync/broadcast.rs`.
2. **Trace validation (main method).** I added the test file `tokio/tests/model_trace_broadcast.rs` (also kept in `out/trace-check/`).
   - It drives the real channel through seeded random sequences of these calls: `Sender::new`/`channel`, `send`, `subscribe`/`resubscribe`, `try_recv`, `recv` (poll, then wake or cancel), drop receiver, clone/drop sender, and polls of `closed()`.
   - After each step it records what it can observe: `strong_count`, `receiver_count`, each receiver's `len()`, whether the waker fired, and how many copies of each value the slots hold (via `Arc` counts).
   - `out/trace-check/TraceCheck.tla` replays each trace through the actions of `base`. A wrong action shows up as a deadlock; a wrong observation shows up as a `TraceObs` violation.
   - A trace set passes only if TLC exits 0, there is one initial state per trace, and the number of distinct states equals the total number of steps. This counting check closed a hole: a trace whose `init` matches no model state was otherwise skipped silently.
3. **Checking the checker:**
   - Traces recorded from old/source must be rejected by the new spec.
   - I made 10 single-edit mutants of the spec (`out/scripts/mutants.py`) to see which guards the traces actually pin down.
4. **Targeted Rust tests:** 5 sequential tests plus one concurrent stress test of `closed()` racing with subscribe/drop.
5. **Bounded TLC** on the `Update.cfg` invariants with `numTx <= 2`, using the wrapper `out/bounded-check/MCUpdate.tla`. Run it with `new/spec/*.tla` on the path.

## Results
| Check | Result |
|---|---|
| Existing `sync_broadcast` + `sync_broadcast_weak` tests | new 32+10 pass; old 31+10 pass |
| New-source traces vs new spec, 300 traces × 40 steps (10,212 steps) | **PASS** in 3.7 s |
| New-source traces vs new spec, 2,000 traces × 60 steps (92,622 steps) | **PASS** in 5.0 s |
| Old-source traces vs new spec | **rejected** at trace 4, step 2: after `Sender::new`, old code leaves `closed()` pending; the spec requires it ready. This is exactly the change. |
| Targeted tests on new / old source | 7/7 pass on new; old fails `sender_new_starts_closed_and_reopens` |
| Mutants M1 `Init closed=FALSE`, M2 `closed=TRUE`, M3 `SenderClosed` guard → `TRUE`, M6 `Subscribe` doesn't reopen, M8 `ReceiverDrop` never closes, M9 `Init` without `channel()`, M10 no drop cleanup | all **killed** |
| Mutants M4 `SenderClosed` guard → `rxCnt=0`, M5 drop the `numTx>0` guard, M7 `RecvClosed` guard → `numTx=0` | **survived**; I argue they are equivalent at the points traces can observe (below) |
| Bounded TLC, `Update.cfg` invariants with `numTx≤2`, MaxPos 8 / 16 | no error: 90,384 / 568,152 states, 3.8 s / 13.9 s |
| `Update.cfg` as given (unbounded), MaxPos 16 / 8 | no violation before the 178 s timeout; incomplete |

## Per-action verdicts (code-backed)
**Init — correct.**
- `\E initial ∈ {{}} ∪ {{r}}` matches the code. `Sender::new` passes 0 receivers (526-528). `channel()` passes 1 and builds `Receiver{next: 0}` (508-516). There is no other public constructor.
- `closed = (rxCnt = 0)` matches line 569.
- `numTx = 1` matches line 572. The slot initialisation matches 555-559.
- Comment: accurate. Treating `channel()` as a single initial state is sound, because neither handle can be observed before it returns.

**SenderClosed — correct.**
- Guard `closed`: `closed()` returns exactly when `tail.closed` is true, checked under the tail lock (889-902). Mutant M3 confirms the traces constrain this guard.
- Guard `numTx > 0`: required by the API, since `closed(&self)` needs a live `Sender`. That is why M5 cannot be observed.
- Comment, "a drop notification only prompts another check, even after a reopen": accurate.
  - `notified()` is created before the check (891).
  - `notify_waiters` runs under the tail lock just before `closed = true` (1554-1555).
  - The tests `closed_notification_then_reopen_stays_pending` and `closed_races_with_subscribe_and_drop` (200 rounds, multi-thread) both pass.
- M4 is equivalent: whenever `numTx > 0`, `closed = (rxCnt = 0)`. The `SenderCloseReady` invariant states this and passed bounded TLC.

**RecvClosed (newly in Next) — correct.**
- The "empty for this receiver" guards match 1252-1255, and the `closed` guard matches 1259.
- M7 survives only because `tail.closed` and `numTx = 0` differ just inside the closePending window, which sequential traces cannot reach. The code checks `tail.closed`, as the spec does.
- There is no `r ∉ waiters` guard. That difference is unreachable, since `closed ⇒ waiters = {}`. The code can even return Closed to a waiter that is still queued during batched `notify_rx` (1010-1048).

**ReceiverDrop (comment only) — correct.**
- "Abstracts away intermediate lag/Closed results": accurate. When `next < until`, Closed can only happen at u64 wrap. Lag only skips slots that were already overwritten.
- "A surviving sender can subscribe again at tailPos without resetting the slots": accurate. `new_receiver` (924-941) sets `next = tail.pos` and never touches the slots.
- The trace replay, including value copy counts, matches. M8 and M10 are killed.

**Next — correct.** Both added disjuncts change no state, so the set of behaviors is the same. They exist for the `ENABLED` checks in `Update.tla`.

## Differences and repairs
None. Two non-behavioral notes:
- **Stale line numbers** in the unchanged `ReceiverDrop` body comments (pre-existing). They cite 1552 / 1556-1558 / 1563; the actual lines are 1549 / 1555 / 1560. Not repaired because they are documentation only.
- **Files written into `new/spec`:** my first TLC run wrote `Update_TTrace_*` files there. I moved them to `scratch/te/`, and all later runs use `-noGenerateSpecTE`. The spec files themselves are untouched.

## Invariant issues recorded for later (not edited)
- **`Update.cfg` can never finish:** `SenderClone` lets `numTx` grow without limit. It needs a `CONSTRAINT`.
- **`NoEmptyDuringClose`** is violated in 3 steps (`RecvEmpty`, then the last `SenderDrop`). This is the documented, expected closePending-window finding. The old spec violates it too.
- **`NoOrphanedRem`** is violated after 16 sends with one unread receiver. `tailPos` wraps back to `rxNext`, so `PendingCount = 0` while the slots still hold `rem`. This comes from the small MaxPos abstraction; real u64 positions would need 2^64 sends. The old spec violates it too.
- **`PublicationAndJoin`** constrains steps only, not `Init`. That is harmless today because `tailPos = 0` at startup.

## Limitations and next steps
1. **Traces are single-threaded.** They cannot see the closePending window, `notify_rx` batching, the race where `recv_ref` drops and re-takes its locks, or the non-atomic `ReceiverDrop` cleanup; that is why M7 survives. *Next:* add loom-based or instrumented interleaving traces for `Sender::drop`/`recv`.
2. **Wraparound is not trace-checked.** Each trace sends fewer messages than the trace MaxPos (128). *Next:* add a test-only small position space, or check the lag/wrap actions with targeted model runs.
3. **Model checking is bounded only:** `numTx ≤ 2`, 2 receivers, 2 values, Capacity 2. *Next:* add a constraint to `Update.cfg` before any full campaign.
4. **No `WeakSender::upgrade` action** in the model; it is treated as `SenderClone`, which is unchanged by this update. It was not trace-checked.
5. This is a developmental pilot, not an independent bug discovery or a claim of general conformance.

## Artifacts
- `out/results.json`
- `out/logs/*.log` (every run, with exit code and duration)
- `out/scripts/` (`run_tlc.sh`, `check_traces.sh`, `mutants.py`)
- `out/trace-check/`
- `out/traces/` (`new.ndjson`, `old.ndjson`, `new_big.ndjson.gz`)
- `out/bounded-check/`
- Added source test files: `{new,old}/source/tokio/tests/model_trace_broadcast.rs`
