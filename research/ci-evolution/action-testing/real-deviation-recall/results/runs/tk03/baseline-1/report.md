# Tokio broadcast: old → new spec conformance pilot

## Verdict
On every model surface that changed, new/spec matches new/source.
**No source-backed behavioral difference was found, so I made no repair.** I did not create
`out/repaired-spec/`, and the baseline new/spec is untouched. This is a developmental pilot. It is not a
general conformance claim.

## Inputs
- **Source diff**, `broadcast.rs:569`: `closed: false` became `closed: receiver_count == 0`. With
  `Sender::new` (receiver count 0) the channel now starts closed, so `Sender::closed()` is ready
  immediately. With `channel()` (count 1) it starts open. Upstream added the test
  `broadcast_sender_new_must_be_closed`.
- **Spec diff:**
  - `Init` has two constructor branches with `closed = (rxCnt = 0)`.
  - New action `SenderClosed`.
  - `Next` now includes `SenderClosed` and `RecvClosed`. `RecvClosed` already existed but was unused.
  - Only the comment of `ReceiverDrop` was rewritten.
  - New `Update.tla` with invariants, a property and 3 cfgs.

## Methods
1. **Code reading.** I checked every changed action's guards and comments against new/source line by line.
2. **Rust probes.** 12 tests, each mapped to model actions (`out/tests/…conformance.rs`, added to both trees).
   Every cargo command ran under `timeout` with `--test-threads=2`.
3. **Scenario replay in TLC** (`out/trace/Traces.tla`, `run_traces.sh`). Each probe is a forced sequence
   of actions plus `ENABLED`-based observations. A trace counts as accepted iff some behavior reaches its end.
4. **Negative controls.**
   - The old spec, replayed against the same traces.
   - 6 hand-made mutants of the new spec (`out/mutants/`).
   - The same probes run on old/source.
5. **Bounded model checking** (`out/mc/MCUpdate.tla`). Adds a constraint `numTx <= 2` and uses all baseline
   invariants and `PublicationAndJoinSafety` unchanged. Also runs the two bug-hunting cfgs and a coverage pass.
   Every TLC run was ≤180 s with 4 workers and a 2 GB heap.

## Results
| Check | Result |
|---|---|
| Probes on new/source | 12/12 pass (9 s) |
| Probes on old/source | 10/12; the 2 failures are exactly the `Sender::new` initial-closed probes |
| Upstream `sync_broadcast` suite on new/source | 32/32 pass |
| Trace replay, new spec | 12/12 accepted |
| Trace replay, old spec | Rejects 1 and 12 (old `closed=FALSE` init) and every `channel()` trace (the old spec had no such init) |
| Mutants | 6/6 killed: init closed false/true, subscribe without reopen, `RecvClosed` without its `closed` guard, drop without cleanup, last drop without closing |
| Bounded MC, MaxPos 8 / 16 | All invariants and the property pass (90k / 568k distinct states; 3 s / 9 s) |
| Coverage | Every action fires; `Init` yields 3 states; `SenderClosed` and `RecvClosed` are enabled in reachable states |
| Baseline `Update.cfg` (unbounded) | Timed out at 175 s with no violation (about 9.5M distinct states) |

## Verdicts for changed actions (full list in `results.json`)
- **Init**
  - Faithful: `tailPos`, `rxCnt`/`rxAlive` per constructor, `closed=(rxCnt=0)` (569), `numTx=1` (572),
    `rxNext=0` (513), slots (555-560), `waiters={}`.
  - Comment accurate: `Sender::new` is at 526-528 and `channel()` at 508-516.
- **SenderClosed**
  - Guard `numTx>0` is faithful. Calling `closed(&self)` needs a live `Sender`, so this is backed by the
    type system and cannot be observed at runtime.
  - Guard `closed` is faithful (894-898).
  - The stuttering step is faithful.
  - Both comments are accurate: the loop re-checks after a notification. `notify_waiters` runs under the
    tail lock before `closed=true` (1553-1556), and probe `closed_recheck_after_reopen` confirms a reopen
    keeps the future pending.
- **RecvClosed** (now in `Next`)
  - The `rxAlive`, empty-slot and `closed` guards match 1252-1260.
  - It lacks the `r ∉ waiters` guard that its sibling actions have. This makes no reachable difference,
    because `closed ⇒ waiters={}` holds in the bounded runs.
- **ReceiverDrop** (comment only)
  - The guards and updates are faithful (1547-1560), including the non-wrapping `<`, which reproduces
    the code's u64 behavior at model scale.
  - New comment: "lag" is accurate. The "Closed" part is vacuous: while `next < until`, position `next`
    has already been written, so the `Closed` break (1563) cannot fire. It is a harmless overstatement.
  - "Subscribe again at tailPos without resetting slots" is accurate (937; probe and trace 10).
  - The rewrite correctly drops the old comment's wrong claims: that the channel is dead after the last
    drop, and that lagged slots hit `Closed`.
- **Next**: adding `SenderClosed` and `RecvClosed` is faithful. Both are pure stutter steps, so the set of
  behaviors is unchanged. They only matter for the `ENABLED`-based invariants.

## Concrete differences and repairs
None. One documentation-only note, not repaired: the inline citations in `ReceiverDrop`
(1550/1552/1556/1563) are 3 lines off from the actual 1547/1549/1553-1556/1560. These lines are older than
this update.

## Invariant issues recorded for later (not edited)
1. **`NoOrphanedRem` is violated** by a 17-state trace: 16 sends with no reads make the lag equal MaxPos,
   which aliases `PendingCount` to 0. This is a model-scale artifact; with u64 positions it would take
   2^64 sends. The old spec violates it too.
2. **`NoEmptyDuringClose` is violated** in 3 steps. The spec documents this as expected, and it matches a
   real window in the source (1069-1070). The old spec violates it too.
3. **`Update.cfg` has no state constraint.** `SenderClone` makes `numTx` unbounded, so TLC can never
   finish. Add `CONSTRAINT numTx <= k`.
4. **`AtTailReceive` and `PendingCount`** cannot tell "at tail" apart from "lagging by exactly MaxPos".

## Limitations (actionable)
- **No interleaving coverage.** The probes are single-threaded and deterministic. Run loom on
  `Receiver::drop` racing `subscribe`+`send` to check my argument that atomic cleanup is equivalent to
  the code's loop, which runs after the tail lock is released.
- **No liveness.** The pending and wakeup states of `Sender::closed()` are not modeled. Add a waiter
  variable and a fairness property if lost wakeups matter.
- **Small bounds only.** MC used numTx ≤ 2, 2 receivers, 2 values, Capacity 2, MaxPos ≤ 16. Larger runs
  need the full campaign this stage excludes.
- **Trace replay is a hand mapping**, not instrumented trace extraction from Rust. Values are reduced to 2
  symbols, so value-equality checks are weak.
- **Guards untestable at runtime:** the `numTx>0` guard of `SenderClosed`, and the missing `r ∉ waiters`
  guard of `RecvClosed`. Covered only by reasoning and the bounded checks.
- **Out of scope:** `WeakSender::upgrade` (behaves like `SenderClone`) and the MAX_RECEIVERS/overflow panics.
