---
name: spec-code-faithfulness
description: Judging whether a TLA+ model action, guard, or simplification comment faithfully matches source code, for example after a code update. Use before giving any "faithful" or "deviates" verdict.
---

# What a "faithful" verdict needs

A verdict that an action is faithful is a claim about everything the code does for that step, not about one function. It holds only when the evidence covers all the code that decides what the step allows and what it changes:

- what runs before the handler: dispatch, filters, early returns, and checks in callers that drop or reshape the input;
- the handler itself;
- what the functions it calls change, including state they update only conditionally or only in one direction;
- the exact boundary of each guard: equal values, empty collections, first and last positions, zero or disabled settings.

Comments, function names, test names, and the old spec are claims to check, not evidence. A deviation is real in both directions: the model allows a step the code refuses, or the code allows a step the model refuses.

A deviation is not real when the model faithfully reproduces a code defect, or when the difference is an abstraction declared in the model scope.

# Verdicts that looked right and were wrong

These come from unrelated systems; they show where behavior hides, not what to look for in this system.

1. **Filter in the caller.** Model: `RecvAck(n, m)` marks the sender as acknowledged for any ack. The handler `on_ack` does exactly that, so a handler-only check says faithful. But the event loop calls `on_ack` only when `m.epoch = epoch[n]`, and stale acks are dropped first. The model allows steps the code refuses.

2. **Callee that only moves one way.** Model: `highWater' = [highWater EXCEPT ![n] = m.offset]`. The handler calls `advance(m.offset)`, and `advance` keeps the maximum. The model can lower `highWater`; the code cannot.

3. **Side effect in a callee.** Model: `AddMember` updates only the pending configuration. The handler calls `configs.push(new)`, which also promotes the previous pending configuration to committed. The model misses a state change.

4. **Comment taken as evidence.** Spec comment: "requests at the end of the window are refused." Code: `if t <= window_end { accept() }`. The model followed the comment, so it refuses a request the code accepts.

5. **Not a deviation.** Model: `Send` delivers in one step. Code: retries with backoff until the peer acknowledges. The model scope says message retries are abstracted as one delivery. No repair.
