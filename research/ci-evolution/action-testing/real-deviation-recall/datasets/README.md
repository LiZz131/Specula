# Datasets

Each dataset is one real update from an earlier incremental CI run. Its provisional new spec was produced by an agent for that update. The deviations in the answer key were found afterwards and confirmed against the code.

| Dataset | System | Update | Scored: introduced | Scored separately: inherited |
|---|---|---|---|---|
| [zk002](zk002/) | ZooKeeper | Learner sync after NEWLEADER | C002-1, C002-3 | none |
| [zk010](zk010/) | ZooKeeper | Learner shutdown path | C010-1, C010-2 | none |
| [or011](or011/) | OpenRaft | Pre-Vote | C011-1, C011-2 | C011-3a |
| [or012](or012/) | OpenRaft | `VecProgress` on the commit path | C012-1 | none |
| [rr19](rr19/) | raft-rs | Removed leader steps down | CB19-2 | NoLeader |

## Datasets without an answer key

These provisional specs are scored by pooled judging: the judge verifies the deviations the runs report and scores every run against the pooled real ones (see the [experiment README](../README.md#setup)). The four held-out updates were added in s05. The three unused provisional specs were added in s06; they test the same updates as zk002, cb003 and or011 with a provisional spec from another inv-e2e arm.

| Dataset | System | Update | CI-bench case | Provisional spec | Round |
|---|---|---|---|---|---|
| [tk03](tk03/) | Tokio | Close the channel in `broadcast::Sender::new()` | 03 | two-round workflow run | s05 |
| [cb003](cb003/) | CometBFT | Validation of consensus-parameter updates | B003 | inv-e2e v0 | s05 |
| [or004](or004/) | OpenRaft | `Raft::transfer_leader()` | B004 | inv-e2e v0 | s05 |
| [er006](er006/) | etcd Raft | Deletion key in `readOnly.advance()` | B006 | inv-e2e v0 | s05 |
| [zk002-v0](zk002-v0/) | ZooKeeper | Learner sync after NEWLEADER | B002 | inv-e2e v0 (zk002 uses v1) | s06 |
| [cb003-v1](cb003-v1/) | CometBFT | Validation of consensus-parameter updates | B003 | inv-e2e v1 | s06 |
| [or011-v1](or011-v1/) | OpenRaft | Pre-Vote | B011 | inv-e2e v1 (or011 uses v0) | s06 |

The old spec, source diff and model scope of each are the CI-bench case input. Their `case.json` also names the CI-bench case and the source of the provisional spec.

## Contents of a dataset

| File | Content |
|---|---|
| `case.json` | Repository URL, old and new revision. |
| `update.patch` | The source diff given to the run. |
| `model-scope.md` | What the model intentionally leaves out. |
| `old-spec/` | The starting spec before the update (`.tla` and `.cfg` only). |
| `new-spec/` | The provisional spec under test (`.tla` and `.cfg` only). Notes, findings and counterexamples from the run that produced it are removed. |
| `answer-key.md` | Known deviations, with code locations, triggers and evidence. Only the five datasets above have one. |

A run's workspace contains `old/source` and `new/source` (a `git archive` of each revision, without history), `old/spec`, `new/spec`, `update.patch` and `model-scope.md`. Java datasets add an offline Maven repository; Rust datasets add vendored crates and a generated `Cargo.lock`. In s05 and s06, the dependencies came from an offline cache per system instead: a Maven repository, a Cargo home and a Go module cache. The er006 source trees predate Go modules, so they also contain a build-only `go.mod` and etcd's `pkg/testutil` under `_build/`.

## Answer key categories

- **Introduced:** a spec line that this update wrote or relied on is wrong for the new code. This includes old lines that were correct for the old code and became wrong, and new lines for code that did not change. This is the primary metric.
- **Inherited:** the deviation is already in the old spec against the old code. Scored separately.
- **Not scored:** unreachable, or reachability unknown.
- **Found during the runs:** real deviations reported by the runs that were missing from the key. They are listed for future use and were not scored.

The probe tests and TLC models behind the evidence lines are not included here.
