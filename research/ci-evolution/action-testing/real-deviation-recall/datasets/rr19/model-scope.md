# raft-rs reference-model scope

Model elections and priority vote guards, log replication/progress bounds,
ReadIndex and leader transfer, joint configuration changes, leadership state,
and the boundary between volatile log entries, persistence, emitted messages,
apply eligibility, and crash recovery. Changes to guards, ordering,
atomicity, or leadership/configuration effects are in scope at the current
finite-state abstraction.

Do not model Rust ownership and cloning, byte container types, generated
protobuf code, dependency or codec migrations, allocation, logging, tests, or
numeric representation widths that preserve comparisons. If a source change
requires a new applied-state/configuration dimension absent from `base.tla`,
report `NEEDS_FULL_REMODEL` instead of approximating it as an unrelated
existing variable.
