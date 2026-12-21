# Recall of real update deviations

This experiment asks whether an agent can find the places where a provisional new spec, written for a code update, no longer matches the new code. It compares two forms of action testing on five real updates:

- **Baseline:** the agent gets only the goal and may use any method.
- **Adapter-based framework (v5-1, v5-3):** the agent must build a reusable test framework, with a fixed case protocol, adapters to the real code and to the model, coverage-directed case generation, and tests in both directions. It is more constrained and more complex.

The primary metric is recall of deviations introduced by the update. Inherited deviations are counted separately. These are mismatches that the old spec already had against the old code and that the update carried forward rather than caused. Harmful repairs are also counted separately.

| Start here | Content |
|---|---|
| [datasets/](datasets/) | Five updates: old and provisional new spec, source diff, revisions, answer key |
| [prompts/](prompts/) | The exact prompt of every run, and the changes between arms |
| [results/runs.tsv](results/runs.tsv) | One row per run: score, harmful repairs, cost, time |
| [results/items.tsv](results/items.tsv) | One row per run and answer-key item: verdict |
| [results/verdicts/](results/verdicts/) | Judge output per run, with evidence for each verdict and other reported items |
| [results/blind-ids.tsv](results/blind-ids.tsv) | The random names the judges saw; verdict text cites other runs by these names |

## Why not seeded mutations

An earlier round seeded mutations into the etcd Raft spec. When a mutation was seeded only into the new spec, it showed up in the spec diff and every arm found all of them. When it was seeded into both the old and the new spec, the task became auditing the whole spec rather than checking the update. Neither case measures what incremental CI needs, so this experiment uses deviations that real agents left in real provisional specs.

## Setup

- **Runs:** Claude Code with `claude-opus-5-5`, default effort, one fresh session per run. The session runs in a filesystem sandbox, without web tools, with a 120-minute limit; the prompt forbids external sources.
- **Workspace:** old and new source without history, old spec, provisional new spec, source diff, model scope. TLC runs are limited to 180 seconds each.
- **s03:** baseline vs v5-1, two runs each per dataset.
- **s04:** the same arms plus v5-3, with one added sentence on scope (see [prompts/](prompts/README.md)); one run each per dataset.
- **Judging:** one blind judge agent per dataset. It sees run outputs under random names, scores each answer-key item, classifies every other reported item, and marks harmful repairs.
  - **Found** means found+repaired or reported-only.
  - **Harmful repair** means the repaired spec is wrong where the provisional spec was right.

## Results

Deviations introduced by the update, summed over five datasets (8 scored items per run):

| | s03 baseline | s03 v5-1 | s04 baseline | s04 v5-1 | s04 v5-3 |
|---|---|---|---|---|---|
| Runs | 10 | 10 | 5 | 5 | 5 |
| Found per run | 4.0 (5, 3) | 4.0 (3, 5) | 6 | 4 | 3 |
| Runs with a harmful repair | 0 | 5 | 0 | 2 | 1 |
| Mean cost per run | $5.3 | $17.7 (9 runs) | $5.9 | $17.0 (4 runs) | $17.2 |
| Minutes per run | 23–77 | 40–120 | 14–77 | 85–120 | 44–93 |

Cost is missing for runs killed at the time limit. The rr19 v5-1 run in s04 stopped at 96 minutes on a usage limit and was judged from the files it had written.

Per item:
- C002-3 (a spec-new exit path where the code did not change) went from 1 of 4 runs in s03 to 3 of 3 in s04, after the scope sentence.
- C010-2 (an over-narrow FIFO guard) was missed by all 7 runs.
- C012-1 was found only by the baseline: 3 of 3 baseline runs, 0 of 5 framework runs.

## Observations

These come from the judge verdicts and from each run's own retrospective after reading the answer key. With one or two runs per arm and dataset, differences of one or two items are within noise.

- **The baseline also tests.** All 15 baseline runs ran TLC, 8 to 41 times each, and ran real-code tests, mostly one-off probes written for a specific suspicion.
- **Framework misses had method causes:**
  - validity filters discarded the cases that triggered a deviation (or011: a real-code panic was classified as invalid input);
  - quiescing the system before each step, or mocking the leader, removed the timing that triggers C010-1 and C010-2;
  - single-step cases from canonical pre-states never reached the out-of-order vector behind C012-1.
- **Inherited deviations:** the framework arms reported more of them. In s03, v5-1 found about 53 and repaired 21, against about 14 and 3 for the baseline; in s04 the gap was smaller. Judges split items at different granularity, so these counts are only indicative.
- **Blocking inherited deviations:** in rr19, the old spec never elects a leader (NoLeader). The changed action can only be exercised after that is fixed, and every run that fixed NoLeader found CB19-2.
- **Harmful repairs:** they appeared only in framework runs.
- **Cost:** a framework run cost about three times a baseline run.

## Next steps

Analyze the deviations the baseline still misses, such as C010-2, which no run found, and C002-1. Use the runs' retrospectives to refine the prompt. The retrospectives suggest these candidates:

1. Require a real-code case that makes a guard false before a guard is judged correct.
2. Build pre-states from real components and API histories, without mocks or quiescing.
3. Run TLC with `-coverage` first to find model actions that never fire, and fix blocking inherited deviations before testing the changed actions.
