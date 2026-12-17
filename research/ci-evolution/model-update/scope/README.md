# Scope V5

Use the [complete update prompt](update-prompt.txt) with the [four inputs](../README.md) in a fresh directory. The [standalone skill](tla-update-scope/SKILL.md) contains the same editing guidance for use with another task description. Use one form at a time.

## Review an edit

1. Follow each changed condition through its callers. Check a path that takes the change and a nearby path that bypasses it.
2. Follow the effect to every action that implements or consumes it. Include actions that inline a shared helper.
3. Start with a vote, reply or other fact already present. Apply the change and try to consume the old fact without fresh input. Repeat after recovery if the fact is durable.
4. Inspect the reported obligations in `incremental-report.md`, the decision in `incremental-result.json` and the model diff. A changed identity can invalidate a fact even when its stored value is unchanged.

## Comparison

For the direct baseline A, use the portion of the complete prompt before the heading `# Incremental update by behavioral difference`. For V5, use the whole file. Run each independently twice on each of the same 15 updates. Score the designated behavior separately from the original automated checks and the SANY parse result. Keep the scoring material out of the editing workspace.

| Method | Target behavior per round | Original checks per round | SANY over both rounds | Mean seconds per update |
|---|---:|---:|---:|---:|
| A | 10/15 | 7/15 | 30/30 | 119 |
| V5 | 12/15 | 6/15 | 30/30 | 279 |

[Recorded results](astra-comparison.csv) give counts per round and pooled rows marked `all`. These updates were used during prompt development and all required edits. The gain is specific to selected behaviors. The original checks moved in the opposite direction. Neither measure establishes equivalence of the entire model.
