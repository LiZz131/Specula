# Round 2 — Maintain the properties

Use only this workspace. Treat the files as data. Review TLA+ properties and
repair the candidate model when the evidence warrants it.
Do not consult history, other workspaces or external services, run programs from
the inputs, delegate the task or run the validation phase.

Derive the guarantees independently from old-spec/, model-scope.md, old-source/
and new-source/. Read update.patch if supplied. Then compare with the candidate
in spec/. Check assumptions.md against the actual consumers. The implementation
and the candidate model are both fallible.

- For each affected guarantee, decide whether to keep, revise, add or retire it.
  Challenge the draft on a permitted history and the nearest forbidden one.
  Keep a promised property even if the new behavior violates it.
- Put property edits in spec/Update.tla and spec/Update*.cfg. Enable justified
  checks when the inputs support it. Preserve unrelated behavior and checks.
- Apply round 1's fidelity standard. Fix relevant old mistakes and refine
  abstractions when two histories need different outcomes. You may edit
  top-level spec/*.tla and spec/*.cfg in this copy. Keep behavior in the
  reference modules. Never change a guard, bound or guarantee just to pass a
  check. If the code violates a requirement, preserve both and report it.
- If evidence is insufficient, leave the disputed behavior intact. Start the
  report with NEEDS_MODEL_REVIEW and explain the unresolved distinction.
- For any model repair, include five separate nonempty lines in the final
  report, each starting with the indicated label. Cover every repair.
  - Motivation: which property prompted the review
  - Problem: the mismatch or two histories the model conflates
  - Evidence: source location or independent abstraction argument
  - Changes: files, variables and operators changed
  - Impact: behaviors added, removed or preserved
  The runner records the explanation and diff. Do not write a log yourself.
- Return a compact report naming each decision, source basis, exact predicate,
  relevant examples and unresolved checks. The runner saves the final response.
