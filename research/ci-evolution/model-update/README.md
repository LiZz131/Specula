# Updating a reference model

Both methods start with the same four inputs.

```text
old-source/      implementation represented by the prior model
new-source/      implementation after the change
spec/base.tla    working copy of the prior reference model
model-scope.md   scope and abstraction policy for this update
```

Use [Scope V5](scope/) for a single editing pass. Use [Delta contract v5.3](delta-contract/) to separate the initial decision from the edit and audit. Their version numbers refer to independent experiments.

Choose one of three outcomes. For `MODEL_UPDATED`, inspect the edited model and its explanation. For `NO_MODEL_CHANGE` or `NEEDS_FULL_REMODEL`, compare `spec/base.tla` byte for byte with the original and inspect the reason given. Run parsing and behavioral checks separately.

The recorded prompts use a fixed scope. They leave unrelated old discrepancies for separate review. If a maintenance task also asks for repairs to old abstractions, record those repairs separately and make that policy explicit before comparing results.
