# Tools

The scripts that ran s05 and s06, kept as run. They use the paths of the machine they ran on and are a record of the procedure rather than a ready-to-run package.

| Script | Purpose |
|---|---|
| `run.py ARM DATASET REP [--resume]` | Prepare a workspace, render the prompt, run one Claude Code session in the sandbox and write `result.json` (status, cost, time, sessions). |
| `queue.py LIST N [--max-5h P] [--max-7d P]` | Run a list of `ARM DATASET REP` lines, N at a time. Start no run while usage is above the limits, and resume runs that stopped on a usage limit. |
| `judge.py DATASET [--runs ...] [--tag T] [--pool] [--false-claims]` | Grade finished runs with one blind judge session. `--pool` selects pooled judging; `--false-claims` adds the false-claims list. |
| `keygrade.py DATASET` | Grade the CI-bench checks against a provisional spec with TLC; pooled judging reads the passing checks. |
| `prep-deps.sh` | Fill the offline dependency cache of each source tree and verify an offline build. |
| `smoke.py` | Run a build or TLC command inside an arm's sandbox. |
| `summary.py`, `summary_skill.py` | Print the s05 and s06 tables from the judge output. |

## Names

The scripts use the local names. The results use the names on the left.

| Results | Scripts |
|---|---|
| baseline, no-exec | `goal`, `noexec` |
| tk03, cb003, or004, er006 | `03`, `B003`, `B004`, `B006` |
| zk002-v0, cb003-v1, or011-v1 | `zk002v0`, `B003v1`, `or011v1` |

## Local layout and dependencies

- Datasets: `datasets/datasets/<dataset>/` for the five with an answer key, `heldout/<dataset>/` for the others. Each `heldout/*/case.json` may name `prompt_from`, the dataset whose prompt it reuses.
- Source trees: `src/<system>/<revision>/`, from `git archive` of local mirrors, with the build-only files described in the [datasets README](../datasets/README.md).
- Runs: `runs/<dataset>/<arm>-<rep>/`; judges: `judge/<dataset>[-<tag>]/`.
- Sandbox: a bubblewrap wrapper (`sbx`) with network limited to the LLM provider and a `--hide PATH` option, which no-exec uses to hide the JDKs, build tools and toolchains.
- Caches: one offline Maven repository, Cargo home or Go module cache per system.
- CI-bench: case inputs, answers and evidence for `keygrade.py`.
- The Java runtime without a compiler: `jlink --add-modules java.se,jdk.management,jdk.unsupported,jdk.zipfs,jdk.crypto.ec,jdk.localedata` from JDK 21.
