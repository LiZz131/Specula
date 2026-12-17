# Delta contract v5.3

Freeze the expected behavior change before anyone sees a proposed edit. This makes it possible to distinguish a missed obligation in the edit from an incorrect plan.

## Run one update

1. Prepare the [common inputs](../README.md). Copy the untouched model to `original-spec/base.tla`. Keep that copy fixed throughout the evaluation.
2. Give the [planning prompt](delta-contract-prompt.md) the two source trees, original model and scope. Save `delta-contract.json` and `delta-contract.md`. Stop without editing unless the decision is `MODEL_UPDATED`.
3. Give a separate editor the [update prompt](guided-updater-prompt.md) and frozen contract. Parse the resulting `spec/base.tla` with SANY. If parsing fails, save the diagnostics as `sany.log`, allow one [syntax repair](syntax-repair-prompt.md) and parse again. Stop on persistent errors.
4. Copy the candidate model and result into the planning workspace as `guided53-candidate-spec/base.tla` and `guided53-candidate-result.json`. Resume the planner with the [audit prompt](guided-audit-prompt.md). Record the verdict.
5. On `GAP`, give the editor the verdict as `guided-audit.json` and allow one [repair](guided-repair-prompt.md). Parse again, refresh the two candidate files and repeat the audit. Record a remaining gap or `CONTRACT_ERROR` separately. Validate passing edits against independent behavioral checks.

## Historical comparison

[Paired results](update-cases.csv) cover the 15 updates requiring a local edit. Each row represents one pair of runs. Sum the true values in each column.

| Column | Meaning | Passes |
|---|---|---:|
| `basic_pass` | Direct update, final assessment | 8/15 |
| `v53_raw_oracle_pass` | Contract workflow, original automated checks | 7/15 |
| `v53_pass` | Contract workflow, after adjudication | 14/15 |

To recover the direct prompt, take the first 50 lines of the [scope prompt](../scope/update-prompt.txt), ending with “smallest semantically complete change.” The adjudication materially affects the result. The contract method also contributed to reference construction for part of the corpus, limiting the independence of this comparison.
