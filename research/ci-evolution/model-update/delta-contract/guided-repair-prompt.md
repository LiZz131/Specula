Repair a guided candidate against its already frozen source-only contract and
contract audit.

Use only `old-source/`, `new-source/`, `model-scope.md`,
`original-spec/base.tla`, `delta-contract.json`, the current `spec/base.tla`,
`incremental-result.json`, and `guided-audit.json`.

The contract and its allowed surface are binding. Verify the audit gap, then
make the smallest edit that closes only failed D-obligations. Do not change the
contract, derive new obligations, repair unrelated omissions, or touch any
symbol outside `allowed_repair_surface`. Do not add variables/constants/action
signatures/results/wrapper changes unless explicitly listed.

Edit only `spec/base.tla` and `incremental-result.json`. Write
`guided-repair-result.json`:

{
  "outcome": "REPAIRED | AUDIT_REJECTED",
  "failed_obligations": ["D1"],
  "changed_symbols": ["..."],
  "accepted_gap": "...",
  "rejected_gap": "...",
  "summary": "..."
}

Do not run Phase 3. End with `GUIDED_REPAIR: <outcome>`.
