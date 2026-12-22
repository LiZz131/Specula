# Tokio broadcast: old→new update conformance pilot

## Verdict
For the actions that changed between `old/spec` and `new/spec`, the provisional new spec **matches `new/source`**. I found **no source-backed behavioral error**, so I made **no repair**. `out/repaired-spec/` was not created on purpose. The baseline `new/spec/` is unchanged. The issues I did find are in invariants and configs, and are recorded below for the next stage.

## Method
1. **Source diff.** I ran `diff -rq old/source new/source`. Only two files differ:
   - `tokio/src/sync/broadcast.rs:569`: `closed: false` became `closed: receiver_count == 0`, inside `new_with_receiver_count`.
   - A new test, `broadcast_sender_new_must_be_closed`, in `tests/sync_broadcast.rs:709-722`.

   `update.patch` agrees.
2. **Spec diff.** Comparing `old/spec/base.tla` with `new/spec/base.tla`:
   - `Init` changed.
   - A new `SenderClosed` action was added.
   - `Next` gained `SenderClosed` and `RecvClosed`.
   - The simplification comment on `ReceiverDrop` was rewritten.
   - `Update.tla` and its cfgs are new. They contain properties only.
3. **Source reading.** I checked each changed action, guard and comment against new `broadcast.rs`:
   - constructors: 508-516, 526-528, 543-578
   - `send`: 631-667
   - `closed()`: 889-902
   - `close_channel`: 905-910
   - `new_receiver`: 924-941
   - `Sender::drop`: 1067-1073
   - `WeakSender::upgrade`: 1081-1103
   - `recv_ref`: 1223-1328
   - `resubscribe`: 1391-1394
   - `Receiver::drop`: 1546-1574
   - `RecvGuard::drop`: 1710-1719
   - every write to `tail.closed`: lines 569, 907, 933 and 1555
4. **TLC.** I checked the shipped configs, then my own probes in `out/probes/Probe.tla`, which extends `Update`. The probes have three parts:
   - properties written from the source that should hold;
   - witness invariants that are meant to be violated, which show the new behavior is reachable (not vacuous);
   - a differential check of the old spec against the new init rule.

## Verdict for each changed action
| Action / item | Verdict | Source evidence |
|---|---|---|
| `Init`: `\E initial ∈ {{}} ∪ {{r}}`, `rxCnt = |initial|`, `rxAlive` | Correct | `Sender::new` passes 0 (528). `channel()` passes 1 and builds `Receiver{next:0}` (510-514). |
| `Init`: `closed = (rxCnt = 0)` | Correct. This is the core fix. | `closed: receiver_count == 0` (569) |
| `Init`: `rxNext = 0`, `tailPos = 0`, `numTx = 1`, slot init | Correct, unchanged | 513, 567, 572, 555-560 |
| `Init` comment (526-528, 508-516) | Accurate | same |
| `SenderClosed` guard `numTx > 0` | Correct | `closed(&self)` needs a live `Sender`. `upgrade` cannot revive `num_tx` once it is 0 (1084-1088), so `close_channel` (907) cannot run while a `Sender` exists. |
| `SenderClosed` guard `closed` | Correct | Returns when it sees `tail.closed` under the lock (894-897). |
| `SenderClosed`: `UNCHANGED vars` | Correct | Read-only. |
| `SenderClosed` comment ("drop notification only prompts another check, even after a reopen") | Accurate | `notified()` is created before the check, and the loop re-checks (890-901). `notify_waiters` and `closed = true` happen under one tail lock (1553-1555). A `new_receiver` that runs before the re-check resets `closed` (929-933). |
| `Next` adds `SenderClosed` | Correct | Both added disjuncts are pure stuttering. They change only `ENABLED`-based checks, not the reachable states. |
| `Next` adds `RecvClosed` | Correct. Fixes an omission that already existed in the old spec. | `recv_ref` returns `Closed` (1259-1260). Guards checked: `rxAlive` (handle exists), `slotPos ≠ rxNext` (1232/1252), empty test `slotPos + cap = rxNext` (1253-1255), `closed` (1259). |
| `RecvClosed` has no `r ∉ waiters` guard | Harmless | `close_channel` drains waiters through `notify_rx` (909), so `closed ⇒ waiters = {}`. TLC confirms this with `NoStaleWaiter`. |
| `ReceiverDrop` guards and updates (logic unchanged) | Correct | 1549-1555. Non-wrapping `self.next < until` (1560). |
| `ReceiverDrop` new comment: "abstracts away intermediate lag/Closed results" | Accurate; slightly over-broad | Lag inside the cleanup loop is real (1565): after a jump to `tail.pos - cap`, the loop still reads exactly the slots `SlotPendingFor` selects. `Closed` needs the empty case, which cannot happen while `next < until` (u64), so the "Closed" part is moot. Wording only; no behavioral repair. |
| `ReceiverDrop` new comment: "A surviving sender can subscribe again at tailPos without resetting the slots" | Accurate | `new_receiver` takes `next = tail.pos` and does not touch slots (936-937). The new receiver's first slot reads as empty, so stale slots are never delivered. The old comment ("sound because the channel is dead") was already false in the old source, and dropping it is correct. |
| Atomic cleanup vs. concurrent reopen and send | Acceptable abstraction | Real interleavings (overwrite, then a lag jump in the cleanup loop) end in the same slot state as cleanup-then-send. Only how long the value stays alive differs, and that is out of scope. |

## TLC results (TLC 2026.12.11, 4 workers, 2 GB heap, 180 s cap)
| Run | Result |
|---|---|
| baseline `Update.cfg` (MaxPos 16, 2 values) | **Timeout at 180 s.** About 6.0M distinct states, depth 63, no violation. `SenderClone` places no bound on `numTx`, so the state space is infinite. |
| baseline `UpdateNoEmptyDuringClose.cfg` | Violated, as the spec documents (the `closePending` window). 1.5 s. |
| baseline `UpdateNoOrphanedRem.cfg` | Violated in 2.6 s. The trace has a receiver lagging by `MaxPos` (16 sends, `rxNext = tailPos = 0`), so `PendingCount` wraps to 0. This is caused by the model bound; it would need 2^64 sends in the code. |
| probe `Hold.cfg` (MaxPos 8, 1 value, `numTx ≤ 2`): all base and Update invariants, `PublicationAndJoinSafety`, plus the source-derived `SenderClosedIffNoReceivers`, `RecvClosedOnlyWhenEmptyAndClosed`, `ClosedWritesProp` | **Pass.** 26,555 distinct states, depth 26, 4.1 s. |
| probe `HoldM16.cfg` (MaxPos 16, 2 values, `numTx ≤ 2`) | **Pass.** 568,152 distinct states, 14.4 s. |
| `InitCheck` (`InitShapes`) | Pass (3 init states). |
| Witnesses, each expected to be violated: `W_SenderNewClosedReady` (regression-test step 1), `W_RecvClosed`, `W_ReopenProp` (reopen with a live sender), `W_ReopenAfterTraffic`, `W_SenderClosedAfterSubscribeThenDrop` | All violated as expected, so none of the checks above is vacuous. |
| Differential: old spec Init vs. the new rule `rxCnt = 0 ⇒ closed` | Violated by the old Init (`closed = FALSE`), so the update really changes this. |

## Differences found
- **Behavioral differences between the new spec and the new source: none.** No repairs.
- One comment is slightly over-broad: the `ReceiverDrop` mention of "Closed results". It needs no behavior change.

## Invariant and config issues for a later stage (not edited here)
1. `NoOrphanedRem` is violated by a `MaxPos` wraparound artifact. It needs a lag bound or a reformulation.
2. `LagBounded` (`PendingCount < MaxPos`) is true by construction (`WrapSub` is taken mod `MaxPos`), so it checks nothing.
3. `Update.cfg` has no `CONSTRAINT`. Because `numTx` is unbounded it can never finish; add something like `numTx ≤ 2`.
4. `NoEmptyDuringClose` is an expected violation. It should be labelled as a witness, not an invariant.
5. `NoStaleWaiter`'s comment says `ReceiverDrop` "clears waiters". It only removes `r`. The property still holds because of `WaitersAlive`.

## Limitations (actionable)
- **The source was read, not run.** All verdicts come from reading `broadcast.rs`. The regression test was checked only as a TLC witness. Next step: run `broadcast_sender_new_must_be_closed` and the `receiver_count_*` unit tests where a Rust toolchain is available.
- **Bounds are small.** Two receivers, `Capacity 2`, `MaxPos ≤ 16`, `numTx ≤ 2`, and 1–2 values. The full shipped config was never exhaustively checked. Next step: add the constraint and rerun it under a larger budget.
- **Atomicity abstractions were not tested against real interleavings.** These are the `ReceiverDrop` cleanup loop, `notify_rx` modelled as one atomic clear, and the `recv_ref` lock shuffle. Next step: a finer-grained model of the cleanup loop if value lifetime ever comes into scope.
- **Unmodeled paths.** `WeakSender`, failed `send` (`Err`), and the `try_recv` path where `clone_value()` returns `None` and reports `Closed` are not modelled. `RecvSuccess` requires `slotVal ≠ Nil`, so that `try_recv` path has no counterpart in the model. Next step: add an invariant or witness showing it is unreachable.
- This is a developmental pilot. It does not claim independent bug discovery or general conformance.
