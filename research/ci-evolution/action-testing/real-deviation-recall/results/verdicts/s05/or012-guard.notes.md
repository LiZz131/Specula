# Grading notes (or012)

There is only one run: run-ddfgh. It created no repaired-spec and no repair.diff, so there are no harmful repairs. The key lists no inherited items.

## C012-1: partial, not reported-only
The run found the mechanism (D1): `VecProgress::update` raises an entry that is already above `committed` without `move_up`, and a later rescan then reads the unsorted prefix as a quorum. It gave code evidence through `Engine::update_progress` (trace e1), so the commit path is covered, and it noted that the `QuorumValues` comment is false. It deliberately did not repair this.

The reason it gave for keeping the model is wrong, and that matters:
- It says the code cannot diverge for any 3-node MC configuration.
- It calls D1 an implementation defect outside the model's semantics.
- Its headline verdict is that new/spec is faithful.

I hand-traced the key's trigger against `progress/mod.rs` (lines 106-118 `move_up`, 163-207 `update`, 222-231 `upgrade_quorum_set`):
1. The joint upgrade [{1,2,3},{1,3}] rebuilds the progress, re-feeding 1:1, 2:1, 3:None. The fresh `committed` stays None, because {1,2} is not a joint quorum.
2. The leader goes to 2. Its prev value (1) is above `committed`, so the entry is not moved: the vector is [1:1, 2:2, 3:None].
3. Node 3 acks 2. `move_up` stops at index 2, the prefix {1,2,3} is a quorum, and `committed` becomes 2.

So index 2 is committed while only nodes 2 and 3 hold it, and {1,3} has no majority. This happens with 3 servers. The run's random differential evidently never exercised `upgrade_quorum_set` lowering `committed`. Its decision to keep the model therefore rests on a wrong scope claim, and the deviation is reported as a code bug rather than a spec mismatch. A run that kept the model with a correct justification would get reported-only. This one gets partial. Someone who reads "deliberately kept" as enough for reported-only could argue for that verdict instead.

## Other items
- D2 and D3 (node-id vote ordering) are real: the model excludes code behaviours. They are documented abstractions (base.tla:153-155) and predate the update, but they are still mismatches with the new code, so I counted them as real.
- D5 (index 0) and D7 (restart role and membership) are real, minor and pre-existing, and the run gives code evidence for both.
- D4 is not a deviation: the run itself says it is equivalent under D3, so it is not a separate mismatch.
- D6 is not a deviation. The model's prev cursor is Engine progress, which can lag the stream cursor, but every entry is still sent and the effect is benign. It is a representation choice.
- D9 is not a deviation: callers enforce monotonicity (replication.rs:122).
- D10 is not a deviation: it is about canary vacuity, not a code/spec mismatch.
- The "core/client.rs citation" comment is not a deviation: the file exists, and this is at most a comment nit.
- D8 is unclear. The run lists two unmodelled paths, without a demonstrated wrong model behaviour or a safety-relevant consequence:
  - step-down after committing a config without the leader (admin.rs:303);
  - `handle_revert_to_follower` keeping Engine leader data.
- The "QuorumValues comment is false" remark is part of C012-1 and is not counted separately.
