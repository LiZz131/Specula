---
name: tla-update-scope
description: Determine the scope of an incremental TLA+ reference model update from two source revisions, an existing model and a declared abstraction boundary. Use for the model-editing phase that produces a brief update report before separate validation.
---

# Incremental update by behavioral difference

Before editing, put at most three short obligations in the required report. Each must say what observable transition changes, under exactly which input conditions, and what nearby transition stays unchanged. After editing, append the relevant operator names and a distinguishing scenario. Use source evidence. Do not write tests.

1. Find the exact change region. For every changed decision compare the effective path predicates in BOTH versions, including enclosing branches and earlier exits. Find the weakest condition under which their effects differ. Subtract cases the old code already handled the same way. Separate alternative callers that bypass the change from common logic. Preserve the old model outside the changed region, including pre-existing approximations. Report independent discrepancies separately.

2. Project both versions. A cause can be hidden even though its effect on existing state is visible. For a fixed modeled input, collect the possible visible outcomes across all concrete cases it represents. If the set changes, implement the complete new set for that input. Check every possible branch, including old fallbacks. Each required outcome must remain possible and every allowed outcome must be justified. Never leave a shortcut that can still grant a forbidden result. When a distinction is deliberately hidden, use constrained nondeterminism at the decision that observes it. Preserve payload meanings and units across variants. Follow newly relevant data back to its producer and through later use. Representational details, timing and alternative schedules already subsumed by the same behavior union add no new transition.

3. Locate the effective event. Show how an ordinary execution without optional paths exhibits the effect, and separately check any special path. Never put a general effect solely in an optional shortcut or earlier preparatory action. Inspect dispatch through Next. If an existing semantic action is disconnected or inert, implement and connect it when the existing state suffices.

4. Challenge the edit with history. Assume previous work has already accumulated enough evidence to enable its consumer. Execute the proposed transition, then the unchanged consumer WITHOUT any fresh input. Repeat through recovery for durable data. Does evidence still belong to the same context? A future input guard cannot protect evidence already collected. If source atomicity, validity checks or keys are abstracted away, invalidate or isolate stale abstract evidence even when the concrete storage was not erased. Never mask a real implementation effect. Check all helper side effects, dependent outputs and invariants.

Keep the patch local and the model finite. Prefer existing operators and data shapes. Model separate occurrences when repeated inputs otherwise erase independent observations. Avoid inventing an additional lifecycle. Keep the report concise.

## Two editing paths share one action

Source change. A photo editor used to clamp exposure to the range −2 through 2 for both slider adjustments and saved presets. The slider now allows −3 through 3. Applying a preset still uses the old limits.

Mapping and assumptions. The model represents both paths with SetExposure(source, value). The action previously ignored source because both paths produced identical results.

Update. Choose the clamp bounds inside SetExposure based on source. Expand the allowed range of stored exposure values in TypeOK. Keep preset loading and the undo action unchanged. Requesting 3 through the slider should store 3 and applying a preset containing 3 should store 2.

## One helper affects two invoice actions

Source change. An invoicing application calls postCredit(amount) for both returned goods and courtesy credits. The helper used to subtract the full amount from the outstanding balance. It now caps the deduction at the outstanding balance and records any excess as customer credit.

Mapping and assumptions. The model inlines the subtraction in AcceptReturn and GrantCourtesyCredit. It already tracks customer credit because customers can spend it on later invoices.

Update. Revise both actions to deduct Min(amount, balance) and add the remainder to customer credit. Remove customer credit from each action's UNCHANGED list. Preserve the separate eligibility checks and the action that spends credit. For either path, posting 12 against a balance of 9 should leave a zero balance and add 3 to customer credit.

## A receiving change breaks a picking assumption

Source change. A stockroom now splits incoming shipments across bins when the first bin fills. The picking routine still checks only the first matching bin.

Mapping and assumptions. The model stores total stock per item. Pick tests that total against the requested quantity. This matched the implementation while each item occupied at most one bin.

Update. Where the scope permits this local refinement, track quantities by bin and represent the order used to find the first match. Update Receive to distribute stock and Pick to test and debit only the first matching bin. Keep the total-stock reporting rule by summing quantities across bins. A request for 5 should fail when the first bin holds 3 and the second holds 4.

## Check the proposed expressions against the obligations

Apply two pencil-and-paper checks to risky edits. Show one concise finding for each applicable check in the report.

- Flip each condition. If the source delta requires several facts together, negate each fact individually while keeping the others fixed where feasible. Evaluate the original and proposed action on each such boundary. Wherever the source delta vanishes the original model must keep its behavior. Account for each condition in the final expression, or name the exact model guard or abstraction equivalence that makes it redundant.
- Replace a value by its meaning. For a context change, pair every carried fact with the key that made it valid. Include separate volatile, durable and auxiliary copies. Start with a positive fact for the old key. Evaluate the actual next-use predicate after the change and after restoring from storage. If unchanged bytes now appear to authorize something under the new key, that is a new effect of this transition. Fix its projected post-state or isolate the stale fact. Check every allowed branch on the affected input, even one that reuses old logic.
