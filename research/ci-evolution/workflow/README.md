# Model updates and optional PR checks

Run one behavior editor followed by an independent property reviewer on a single update. Python prepares the workspaces, loads the selected skills and runs optional checks. Add an independent, read-only TLC review with `--round3`.

| Round | Default skills | Writes |
|---|---|---|
| 1 · [Model](model.md) | [Action notes](../assumption-maintenance/action-notes/SKILL.md), [scope](../model-update/scope/tla-update-scope/SKILL.md), [assumptions](../assumption-maintenance/review-assumptions/SKILL.md) | A revised `spec/` with its action notes refreshed |
| 2 · [Properties](properties.md) | [Property maintenance](../invariant-evolution/property-maintenance/SKILL.md), [clause review](../invariant-evolution/review-property/SKILL.md) | Properties in `spec/Update.tla` and `spec/Update*.cfg`, plus justified model repairs in its own copy |
| 3 · [Check](checking.md) (optional) | [TLC Watch](watch/README.md) | A bounded report and evidence in `checking-NN/` |

The two editors get the same old specification and source revisions. Round 2 also receives a copy of the proposed model, whose action notes carry its assumptions. The runner keeps the first report and conversation out of that handoff. It rejects edits to protected files after each turn. The workspaces share a host and do not provide read isolation.

## Before the first update

Add [action notes](../assumption-maintenance/action-notes/) to the model once. They record which code each action models and which simplifications and assumptions it depends on. Round 1 rechecks them on every update. Without them the workflow still runs, and round 1 adds notes only to the operators it touches.

## Start

Use Python 3.10+ and a signed-in Codex CLI supporting `exec --json` and `exec resume`. Run from `research/ci-evolution/workflow`. Use a self-contained case directory without symlinks.

```text
case/
  old-source/
  new-source/
  spec/base.tla      plus any wrappers and configurations
  model-scope.md
  update.patch       optional
```

```sh
python3 run.py start /path/to/case /path/to/new-run
```

Choose a fresh output directory outside the case. Add `--model NAME` to select a model for both rounds. Set `TLA2TOOLS` to an absolute path to `tla2tools.jar` before starting to parse `base.tla` and any `Update.tla` with SANY.

Read `model.md` and `properties.md` in the run directory. The combined candidate is in **`properties/spec/`**. For the next update, copy that suite into the next input case. Review notes with an `open` line first. The ones that ask for a comparison with the code are leads for [action testing](../action-testing/).

The run directory also holds the exact prompts, session IDs, command events and check logs. Keep it private. Exit 0 means the workflow completed. It makes no claim of model equivalence. Exit 2 on a completed run with `needs_review` indicates a failed check or an explicit request for model review. Inspect `run.json` and the corresponding log.

## Check an updated model

Set `TLA2TOOLS` to an absolute path to the tested jar. Set `TLC_COMMUNITY_MODULES` if a suite needs the extra modules. Use the full JDK for Round 3. The default two rounds require no additional setup.

```sh
python3 run.py start /path/to/case /path/to/new-run --round3
```

To add checking to a finished two-round run, or run a fresh check on the same candidate, use the following command.

```sh
python3 run.py check /path/to/existing-run
```

Once enabled, checking also runs after a successful repair. Each check starts from a copy of `properties/spec/` with the old model and source snapshots. Earlier reports and conversations stay outside that workspace. Read the latest `checking-NN/report.md`, `.runs/evidence.csv` and `.runs/report.json` inside the indicated directory. A check has ten minutes of wall time, including up to 180 seconds of single-worker TLC time.

A request for model review or full remodeling, an unexplained repair or a failed upstream check skips Round 3 and returns `needs_review`. Round 3 also requests review when the report flags an issue, a declared scenario lacks joint evidence, required state invariants lack measured returns, or a watched or supplied property fails. Scope, replay and temporal obligations remain subject to review. A completed check describes the explored scope only.

## Review a model repair

Round 2 may repair top-level `.tla` and `.cfg` files in its copy of `spec/` under the same evidence standard as round 1. The original candidate stays in `model/spec/`. A failed property alone cannot justify a behavior change.

Each property turn that edits the suite produces a separate diff such as `02-properties.diff`. For changes outside `Update.tla` and `Update*.cfg` other than comments, the runner also appends the report and diff links to `model-repairs.md`. Missing motivation, problem, evidence, changes or impact triggers `needs_review`. Use `repair … properties` to supply the missing explanation. The runner checks field presence. Reviewers judge the evidence and the actual diff.

## Swap components

Copy [default.json](default.json) beside it and pass `--config experiment.json`. Replace a skill path to try a different method, or remove it to disable that guidance. Paths are relative to the configuration file. An empty list keeps the role instructions alone. The model role allows evidence-backed repairs and abstraction changes even when a historical skill assumes a fixed boundary.

To add a tool, put an argument list under `checks`. For example, on a suite that defines `AffectedActions` and has checking configurations, use this entry for [update coverage](../update-coverage/).

```json
{
  "coverage": ["python3", "{research}/update-coverage/check.py", "{spec}",
               "--seconds", "10", "--retry-seconds", "0", "--out", "{out}"]
}
```

Use a trusted configuration. Each command runs directly in the final spec directory. The runner expands `{research}` to this research tree, `{spec}` to the candidate directory and `{out}` to a fresh path for the tool. A nonzero exit requests review. Inspect the report for coverage gaps even when the command succeeds.

## Repair

Use the original machine and account. Supply the specific evidence and select the owner.

```sh
python3 run.py repair /path/to/new-run properties "Check whether a retry inherits an old acknowledgement."
python3 run.py repair /path/to/new-run model "The current state merges two request identities. Separate them."
```

A property repair resumes only round 2. A model repair resumes round 1, archives the previous candidate in `previous-spec-*/` and resumes round 2 on the revised model. Both paths rerun the checks. Feedback is manual so a counterexample can be investigated before a property changes.

Run `python3 -m unittest test_run test_checking` for offline tests. Set `TLA2TOOLS` to include real TLC integration tests. Project-specific action and trace adapters and automatic routing of counterexamples remain TODOs. The [contract experiment](../model-update/delta-contract/) uses a separate multi-step protocol.
