# Testing the old→new CometBFT spec update (ValidateUpdate / ASA-2024-001)

**Verdict:** `new/spec` faithfully models `new/source` for every action that changed between `old/spec` and `new/spec`. I found **no source-backed behavioral difference**, so I propose **no repair** and did not create `out/repaired-spec/`. `new/spec` is untouched and serves as the baseline. Three invariant/comment issues are recorded below for a later stage. This is a developmental pilot, not a conformance claim.

## Source delta
`diff -rq old/source new/source` shows three changes: `types/params.go`, `types/params_test.go` and a changelog entry. The behavioral change is `ConsensusParams.ValidateUpdate` (params.go:208-261), now a 9-row decision table. Its only production caller is `updateState` (internal/state/execution.go:622). That call runs after `ValidateBasic(Update(...))` (:616-620), and the response has already been saved by then (:253-256).

## Methods
1. **Reading the code:** I reviewed the source diff, the spec diff, every changed action, guard and simplification comment, and checked each line citation against `new/source`.
2. **Grid of real `updateState` calls** (added test file `internal/state/zz_modelconf_update_test.go`). It enumerates current VEH c∈{-2,0..7}, proposed u∈{nil,-2..8}, h∈1..7, current body ∈{b0,b1}, and update body ∈{b0,b1,bBad,Block-nil}, plus a nil update: 6174 observations in total. Each row records accept/reject, reject stage (from the error prefix), resulting `{body,veh}`, `LastHeightConsensusParamsChanged`, and whether the input State was returned.
3. **Action-level check in TLC** (`out/conformance/run_new/ConfUpdateState.tla`, using an identical copy of `new/spec/base.tla`). Each observation becomes an initial state in phase `responseSaved`. The model's own `UpdateStateAccepted` / `UpdateStateRejected(stage)` actions are executed, and the successor is compared with the observation. Deadlock checking is on.
4. **Control:** the same harness on `old/source` must fail against the new model, and it does.
5. **End-to-end `ApplyBlock` test** (`zz_modelconf_applyblock_test.go`): a real BlockExecutor, store and app, run for rows 5, 6 (twice), 7 and 9 plus a negative value. Each case is followed by a second `ApplyBlock` on the same input, which emulates a real replay.
6. **Smoke runs** of all 40 non-trace configs in `new/spec`, each ≤180 s with 2 workers × 2 runs in parallel. Logs are in `out/smoke/`.

## Results
| Check | Result |
|---|---|
| New model vs new code (TLC) | **No error**: 6174/6174 observations match. Each enables exactly one model action (max outdegree 1); no deadlock. |
| New model vs old code (control) | `Conforms` violated, so the harness discriminates. 672 rows differ: `u=c` while enabled (old accept→new reject, 168); `c=0,u>h` (168), `c>h,u=0` (126), `c<0` (210) (old reject→new accept). These are exactly the classes listed in the `Update.tla` header. |
| Reject stage | u<0 is always a `basic` rejection (1008 rows; 0 are `update`-stage). Row 2 is shadowed by `ValidateBasic`, and the model gets this right. Every rejection returned the input State. |
| ApplyBlock end-to-end | PASS. Response saved before validation; on reject there is no app Commit and no state save; on accept `LastHeightConsensusParamsChanged=H+1` and the state is saved; real replay rejects again. |
| Upstream unit tests (`types`) | ok |
| Smoke runs | Safety configs: no error. Reach canaries: violated as expected (all witnesses found). `Update_discharge` passes and its canary fires. Six configs violate `ContractLegalUpdateAccepted` (see I1). `Update_sim_deep_safety` stopped at the 180 s cap with no violation (~16.5M states simulated). |

## Per-action verdicts (base.tla unless noted)
- **Init** (now `[body,veh]` with `∃v∈InitialVEHs`): faithful to genesis. `MakeGenesisState`→`ValidateAndComplete`→`ValidateBasic` (types/genesis.go:85; params.go:188-190) matches `InitialVEHs ⊆ Nat`. InitChain is not modeled (I3).
- **FinalizeBlock(p)**:
  - Guard `p∈UpdateOrNone` is faithful: nil, or non-nil with `Abci` nil/present (execution.go:614; params.go:221,314-316).
  - Guard "a saved response replays identically" is unchanged. It is an ABCI determinism assumption for real replay, and the mock app enforces it for mock replay (replay.go:417-433).
  - The body abstraction ("body after applying the non-ABCI sub-records") is sound because the replay validates against the same persisted State.
- **UpdateStateAccepted**: guard `UpdateAccepted` = nil (:614) ∨ (`ValidateBasic(Update)` :616-620 ∧ `ValidateUpdate(state.ConsensusParams, upd, header.Height)` :622-625). Effects: `ApplyParamUpdate` (params.go:289-318), `lastParamChange'=H+1` (:630), `stateHeight'=H` (:641). All faithful, with h = `pendingBlockHeight` = `header.Height`.
- **UpdateStateRejected(stage)**: the `updatePresent` guard, the stage split (basic first, then update) and the unchanged-input frame (:617-625, :279-282) are all faithful.
- **ValidateUpdateOK**: branch order is identical to rows 1-9 (params.go:221-260). Row 1's `updated==nil` branch can't be reached from `updateState`, and the model never calls it with NoParam. **VEEnabled** matches params.go:75-83 for h≥1. Both are faithful.
- **Next / MCNext / MCUpdateStateRejected(s)**: quantification only. Faithful.
- **Comment-only changes** (ApplyBlockStart, CommitApp, AbortRejectedApply, BeginHandshake, SelectRealReplay, SelectMockReplay): all citations verified. The "replayed ApplyBlock re-runs ValidateUpdate" comment is confirmed by the replay step of test 5.
- **Trace.tla** (ToParam/ToUpdate mapping, `ProposedMatchesPending`, stage parameter): structurally consistent with base. **Not executed**: no trace instrumentation exists in either source tree, and the referenced `instrumentation-spec.md` / `spec/output/*` are absent.
- **Update.tla**: adds no new behavior (only wrappers and the rely `EnvUpdate`, whose discharge check passes).

## Concrete differences and repairs
None. Every difference I observed is between the **old** code and the new model (the control), which is expected.

## Invariant issues recorded for later (not edited)
- **I1 — `ContractLegalUpdateAccepted` / `ContractLegalAbci`:** treats re-sending an unchanged enable height (u=c) as legal even after VE is enabled (c≤h).
  - The new code rejects this at row 6 (params.go:244-248), and the new upstream test expects that error ("current: 100, 100 -> 100").
  - Every counterexample in the 6 violating configs is this class, including the one in `Update_hunt_U1_enable_from_zero`.
  - The model faithfully reproduces the code. What needs deciding is whether this is a code hazard (a halt when an app echoes `Abci`) or whether the invariant reads the contract too broadly.
- **I2 — `Update.tla` header comment:** "accepts iff u≥0 ∧ ¬VEEnabled(c,h) ∧ ¬VEEnabled(u,h)" holds only for c≥0. The code accepts c<0 (e.g. c=-5, u=100). This is unreachable given `InstalledParamsBasicValid`, so it is a comment issue only.
- **I3 — `InstalledParamsBasicValid` / Init scope:** InitChain-returned params are applied with no `ValidateBasic` or `ValidateUpdate` (replay.go:346-349). This path is unmodeled; the gap predates the update.

## Actionable limitations
1. **Trace validation is untested.** Build the instrumentation the trace module expects (events `FinalizeBlock`/`UpdateStateAccepted`/`UpdateStateRejected` with `stage`, `proposedBodyValid`), then run `Trace.cfg` on real traces that include a crash and both replay modes.
2. **The grid is bounded.** It covers c∈{-2,0..7}, u∈{-2..8}, h∈1..7, and models the body only via `Block.MaxBytes`. Extend it to other `ValidateBasic` failures (Evidence/Validator) and to large int64 edge values.
3. **Consumers of `VoteExtensionsEnabled` aren't exercised in code** (reconstructLastCommit, blocksync, buildExtendedCommitInfo). `VEStatusOfDecidedHeightsPreserved` is checked only in the model.
4. **Resolve I1 before a full campaign.** Otherwise `ContractLegalUpdateAccepted` will keep masking other counterexamples. I3 needs a scope decision (model InitChain or document it).
5. **No full model-checking campaign was run.** All TLC runs were under 180 s; the deep simulation was cut off at its cap.

## Artifacts
- `out/results.json`: verdicts, experiments, commands, durations, all 40 smoke runs.
- `out/conformance/`: Go harness copies, JSON observations, TLC modules and logs.
- `out/smoke/`: the identical spec copy used for runs, the runner script, logs and a TSV.
- Added test files (sources otherwise untouched): `new/source/internal/state/zz_modelconf_{update,applyblock}_test.go`, `old/source/internal/state/zz_modelconf_update_test.go`.
