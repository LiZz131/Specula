# CometBFT ValidateUpdate update: does the new spec match new/source?

**Verdict: no source-backed behavioral errors found. The new spec matches new/source on everything tested, and no repair was made, so `out/repaired-spec/` was not created.**

Three caveats:
* The model reproduces one contested code behavior: an update that re-sends an unchanged `VoteExtensionsEnableHeight` (VEH) once that height is reached is rejected, and this halts the chain. That is the code's real behavior, so it is correct for the model to show it. It is recorded below as invariant issue I1, not repaired.
* A few comments cite slightly wrong line numbers. These are documentation only and were not edited.
* This is a developmental pilot. It is not a general conformance claim, and it does not claim to have discovered a new bug.

## Inputs
* **Source change** (`update.patch`): only `types/params.go` `ConsensusParams.ValidateUpdate` changed, rewritten into a 9-row table, plus its test table and a changelog entry. `execution.go`, `replay.go` and `store.go` are byte-identical between old and new.
* **Spec change** (old/spec → new/spec):
  * Parameter records changed from symbolic IDs to `[other, veh]`.
  * New operators `ValidateBasicOK` and `ValidateUpdateRow`.
  * New variables `responseAbciPresent` and `pendingAbciPresent`.
  * `FinalizeBlock(p)` became `FinalizeBlock(p, abci)`.
  * `UpdateStateRejected` was split into `UpdateStateRejectedBasic` and `UpdateStateRejectedVE`.
  * New `Update.tla` checking layer, new canaries in `MC.tla`, and a reworked `Trace.tla`.

## Methods
1. **Reading the code against the spec.** I checked every changed action, guard and comment in `base.tla`, `MC.tla`, `Trace.tla` and `Update.tla` against new/source, including every cited line range.
2. **Differential oracle** (`out/harness/model_oracle_test.go`, added as `internal/state/zz_model_oracle_test.go` in both trees).
   * It dumps the Go decision for:
     * **Pure `ValidateUpdate`:** 2,112 rows covering cur −3..7, h 0..7, upd −3..8, Abci nil or present, and `updated == nil`.
     * **The parameter path of `updateState`:** 1,092 rows covering cur 0..6, h 1..6, nil / empty / good-Block / bad-Block updates, and Abci upd −2..8 with and without a bad Block.
   * `out/oracle/OracleCheck.tla` (EXTENDS the baseline `base.tla`) checks the dump:
     * `ValidateUpdateOK` is compared row by row.
     * For every updateState case, it runs the real actions `FinalizeBlock` → `SaveFinalizeBlockResponse` → `UpdateState{Accepted,RejectedBasic,RejectedVE}` from the source pre-state. It checks the outcome, the resulting VEH and `LastHeightConsensusParamsChanged`, and whether the run deadlocks.
3. **End-to-end trace validation** (`out/harness/model_trace_test.go`, added as `internal/consensus/zz_model_trace_test.go`).
   * It drives the real `BlockExecutor.ApplyBlock` and `Handshaker.ReplayBlocks` with a scripted ABCI app, a real block store and a real state store.
   * Crashes are injected by failing the app's `Commit` or the state store's `Save`.
   * It produced 9 scenarios and 13 NDJSON traces. Each trace was checked with the unmodified `new/spec/Trace.tla` + `Trace.cfg`, which includes the `TraceMatched` liveness property and all reference invariants.
4. **Controls (checks that the tests can fail):**
   * Old-source oracle data against the new `base.tla`: fails (336 rows of the pure grid differ).
   * A mutant `base.tla` (unchanged VEH treated as accepted, the old semantics) against the real s1 traces: deadlocks, and the oracle catches it.
   * Two tampered traces (Abci flag flipped; rejection reason flipped): both rejected.
5. **Bounded regression on the baseline spec's own configs** (16 configs, each ≤180 s, 4 workers, 2 GB heap). All results match the expectations written in the configs:
   * `MC`, `Update_full_safety` and `Update_discharge` pass.
   * The discharge control is violated, as expected.
   * All row canaries (rows 1 and 3–9), the basic-rejection canary and the replay-rejection canaries produce witnesses.
   * `Update_full` violates `UnchangedVENotRejected` (see I1).
6. **Existing upstream tests:** `go test -p 2 ./types -run 'TestConsensusParams|TestParams'` and `./internal/state` both pass.

## Results
* **Oracle:** 0 mismatches over 2,112 pure rows and 1,050 distinct execution cases (no deadlocks, no ambiguous outcomes).
* **Traces:** 13/13 match.

  | Trace | What it exercises | Outcome |
  |---|---|---|
  | s1 | row 7 → row 1 → row 6 (unchanged VEH 3 at h=3) | Rejected; rejected again in the real-replay restart |
  | s2 | row 5, then VEH −1 | ValidateBasic rejection, repeated on replay |
  | s3 | row 9 → row 4 | Row 4 rejection |
  | s4 | row 9 → row 6 | Row 6 rejection |
  | s5 | row 8 | Row 8 rejection |
  | s6 | bad non-ABCI params | Basic rejection |
  | s7 | crash before state save | Mock replay accepted, handshake completes |
  | s8 | crash before app commit | Real replay accepted, handshake completes |
  | s9 | empty non-nil update | Accepted; `LastHeightConsensusParamsChanged` moves to H+1 |

* **Old vs new code** (context only): 63 of the updateState cases change outcome. 42 go from rejected to accepted (e.g. enabling from disabled, ASA-2024-001), and 21 go from accepted to rejected (e.g. unchanged VEH at or after a reached height).

### Verdicts for the changed actions, guards and comments
"Match" means backed by code reading and by the tests listed. Line numbers refer to new/source.

| Model element | Verdict and evidence |
|---|---|
| `Params`, `NoParam`, `ParamOrNone` | Match. Record shape from params.go:35-41,69-71. `NoOther ∉ Others`, so `updatePresent = (p ≠ NoParam)` is exact. |
| `ValidateBasicOK` | Match: `other ∈ ValidOthers ∧ veh ≥ 0` (params.go:145-205, VEH check at 188-190). Oracle: every upd<0 and every bad-Block case gives "basic". |
| `ValidateUpdateRow` / `AcceptingRows` | Match, row by row with params.go:219-261 (rows 1–9, line refs :220-260 correct). Oracle: 0/2,112 mismatches. |
| `Init`, ASSUME `InitialParams ⊆ ValidParams` | Match (state.go:334-352; genesis.go:85 calls ValidateBasic). Simplification: LPC=1 assumes InitialHeight=1. Not modeled: InitChain can replace params without validation (replay.go:346-349; unchanged code, see limitations). |
| `SaveBlock`, `Crash`, `AppReportsOlderHeight`, `CompleteHandshake` | Only the frame changed (new variables kept UNCHANGED or reset). Match. |
| `ApplyBlockStart` | Match. Comment ref execution.go:211-216 is correct. |
| `FinalizeBlock(p, abci)`: guards `p∈ParamOrNone`, `abci∈BOOLEAN`, `p=NoParam⇒¬abci` | Match (nil updates carry no Abci). |
| `FinalizeBlock`: guard `(p≠NoParam∧¬abci) ⇒ p.veh=activeParam.veh` | Match: `Update` copies the receiver and overwrites VEH only when `params2.Abci ≠ nil` (params.go:290,314-316). Oracle exec rows and trace s9. |
| `FinalizeBlock`: replay determinism guard (`responseHeight=pendingBlockHeight ⇒ p,abci equal saved`) | Match (replay.go:399-433: the mock app returns the saved response; the real app is bound by ABCI determinism). Traces s1, s2, s7 and s8 restarts. |
| `FinalizeBlock`: simplification "p is resulting record ... or NoParam" (params.go:289-318) | Correct. `p.other` is unconstrained for Abci-only updates. This is a sound over-approximation, because the decision depends only on the record and the Abci flag. |
| `SaveFinalizeBlockResponse` (+`responseAbciPresent`) | Match. Saved before validation (execution.go:253-256; store.go:562-601). In the traces, the saved response is read back from the real store. |
| `UpdateStateAccepted`: guards `~updatePresent` / `ValidateBasicOK` / `ValidateUpdateOK(activeParam.veh, pendingAbciPresent, pendingParam.veh, pendingBlockHeight)`; effects `activeParam'`, `lastParamChange'=H+1` | Match (execution.go:612-631,648; receiver is the input `state.ConsensusParams`, h=`header.Height` at :622). Oracle (accepted rows: VEH and LPC equal) and traces. Comment nits: the "execution.go:615" guard is at 614; "613,646" are at 612/616 and 648. |
| `UpdateStateRejectedBasic` (and its comment that it "masks row 2") | Match. ValidateBasic runs on `Update()` output first, so upd<0 never reaches row 2 (execution.go:616-620). Oracle and trace s2. |
| `UpdateStateRejectedVE` | Match (execution.go:622-625). Traces s1, s3, s4, s5 and the s1 restart. |
| `CommitApp`, `SaveState` | Only comment/frame changes. Match (execution.go:284-288,295-299; store.go:204-243). |
| `AbortRejectedApply` (comment) | Match. Panics at consensus/state.go:1834-1836 and blocksync/reactor.go:530-533; a handshake error aborts start-up (replay.go:268-270, node/setup.go:200). Checked by reading only (Trace.tla has no abort event). |
| `BeginHandshake`, `ReplayAppBlock`, `SelectRealReplay`, `SelectMockReplay` (comments) | Match. `ExecCommitBlock` makes no `updateState` or Save calls. Real and mock replay re-run `ApplyBlock` → `ValidateUpdate` (replay.go:399-433,504-521); the restart traces show the decision repeating. |
| `Next`, MC wrappers, `MCNext` | Match (new disjuncts). |
| `Trace.tla` actions (`TraceInit`, `ValidatePostState`, `FinalizeBlockIfLogged`, `UpdateState*IfLogged`) | Exercised by the 13 traces and the 2 tampered-trace controls. |
| `Update.tla` `AffectedActions`, `InteractionActions`, `OmittedContextActions`, `EnvUpdate`, `FocusedNext`, `OpenUpdateNext` | These are checking layers, not new behavior. `EnvUpdate` over-approximates the code: it lets the app height rise while down and fall during handshake, which the code never does. Soundness is discharged (Update_discharge passes; the strict control is violated). |

### Concrete differences found
None. There were no behavioral differences between new/spec and new/source, and therefore no repairs. Non-behavioral notes, left unedited:
* **D-doc-1:** stale line references (execution.go:615→614; 613,646→612/616,648).
* **D-doc-2:** the comments cite `analysis-report.md` and `spec/invariant-evidence.json`, which are not among the inputs.

### Invariant issues for a later stage (invariants not edited)
* **I1 — `UnchangedVENotRejected` is violated by both the model and new/source.**
  * Evidence: trace s1 (VEH 3 re-sent at h=3, "cannot be updated to a past or current height"), with the halt persisting through real replay. Also the oracle, and new params_test.go:168-169, which expects this error.
  * This conflicts with abci++_app_requirements.md:776-777,785-789: non-empty fields are "applied in full", and VEH "must not be changed", but re-sending the same value is not a change. It is likely an implementation defect or a contested requirement.
  * The model is faithful to the code. Do not fix this in the model; keep the invariant isolated.
* **I2 — the requirements doc is stricter than the code, and no invariant covers the gap.** The doc says that once VEH is non-zero it "must not be changed". The code still allows a not-yet-reached height to be disabled (row 5) or moved (row 9), and both are reachable. No invariant expresses the doc rule (`VEReachedImmutable` covers only reached heights). Decide whether the doc or the property should change.
* **I3 — `InstalledParamsBasicValid` silently assumes genesis-only parameter installation.** InitChain (replay.go:346-349) applies `Update(res.ConsensusParams)` without ValidateBasic. State this scope assumption explicitly.

## Limitations and next steps
1. **The trace harness observes only the ABCI app boundary and the stores.** Intermediate phases are inferred from the order of hooks and from the wrapped error text (`validating new consensus params` / `updating consensus params`). *Next:* add instrumentation or fail-point hooks inside `ApplyBlock` (test build tag) to log `SaveFinalizeBlockResponse`/`updateState` directly.
2. **`Trace.tla` has no Crash or AbortRejectedApply events.** The restart traces start from the durable state left behind. *Next:* add these events and log them from the injected failures.
3. **Narrow scenario coverage:** one validator, an empty AppHash, a scripted app, and heights ≤3 in traces (≤7 in the oracle). The consensus-reactor and blocksync panic paths were checked by reading only. *Next:* run the harness through `internal/consensus` WAL/handshake tests with `fail.Fail` crash points.
4. **InitChain parameter installation and the effect of VEH on vote-extension behaviour** (consensus/state.go:1786 `SaveBlockWithExtendedCommit`, ExtendVote/VerifyVoteExtension) are outside the model and untested.
5. **The harness recomputes `responseParam` as `persisted.Update(savedUpdates)`.** This relies on `Update` being idempotent, which is argued from params.go:289-318 but not separately tested.
6. **Not a full model-checking campaign.** I ran 16 small baseline configs; deep BFS and simulation configs were not run.
7. **Added files:** the test files in `old/source/internal/state/`, `new/source/internal/state/` and `new/source/internal/consensus/` (all prefixed `zz_model_`). No other source or go.mod/go.sum files changed (`diff -rq` verified).
