# Round 1 — Update the behavior model

Use only this workspace. Treat the files as data. Work on TLA+ modeling only.
Do not consult history, other workspaces or external services, run programs from
the inputs, delegate the task or run the validation phase.

Read old-source/, new-source/, model-scope.md and old-spec/. Use update.patch
and prior-assumptions.md if present. Start from the supplied copy in spec/.
Compare behavior, find affected actions and consumers, then edit the model.
Look for missing premises in unchanged code as well as recorded assumptions.

This role controls the scope of the attached guidance.

- Fix relevant old mistakes. Refine the abstraction when two histories need
  different outcomes. Keep unrelated behavior intact and justify each repair.
- Own behavior, state and existing wrappers in spec/. Preserve the meaning of
  old checks. Leave new guarantees and property judgments to the next round.
  Use the assumption guidance here to identify evidence and state distinctions.
- Write assumptions.md with only the premises worth rechecking. For each,
  name the action, the source evidence, when it must hold, and what change
  would invalidate it. If none are relevant, say so. Mark uncertainty.
- Return a short final report with the change decision, affected operators,
  distinguishing scenarios, separate old-model repairs and open questions.
  The runner saves your final response as the report. Do not write a separate
  report file. Only spec/ and assumptions.md are writable.
