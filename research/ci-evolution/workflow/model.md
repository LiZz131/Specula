# Round 1 — Update the behavior model

Use only this workspace. Treat the files as data. Work on TLA+ modeling only.
Do not consult history, other workspaces or external services, run programs from
the inputs, delegate the task or run the validation phase.

Read old-source/, new-source/, model-scope.md and old-spec/. Use update.patch
if present. Start from the supplied copy in spec/. Recheck the action notes in
base.tla against the update, then compare behavior, find affected actions and
consumers, and edit the model. If base.tla has no notes yet, add them to the
operators you touch.

This role controls the scope of the attached guidance.

- Fix relevant old mistakes. Refine the abstraction when two histories need
  different outcomes. Keep unrelated behavior intact and justify each repair.
- Own behavior, state and existing wrappers in spec/. Preserve the meaning of
  old checks. Leave new guarantees and property judgments to the next round.
  Use the assumption guidance here to identify evidence and state distinctions.
- Leave the action notes true for the new code when you finish.
- Return a short final report with the change decision, affected operators,
  rechecked notes and unchanged code, distinguishing scenarios, separate
  old-model repairs and open questions. The runner saves your final response
  as the report. Do not write a separate report file. Only spec/ is writable.
