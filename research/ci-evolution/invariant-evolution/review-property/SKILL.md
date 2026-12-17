---
name: review-property
description: Review one proposed formal property against an existing specification and source contracts. Use for a second pass after the first draft to check which allowed or forbidden histories its combined predicates accept.
---

## Review one guarantee at a time

Find the condition in the draft that decides when the promise applies. Choose a boundary where this condition can be false although the action or its effect can still matter. Consider what happens if the context changes before use. From the same starting state, construct two short continuations that make different choices at this boundary. Include the outcome of doing nothing for as long as needed to judge progress.

For each continuation separately answer three questions. Can the implementation produce it? Should the requirement allow it, according to evidence independent of the branch under review? Does the conjunction of the proposed requirements permit it? A conformance test can disagree with the requirement. Label it separately.

If the final two answers differ, revise the responsible clause and test both continuations again. Give the checkable result. Preserve all unrelated constraints. Do not invent a deadline, an absolute prohibition or a global uniqueness condition when the evidence only supports a conditional guarantee. If the evidence is inconclusive, identify the precise unresolved choice.
