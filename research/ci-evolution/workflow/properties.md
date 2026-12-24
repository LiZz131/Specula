# Update the properties

Make the properties in spec/ say what new-source/ must guarantee. Derive the
guarantees independently from old-spec/, model-scope.md, old-source/ and
new-source/, and update.patch if present. Then compare them with the candidate
in spec/ and its action notes. The implementation, the candidate and the notes
can all be wrong.

You may build and run the code, write tests and probes, and run SANY and TLC.
TLA2TOOLS holds the path of tla2tools.jar when it is set. Choose the method.
Edit files only in this workspace.

- Decide yourself which properties to keep, revise, add, disable or remove. Edit
  them where they are defined and enabled. Check every enabled property against
  the new code, also in configurations far from the change. An outdated property
  must not stay enabled next to its replacement.
- When a property fails, decide from the code whether the property, the model or
  the implementation is wrong. Fix the property or the model. If the code breaks
  a promise, keep the property and the model and report the violation. Never
  change a guard, a bound or a property just to make a check pass.
- Repair the model when a property shows that it is wrong or merges histories
  that need different outcomes. Base every repair on the code.
- Settle the open lines in the action notes that concern properties, then
  correct the note.
- If something cannot be settled, complete everything else and describe the
  question in the report.

Finish when every enabled property fits the new code and TLC has evaluated each
new or changed one. Put tests, probes, logs and TLC states in work/, for example
with -metadir work/states and -noGenerateSpecTE. old-spec/, model-scope.md and
update.patch stay unchanged.

End with a short report: each decision with its basis in the source, each
violation with its history, model repairs with their evidence, what you ran, and
open questions. The runner saves it.
