# Reviewing assumptions behind properties

Use [review-assumptions](review-assumptions/SKILL.md) with an old property, the prior code and model, the update and the current behavior model. If a maintenance note is available, check its claims against the actual callers. Find the first point at which the property must hold. Compare two nearby histories and check that the proposed predicate admits the legal one.

## OpenRaft 004

A role check for `LeaderVoteCommitted` stops applying when a node becomes a candidate. The node can still hold its old leader object. Check the [prior definition](../blind-incremental-bugs/blind-incremental-v0/case-004/.specula-output/spec/base.tla), the [updated model](../inv-e2e/results/v2/case-004/r1/output/spec/base.tla) and the [recorded steps](../inv-e2e/analysis/epoch-1/evidence/case-004/v2/P-LVNS-MC.steps.txt). At step 10 the term changes, the role becomes Candidate and the current vote is uncommitted.

To reproduce the state, start in `research/ci-evolution` with `TLA2TOOLS` set to the absolute path of a local `tla2tools.jar`.

```sh
spec=inv-e2e/results/v2/case-004/r1/output/spec
evidence=inv-e2e/analysis/epoch-1/evidence/case-004/v2
work=$(mktemp -d)
cp "$spec/base.tla" "$spec/MC.tla" "$spec/Update.tla" \
   "$evidence/Probe004.tla" "$evidence/P-LVNS-MC.cfg" "$work/"
(cd "$work" && java -Xmx1g -cp "$TLA2TOOLS" tlc2.TLC -workers 1 -config P-LVNS-MC.cfg Probe004.tla)
```

Expect TLC to report a violation of `ProbeLeaderVoteNotSuperseded` and exit with code 12. The [probe](../inv-e2e/analysis/epoch-1/evidence/case-004/v2/Probe004.tla) tests an internal state condition. The model omits the handler call itself, so this witness alone does not establish a user-visible defect.

## Review comparison

For each attempt, name the old property, hold the new behavior model fixed and ask for up to three additional step predicates. Check the candidate on the witness and on allowed histories. Withhold the probe and scores until the review ends.

[Six recorded attempts](openraft-004.json) used the same case without a previous maintenance note. P0 used the original task. P3 clarified the restriction on new TLA+ `ASSUME` declarations and added the review procedure. The old-object check passed in 0/3 and 3/3 attempts respectively. Each bit in `owner`, `votes` and `joint` records a pass for the object check, election eligibility and both together. This comparison concerns one named property. It leaves automatic selection of properties open.
