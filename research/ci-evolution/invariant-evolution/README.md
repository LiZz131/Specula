# Invariant evolution

Use [property-maintenance](property-maintenance/SKILL.md) to decide which safety or progress obligations to keep, revise, add or remove. Check when eligibility must hold, whether evidence belongs to the current attempt and whether a whole-value equality excludes a legal change.

Use [review-property](review-property/SKILL.md) separately on a proposed clause. From the same initial state, contrast two continuations. Compare what the implementation can do, what the requirement allows and what the combined predicates accept. Keep the source evidence for each decision.

## Compare first-pass decisions

1. Place the old specification in `old/spec/`, the source revisions in `old/source/` and `new/source/`, and their diff in `update.patch`. Set aside the scoring criteria and old decisions.
2. In [task.txt](task.txt), replace `{{SKILL}}` with the body of the first-pass skill, excluding the YAML header and the later section headed `Model repairs in the two-round workflow`. For the baseline use only the material before the heading `Derive each obligation independently`. Use a fresh workspace for each decision.
3. Score each previously selected obligation independently. Require an explicit predicate or checkable condition. Count a case as complete when every selected obligation passes. Keep subsequent review separate from this score.

| Updates | Baseline | V4 |
|---|---:|---:|
| 3 etcd transitions, existing rubric | 9/12 | 8/12 |
| 8 other transitions, retrospective criteria | 8/16 | 13/16 |
| Cases passing all selected checks | 3/11 | 5/11 |

In the [paired counts](paired.json), the first bit is the baseline and the second is V4. Six checks improved and two regressed. The 17/28 to 21/28 comparison pools two rubrics and includes development cases. It measures the first decision only. The separate review skill was tried on individual drafts.

## Related implementations

- [Concrete state and transition evidence](../etcd-v0-v3/agent-runs/inv-evidence/out/report.md)
- [Judgment experiments](../etcd-v0-v3/inv-ablation/) and [requirement evidence](../etcd-v0-v3/inv-evidence-ledger/)
- [End-to-end incremental experiments](../inv-e2e/)
