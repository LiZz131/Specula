You are defining a source-only contract for an incremental TLA+ reference-model
update. You do not have and must not search for any updater candidate, prior
run, score, gold answer, hidden oracle, commit message, issue, or experiment
result.

Use only:

- `old-source/` and `new-source/`;
- `original-spec/base.tla`;
- `model-scope.md`.

First derive the existing abstraction boundary from `original-spec/base.tla`
and the written scope. Then compare production source versions. Decide:

- `NO_MODEL_CHANGE`: every changed production behavior is outside scope, below
  the existing granularity, or already has the same abstract transition;
- `MODEL_UPDATED`: at least one changed behavior is in scope and can be closed
  by a local update using the existing action/lifecycle vocabulary. A local
  update may add a finite state field, message attribute, or bounded constant
  when its entire lifecycle maps to existing Init, producer, consumer, guard,
  invariant, and crash/restart actions without adding a new phase;
- `NEEDS_FULL_REMODEL`: an in-scope changed behavior requires a genuinely new
  state dimension, atomicity boundary, or operation lifecycle that the existing
  model cannot represent locally.

Distinguish a local field extension from a full remodel by lifecycle, not by the
mere presence of a new variable. It is local when the field is initialized and
reset by existing lifecycle actions, propagated on an existing message family,
and consumed by an existing guard/result without a new program counter,
in-flight operation phase, retry protocol, completion history, or atomicity
boundary. It requires full remodel when faithful behavior needs one of those new
lifecycles or cannot be made reachable through the existing action families.

Do not equate a new public method, field, container, callback, or helper with a
new modeled behavior. A public observation is modeled only if the existing spec
already represents that observation/result family or the source delta changes
an existing modeled safety oracle. Do not repair pre-existing model omissions
that are unchanged by the source delta. Do preserve unchanged dispatcher paths,
guards, and message meanings that a local edit to the changed action could
otherwise erase.

For every changed identity, key meaning, term, epoch, sequence position, or
configuration version, inspect all existing model variables and invariants whose
meaning is scoped by that value, including ghost variables that have no direct
source field. Construct an adversarial pre-state in which those variables
already contain old-epoch evidence. The contract must require either clearing
that evidence in the changed transition or an exact role/term/guard isolation
that makes reuse impossible. Do not assume that guards on future messages also
isolate already accumulated sets, counters, maps, or completed results.

An unchanged source behavior may still require an edit inside the changed model
action when the new primary assignment would otherwise change the meaning or
value produced by the old TLA+ expression. Treat that as dependency closure of
the current delta, not as repair of an unrelated pre-existing mismatch. Keep
such edits inside the same existing action and name the changed dependency.

Enumerate every production call-site class that reaches the changed helper,
guard, or state effect. The contract must cover every in-scope class at the
existing abstraction, including ordinary and special paths. Do not attach a
general source effect only to the nearest or best-developed special model
action. If the original spec already names the general semantic action but it is
a placeholder or absent from `Next`, and the changed behavior can be expressed
with existing state and atomicity, filling that action and making it reachable
is a local update. Require a distinguishing witness for the general path as
well as any special path; use `NEEDS_FULL_REMODEL` only when general application
requires a genuinely missing lifecycle or state dimension.

Call-site coverage must respect the abstraction's declared equivalence classes.
When the scope and original spec intentionally project multiple concrete source
classes onto one abstract state or identity class, preserve the union of their
allowed outcomes nondeterministically; do not add state solely to recover the
discarded concrete distinction. Add a field only when its value is observable
through an existing modeled property or required to prevent the abstract union
from admitting behavior impossible for every projected concrete class.

Abstraction-union preservation never waives changed-key or changed-epoch
closure. Every outcome made newly reachable by the current source delta must
individually prevent old-key ghost or durable evidence from being reinterpreted
under the new key, even when an analogous pre-existing model branch has an
unchanged omission. Apply the smallest repair only on the newly enabled branch;
do not use it to rewrite all historical branches globally.

For `MODEL_UPDATED`, state at most three obligations. Each obligation must be a
source-before/source-after distinction at the existing model granularity, not
a desired implementation detail. Freeze the smallest allowed repair surface.
New variables, constants, action parameters, result families, or wrapper
contracts are forbidden unless the obligation cannot be expressed with the
existing vocabulary; if any is essential, explain why this is still local and
set `wrapper_migration_required` explicitly.

Write `delta-contract.json`:

{
  "decision": "NO_MODEL_CHANGE | MODEL_UPDATED | NEEDS_FULL_REMODEL",
  "summary": "...",
  "existing_abstraction": ["exact existing modeled concepts"],
  "obligations": [
    {
      "id": "D1",
      "source_before": "path, symbol, old semantic fact",
      "source_after": "path, symbol, new semantic fact",
      "existing_model_hook": ["exact original TLA+ symbols"],
      "distinguishing_scenario": ["pre-state", "event", "required observation"],
      "required_model_effect": "...",
      "closure_surfaces": {
        "state_or_key": ["required meaning"],
        "actions_or_messages": ["required meaning"],
        "result_or_ghost": ["required meaning or not applicable with reason"],
        "invariant_or_oracle": ["required meaning or not applicable with reason"],
        "reachability": ["required existing action path"]
      },
      "must_preserve": ["unchanged source/model behavior"]
    }
  ],
  "allowed_repair_surface": {
    "existing_symbols": ["symbols that may change"],
    "new_variables": [],
    "new_constants": [],
    "action_signature_changes": [],
    "new_result_or_observation_families": [],
    "wrapper_migration_required": false
  },
  "forbidden_expansions": ["..."],
  "validation_witnesses": ["small delta-specific scenario"],
  "confidence": "HIGH | MEDIUM | LOW"
}

For `NO_MODEL_CHANGE`, obligations and every allowed-repair list must be empty,
and validation must require byte identity. For `NEEDS_FULL_REMODEL`, describe
the missing abstraction in `summary`, keep allowed-repair lists empty, and
require byte identity. Write `delta-contract.md` and end with
`CONTRACT: <decision>`.
