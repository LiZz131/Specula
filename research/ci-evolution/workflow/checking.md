# Round 3 — Check the updated model

Use only this workspace. Check the candidate in spec/ against the supplied properties. Focus on the behavior affected by the update and its interactions. Use old-spec/, model-scope.md, update.patch if present, and the two source revisions as read-only context. Do not execute the implementation. Put any additional files in work/. Preserve the behavior and obligations.

## Acceptance

Before checking, briefly name the key scenarios and relevant properties. Add new scenarios as you go. For a state scenario, require evidence that TLC returned a value for every relevant invariant in the same matching state. A false result counts as evaluated and violated. A configured name, a match alone, or results from different visits cannot establish this. Report any gaps. Assess temporal obligations separately.

Account for all supplied properties. Group those with the same evidence. Cite the run IDs, bounds, restrictions and whether the search was sampled or exhaustive. Verify counterexamples from the model's original initialization and transitions with the stated bounds. Separate model violations from confirmed implementation behavior. Stop when the intended checks are covered or the budget expires.

This round has a ten-minute wall limit. Start the final report with CHECKED or NEEDS_REVIEW on its own line. Use NEEDS_REVIEW for an unresolved violation, an unchecked obligation, unsupported evidence or a remaining scenario gap. A completed bounded search only speaks for that scope.

## Tools

Use ./tlc for every run. Read TOOLS.md. Use ./tlc --report for the evidence table and cite it directly. Use --watch to substantiate state scenarios. Choose the search strategy. A short simulation from Init can give quick feedback. If a violation stops a run, save the trace, then check the remaining properties separately. If a scenario is missing, consider the bounds or guide the action order. Include search and validation of any intermediate state in the budget.
