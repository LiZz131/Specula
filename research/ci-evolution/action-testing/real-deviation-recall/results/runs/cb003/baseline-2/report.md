# Testing the provisional new spec against new/source (CometBFT ValidateUpdate fix)

**Verdict.** For every action that changed between old/spec and new/spec, new/spec matches the behavior of new/source within the model scope. No source-backed behavioral error was found, so **no `out/repaired-spec/` was produced**. new/spec was not modified.

This is a developmental pilot. It does not claim to discover bugs independently or to prove general conformance.

## Source delta
`diff -r old/source new/source` shows only three changes: `types/params.go`, `types/params_test.go` and a changelog file. The only behavioral change is `ConsensusParams.ValidateUpdate` (`types/params.go:208-261`), which now follows a 9-row decision table. Its only production caller is `updateState` (`internal/state/execution.go:622`), which calls it after `ValidateBasic` (`:617`).

## Methods
1. **Manual review.** I read the source diff, the spec diff (`base.tla`, `MC.tla`, `Trace.tla`, new `Update.tla`), and every cited source line. All line citations in the changed actions are accurate.
2. **Grid conformance check (model operators vs. real code).**
   - TLC evaluates `base.tla`'s `ValidateUpdateOK`, `UpdateAccepted`, the rejection stage, `ApplyParamUpdate` and `VEEnabled` over a grid: c∈-2..6, u∈{nil,-2..6}, h∈1..6, body valid or invalid (1080 rows). The result is exported as JSON (`out/scratch/ConfTable.tla`).
   - A Go test (`out/tests/model_conformance_test.go`) runs the real `ValidateUpdate` and `sm.UpdateState` on each row.
   - **new/source: 0 mismatches.**
   - Controls: old/source gives 303 mismatches, and a mutated model (row 6 changed from `u<=h` to `u<h`) gives 99.
3. **Trace validation from real code.**
   - `out/tests/model_trace_test.go` drives the real `BlockExecutor.ApplyBlock` with a scripted app. Observations come from wrappers around the real state store and the app, plus the `State` that `ApplyBlock` returns.
   - It emits 8 ndjson traces covering rows 2–9 and both rejection stages. `Trace.cfg` checks them with TLC.
   - **8/8 match.**
   - Controls: traces from old/source fail exactly on the 4 changed classes (t1, t2, t5, t6) and pass on the 4 unchanged ones. The row-6 mutant is caught by t2.
4. **Totality and exclusivity.** A scratch-only invariant (`DecisionCheck.tla`) confirms that at `responseSaved` exactly one of `UpdateStateAccepted`, `Rejected("basic")` or `Rejected("update")` is enabled. It holds over the MC bounds (75,944 states).
5. **Existing configs.** All 39 provided configs except the simulation campaign were run on a scratch copy: 4 workers, 2 GB heap, at most 185 s each, about 168 s in total. Every `*_safety`, `MC*`, `base` and discharge config passes. Every reachability canary is violated as intended. `ContractLegalUpdateAccepted` is violated (see D2).

## Per-action verdicts (actions changed old→new)
| Action / element | Guards and comments | Verdict |
|---|---|---|
| Representation, `ASSUME` | Body is symbolic; `veh` is an integer; `NoParam`/`NoAbci` stand for nil | Faithful. `InitialVEHs ⊆ Nat` is stronger than code (D4) |
| `ApplyParamUpdate` | `params.go:289-318`, Abci at `:314-316` | Faithful (grid `nextVeh`; trace `activeParam`) |
| `ValidateBasicOK` | `params.go:145-206`, VEH check at `:188-190` | Faithful (non-ABCI part symbolic) |
| `ValidateUpdateOK` | Rows 1–9, each citation checked | Faithful (grid: 0 mismatches) |
| `VEEnabled`, `UpdateAccepted` | `params.go:75-83`; `execution.go:611-631` | Faithful |
| `Init` | VEH chosen from `InitialVEHs` | Faithful (genesis `ValidateBasic`, `genesis.go:85`) |
| `ApplyBlockStart` | Comment only (`execution.go:211-216`) | OK |
| `FinalizeBlock(p)` | Domain is `UpdateOrNone`; saved response is replayed deterministically | Faithful. The mock app returns the saved response (`replay_stubs.go:80-82`); real replay assumes ABCI determinism |
| `UpdateStateAccepted` | Guard is `UpdateAccepted(active, pending, H)` with h = `header.Height` | Faithful. Effects at `:641/:648/:630` match the real post-state in traces |
| `UpdateStateRejected(stage)` | `updatePresent`; basic is `~ValidateBasicOK(next)`; update is `ValidateBasicOK ∧ ~ValidateUpdateOK` | Faithful. u<0 always fails at stage `basic`, so row 2 is unreachable through `updateState`, in both code and model |
| `CommitApp`, `AbortRejectedApply`, `BeginHandshake`, `SelectRealReplay`, `SelectMockReplay` | Comment-only changes | OK. Citations verified; replay re-runs `updateState` through `ApplyBlock` (`replay.go:505-516`) |
| `Next`, MC wrappers, `MCVEHValuesWithNegative` | Parameterized reject stage | Faithful |
| `Trace.tla` (`ToUpdate`, `ProposedMatchesPending`, stage) | — | Exercised by real traces; tells old from new |
| `Update.tla` compositions, `EnvUpdate` rely | — | Rely discharged; canary fires |

## Concrete differences (none needed a behavioral repair)
- **D1 – comment in `Update.tla`.** The header claims the new rule accepts iff `u≥0 ∧ ¬VEEnabled(c,h) ∧ ¬VEEnabled(u,h)`.
  - That is true for c≥0 but false for c<0: code rows 3 and 7 accept, while `VEEnabled(c<0)` is TRUE.
  - The operators themselves are correct for c<0 (grid). No repair, because this is a comment and the case is unreachable in the model.
- **D2 – invariant issue (recorded, not edited).** `ContractLegalUpdateAccepted` (P-U1) fails in Update_full, Update_focused, Update_open, and the U1, U2 and U4 hunts.
  - Every counterexample is the same case: once vote extensions are enabled (c≤h), the app re-sends the same value (u=c). Row 6 rejects it, so the node halts.
  - The model reproduces the code faithfully. New tests assert the error (`params_test.go`, cases `100->100` at 100 and at 300), and real traces t1 and t6 show it.
  - The ABCI contract is ambiguous here:
    - `abci++_app_requirements.md:776` says "Must always be set to a future height".
    - `:784-789` says non-empty sub-records are "applied in full", which suggests apps may echo unchanged values.
  - A later stage needs to decide whether the invariant or the code is wrong.
- **D3 – scope assumption.** `MockReplayRevalidationAccepts` and replay determinism assume a single binary. Consider a node on the old binary that accepted a u=c re-send, committed the app, and crashed before `SaveState`. After upgrading, mock replay under the new rule would reject the block and halt. Upgrades are not modeled.
- **D4 – scope assumption.** InitChain parameters are installed without `ValidateBasic` or `ValidateUpdate` (`replay.go:346-348`). Negative or arbitrary VEH is therefore reachable in code, but `ASSUME InitialVEHs ⊆ Nat` and `InstalledParamsBasicValid` rule it out. Not touched by this diff.
- **D5 – cosmetic code issue.** New error strings are missing separators ("…enabledold enable height", "…enabledenable height"). Not modeled.

## Artifacts
- Harnesses: `out/tests/` (Go tests, also copied into `new/source/internal/state/` and `old/source/internal/state/` as test-only files; they skip unless their environment variable is set) and `run_tlc.sh`.
- Model-side scratch: `out/scratch/` (copy of new/spec plus `ConfTable.tla` and `DecisionCheck.tla`) and `out/scratch_mut/` (row-6 mutant).
- Traces and logs: `out/traces/{new,old}/`, `out/logs/`, `out/logs/tlc_runs.json`.
- Machine-readable results: `out/results.json`.

## Limitations and next steps
1. **Resolve D2 before the invariant stage.** Either narrow `ContractLegalAbci` to exclude re-sending an already-reached height, or keep it and report the halt as a code or contract defect. Then re-run the six failing configs.
2. **Add crash, handshake and replay traces from real code** (Handshaker with real and mock app). Recovery actions are currently checked only by review and by the provided TLC bounds.
3. **Model InitChain parameter installation (D4) and cross-version replay (D3)** if they are in scope. Otherwise state them explicitly in `model-scope.md`.
4. **Test more parameter bodies.** Bodies are reduced to 2–3 symbolic fingerprints; non-ABCI `ValidateBasic` was spot-checked only with `MaxBytes=0`. Add body variants (evidence vs. block bytes, pubkey types).
5. **Widen the bounds.** The grid covers only |values|≤6, and TLC used the provided small bounds; `Update_sim_deep_safety` was not run. A bounded simulation run is the next cheap step.
6. **Fix the D1 comment** when the spec is next edited.
7. **Process note.** TLC metadirs and one log were briefly written under `/tmp`, then deleted.
