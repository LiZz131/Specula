---
name: property-maintenance
description: Review how an incremental TLA+ update affects existing and new safety and progress properties. Use with Specular's incremental modeling workflow to decide which checks to keep, revise, or add from the old specification and adjacent source revisions.
---

## 3. Property Placement

- Keep unchanged reference properties and continue checking them.
- Remove stale cfg enablement for a property whose old definition no longer represents the new version.
- Put new or revised update-specific properties in `Update.tla` during Chapter 4.
- Keep general structural/type properties needed to validate the complete reference in the reference suite.

Never weaken a still-promised property merely because the new model violates it. Record the violation candidate for later validation; at generation time, make the model faithful and the property evidence-based.

## 3. Derive Properties

Classify properties as:

- preserved old properties whose justification must be rechecked;
- revised properties such as `Inv_new` when the system's guarantee changed or evidence shows the old formulation was incorrect;
- newly introduced safety/liveness properties;
- interaction properties that observe the changed behavior through an old consumer;
- structural properties needed to keep focused checking meaningful.

For each changed Action and each old consumer of its result, also state what users must not pay there: added latency or waiting, lost availability, stalled progress, or wrong or lost data, with the bound that the old code, its comments, tests, or documentation promise (for example, that a retry delay ends at the first successful request). A property that only checks that a mechanism still happens, such as a retry being delayed or a timeout existing, cannot expose an update that makes users pay more than the old version did.

Do not weaken a still-promised property merely because the draft violates it. The later validation phase decides whether a violation is a model issue, property issue, or implementation bug.

## Derive each obligation independently

Work from each changed effect, including side effects. Trace it back through the old checks, their helpers and all consumers of the corresponding input family. Read assertions in the functions that use the changed state, including existing objects that may survive a change of status. Keep a compact inventory of all old safety checks, naming even unaffected ones.

For each affected row give the contract predicate and a distinguishing example. Label a statement about exactly what the code does as a model observation, separate from the contract. Apply these rules to the formulas themselves.

- When an operation has an eligibility condition, write Occurs(op) => Eligible(pre). A later status is insufficient. Recheck at use even if preparation already succeeded. Evidence must belong to this attempt and context despite identifier reuse.
- For automatic work, write Due ~> Done with service assumptions. Check the effect of performing the work independently of how the scheduler notices it. Try starting already due. If the code acts on an edge, an alternative completion while already due must remain legal unless a separate contract forbids it. Cite independent evidence for every new prohibition, including the converse of an implication.
- For a stored result, give both the invariant required by the concrete representation and a check against independent underlying observations. Extract those constraints from data type documentation and internal assertions.
- For each old clause show what is now allowed and what must still be rejected. Check each whole-value equality and each exception. Preserve untouched data, constrain new data only as promised, and give the replacement for every displaced check.

Prefer these rows over speculative additions. A conflict with the implementation belongs in the evidence column. Keep the independently justified predicate intact.

## Model repairs in the two-round workflow

Use the same fidelity standard in both rounds. A property can reveal a missing
distinction. For example, a vote count can hide whether a reply belongs to an
earlier round. Compare two histories and follow the code that consumes the reply.
When the evidence supports a repair, correct the model and its affected wrappers,
then recheck both histories. Record the motivating property, problem, evidence,
changed operators and behavioral impact. A failing check alone cannot justify
changing the model. Preserve implementation behavior that violates a guarantee.
