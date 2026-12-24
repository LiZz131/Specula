# Compare the updated model with the code

Inputs are old-source/, new-source/, old-spec/, model-scope.md (what the model
leaves out on purpose) and, if present, update.patch. The model in spec/ is a
provisional update to be tested, not a trusted oracle.

Determine whether spec/ faithfully models the behavior of new-source/, using any
method you choose. You may build and run the code, add tests to the source
trees, and run SANY and TLC. TLA2TOOLS holds the path of tla2tools.jar when it
is set. Edit files only in this workspace.

- Read the source diff, the difference between old-spec/ and spec/, and the
  affected model surfaces. Give a code-backed verdict for every model action
  that changed, and for each of its guards and simplification comments, even
  where the code did not change.
- Repair behavioral errors directly in spec/. Base every repair on the code.
  If the code itself has a defect, the model reproduces it. List such a defect
  in the report with the test that shows it.
- Adapt the properties and configurations that a repair makes outdated. Never
  change a guard, a bound or a property just to make a check pass.

Finish when every changed action has a verdict and every repair has been
checked against the code. Put tests, probes, logs and TLC states in work/, for
example with -metadir work/states and -noGenerateSpecTE. old-spec/,
model-scope.md and update.patch stay unchanged.

End with a short report: the method, each concrete difference with its repair
and evidence, the result of every open line in the action notes, and what
remains unchecked. The runner saves it.
