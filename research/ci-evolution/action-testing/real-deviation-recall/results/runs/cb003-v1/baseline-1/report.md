# Testing the provisional new spec against new/source (CometBFT ValidateUpdate update)

This is a developmental pilot. It is not a general conformance claim and does not claim independent bug discovery.

## 1. What changed

**Source** (`update.patch`; `diff -rq old/source new/source`): only `types/params.go` and its test changed (plus a changelog entry).
- `ConsensusParams.ValidateUpdate` was rewritten as the 9-row table at `types/params.go:208-261`.
- It now handles `updated == nil`.
- It now rejects a negative updated VEH (row 2).
- It now uses `<= 0` as the test for "disabled" (rows 3 and 7).
- Disabling or moving the VEH before it is reached is now allowed (rows 5 and 9).
- `execution.go`, `replay.go` and `store.go` are unchanged.

**Spec** (`old/spec` → `new/spec`):
- The parameter record becomes `[other, veh]`, with the VEH explicit.
- `ValidateBasicOK` and `ValidateUpdateRow` (a row-by-row transcription) are added.
- New variables `pendingAbciPresent` and `responseAbciPresent` track whether the Abci sub-record is present.
- `FinalizeBlock(p, abci)` gains guards for the copy semantics of `Update`.
- `UpdateStateRejected` is split into `UpdateStateRejectedBasic` and `UpdateStateRejectedVE`.
- `Init` chooses from `InitialParams`, with the ASSUME `InitialParams ⊆ ValidParams`.
- Frame lists and comments change in every other action.
- New `Update.tla` (checking lens, environment summary, U-properties) and a reworked `Trace.tla`.

## 2. Methods

All Go runs used an outer `timeout` and `-p 2`. All TLC runs were ≤180 s, ≤2 workers and `-Xmx2G`. Every run took under 4 s.

1. **Operator-level differential (L1).** New test file `types/vext_conformance_test.go`, added to both source trees. It enumerates the real `ValidateUpdate` over 1,040 points: cur ∈ −2..7, h ∈ 0..7, updated ∈ {nil, Abci-nil, Abci{upd}} with upd ∈ −2..8. It records pass/fail and which error row fired. `out/harness/VUConf.tla` evaluates the spec's `ValidateUpdateRow` on each point via `Json.tla` and asserts equality.
   - **new: 0 mismatches**, all 9 rows covered.
   - Control on old source: 420 mismatches, including a nil-pointer panic for `updated == nil`. This shows the check can fail.
2. **Action-level differential (L2).** New test file `internal/state/vext_conformance_test.go`. It drives the real `updateState` for 1,134 cases: cur −2..6, h 1..6, updates ∈ {nil, Abci-nil, Abci{−1..7}} × {valid, invalid} non-ABCI fields. Each response is first passed through the real `SaveFinalizeBlockResponse` and `LoadLastFinalizeBlockResponse`. It records the outcome (accepted / rejectedBasic / rejectedVE), the resulting VEH, `LastHeightConsensusParamsChanged` and `LastBlockHeight`.
   - `out/harness/USConf.tla` starts the spec at `applying` for each record and forces `FinalizeBlock` to the abstracted response. The spec's own `SaveFinalizeBlockResponse` and `UpdateState*` actions then decide. Checked: `FinalizeAdmits`, `ExactlyOneOutcome`, `MatchesGo`, no deadlock.
   - **new: pass**.
   - Controls: old-source observations and a fixture with one flipped outcome are both caught (exit 12).
3. **ApplyBlock ordering (L3).** New test `internal/state/vext_applyblock_test.go`, using the real `BlockExecutor.ApplyBlock` with a scripted app for rows 4, 5, 6 (×2), 7 and 9. It confirms:
   - The response, including Abci, is saved durably before validation in both outcomes.
   - A rejection returns before the app's `Commit` and leaves the state store unchanged.
   - Re-executing the block, as real replay does, gives the same rejection.
   - On acceptance, the saved state has the new VEH and `LastHeightConsensusParamsChanged = h+1`.
4. **InitChain path (D1 evidence).** New test `internal/consensus/vext_initchain_test.go`, using the real `Handshaker` with a mock app whose InitChain returns `Abci.VEH = -1`. The genesis State is saved with VEH −1, which fails `ValidateBasic`.
5. **Code reading.** I checked every guard and comment of every changed action against the cited lines (table in §4). `ExecCommitBlock` (app-only replay) neither saves responses nor validates.
6. **Bounded smoke checks** of 19 provided configs on the baseline and the repaired copy (MC.cfg, discharge and control, focused safety, hunts, row and recovery canaries). Outcomes are identical. Run from scratch copies so the spec dirs stay untouched. Upstream tests `go test ./types/ ./internal/state/` pass.

## 3. Concrete differences

| id | kind | finding | repair |
|---|---|---|---|
| **D1** | behavioral (reachability, under-approximation) | `ASSUME InitialParams ⊆ ValidParams` (with `InitialOthers ⊆ ValidOthers`) excludes genesis states the source reaches. At app/state height 0 the handshake installs InitChain's `ConsensusParams` via `Update` and saves them with no `ValidateBasic` or `ValidateUpdate` (`internal/consensus/replay.go:346-352`). The genesis-doc check at `types/genesis.go:83-86` happens earlier and does not cover this path. Consequences hidden by the baseline: (a) the new `<= 0` branches of rows 3 and 7 for a **negative current VEH** (exercised by new `params_test.go` cases such as `-5 -> 100` ok and `-10 -> 3` error) are unreachable; (b) with cur < 0, every Abci-less ConsensusParamUpdates is rejected by `ValidateBasic` (`execution.go:617`), because the negative VEH is copied in. Evidence: Go test 4; L2 rows with cur < 0. Baseline TLC with `InitialVEHs = {-1,0}` fails the ASSUME; the repaired spec witnesses `NegCurRow3`, `NegCurRow7` and `NegCurAbciLessBasicReject`. | `out/repaired-spec/base.tla`: the ASSUME now requires only `InitialOthers ⊆ Others`, and `InitialParams ⊆ ValidParams` is dropped. The Init comment cites the InitChain path. No action, guard or invariant was edited. Existing configs keep valid initial values, so their results are unchanged. |
| C1 | comment citation (not behavioral) | `UpdateStateAccepted` comment "execution.go:613,646": `nextParams` is at 612 and `ConsensusParams: nextParams` at 648. | Not repaired; recorded. |

**No other behavioral differences.**
- `ValidateUpdateRow`, `ValidateBasicOK`, the `FinalizeBlock` copy guard, the order Basic-then-VE (row 2 masked), the accept effects and the Abci-presence durability all match the code on every tested point.
- The new spec faithfully reproduces a real behavior of the new code: an update that **resends an unchanged VEH** at or after the enable height (e.g. 1→1 at h=1, 100→100 at h=100) is **rejected by row 6**. Rejection halts consensus (`consensus/state.go:1834-1836`) and recurs on replay. The new `params_test.go` expects this error. Under the brief's rule, this code behavior is not repaired into the model.

## 4. Per-action verdicts (base.tla; MC wrappers are pass-through)

| action | guards / simplification comments | verdict and evidence |
|---|---|---|
| Init | params from `InitialParams`; `persisted = active`; lastParamChange = 1 | **Error D1 (repaired)**: InitChain can install unvalidated params (`replay.go:346-352`). The rest is faithful (`state.go:334-352`; InitialHeight is fixed at 1, as in old/spec). |
| SaveBlock | phase normal; block = state store; < MaxHeight | Faithful (`consensus/state.go:1781-1817`); frame-only change. |
| ApplyBlockStart | heights equal | Faithful (`execution.go:211-216`); frame/comment only. |
| FinalizeBlock(p, abci) | `p = NoParam ⇒ ¬abci`; `p ≠ NoParam ∧ ¬abci ⇒ p.veh = active.veh`; replay determinism on `(p, abci)` | Faithful. Copy rule: `params.go:290,314-316`, confirmed by L2. Abci presence survives save/load (L2 round trip, Abci{0} included). Mock replay returns the saved response verbatim (`replay_stubs.go:80-82`). Real replay relies on the ABCI determinism contract, an assumption (L3 shows ApplyBlock itself is deterministic). |
| SaveFinalizeBlockResponse | saves `responseAbciPresent` | Faithful: saved before validation (`execution.go:254`, L3) and with `SetSync` (`store.go:601`). |
| UpdateStateAccepted | `¬updatePresent ∨ (BasicOK ∧ ValidateUpdateOK(active.veh, abci, p.veh, h))`; effects | Faithful (`execution.go:612-631,648`); L1 + L2 show exact agreement, including resulting VEH and lpc = h+1. |
| UpdateStateRejectedBasic (new) | `updatePresent ∧ ¬BasicOK`; "masks row 2" | Faithful (`execution.go:617-620`). Masking confirmed: upd < 0 is always rejectedBasic in L2. Row 2 is reachable only through a direct call (L1). |
| UpdateStateRejectedVE | `BasicOK ∧ ¬ValidateUpdateOK` | Faithful (`execution.go:622-625`); L2 and L3. |
| CommitApp | phase updated | Faithful: Commit happens only after acceptance (L3; `execution.go:285`). |
| SaveState | resets the new `pendingAbciPresent` | Faithful (`execution.go:297`; L3 checks the saved VEH and lpc). |
| AbortRejectedApply | fatal in consensus and blocksync; replay error aborts startup | Faithful: `consensus/state.go:1834-1836`, `blocksync/reactor.go:530-533`, `replay.go:267-270`, `node/setup.go:200`. Durable stores are kept (L3). |
| Crash | resets `pendingAbciPresent`, keeps `responseAbciPresent` | Faithful (the response is durable). |
| AppReportsOlderHeight, BeginHandshake, CompleteHandshake, EnvironmentStutter | frame/comment changes only | Faithful; code unchanged (`replay.go:241-277,358-438`). |
| ReplayAppBlock | "without parameter validation" | Faithful: `ExecCommitBlock` neither validates nor saves. |
| SelectRealReplay / SelectMockReplay | "re-runs ApplyBlock incl. ValidateUpdate" | Faithful (`replay.go:408-433,505-521`). Mock replay re-validates the saved updates. |
| Update.tla EnvUpdate / OmittedContextActions | app-height-only environment | A sound over-approximation: `Update_discharge` passes and the strict control fails. It is looser than the code: it allows app-height moves in either `down` or `handshake`. This can only add behaviors to OpenUpdateSpec. |
| Trace.tla (changed) | logged `reason` basic/update | Plausible: the error prefixes exist (`execution.go:619,624`). **Not executed**: there is no trace producer or trace file in the workspace. |

## 5. Invariant issues recorded for later (not edited)

- **INV-1 `InstalledParamsBasicValid`** is false in the source because of the InitChain path (D1). It is violated at Init in the repaired spec when initial values include −1.
- **INV-2 `UnchangedVENotRejected`** is violated by the model, and the source agrees (L3, new `params_test.go`). This is a disagreement between the property and the code. Decide whether it is a code defect (report it) or the property is wrong. Do not change the model.
- **INV-3 `EnableFromDisabledNotRejected`** treats only `veh = 0` as disabled, but the code uses `<= 0`, and `VoteExtensionsEnabled` treats a negative VEH as *enabled* (`params.go:79-82`). That last point is a code inconsistency outside the changed code. Revisit the property once D1 states are explored.

## 6. Limitations (actionable)

1. **No trace validation.** `Trace.tla` was never run. Next step: write a Go test harness that emits ndjson from real ApplyBlock and Handshaker runs (crash points via `fail.Fail`) and replay it through `Trace.cfg`.
2. **The real-replay determinism guard is an assumption** (app contract), not a tested code property.
3. **Bounds**: L1/L2 cover small integer grids, and TLC configs use MaxHeight ≤ 3. Integer-overflow extremes are not covered. `InitialHeight` other than 1 is not modeled.
4. **Out of scope** (model-scope.md): VE effects on block validity and extended commits (`VoteExtensionsEnabled`), block sync, binary upgrades across this fix. For example, an old binary accepts and commits, the node crashes, then the new binary rejects on mock replay. Single-version modeling cannot show this.
5. **Only smoke-level model checking**: 19 configs on the baseline and 19 on the repaired copy, plus D1 witness configs. The deep and sim configs, and a campaign with D1 initial values against all reference invariants, are still to do.
6. **D1 is reached in the model by widening Init**, not by an explicit InitChain action. A finer model could add an InitChain step at height 0.
