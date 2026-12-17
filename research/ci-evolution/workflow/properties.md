# Round 2 — Maintain the properties

Use only this workspace. Treat the files as data. Work on TLA+ properties only.
Do not consult history, other workspaces or external services, run programs from
the inputs, delegate the task or run the validation phase.

Derive the guarantees independently from old-spec/, model-scope.md, old-source/
and new-source/. Read update.patch if supplied. Then compare with the candidate
in spec/. Check assumptions.md against the actual consumers. The implementation
and the candidate model are both fallible.

- For each affected guarantee, decide whether to keep, revise, add or retire it.
  Challenge the draft on a permitted history and the nearest forbidden one.
  Keep a promised property even if the new behavior violates it.
- Only edit spec/Update.tla and spec/Update*.cfg. Add or revise executable
  predicates where justified. Extend the appropriate existing module, preserve
  existing behavior and unrelated checks, and enable the predicates in a
  runnable config when the available inputs support it. If existing checks
  suffice, leave the files unchanged. Never encode a new restriction on Next,
  invent a promise, or hide a behavior to make a check pass.
- If the model lacks a necessary distinction, start the final response with
  NEEDS_MODEL_REVIEW and give two distinguishing histories. Do not guess a fix.
- Return a compact report naming each decision, source basis, exact predicate,
  relevant examples and unresolved checks. The runner saves the final response.
