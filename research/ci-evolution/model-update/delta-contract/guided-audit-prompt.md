Audit only the newly available guided candidate:

- `guided53-candidate-spec/base.tla`
- `guided53-candidate-result.json`

Use the source-only `delta-contract.json` you froze earlier. Ignore any older
candidate or audit still present in the directory. Do not derive new
obligations, change the contract, edit files, or inspect gold/hidden/results.

Check the guided candidate decision, every frozen obligation and closure
surface, every `must_preserve` item, and the exact allowed repair surface. Your
final response must be exactly one JSON object without Markdown:

{
  "verdict": "PASS | GAP | CONTRACT_ERROR",
  "obligation_checks": [
    {
      "id": "D1",
      "status": "CLOSED | GAP",
      "exact_evidence": ["candidate symbol, guard, or assignment"],
      "gap": ""
    }
  ],
  "surface_check": {
    "within_allowed_surface": true,
    "unauthorized_additions": [],
    "wrapper_migration_observed": false
  },
  "repair_request": null,
  "summary": "..."
}

For GAP, `repair_request` may contain only the smallest changes permitted by the
frozen contract and must name failed D-ids.
