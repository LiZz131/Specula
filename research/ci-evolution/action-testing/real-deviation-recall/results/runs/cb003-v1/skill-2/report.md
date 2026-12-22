# CometBFT ValidateUpdate update: does new/spec model new/source?

This is a developmental pilot. It does not claim independent bug discovery or general conformance.

## Verdict
The provisional new spec models the changed behavior faithfully. The changed `ValidateUpdate` decision, how `updateState` uses it, and the crash and replay paths that run it again all match new/source.

There is **one source-backed deviation (D1)**, and it has been repaired in `out/repaired-spec/base.tla`. It came over from old/spec, but the new code's `cur <= 0` branches make it more relevant now. Separately, four invariant issues are recorded for later; no invariant was edited.

## Source change
- Only `types/params.go` `ConsensusParams.ValidateUpdate` changed. It was rewritten as a 9-row table, and the tests and changelog were updated to match.
- Its only production caller is `internal/state/execution.go:622`. That call sits inside `updateState`, after the nil filter at :614 and `nextParams.ValidateBasic()` at :617.

## Methods
1. **Reading the code.** I traced the whole path:
   - consensus `finalizeCommit` and block sync → `ApplyBlock` → `SaveFinalizeBlockResponse` → `updateState`, which calls `Update`, then `ValidateBasic`, then `ValidateUpdate`;
   - what callers do on error (panic, or a failed handshake);
   - the handshake paths (InitChain, app-only replay, real replay, mock replay);
   - the state store and the response store.
2. **Code-to-model check of the decision (Go grid harness and TLC).**
   - `new/source/internal/state/zz_modelconf_test.go` calls the real `updateState` for cur ∈ −2..7, h ∈ 1..6, and three update shapes: no updates, updates without an Abci record, and Abci with upd ∈ −2..8. That is 780 cases.
   - For each case it records the outcome (accepted / ValidateBasic rejection / ValidateUpdate rejection), the resulting VEH, and `LastHeightConsensusParamsChanged`.
   - `out/conformance/ConfCheck.tla` evaluates the spec's own `ValidateBasicOK`, `ValidateUpdateOK`, the FinalizeBlock update-shape constraint and the accepted post-state formulas on every case.
   - **Result: 0/780 mismatches** for both the baseline and the repaired spec. The grid covers every sign and ordering relation among cur, upd and h, including equality and the zero and negative values.
   - Two controls show the check can fail: a mutant with row 6 changed to `upd < h` gives 39 mismatches, and the old-source grid compared against the new spec gives 135.
3. **Persistence check.** A Go test shows that whether the Abci record is present, including Abci with VEH = 0, survives `SaveFinalizeBlockResponse` → `LoadLastFinalizeBlockResponse`. It also confirms that loading refuses a response saved at a different height, and that the state store round-trips VEH (including −1) without validating it.
4. **InitChain probe.** `new/source/internal/consensus/zz_modelconf_test.go` runs a genesis handshake where the app's InitChain returns `Abci{VEH:-1}`. The handshake succeeds and stores VEH = −1, a record that fails `ValidateBasic`.
5. **TLC.** I ran all 45 shipped configs (all except `Trace.cfg`) on the baseline and on the repaired spec. Every run took 9.2 s or less, with 4 workers and a 2 GB heap. Exit codes and verdicts are identical, and the completed runs have identical state counts. I also ran the D1 witness configs in `out/checks/`.

## Concrete difference D1 and repair R1
- **What the model gets wrong.** The ASSUME `InitialParams ⊆ ValidParams` (and `InitialOthers ⊆ ValidOthers`) says the initial parameters always pass ValidateBasic. Source evidence:
  - `replay.go:346-353` applies `InitChainResponse.ConsensusParams` with `Update` and saves it with no `ValidateBasic` or `ValidateUpdate`;
  - only the genesis-doc parameters are validated (`genesis.go:83-87`).
- **What the code allows that the model refuses.**
  - An initial VEH below 0. ValidateUpdate treats it like 0 (rows 3 and 7, `cur <= 0`).
  - A rejection by `ValidateBasic` of an update that has no Abci record: `nextParams` inherits the negative VEH (`execution.go:616-620`).
  - The Go probe and the grid cases with cur < 0 confirm both.
- **Repair R1.** The ASSUME now only requires `InitialOthers ⊆ Others` and `InitialVEHs ⊆ VEHeights`, and the Init comment documents the InitChain override. Shipped configs are unchanged.
- **Witness.**
  - `W_NeverAbciAbsentBasicRejection` / `W_NeverRow7FromNegative` with initial VEH = −1: on the baseline the ASSUME is false (TLC exit 10); on the repaired spec the invariant is violated, which is the witness (exit 12).
  - `W_fullinv` (the MC.cfg invariants without `InstalledParamsBasicValid`, initial VEH ∈ {−1,0,1,2}) passes.

## Verdicts for every changed action
| Action | Verdict | Evidence for guards and comments |
|---|---|---|
| Init | D1, repaired | `persistedParam = activeParam` holds (genesis/handshake save). `lastParamChange = 1` relies on the InitialHeight = 1 abstraction. |
| FinalizeBlock(p, abci) | faithful | `p = NoParam ⇒ ¬abci`: updates are nil (:614). `¬abci ⇒ p.veh = active.veh`: `params.go:314-316` and the grid. Free upd when abci is present: :315. Same-height response guard: in mock replay the saved response comes back exactly (`replay.go:417-433`, `replay_stubs.go:80-82`, round-trip test). In real replay it rests on the ABCI determinism assumption. |
| SaveFinalizeBlockResponse | faithful | `store.go:568-602`. Abci presence round trip. The load-height filter matches the `SelectMockReplay` guard. |
| UpdateStateAccepted | faithful | 780/780 match. Without updates, params and lastChange are kept. With updates: `ValidateBasicOK` (:617) and `ValidateUpdateOK(cur=state.ConsensusParams, h=header.Height)` (:622). Post-state: new record, `LastHeightConsensusParamsChanged = h+1` (:630). |
| UpdateStateRejectedBasic (new) | faithful | The comment that it "masks row 2" is verified: when Abci upd < 0, ValidateBasic fails before ValidateUpdate runs. The input state is returned unchanged (asserted in the Go grid). |
| UpdateStateRejectedVE (new) | faithful | Rows 4, 6 and 8, with exact `<= h` boundaries. The spec follows the code, not the source table comment that says only a "past height" is rejected for row 6. |
| ValidateUpdateRow / ValidateBasicOK | faithful | Matches `params.go:219-261` row by row, and :188-190. Row 1's `updated == nil` case is filtered out by the caller. |
| SaveState, Crash | faithful | `pendingAbciPresent` is reset. The state store round-trips VEH. |
| AbortRejectedApply | faithful | Consensus panics (`state.go:1834-1836`), block sync panics (`reactor.go:530-533`), and a handshake error stops the node (`node/setup.go:200`). |
| ReplayAppBlock | faithful | `ExecCommitBlock` never calls `updateState`, so no parameter validation runs. |
| SelectRealReplay / SelectMockReplay | faithful | `replayBlock` → `ApplyBlock` runs ValidateUpdate again (`replay.go:505-521`). |
| SaveBlock, ApplyBlockStart, CommitApp, AppReportsOlderHeight, BeginHandshake, CompleteHandshake | faithful | Only frame variables and comment line numbers changed. |

## Invariant issues for later (not edited)
- **I1 `UnchangedVENotRejected`** is violated on both the baseline and the repaired spec.
  - The code rejects an unchanged VEH when 0 < cur ≤ h (row 6), and the new upstream test expects that ("current: 100, 100 -> 100" → error).
  - The model reproduces the code. The invariant encodes a contract expectation the code does not meet.
  - This could be a code/documentation conflict worth triaging: an app that re-sends its Abci record would halt the chain. It is not a model repair.
- **I2 `InstalledParamsBasicValid`** is false in the code because of the InitChain path (D1). With R1 and an invalid initial record it fails in the initial state (`W_fullinv_basicvalid`).
- **I3** `EnableFromDisabledNotRejected` and `ReachedEnableAttemptRejected` treat `activeParam.veh = 0` as "disabled". Since the code uses `cur <= 0`, they should probably say `<= 0` now that R1 allows negative values.
- **I4** The spec comments cite `analysis-report.md` and `invariant-evidence.json`. Neither file exists in the workspace.

## Limitations (actionable)
1. **No trace validation.** `Trace.tla` expects `../traces/*.ndjson`, and nothing in the source emits it. Next step: add an instrumented harness around `ApplyBlock` and `Handshake`, with fail points, to drive the full step-by-step check.
2. **The grid check covers the decision and its post-state, not phase sequencing.** How phases compose is argued from reading the code, not executed.
3. **Some rejection paths are not modeled.** Rejections that happen before parameter validation are abstracted away, in both old and new specs: FinalizeBlock errors, tx-result count mismatches, validator-update errors (`execution.go:245,261-268,599-603`). Consider an explicit "rejected-other" action.
4. **Fixed assumptions.** InitialHeight is fixed at 1. Real replay assumes ABCI determinism. Non-ABCI parameter fields are symbolic, so how `Update` merges sub-records is not checked.
5. **Bounded checking only.** TLC used small bounds (MaxHeight ≤ 5). There was no full campaign. Add an R1-enabled config with negative initial VEH to the regular suite once I2 and I3 are settled.
6. **Out of scope.** With a negative VEH, `VoteExtensionsEnabled` returns true (`params.go:75-83`). Vote-extension behavior is outside this model.

## Files
- `out/repaired-spec/`: copy of new/spec with only `base.tla` changed (R1).
- `out/conformance/`: `ConfCheck.tla` / `.cfg` (the model-vs-code grid check), plus the mutant control.
- `out/checks/`: the D1 witness wrapper and configs, and `runw.sh`.
- `out/runall.sh`, `out/runs/`: TLC logs and TSV summaries.
- `out/evidence/`: the grid outputs from Go (new and old source).
- Go test files added: `new/source/internal/state/zz_modelconf_test.go`, `new/source/internal/consensus/zz_modelconf_test.go`, `old/source/internal/state/zz_modelconf_test.go`.
- `out/results.json`: machine-readable version of all of the above.
