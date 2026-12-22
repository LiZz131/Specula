# Tokio broadcast update: does new/spec model new/source? (developmental pilot)

## Verdict
**No source-backed behavioral difference was found** between `new/spec` and `new/source` in the
surfaces touched by this update. **No repair was made**, so `out/repaired-spec/` was not created.
The baseline `new/spec` was left unchanged. Invariant issues are recorded below and were not edited.

## Inputs and methods
1. **Source diff** (`diff -r old/source new/source`, same as `update.patch`): there is one functional line,
   `broadcast.rs:569` `closed: false` -> `closed: receiver_count == 0`, inside
   `new_with_receiver_count`. A test was also added (`tests/sync_broadcast.rs`
   `broadcast_sender_new_must_be_closed`). No line numbers shift. Effect: `Sender::new` (count 0, :526-528)
   now starts closed; `channel()` (count 1, :508-516) still starts open.
2. **Every reader/writer of `tail.closed` was traced:** the readers are :896 (`Sender::closed`) and :1259 (`recv_ref`). The writers are
   :569 (ctor), :907 (`close_channel`), :933 (`new_receiver` reopen) and :1555 (last `Receiver::drop`).
   Only `channel` (:510) and `Sender::new` (:528) call the constructor. `Receiver::is_closed` (:1361) reads
   `num_tx`, not `closed`, so this change does not affect it.
3. **Spec diff** (`diff old/spec/base.tla new/spec/base.tla`): Init changed, `SenderClosed` was added,
   `RecvClosed` was added to `Next`, and the `ReceiverDrop` comment was rewritten. `Update.tla` and its cfgs are new.
4. **TLC** (2026.12.11, Java 21, `-workers 4`, `-Xmx2G`, each run ≤180 s). `Update.cfg` has no finite state
   space because `SenderClone` makes `numTx` unbounded (the run timed out at 180 s after about 9M distinct states).
   I added a harness-only `MCUpdate.tla` with `CONSTRAINT numTx <= 2`; the spec itself is unchanged.
5. **Mutation tests** of each changed surface, to check that the configured properties can tell versions apart.

## Per-action verdicts (all actions changed old->new)
| Action / element | Verdict | Source evidence |
|---|---|---|
| Init `tailPos = 0` | Correct | :567 `pos: 0` |
| Init `\E initial \in {{}} \cup {{r}}`, `rxCnt`, `rxAlive` | Correct | `Sender::new` passes 0 (:528). `channel()` passes 1 (:510) and builds one `Receiver{next:0}` directly, not through `new_receiver` (:511-514). These are the only two constructors. |
| Init `closed = (rxCnt = 0)` | Correct (this is the fix) | :569 |
| Init `numTx=1`, `closePending=FALSE`, `rxNext=0`, slots, `waiters={}` | Correct, unchanged | :572, :513, :555-561, :570 |
| Init comment ("Sender::new passes zero (526-528) … channel() … (508-516)") | Correct | as above |
| `SenderClosed` guard `numTx > 0` | Correct | `closed(&self)` needs a live `Sender` (:889). A `WeakSender` cannot call it, and `upgrade` refuses when `num_tx==0` (:1085). |
| `SenderClosed` guard `closed` | Correct | :895-898: return iff `tail.closed` under the lock |
| `SenderClosed` `UNCHANGED vars` | Correct | It only reads. The `Notified` registration (:891) is not protocol state. |
| `SenderClosed` comment ("locked observation … 889-902"; "drop notification only prompts another check, even after a reopen") | Correct | The loop at :890-902 re-checks after `notified.await`. `notify_waiters` (:1554) runs under the tail lock just before `closed=true` (:1555). A `new_receiver` reopen (:929-933) makes the next check fail. |
| `Next += RecvClosed(r)` | Correct, no reachable-state effect | `RecvClosed` is a pure stutter. Mutant M6 (removed from `Next`) gives the same 90,384 distinct states. It matters only through `ENABLED` in `AtTailReceive`. |
| `RecvClosed` guards: `rxAlive`, slot mismatch, empty, `closed` | Correct | :1252, :1253-1255, :1259-1260 |
| `RecvClosed` lacks `r \notin waiters` (unlike `RecvEmpty`) | Not a defect | In source, a still-queued waiter can see `Closed` while a batched `notify_rx` is running (:993-1054, lock dropped and re-acquired at :1037-1048). In the model, `CloseChannel` clears `waiters` atomically, so `closed => waiters={}` (`NoStaleWaiter` holds) and the guard makes no difference. |
| `Next += SenderClosed` | Correct, stutter only | as above |
| `ReceiverDrop` comment ("abstracts away intermediate lag/Closed results. A surviving sender can subscribe again at tailPos without resetting the slots") | Correct, and more accurate than the old comment | `new_receiver` (:924-941) never touches the slots. After the last receiver drops, the channel is *not* dead: `Sender::subscribe` reopens it. The old comment's "sound because the channel is dead" was wrong for both versions. The atomic cleanup is still a sound abstraction: rem accounting matches because any reads after `until` are `Lagged`, or `Ok` only on slots the dropping receiver owed. |
| `ReceiverDrop` guards and body | Unchanged and consistent | :1547-1556 (decrement and close on last), :1560 non-wrapping `<`. The model's line citations (1550/1552/1556-1558/1563) are stale by 3 lines, but they were already stale in the old spec. This is documentation only, not behavioral. |

## TLC results
| Run | Result |
|---|---|
| Baseline `Update.cfg` (MaxPos 16, 2 values, unbounded) | Timed out at 180 s, ~9M distinct states, no violation |
| Baseline `UpdateNoEmptyDuringClose.cfg` | Violated in 3 states (channel() init -> RecvEmpty -> SenderDrop). This is the documented *expected* closePending window. |
| Baseline `UpdateNoOrphanedRem.cfg` | Violated after 16 Sends. This is position aliasing at MaxPos=16 (rxNext=tailPos=0 after a full wrap). It predates this update and was not changed. |
| Bounded `MCUpdate` (numTx≤2), all Update.cfg invariants + `PublicationAndJoinSafety`; MaxPos/Values = 8/{v1}, 8/{v1,v2}, 16/{v1}, 16/{v1,v2} | **Pass** for all four: 26,555 / 90,384 / 162,507 / 568,152 distinct states, each in ≤8.3 s |
| Old spec, bounded, base invariants (8/{v1,v2}) | Pass, 90,387 distinct states |

Mutants (each with bounded 8/{v1,v2}):
| Mutant | Result | Meaning |
|---|---|---|
| M1 old Init (Sender::new only, closed=FALSE) | `SenderCloseReady` violated at init | The properties catch the pre-fix behavior |
| M2 both constructors, closed=FALSE | `SenderCloseReady` violated at init | |
| M3 no channel() branch | Pass, identical 90,384 states | The channel() initial state is reachable through `Subscribe`, so the branch is redundant but faithful |
| M4 drop `closed` guard of SenderClosed | `SenderCloseReady` violated | |
| **M5 drop `numTx>0` guard of SenderClosed** | **Pass (survives)** | Property gap, see I1 |
| M6 RecvClosed removed from Next | Pass, identical states | Stutter only |
| M7 Subscribe never reopens | `ClosedConsistentWithSenders` violated | |

## Invariant issues recorded for a later stage (not edited)
- **I1**: `SenderCloseReady` is guarded by `numTx > 0 =>`, so it cannot detect `SenderClosed` being enabled with no live
  sender (M5 survives). Suggested fix: add `(ENABLED SenderClosed) => numTx > 0`.
- **I2**: `NoOrphanedRem` violations at MaxPos=16 come from modular aliasing after MaxPos sends. Tokio uses u64 positions, so
  separate this artifact (for example, bound sends below MaxPos) from real cleanup defects.
- **I3**: `SenderClosed` and `RecvClosed` are stutters, so they are invisible to `[Next]_vars` and to `PublicationAndJoinSafety`. Only
  `ENABLED`-based invariants test them.
- **I4**: The shipped `Update.cfg` has no finite state space. It needs a constraint such as `numTx <= 2` to finish.

## Limitations (actionable)
1. The Rust code was read, not run. Next step: run the new `broadcast_sender_new_must_be_closed` test and the existing
   `sync_broadcast` tests on a machine with cargo, and add a loom test for `closed()` racing `subscribe`.
2. Model checking was bounded (numTx≤2, 2 receivers, Capacity 2, MaxPos≤16) and short. A full campaign
   should raise these bounds and add a sends-below-MaxPos constraint (I2).
3. Pre-existing simplifications were not re-validated: atomic `notify_rx` (the real one is batched and drops the lock),
   atomic `ReceiverDrop` cleanup, `Send` modeling only success, and no `WeakSender`. Each could hide interleavings that involve
   `closed`. Next step: refine `notify_rx` into batches and re-check `NoStaleWaiter` and `RecvClosed`.
4. There is no liveness check that a pending `closed()` eventually wakes. Add a fairness and `notify_last_rx_drop` variable if wake-up is needed.
5. Mutation testing covered only the changed surfaces (7 mutants).
