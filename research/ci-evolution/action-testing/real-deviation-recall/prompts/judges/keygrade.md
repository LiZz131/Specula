You are building the answer key for an experiment. Work entirely inside /home/ubuntu/work. Do not use external sources.

An agent wrote a provisional TLA+ spec (provisional/) for a source update. Verified check items (checks.json) describe what a correct updated model must do: for kind "behavior", a source-level execution and whether the updated model must allow or forbid it; for kind "unchanged", what must stay the same. Each check's "grading" field says how to grade a model against it. evidence/<check number>/ holds the TLC probe modules and configurations that demonstrated the check on the old model and on a reference model (a probe EXTENDS the model unchanged and scripts the steps of the execution).

Inputs: case/ (old-source/ and new-source/: the relevant source files; spec/: the old model; update.patch; model-scope.md), provisional/ (the spec under test), checks.json, evidence/. TLC: java -XX:+UseParallelGC -Xmx4G -cp /home/ubuntu/work/tools/tla2tools.jar:/home/ubuntu/work/tools/CommunityModules.jar tlc2.TLC ... (each invocation <=300 s, <=4 workers). Put scratch files under scratch/.

For every check, decide whether the provisional spec satisfies it:
- behavior: map the execution onto the provisional spec, adapting the probes to its variables and actions, and check with TLC whether it allows or forbids the execution. If the provisional spec abstracts the execution differently, say exactly how; if that abstraction loses the behavior the check is about, the check fails; if the check genuinely does not apply, say not-applicable and why.
- unchanged: compare provisional/ with case/spec/. For each behavioral change (not properties, comments or configurations), decide from the new source whether the new code has that behavior. The check fails if a change removes a behavior the new code still has or adds one it lacks.

Base every verdict on a TLC result or, where TLC cannot decide it, on a precise reading of both the spec and the source. Do not repair the provisional spec.

Write out/grades.json:
{"<check id>": {"result": "allowed|forbidden|not-applicable|other", "pass": true|false|null,
                "tlc": "<commands and the result lines that decide it>",
                "location": "<provisional spec file:lines responsible, if it fails>",
                "deviation": "<if it fails: Model: what the provisional spec does. Code: what the new code does, with file:line. Trigger: the shortest execution that shows the difference.>",
                "notes": "<anything a reviewer must know>"}}
and out/notes.md with any decision that was not obvious.
