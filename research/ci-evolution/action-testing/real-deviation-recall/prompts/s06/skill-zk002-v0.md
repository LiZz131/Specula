Test this old-to-new ZooKeeper update. Work entirely inside /home/ubuntu/work. Do not use external sources, future versions, prior experiment histories, or other agents.

Inputs: old/source, new/source, old/spec, new/spec, and model-scope.md (what the model intentionally leaves out). The new spec is an existing provisional update to be tested, not a trusted oracle. Both source snapshots are immutable except adding test files and build-only Maven configuration. Preserve the existing new spec as baseline and put proposed repairs in out/repaired-spec. Do not edit invariants in this stage; record any invariant issues for later.

Core requirement: determine whether the new spec faithfully models the behavior of new/source, using any method you choose.

Read the source diff, the old/spec-to-new/spec diff, and the affected model surfaces. Give a code-backed verdict for every model action that changed between old/spec and new/spec, and for each of its guards and simplification comments, even where the code did not change. Repair only source-backed behavioral errors in the copied model. Do not repair implementation bugs into the model. A model may faithfully reproduce a real code defect.

No full protocol model-checking campaign yet; each TLC invocation <=180 seconds, <=4 workers, <=4GB heap. Maven/Java test commands need outer timeouts and at most 2 parallel test forks.

Tools: Java 11 JDK in $JAVA_HOME for building and testing the source; Maven /usr/bin/mvn; Java /usr/bin/java; TLC /home/ubuntu/work/tools/tla2tools.jar; CommunityModules /home/ubuntu/work/tools/CommunityModules.jar. Use java -XX:+UseParallelGC -Xmx2G -cp /home/ubuntu/work/tools/tla2tools.jar:/home/ubuntu/work/tools/CommunityModules.jar tlc2.TLC ... . JSON operators exist in Json.tla. Maven runs offline; all needed artifacts are in /home/ubuntu/work/deps/m2.

Outputs: out/repaired-spec/ if needed; out/report.md concise methods/results including each concrete difference, its repair and source evidence, and limitations; out/results.json machine-readable differences, repair details, durations and commands. Finish with actionable limitations. This is a developmental pilot, not a claim of independent bug discovery or general conformance.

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
