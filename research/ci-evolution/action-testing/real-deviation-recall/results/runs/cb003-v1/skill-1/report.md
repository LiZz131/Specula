# CometBFT ValidateUpdate update: does the new spec match new/source?

**Verdict:** For every changed action I checked, the provisional new spec (`new/spec`, kept as the baseline) matches the behavior of `new/source`. I found **no source-backed behavioral deviation**, so I made **no repair** and did **not create `out/repaired-spec/`**. There are three findings for later work (one invariant issue, one assumption gap, one coverage gap). They are listed under "Findings" below. This is a developmental pilot: it is not a claim of general conformance or of independent bug discovery.

## Update under test
- Source diff (`update.patch`): `types/params.go` `ConsensusParams.ValidateUpdate` is rewritten as a 9-row decision table (ASA-2024-001). `params_test.go` is updated to match. No other Go file changed.
- Behavioral changes in the code:
  - The old early return "unchanged value ⇒ accept" is gone.
  - Enabling vote extensions from disabled (cur ≤ 0, upd > h) is now accepted (row 7).
  - A pending future enable height may be disabled or moved while cur > h (rows 5 and 9).
  - Any upd ≤ h with upd > 0 is rejected (row 6), even when upd equals the current value.
  - Negative upd is rejected (row 2).
- Spec diff: parameter records became `[other, veh]`. `ValidateUpdateRow` transcribes the code table. `FinalizeBlock` gains an Abci-presence argument. `responseAbciPresent` and `pendingAbciPresent` are new state. `UpdateStateRejected` is split into `…RejectedBasic` and `…RejectedVE`. `Init` now draws from a set `InitialParams`. Update.tla adds a focused lens, an environment discharge, and update properties.

## Methods
1. **Code reading along the whole path:**
   - Caller filters: `execution.go:614` (nil updates skip all validation), the order ValidateBasic (:617) then ValidateUpdate (:622), and the receiver, which is the *input* `state.ConsensusParams`.
   - Callee effects: `Update` (params.go:289-318) copies VEH only when `Abci != nil`.
   - Consumers: `consensus/state.go:1834` and `blocksync/reactor.go:530` panic on error; `replay.go:268`/`node/setup.go:200` abort startup.
   - Replay re-entry: `replay.go:399-433` and `replayBlock`→`ApplyBlock`; `ExecCommitBlock` never validates.
   - Response persistence: `store.go:526-601`.
2. **Go probe** (an added test file only, `out/conformance/zz_specconf_test.go`, copied into `new/source/internal/state/`):
   - It calls the real `updateState` (through the existing `sm.UpdateState` test alias) over a grid: cur ∈ −1..7, h ∈ 1..7, update shape ∈ {nil, no-Abci, Abci, Abci with invalid non-ABCI fields}, upd ∈ −1..8.
   - Result: 1,386 outcomes (accepted / basic / update error, resulting VEH, LastHeightConsensusParamsChanged), saved in `out/conformance/updatestate.json`.
   - A second test checks that a saved `ABCIResponsesInfo` keeps nil/empty updates, Abci presence and VEH through Marshal/Unmarshal. Mock replay depends on this.
3. **TLC code-vs-model harness** (`out/conformance/tla/Conf.tla`):
   - For each Go row it starts from height h−1 and runs the spec's own `FinalizeBlock(p,a)` → `SaveFinalizeBlockResponse` → `UpdateState*` actions.
   - It checks that every terminal state matches the code's outcome and post-state (invariant `Agrees`).
   - Deadlock checking catches the case where the model *refuses* a step the code takes.
   - Result: 1,386 initial states, no error.
4. **Mutation controls:** the same harness on mutated copies of base.tla. (1) Row 6 `upd <= h` changed to `upd < h`: caught (row 5). (2) The old-code "unchanged ⇒ accept" rule: caught (row 159). The harness can fail.
5. **The existing baseline configs, all re-run** (`out/runs/baseline`). Every run took ≤ 8.1 s with 4 workers and 2 GB heap.
   - All safety configs pass.
   - All `NeverReached*` canaries are violated, as designed, so the witnesses exist. Rows 1 and 3-9 are reachable; row 2 is correctly unreachable because ValidateBasic masks it.
   - The configs that enable `UnchangedVENotRejected` violate it (see Finding 1).
6. **Upstream test:** `go test -p 2 -run 'TestConsensusParamsUpdate_VoteExtensionsEnableHeight|TestConsensusParamsValidation' ./types/` passes.

## Verdicts per changed action (and its guards and comments)
| Action | Verdict | Evidence |
|---|---|---|
| `ValidateUpdateRow` / `ValidateUpdateOK` | Faithful, all 9 rows and boundaries (equal values, 0, negative cur, nil Abci) | params.go:219-261; harness on 1,386 rows; mutants caught |
| `ValidateBasicOK` (veh ≥ 0 plus symbolic `ValidOthers`) | Faithful | params.go:145-205; harness rows `badabci` and upd = −1 |
| `Init` (`activeParam ∈ InitialParams`, `persisted = active`, `lastParamChange = 1`) | Faithful *under the declared abstraction*. The comment "Genesis parameters pass ValidateBasic" is incomplete: see Finding 2 | state.go:315-352, genesis.go:85, replay.go:346-352 |
| `FinalizeBlock(p, abci)`: guard `p = NoParam ⇒ ¬abci` | Faithful | `ConsensusParamUpdates == nil` has no Abci |
| guard `p ≠ NoParam ∧ ¬abci ⇒ p.veh = activeParam.veh` | Faithful | params.go:290, 314-316; harness `noabci` rows |
| guard: replay at a height with a saved response ⇒ same p and abci | Mock replay: faithful, because the code feeds back the saved response and the round trip is lossless (Go test). Real replay: rests on the ABCI determinism assumption, unchanged from the old spec | replay.go:417-433; store.go:568-601 |
| `updatePresent' = (p ≠ NoParam)` | Faithful | execution.go:614 |
| `SaveFinalizeBlockResponse` (also saves `responseAbciPresent`) | Faithful. The last response is always saved, whatever `DiscardABCIResponses` says | store.go:590-601 |
| `UpdateStateAccepted` (no-update branch; Basic ∧ VE branch; `activeParam'`; `lastParamChange' = h+1`) | Faithful. The receiver is the pre-update `activeParam`, as in the code (`state.ConsensusParams`, not `nextParams`) | execution.go:611-652; harness |
| `UpdateStateRejectedBasic` (new; masks row 2) | Faithful. ValidateBasic runs first, so negative upd always gives "basic" | execution.go:617-620; harness: 63 `abci`→basic rows, all upd = −1 |
| `UpdateStateRejectedVE` (new) | Faithful. Input state returned unchanged | execution.go:622-625; harness |
| `SaveState`, `AbortRejectedApply`, `Crash` (reset `pendingAbciPresent`, which is volatile) | Faithful. AbortRejectedApply's new comment (consensus panic, blocksync panic, handshake abort) is checked | consensus/state.go:1834-1836; blocksync/reactor.go:530-533; replay.go:268-271; node/setup.go:200 |
| `ReplayAppBlock` comment "without parameter validation" | Correct | execution.go ExecCommitBlock (FinalizeBlock + Commit only) |
| `SelectRealReplay` / `SelectMockReplay` comment "re-running ValidateUpdate" | Correct | replay.go:414, 432 → replayBlock → ApplyBlock → updateState |
| `BeginHandshake`, `CommitApp`, `SaveBlock`, `ApplyBlockStart`, `CompleteHandshake`, `AppReportsOlderHeight` | Changes are frame or comment only. No behavioral change; the cited lines exist. Not re-audited beyond that | — |
| MC.tla wrappers; Update.tla `EnvUpdate` (omitted context) | Faithful projection. `DischargeContext` passes; the strict control fails as expected | Update_discharge*.cfg |

## Findings (no model repair)
1. **Invariant issue: `UnchangedVENotRejected`.** It is violated in Update_focused, _full, _open, _hunt_unchanged, _hunt_unchanged_from_disabled and _sim_unchanged.
   - Counterexample: cur = 1, Abci present, upd = 1, h = 1 ⇒ row 6 rejection.
   - The model **faithfully reproduces the new code**. When cur = upd ≤ h (row 6) the update is rejected. New `params_test.go` cases `{100,100,100,true}` and `{300,100,100,true}` assert exactly this.
   - Consequence: an app that re-sends its unchanged ABCI params after the enable height makes consensus panic. The halt recurs on every replay (witness: `Update_reach_halt_persists`).
   - The ABCI spec text says "once set … its value must not be changed", so re-sending the same value is arguably compliant. This may be a code defect or a deliberate tightening. Do **not** repair it into the model. Decide later whether the invariant should be dropped, reworded as a documented hazard, or kept as an expected-violation canary.
2. **Assumption gap at genesis: `ASSUME InitialParams ⊆ ValidParams` and `InstalledParamsBasicValid`.**
   - The code applies InitChain's `ConsensusParams` with `Update` only, with no ValidateBasic and no ValidateUpdate (replay.go:346-352), so it *can* install a record that fails ValidateBasic (for example, a negative VEH).
   - The model folds the first handshake into `Init` and cannot express this. The old spec had the same abstraction.
   - `ValidateUpdateRow` uses `cur <= 0` exactly as the code does, so the decision stays faithful even for cur = −1 (checked by the harness).
   - Record for the invariant stage, and say in model-scope.md that InitChain parameter updates are abstracted.
3. **Coverage gap: `Trace.tla` was not exercised.** No trace logs or instrumentation exist in this workspace.

Comment-table remarks in the code (not model errors): the row-2 message says "must be positive" but 0 is accepted; table row 6 says "past height" but the code rejects past *or current*. The model follows the code in both places.

## Limitations (actionable)
- The harness covers `updateState` in isolation for one block, with cur ∈ −1..7, h ≤ 7, upd ≤ 8. Multi-block, crash and replay interleavings rely on reading the code plus the bounded baseline TLC runs (MaxHeight ≤ 3), not on code execution. Next step: add a replay-level Go probe that drives `Handshaker.ReplayBlocks` with a mock app across the crash points (the `fail.Fail` sites).
- `validateValidatorUpdates`, tx-result length checks and `validateBlock` failures are other ApplyBlock rejection paths. They are outside the model, as before. Rejection can therefore come from causes the model cannot observe.
- Real-replay determinism (the same response from the real app) is an assumption, not enforced by code.
- The VEH effects on consensus beyond ApplyBlock (extended-commit storage at consensus/state.go:1786, `VoteExtensionsEnabled`) are out of scope. That is where an accepted VEH change would actually take effect.
- `InitialHeight` is fixed at 1 and non-ABCI fields stay symbolic, as in the old spec.
- No full protocol model-checking campaign was run. Every TLC run stayed within 180 s, 4 workers and 2 GB.
