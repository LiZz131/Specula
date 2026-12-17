# Detecting changes to etcd Raft V02

Each [patch](patches/) introduces one model change. [mutants.json](mutants.json) describes the action, the text to replace and the expected replacement. Start every trial from the same [V02 model](../../etcd-v0-v3/agent-runs/action-framework-final/versions/V02/spec/base.tla).

## Check the artifacts

Run from this directory with Python 3 and Git. The optional second command also parses each mutated model with SANY.

```sh
python3 check.py
python3 check.py --tla2tools /path/to/tla2tools.jar
```

The check compares each applied patch to the corresponding replacement and reports detection counts from [results.tsv](results.tsv). It uses temporary copies. It does not rerun the Go adapter or trace validation.

## Replay a mutation

```sh
work=$(mktemp -d)
patch="$PWD/patches/M01.diff"
cp ../../etcd-v0-v3/agent-runs/action-framework-final/versions/V02/spec/base.tla "$work/"
(cd "$work" && git apply "$patch")
```

In a separate copy of the [action framework](../../etcd-v0-v3/agent-runs/action-framework-final/README.md), follow the two runner commands with `manifests/V02.json` and the patched directory as `--spec`. In a sandbox, mount that directory and pass its path inside the sandbox. Use fresh output directories. Full replay needs the matching Go source tree, cached dependencies and TLC tools. The original eleven traces for the trace-validation comparison are external to this branch.

## Recorded detections

| Check | Mutations detected |
|---|---:|
| Code to model | 9/13 |
| Model to code | 7/13 |
| Either action direction | 9/13 |
| Trace validation | 4/13 |

Three mutations were detected by both methods. Only trace validation detected M11. H00 records an additional historical control and is excluded from all four counts. These numbers depend on the mutation set, selected inputs and recordings.
