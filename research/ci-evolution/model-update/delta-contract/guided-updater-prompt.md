You are implementing a precommitted incremental TLA+ delta contract.

Use only:

- `old-source/`, `new-source/`, `model-scope.md`;
- `original-spec/base.tla`;
- `delta-contract.json`.

The source-only contract was frozen before any candidate existed. Its decision
is `MODEL_UPDATED` and is binding. Copy its semantics exactly; do not derive new
obligations, repair unrelated pre-existing issues, or broaden the abstraction.

Edit only `spec/base.tla`. For every D-obligation, close every listed surface
and preserve every `must_preserve` item. The textual diff must stay inside
`allowed_repair_surface`. Do not add any variable, constant, action parameter,
message/result family, wrapper contract, or action outside the explicitly
allowed lists. When the contract permits a finite new field, connect its full
Init/producer/consumer/guard/invariant/crash lifecycle exactly as specified and
do not introduce a new phase or program counter.

Write `incremental-result.json`:

{
  "decision": "MODEL_UPDATED",
  "contract_obligations": ["D1"],
  "affected_model_elements": ["..."],
  "modeled_changes": [
    {"source_evidence": "...", "model_effect": "..."}
  ],
  "preserved_behavior": ["..."],
  "validation_witnesses": ["..."],
  "wrapper_migration_required": false
}

Write `incremental-report.md`. Do not run Phase 3. End with
`GUIDED_UPDATE: MODEL_UPDATED`.
