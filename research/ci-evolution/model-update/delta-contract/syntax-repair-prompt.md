Repair only the TLA+ parse or semantic-analysis errors reported in `sany.log`.

Use `delta-contract.json`, `original-spec/base.tla`, current `spec/base.tla`, and
`sany.log`. The contract, obligations, behavior, and allowed surface are
binding. Fix indentation, parentheses, LET scope, bound identifiers, or another
purely syntactic/static semantic defect without changing any guard, assignment,
action reachability, variable/constant/signature/result family, or modeled
behavior. Edit only `spec/base.tla`.

Write `syntax-repair-result.json`:

{
  "outcome": "REPAIRED | CANNOT_REPAIR_WITHOUT_SEMANTIC_CHANGE",
  "errors_addressed": ["..."],
  "changed_symbols": ["..."],
  "semantic_change": false,
  "summary": "..."
}

Do not run Phase 3. End with `SYNTAX_REPAIR: <outcome>`.
