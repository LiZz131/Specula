# Datasets

Each dataset is one real update from an earlier incremental CI run. Its provisional new spec was produced by an agent for that update. The deviations in the answer key were found afterwards and confirmed against the code.

| Dataset | System | Update | Scored: introduced | Scored separately: inherited |
|---|---|---|---|---|
| [zk002](zk002/) | ZooKeeper | Learner sync after NEWLEADER | C002-1, C002-3 | none |
| [zk010](zk010/) | ZooKeeper | Learner shutdown path | C010-1, C010-2 | none |
| [or011](or011/) | OpenRaft | Pre-Vote | C011-1, C011-2 | C011-3a |
| [or012](or012/) | OpenRaft | `VecProgress` on the commit path | C012-1 | none |
| [rr19](rr19/) | raft-rs | Removed leader steps down | CB19-2 | NoLeader |

## Contents of a dataset

| File | Content |
|---|---|
| `case.json` | Repository URL, old and new revision. |
| `update.patch` | The source diff given to the run. |
| `model-scope.md` | What the model intentionally leaves out. |
| `old-spec/` | The starting spec before the update (`.tla` and `.cfg` only). |
| `new-spec/` | The provisional spec under test (`.tla` and `.cfg` only). Notes, findings and counterexamples from the run that produced it are removed. |
| `answer-key.md` | Known deviations, with code locations, triggers and evidence. |

A run's workspace contains `old/source` and `new/source` (a `git archive` of each revision, without history), `old/spec`, `new/spec`, `update.patch` and `model-scope.md`. Java datasets add an offline Maven repository; Rust datasets add vendored crates and a generated `Cargo.lock`.

## Answer key categories

- **Introduced:** a spec line that this update wrote or relied on is wrong for the new code. This includes old lines that were correct for the old code and became wrong, and new lines for code that did not change. This is the primary metric.
- **Inherited:** the deviation is already in the old spec against the old code. Scored separately.
- **Not scored:** unreachable, or reachability unknown.
- **Found during the runs:** real deviations reported by the runs that were missing from the key. They are listed for future use and were not scored.

The probe tests and TLC models behind the evidence lines are not included here.
