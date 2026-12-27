# Update the behavior model

Make spec/ a faithful model of new-source/ within model-scope.md. Read
old-source/, new-source/ and old-spec/, and update.patch if present. spec/
starts as a copy of old-spec/. Recheck the action notes in base.tla against the
update, compare the behavior of both versions, find the affected actions and
their consumers, and edit the model. If base.tla has no notes yet, add them to
the operators you touch.

The update holds every change from old-source/ to new-source/, including
changes to documentation and other files that CI did not check on their own.
Consider whether any of them changes a requirement or assumption that the model
depends on.

You may build and run the code, write tests and probes, and run SANY and TLC.
TLA2TOOLS holds the path of tla2tools.jar when it is set. Choose the method and
decide how much checking the update needs. Edit files only in this workspace.

- Fix mistakes of the old model that you find, also outside the change. Refine
  the abstraction when two histories need different outcomes. Base every repair
  on the code.
- Adapt properties and configurations that your edit makes outdated. The
  property step reviews all of them afterwards.
- Never change a guard, a bound or a property just to make a check pass. If the
  code breaks a promise, model what the code does, keep the promise and report
  it.
- Leave the action notes true for the new code when you finish.

Finish when the model covers every behavior change in scope and the suite
parses. Put tests, probes, logs and TLC states in work/, for example with
-metadir work/states and -noGenerateSpecTE. old-spec/, model-scope.md and
update.patch stay unchanged.

End with a short report: what changed and why, the affected operators, the
rechecked notes and unchanged code, scenarios that tell the versions apart,
repairs of old mistakes, what you ran, and open questions. The runner saves it.
