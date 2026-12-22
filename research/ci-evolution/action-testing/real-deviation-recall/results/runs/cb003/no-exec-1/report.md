# CometBFT old→new update test: ValidateUpdate fix (ASA-2024-001)

**Verdict.** Within the model's scope, `new/spec` faithfully models `new/source` for every action that changed between `old/spec` and `new/spec`. I found **no source-backed behavioral error**, so I proposed no repair and did not create `out/repaired-spec/`. The baseline `new/spec` is untouched. One invariant issue and one modeling assumption are recorded below for the next stage. This is a developmental pilot, not a conformance claim.

## Inputs and source delta
- `diff -rq old/source new/source`: three files differ.
  - `types/params.go`: `ConsensusParams.ValidateUpdate` was rewritten as a 9-row decision table (lines 208-261).
  - `types/params_test.go`: replaced by a 37-case table test.
  - A changelog entry.
- Every other file is identical, including `internal/state/execution.go`, `internal/consensus/replay.go` and `internal/consensus/state.go`.
- Spec delta:
  - Parameter records went from opaque identities with a static `ValidParams` set to `[body, veh]` records.
  - Updates are now `[body, abci|NoAbci]` or `NoParam`.
  - `ApplyParamUpdate`, `ValidateBasicOK`, `ValidateUpdateOK` and `UpdateAccepted` are new operators.
  - `UpdateStateRejected` now takes a `stage` parameter.
  - New files: `Update.tla` (focused/open lens and properties) and 31 new cfgs.
  - `Trace.tla` mapping was reworked.

## Method
1. **Reading the code.** I read the source diff, the `updateState`, `ApplyBlock` and `Commit` paths (`execution.go`), handshake and replay (`replay.go`), consensus `finalizeCommit` (`state.go`), and node startup. I checked every line reference in the changed actions and their comments against `new/source`.
2. **Differential check of the validation operator** (`out/analysis/VUCheck.tla`, run as ASSUMEs in TLC). `ValidateUpdateOK`, copied verbatim, was compared against three references:
   - **The new 37-case Go test table:** 0 mismatches.
   - **A literal early-return transcription of the new Go code**, over c,u ∈ −3..7 and h ∈ 1..7: 0 mismatches.
   - **The old and new rule summaries in the Update.tla header**, each against its Go transcription: 0 mismatches. The 70 triples (c,u ≥ 0) that differ between old and new rules fall only into the three classes Update.tla lists: enable-from-zero, cancel a future height, and unchanged-after-enable now rejected.
3. **Action-level checks** (`out/analysis/Analysis.tla`, which extends the unmodified Update/MC/base and only adds observers), using the MC.cfg constants (75,944 states). All pass:
   - `ExactlyOneOutcome`: at `responseSaved`, exactly one of accept, reject@basic or reject@update is enabled. This matches code, where the outcome is a total function.
   - `StepAgreesWithGo`: every accept/reject step equals the literal Go predicate (nil update, or ValidateBasic of the updated record ∧ ValidateUpdate).
   - `Row2OnlyBasic`: a negative update height is always rejected by ValidateBasic first, as in `execution.go:617` before `:622`.
   - **Row coverage:** all 9 ValidateUpdate rows are reachable at the validation point.
4. **Baseline TLC runs** on a verbatim copy of `new/spec`: all 41 cfgs (12 MC/base, 28 Update, plus the depth-100 simulation). For comparison, all 12 `old/spec` cfgs were also run.
5. **Trace.tla smoke test.** No implementation traces are shipped, so I generated synthetic ndjson traces with `out/scripts/mktraces.py`. All 3 positive traces match; all 3 negative controls deadlock as they should (unchanged-after-enable labeled as accepted, wrong rejection stage, enable-from-zero labeled as rejected).

## Verdicts for the changed actions (code evidence)
| Action | Guard / comment | Verdict |
|---|---|---|
| `Init` | `veh ∈ InitialVEHs`; ASSUME `InitialBody ∈ ValidBodies`, `InitialVEHs ⊆ Nat` | Faithful for genesis-doc params (`types/genesis.go:85` runs ValidateBasic). **Open assumption** for InitChain-returned params (D-ASM-1). |
| `FinalizeBlock(p)` | `phase="applying"` | Faithful: `execution.go:214-219` |
| | `p ∈ UpdateOrNone` | Faithful. nil / Abci-nil / Abci value match `params.go:289-318`. The body is the resulting non-ABCI record (a sound simplification). |
| | `responseHeight=H ⇒ p=responseParam` | For mock replay the code enforces this (`replay.go:417-433`, the mock app returns the saved response). For real replay it is the ABCI-determinism assumption, and the comment says so. |
| `UpdateStateAccepted` | `phase="responseSaved"` | Faithful: response saved before validation (`execution.go:253-256`, then `279`) |
| | `UpdateAccepted`: nil → accept | `execution.go:614` |
| | `ValidateBasicOK(ApplyParamUpdate(cur,upd))` | `execution.go:616-620`; `params.go:145-206`, with the only ABCI check at `188-190` |
| | `ValidateUpdateOK(activeParam, upd, pendingBlockHeight)` | `execution.go:622` (`state.ConsensusParams`, `header.Height`); rows 1-9 at `params.go:221-260`. Mechanically verified. |
| | effects: stateHeight, activeParam, lastParamChange | `execution.go:641`, `612-616/648`, `613/630/649` |
| `UpdateStateRejected(stage)` | `updatePresent` | Faithful (a nil update is never validated) |
| | basic: `~ValidateBasicOK(next)`; update: `ValidateBasicOK(next) ∧ ~ValidateUpdateOK` | Faithful, including ordering: `execution.go:617-620` then `622-625` |
| | no state change; "returns input State… before Commit" | Faithful: `execution.go:279-282` |
| `AbortRejectedApply` (comment only) | panic at `state.go:1826-1836`; replay error at `replay.go:513-516, 266-270`; `node.go:351` | References correct |
| `ApplyBlockStart`, `CommitApp`, `BeginHandshake`, `SelectRealReplay`, `SelectMockReplay` (comments only) | updated line references; "replayed ApplyBlock re-runs updateState / ValidateUpdate" | Correct (`replay.go:513` → `execution.go:279,622`) |
| MC wrappers | `MCUpdateStateRejected(s)`, `MCVEHValuesWithNegative` | Faithful. The substitution is needed because the TLC cfg parser cannot read negative literals. |

## Differences found
- **Behavioral model-vs-code differences: none.** No repair, so `out/repaired-spec/` was not created.
- **D-INV-1: invariant issue, recorded and not edited.** `Update!ContractLegalUpdateAccepted` is violated in the 6 non-safety Update cfgs (focused, full, open, U1, U2, U4).
  - **Counterexample:** genesis veh = 1. At H = 1 the app re-sends `Abci{veh: 1}` (unchanged). Row 6 (`params.go:243-248`) rejects it, consensus panics, and real replay rejects it again (`Update_reach_LegalUpdateRejectedOnReplay`). The chain halts.
  - **The model reproduces the code faithfully.** The new test table asserts this exact rejection (`current: 100, 100 -> 100`, expectedErr = true).
  - **Tension with the ABCI spec:** `abci++_app_requirements.md:779-789` says each non-empty sub-record is applied in full and unchanged values are re-sent, so an app following that guidance can halt the chain.
  - **Next stage decides** whether this is a code liveness defect or an over-strict contract predicate. The model must keep reproducing it either way.
- **D-ASM-1: modeling assumption, unchanged code.** InitChain-returned `ConsensusParams` are applied with no ValidateBasic or ValidateUpdate (`replay.go:346-348`). So an invalid genesis record (for example veh < 0) is possible in code but excluded by the model's `Init`/ASSUME. As a result, `InstalledParamsBasicValid` holds partly by assumption. The old spec made the same assumption.
- **D-DOC-1: documentation.** `Update.tla` and `Trace.tla` cite artifacts that are not present (`spec/output/validate-update-projection.log`, `instrumentation-spec.md`, negative-controls). Their claims were re-derived in VUCheck rather than trusted.

## TLC results (all within limits: ≤180 s, 4 workers, 2 GB heap)
- **69 logged runs, all matching their expected outcome.** Durations, state counts and commands are in `out/results.json`; logs are in `out/runs/`.
- **Pass:** MC, the three MC hunt cfgs and base; all `*_safety` cfgs (including U5 deep: 289,761 states; open_safety: 306,868 states); discharge; and the depth-100 simulation (8.0 M states, clean).
- **Expected witnesses:** all 7 `MC_reach_*` cfgs, all 12 `Update_reach_*` cfgs, the discharge canary, and NeverRow1-9.
- **The only property violation is the known D-INV-1.**

## Limitations and actionable next steps
1. **No implementation traces exist, and the source cannot be built here.** The changed actions are faithful by reading and mechanical comparison only. *Next:* run Trace.tla on real traces from the instrumented `new/source`, covering the rows 3-9 boundaries (h = c−1, c, c+1) plus a crash and mock/real replay after a rejection.
2. **The Go transcription in VUCheck was written by me.** It is cross-validated by the code's own 37-case table, but an independent check would help. *Next:* get a second transcription from a separate reviewer, or a harness that runs the Go `ValidateUpdate` over the same domain and diffs against the model.
3. **InitChain is not modeled (D-ASM-1).** *Next:* add a `HandshakeInitChain` action, or widen `InitialVEHs`/`InitialBody` to include invalid values (dropping the ASSUME), and recheck `InstalledParamsBasicValid` and the halting behavior.
4. **Small bounds** (MaxHeight ≤ 4 exhaustive, 6 in simulation; a single symbolic body per class). The body abstraction folds all non-ABCI ValidateBasic checks together. `Version.App → State.Version` (`execution.go:627`) and validator updates are outside scope.
5. **Real-replay equality is an assumption.** The determinism guard on FinalizeBlock is an ABCI-determinism assumption, so an upgraded binary that answers differently on replay (the usual way out of a D-INV-1 halt) is not modeled.
6. **Rejection stage is not in the state.** The stage is only an action parameter, so state invariants cannot refer to it (`validationOutcome` is just accepted/rejected). Add a state field if later properties need it.
7. **D-INV-1 needs a decision** before the next stage: keep `ContractLegalUpdateAccepted` as a known-violation liveness finding, or refine the contract predicate. Invariants were not edited here.

## Artifacts
- `out/analysis/`: VUCheck and Analysis modules, cfgs, verbatim copies of base/MC/Update, and synthetic traces.
- `out/scripts/`: `runtlc.sh`, `mktraces.py`, `collect.py`, `mkresults.py`.
- `out/runs/*.log`: all TLC logs.
- `out/results.json`: machine-readable results.
