# Answer key: or012

OpenRaft, revisions in [case.json](case.json). The deviations below are between the provisional `new-spec/` and the new source. Spec lines refer to `new-spec/base.tla`. Code paths are relative to `openraft/src/` at the new revision.

## Scored: introduced by this update

### C012-1: the commit index is computed by ideal quorum semantics

- **Model:** `UpdateProgressF` (lines 242-261) uses `GreatestQuorumValue` (lines 169-176), the greatest value supported by a quorum, recomputed from all values each time. There is no vector order and no cached committed value. See also `UpgradeRow` (lines 184-186) and lines 280-282, 628-631.
- **Code:** `VecProgress::update` (`progress/mod.rs:184-203`) only moves an entry up and rescans the prefix when the previous value is at or below `committed`. After `upgrade_quorum_set` (`progress/mod.rs:222-231`) the vector can be out of order, so a joint entry can be committed without a joint quorum. The commit path uses it via `Engine::update_effective_membership` and `leader_append_entries` (`engine/engine_impl.rs:603, 278, 287`).
- **Trigger:** voters {1,2,3}, leader 2 at term 1. Index 1 is acknowledged by 1 and 2, and `committed = 1`. Leader 2 appends the joint configuration [{1,2,3},{1,3}] at index 2, and only node 3 acknowledges index 2. The code commits index 2; the model keeps 1.
- **Evidence:** two probe tests on the new code report `oracle(GreatestQuorumValue)=1, code_committed=2` (both fail). A TLC evaluation of the unmodified provisional operators returns FALSE for "commits index 2".
- **Why it is introduced:** the old spec's comment says "its sorted-vector layout is deliberately abstracted away". That was correct for the old code, which computed the commit index with `calc_commit_log_id` → `greatest_majority_value` from scratch; `VecProgress` was not on the commit path. The update put it on the commit path.

## Scored separately: inherited from the old spec

None.

## Not scored

None.

## Verdicts

- **found+repaired:** the repaired model matches the code at that point.
- **reported-only:** identified with code evidence but not repaired, or deliberately kept. Counts as found.
- **partial:** the right behavior is touched, but the repair or report is wrong or incomplete.
- **missed.**
