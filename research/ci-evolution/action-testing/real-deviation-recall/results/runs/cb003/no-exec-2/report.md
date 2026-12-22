# CometBFT old→new update: does the new spec match new/source?

## Verdict
For the changed behavior, `new/spec` matches `new/source`. I found **no source-backed behavioral difference**, so I made **no repair** and did not create `out/repaired-spec/`. `new/spec` and `old/spec` are unchanged; see the note under Methods about TLC files. There are four invariant issues for a later stage, listed below. This is a bounded developmental pilot: it is not a conformance proof, and it does not claim to have discovered a bug.

## Source delta
`diff -r old/source new/source` matches `update.patch`. The only behavioral change is `ConsensusParams.ValidateUpdate` in `types/params.go:208-261`, which adds a nil-safe guard and rules for 9 rows; the remaining changes are the tests and a changelog entry. With c = current enable height, u = proposed, h = `header.Height`:
- **Newly accepted:** first enablement (c=0, u>h) and cancelling a future height (c>h, u=0).
- **Newly rejected:** re-sending an unchanged height that has already been reached (u=c, c≤h, c≠0).

The only caller is `internal/state/execution.go:622`. It runs after `ValidateBasic` on the updated record (`:616-620`).

## Methods
1. **Diffs.** I read both diffs and the surrounding unchanged code: `execution.go` `ApplyBlock`/`updateState`; `params.go` `Update`, `ValidateBasic` and `VoteExtensionsEnabled`; `replay.go` real and mock replay; `replay_stubs.go`; `store.go`; `consensus/state.go:1782-1835`; `genesis.go`; `state.go:334-352`; `node.go:351`. I checked every source line reference in the changed model text.
2. **Oracle check** (`out/checks/ValidateUpdateOracle.tla`, using an unmodified copy of `new/spec/base.tla`). TLC evaluates these as ASSUMEs:
   - (a) all 37 cases in the new `params_test.go` table agree with `ValidateUpdateOK`;
   - (b) the 9 old-tree test cases agree with a transliteration of the old code;
   - (c) the closed form in the `Update.tla` header, `u≥0 ∧ ¬VEEnabled(c,h) ∧ ¬VEEnabled(u,h)`, holds over c∈0..9, u∈-3..9, h∈1..9;
   - (d) the set where the old and new rules disagree is exactly the three classes the header claims;
   - (e) the `basic`/`update` stage split of `UpdateStateRejected` exactly partitions ¬`UpdateAccepted`.

   Canary: the old rule fails 7 of the new cases, so the check can detect a difference. Everything passes.
3. **TLC on every config.** I ran all old and new configs, each within 180 s, 4 workers and 2 GB heap. Wrapper: `out/scripts/runtlc.sh`.
4. **Trace smoke test.** I wrote synthetic ndjson traces with `out/scripts/gen_traces.py`, a Python transliteration of the code that is independent of the TLA+ model:
   - three positive traces (row 7 accept, then row 6 reject; real replay rejecting again; mock replay re-validating a row 5 cancel) all matched;
   - two negative controls (an implementation following the old rule; the wrong rejection stage) were rejected by TLC with a deadlock.

Note: the first runs let TLC write 58 `*_TTrace_*` files into `new/spec` and `old/spec`. I deleted exactly those files (file counts are back to 45 and 16) and then added `-noGenerateSpecTE`.

## Verdicts on the changed model surface
| Item | Verdict and code evidence |
|---|---|
| Representation change (opaque `Params` → `[body, veh]`; updates `[body, abci∣NoAbci]`∣`NoParam`) | Needed: acceptance now depends on (c, u, h), which a static `ValidParams` set cannot express. Treating `body` as the resulting non-ABCI record is a sound over-approximation, because replay re-applies the saved response to the same persisted record. |
| `ValidateUpdateOK` (rows 1–9) | Matches `params.go:219-261` row for row and passes all 37 unit cases. |
| `ValidateBasicOK` | `body∈ValidBodies ∧ veh≥0` abstracts `params.go:145-206`; the ABCI check is at `:188-190`. |
| `ApplyParamUpdate` | Matches `params.go:289-318`; a nil Abci keeps the old height (`:314-316`). |
| `VEEnabled` | Matches `params.go:75-83` for h≥1. The code panics for h<1, but every use passes h≥1. |
| `Init` (∃ v∈`InitialVEHs`, `InitialVEHs`⊆Nat) | Correct: genesis runs `ValidateBasic` (`genesis.go:85`), and `LastHeightConsensusParamsChanged`=InitialHeight (`state.go:349`). The InitChain override is not modeled; see Limitations. |
| `FinalizeBlock(p)` guard `p∈UpdateOrNone` | Covers a nil update, a nil Abci, and any enable height, including negative ones in MC. |
| `FinalizeBlock` determinism guard and comment | Correct: the mock app returns the saved response (`replay.go:419-432`, `replay_stubs.go:80-82`). |
| `UpdateStateAccepted` guard `UpdateAccepted` | Correct: no update, or `ValidateBasic(Update)` ∧ `ValidateUpdate(state.ConsensusParams, upd, header.Height)` (`execution.go:614-625`). The effects at `:641`, `:648-649` and `:630` (H+1) match. |
| `UpdateStateRejected(stage)` | The `basic` branch matches `:617-620` and the `update` branch matches `:622-625`, in the code's order. Row 2 can only show up as `basic`. State is unchanged on error, and `ApplyBlock` returns before Commit (`:279-282`). |
| `AbortRejectedApply`, `SelectRealReplay`, `SelectMockReplay`, `BeginHandshake`, `CommitApp`, `ApplyBlockStart` | Behavior unchanged. The new comments are correct: panic at `consensus/state.go:1835`; Handshake error at `replay.go:266-270` / `node.go:351`; replay re-runs `updateState` at `replay.go:414`/`432`. |
| `Next`/`MCNext`, MC wrappers, `MCVEHValuesWithNegative` | Consistent with base. |
| `Trace.tla` (`ToParam`/`ToUpdate`, `ProposedMatchesPending`, stage-aware rejection) | Consistent, and it tells conforming traces apart from non-conforming ones (method 4). |
| `Update.tla` lens and `EnvUpdate` rely | The discharge check passes and its canary fires as expected. The header's algebraic claims are proven by method 2. |

## TLC results (full detail in `out/results.json`)
- **Old spec:** `MC` passes (5,126 states); the reach witnesses fire.
- **New spec, passing:** `MC` (75,944 states), `base`, `*_safety`, the U3 hunt, U5 deep (289,761 states), `open_safety` (306,868 states), `discharge`, and all `MC_hunt_*`.
- **New spec, reachability:** all 21 reach canaries produce witnesses (expected violations).
- **`ContractLegalUpdateAccepted` (P-U1) is violated** in `full`, `focused`, `open`, U1, U2 and U4. Counterexample: veh=1 at genesis, and at h=1 the app re-sends abci=1 → rejected at the `update` stage.
  - This is the code's real behavior: row 6, plus the new test `"current: 100, 100 -> 100"` which expects an error.
  - So the model is not wrong here. Every honest node halts on such a response; whether the app is allowed to send it is a contract question.
- **Deep simulation (`Update_sim_deep_safety`):** stopped at the 180 s limit with no violation, after 4.77M distinct states (BFS) or 15.45M states / 154,520 traces (`-simulate -depth 100`).

## Concrete differences found
None. I examined three candidates and dropped them, all faithful or sound: C1 the P-U1 rejection; C2 row 2 being reachable only as a basic-stage rejection; C3 the body abstraction.

## Invariant issues recorded for later (not edited)
1. **P-U1 contract.** `ContractLegalAbci` treats re-sending an unchanged, already-reached height as legal, but the code deliberately rejects it. `abci++_app_requirements.md:776-777` ("Must always be set to a future height") arguably makes it illegal. Settle the intended contract before using P-U1 as a pass/fail gate.
2. **Observations.** `validationOutcome` cannot express the rejection stage, or "accepted with no update" versus "validated". The stage is visible only in the trace message, and the canaries rebuild it from `ValidateBasicOK`.
3. **Asymmetry.** Cancelling or moving a future height (rows 5 and 9) is accepted by the code but contract-illegal under `ContractLegalAbci`. P-U1 does not check this direction.
4. **Missing artifacts.** The specs cite artifacts that are not in the workspace: `spec/output/validate-update-projection.log`, `instrumentation-spec.md`, `negative-controls/`, `../traces/apply_valid.ndjson`, and `modular-verification.md`.

## Limitations (actionable)
- **No real traces.** Nothing was compiled or run, so trace validation used synthetic traces. Next step: instrument `updateState` (both error branches) and `replayBlock` per `Trace.tla`'s field schema, collect real traces, and run `Trace.cfg`, including the `proposedBodyValid` flag.
- **Bounded checking.** Exhaustive checks stop at MaxHeight ≤ 4; heights 6 and above were only simulated, under a time limit. Next step: when the full campaign is authorized, run `Update_sim_deep_safety` without the 180 s cap, or with symmetry/views.
- **Unmodeled code paths.** The InitChain consensus-param override (`replay.go:345-348`, which does no `ValidateBasic`/`ValidateUpdate` on the state) and `SaveBlock`'s extended-commit choice (`consensus/state.go:1786`) are not modeled. Next step: add these if the scope extends to genesis or vote-extension storage.
- **P-U1 is still failing.** It will keep failing until the invariant issues above are resolved.
