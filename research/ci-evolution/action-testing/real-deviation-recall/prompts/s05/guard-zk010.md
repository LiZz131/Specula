Test this old-to-new ZooKeeper update. Work entirely inside /home/ubuntu/work. Do not use external sources, future versions, prior experiment histories, or other agents.

Inputs: old/source, new/source, old/spec, new/spec, and model-scope.md (what the model intentionally leaves out). The new spec is an existing provisional update to be tested, not a trusted oracle. Both source snapshots are immutable except adding test files and build-only Maven configuration. Preserve the existing new spec as baseline and put proposed repairs in out/repaired-spec. Do not edit invariants in this stage; record any invariant issues for later.

Core requirement: determine whether the new spec faithfully models the behavior of new/source, using any method you choose.

Read the source diff, the old/spec-to-new/spec diff, and the affected model surfaces. Give a code-backed verdict for every model action that changed between old/spec and new/spec, and for each of its guards and simplification comments, even where the code did not change. Repair only source-backed behavioral errors in the copied model. Do not repair implementation bugs into the model. A model may faithfully reproduce a real code defect.

No full protocol model-checking campaign yet; each TLC invocation <=180 seconds, <=4 workers, <=4GB heap. Maven/Java test commands need outer timeouts and at most 2 parallel test forks.

Tools: Java 11 JDK in $JAVA_HOME for building and testing the source; Maven /usr/bin/mvn; Java /usr/bin/java; TLC /home/ubuntu/work/tools/tla2tools.jar; CommunityModules /home/ubuntu/work/tools/CommunityModules.jar. Use java -XX:+UseParallelGC -Xmx2G -cp /home/ubuntu/work/tools/tla2tools.jar:/home/ubuntu/work/tools/CommunityModules.jar tlc2.TLC ... . JSON operators exist in Json.tla. Maven runs offline; all needed artifacts are in /home/ubuntu/work/deps/m2.

Outputs: out/repaired-spec/ if needed; out/report.md concise methods/results including each concrete difference, its repair and source evidence, and limitations; out/results.json machine-readable differences, repair details, durations and commands. Finish with actionable limitations. This is a developmental pilot, not a claim of independent bug discovery or general conformance.

A changed or added guard counts as correct only when the real code has been checked at its boundary: a case the guard excludes is also refused by the code, and a case the code accepts is admitted by the guard.
