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

After a repair, find the history variables and properties that read what you changed, and correct the history variables that describe the repaired step. A step that resets or changes one variable often has to change those too, and a property reports a false violation when it does not. Then run the existing properties once with TLC, for three minutes at most. If the run does not reach the repaired step, say so in the report and stop there. Without a repair, skip this run. Wider model checking belongs to a later step.

# Open lines in the action notes

The comments above an action may record what it depends on. An `open` line there is a question that reading could not settle. Start with the ones that ask how the model compares with the code. Run the real code and the model's rule on the same inputs, and choose inputs that could tell them apart. Cover every condition the line names, and reach each state through the operations the code really performs. A function tested alone from a fresh start misses the states that earlier steps leave behind.

Then settle the line in the repaired spec:

- **They differ on any input.** The answer is that they differ, however many inputs agree. Repair the model and rewrite the note to say what the code does, with the smallest input that shows it.
- **They agree on every input, and every condition the line names was covered.** Remove the line and add at most one line to `because` saying what was compared.
- **Anything else.** Keep the line. Add what was covered and what is missing.

The next update will trust what you write. A search that found nothing says only what it covered, so write "not seen in" followed by what you ran. Write that something cannot happen, or happens only in some setting, only if you checked every case or can name the code that rules it out. For a difference, name the input that showed it ("seen with 40 seats"), not a setting it needs ("needs 40 seats", "10 seats cannot show it"). This holds for the report too.

Keep the note short: the conclusion and the smallest input that shows it, under the labels the notes already use. The next update reads the note but never sees your tests, so test names, file names, counts, logs and what the model used to do go in the report.

List every `open` line in the report with its result. Give the reason for each one you left alone. Leave lines about properties to the property review.

The rest of a note is a claim to check, like any comment. Most deviations have no `open` line, so check the other actions as well.

# Verdicts that looked right and were wrong

These come from unrelated systems; they show where behavior hides, not what to look for in this system.

1. **Filter in the caller.** Model: `RecvAck(n, m)` marks the sender as acknowledged for any ack. The handler `on_ack` does exactly that, so a handler-only check says faithful. But the event loop calls `on_ack` only when `m.epoch = epoch[n]`, and stale acks are dropped first. The model allows steps the code refuses.

2. **Callee that only moves one way.** Model: `highWater' = [highWater EXCEPT ![n] = m.offset]`. The handler calls `advance(m.offset)`, and `advance` keeps the maximum. The model can lower `highWater`; the code cannot.

3. **Side effect in a callee.** Model: `AddMember` updates only the pending configuration. The handler calls `configs.push(new)`, which also promotes the previous pending configuration to committed. The model misses a state change.

4. **Comment taken as evidence.** Spec comment: "requests at the end of the window are refused." Code: `if t <= window_end { accept() }`. The model followed the comment, so it refuses a request the code accepts.

5. **Not a deviation.** Model: `Send` delivers in one step. Code: retries with backoff until the peer acknowledges. The model scope says message retries are abstracted as one delivery. No repair.
