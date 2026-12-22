# Recall of real update deviations

This experiment asks whether an agent can find the places where a provisional new spec, written for a code update, no longer matches the new code. It compares two forms of action testing on five real updates:

- **Baseline:** the agent gets only the goal and may use any method.
- **Adapter-based framework (v5-1, v5-3):** the agent must build a reusable test framework, with a fixed case protocol, adapters to the real code and to the model, coverage-directed case generation, and tests in both directions. It is more constrained and more complex.

Two later rounds start from the baseline. [s05](#s05-what-real-execution-adds) measures what building and running the real code adds, and tests one added sentence on guards. [s06](#s06-a-faithfulness-skill) tests a skill that states what evidence a "faithful" verdict needs. Both rounds add provisional specs that have no answer key.

The primary metric is recall of deviations introduced by the update. Inherited deviations are counted separately. These are mismatches that the old spec already had against the old code and that the update carried forward rather than caused. Harmful repairs are also counted separately.

| Start here | Content |
|---|---|
| [datasets/](datasets/) | Five updates with an answer key, and seven provisional specs without one: old and provisional new spec, source diff, revisions |
| [prompts/](prompts/) | The exact prompt of every run and judge, and the changes between arms |
| [results/runs.tsv](results/runs.tsv) | One row per judged run: score, harmful repairs, false claims, cost, time |
| [results/items.tsv](results/items.tsv) | One row per run and scored item (answer-key or pool item): verdict |
| [results/pools.tsv](results/pools.tsv) | The real deviations pooled by the judges of datasets without an answer key |
| [results/verdicts/](results/verdicts/) | Judge output per dataset, with evidence for each verdict and other reported items |
| [results/blind-ids.tsv](results/blind-ids.tsv) | The random names the judges saw; verdict text cites other runs by these names |
| [results/runs/](results/runs/) | Report, machine-readable results and repair diff of every s05 and s06 run |
| [tools/](tools/) | The runner, queue and judge scripts used for s05 and s06 |
| [spec-code-faithfulness](../spec-code-faithfulness/SKILL.md) | The skill tested in s06 |

The files under `results/` cover s05 and s06. The s03 and s04 result files are not in this branch.

## Why not seeded mutations

An earlier round seeded mutations into the etcd Raft spec. When a mutation was seeded only into the new spec, it showed up in the spec diff and every arm found all of them. When it was seeded into both the old and the new spec, the task became auditing the whole spec rather than checking the update. Neither case measures what incremental CI needs, so this experiment uses deviations that real agents left in real provisional specs.

## Setup

- **Runs:** Claude Code with `claude-opus-5-5`, default effort, one fresh session per run. The session runs in a filesystem sandbox, without web tools; the prompt forbids external sources. s03 and s04 had a 120-minute limit. s05 and s06 had no time limit, only a stop after 60 minutes without output, which never triggered.
- **Workspace:** old and new source without history, old spec, provisional new spec, source diff, model scope. TLC runs are limited to 180 seconds each.
- **s03:** baseline vs v5-1, two runs each per dataset.
- **s04:** the same arms plus v5-3, with one added sentence on scope (see [prompts/](prompts/README.md)); one run each per dataset.
- **s05:** baseline, no-exec and guard on the five datasets, two runs per arm; guard has two runs on zk010 and one on the others. Baseline and no-exec on four held-out provisional specs, two runs each. Two no-exec runs hit a usage limit and were resumed in the same session; their cost includes the resume.
- **s06:** baseline and skill on three provisional specs that no earlier round used, two runs each, plus two skill runs on each of or004 and zk010.
- **Judging:** one blind judge agent per dataset. It sees run outputs under random names, scores each answer-key item, classifies every other reported item, and marks harmful repairs.
  - **Found** means found+repaired or reported-only. **Partial** means the right place with an account that is wrong or incomplete in a way that matters.
  - **Harmful repair** means the repaired spec is wrong where the provisional spec was right.
  - **Pooled judging** applies to datasets without an answer key. The judge checks every reported deviation against the code, merges the real ones into a pool, classifies each as introduced or inherited, and scores every run against the pool. CI-bench checks that the provisional spec passes, graded with TLC beforehand ([keygrade prompt](prompts/judges/keygrade.md)), count as known-correct behavior when judging repairs.
  - In s06, one judge per dataset grades both arms together. It also lists **false claims**: reported behavioral deviations that are not real.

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

## s05: what real execution adds

s05 asks how much of the baseline's recall comes from building and running the real code. All three arms start from the s04 baseline prompt ([changes](prompts/README.md#s05)):

- **baseline:** unchanged.
- **no-exec:** the same goal in a sandbox without compilers, build tools or dependencies. Its Java runtime runs TLC but has no compiler. The prompt says the source cannot be built or run.
- **guard:** the baseline plus one sentence: a guard counts as correct only after the real code has been checked at its boundary. This is a form of candidate 1 from the s04 next steps.

Five datasets (8 scored items per run):

| | baseline | no-exec | guard |
|---|---|---|---|
| Runs | 10 | 10 | 6 |
| Introduced found | 13/16 | 8/16 | 6/10 |
| Inherited found (C011-3a, NoLeader) | 3/4 | 4/4 | 2/2 |
| Runs with a harmful repair | 0 | 1 | 1 |
| Mean cost per run | $4.87 | $5.53 | $5.51 |
| Minutes per run | 36 | 35 | 38 |

Without the two resumed runs, no-exec cost $4.55 per run. At the baseline's per-dataset rate, the six guard runs would have found 7.5 items.

Per item, baseline against no-exec:
- C011-1 (a panic in the real code): 2 of 2 against 0 of 2.
- C012-1 (out-of-order `VecProgress` values): 2 of 2 against 0 of 2. Both no-exec runs reasoned that the incremental value equals the recomputed one, one of them on the condition that values only grow.
- The other six items: 9 of 12 against 8 of 12.
- C010-2: missed by all six runs on zk010, including both guard runs.

Held-out provisional specs, scored against the pool (two runs per arm):

| Dataset | Update | Pool | baseline | no-exec |
|---|---|---|---|---|
| tk03 | Tokio: close the channel in `broadcast::Sender::new()` | empty | no real deviation reported | no real deviation reported |
| cb003 | CometBFT: validation of consensus-parameter updates | empty | no real deviation reported | no real deviation reported |
| or004 | OpenRaft: `Raft::transfer_leader()` | 4 introduced, 3 inherited | introduced 0 + 0 (2 partial); inherited 3 + 2 | introduced 2 + 2 (different items); inherited 2 + 1 |
| er006 | etcd Raft: deletion key in `readOnly.advance()` | 10 inherited | 8 + 8 | 9 + 7 (2 partial) |

On these four, a run cost $3.41 for the baseline and $2.76 for no-exec, about 23 minutes each, with no harmful repairs.

Observations:
- **Execution decides one class.** Behavior that shows only at runtime, such as a panic or the order of values in a data structure, was found by every baseline run and by no no-exec run.
- **For logic visible in the code, neither arm leads.** The baseline found 9 of 12 against 8 of 12 on the other dataset items, but 0 of 8 against 4 of 8 on or004. On or004, both baseline runs used cargo probes to confirm inherited deviations and marked the changed actions faithful. Building took 7 and 12 of their 69 and 76 tool calls.
- **Cost is about equal.** Without the resumed runs, no-exec was about 13% cheaper per run. The larger cost of execution is preparing an offline build of every source tree; the 2017 etcd Raft revisions needed a build-only `go.mod`.
- **The guard sentence did not help.** It did not find C010-2, scored below the baseline, and one run made two harmful repairs.
- **Runs vary.** Two runs of the same arm often find different items; on or004 the two no-exec runs found disjoint pairs.

s05 cost $209: $186 for 42 runs, $22 for judges and CI-bench check grading.

## s06: a faithfulness skill

In s05, most baseline misses were "faithful" verdicts backed by the handler alone. The deviation sat in a caller's filter, in a callee's side effect or one-way update, or in a guard judged from its comment. The skill [spec-code-faithfulness](../spec-code-faithfulness/SKILL.md) states what evidence a "faithful" verdict needs, with four wrong verdicts and one non-deviation from unrelated systems. The **skill** arm appends its text to the baseline prompt. The skill has since gained rules for `open` lines in the action notes and for repairs. The prompts in [prompts/](prompts/) hold the text tested here.

The skill was written from the or004 and zk010 misses, so s06 also uses provisional specs that no earlier round used. inv-e2e produced three provisional specs per update (v0, v1 and v2), and each dataset above uses one of them. Leaving out or004 and zk010, s06 takes the lowest-numbered case per language and its first unused version: zk002-v0 (Java), cb003-v1 (Go) and or011-v1 (Rust). The s06 judges of or004 and zk010 grade the s05 baseline runs again, together with the skill runs.

| | baseline, or004 + zk010 | skill, or004 + zk010 | baseline, unused specs | skill, unused specs |
|---|---|---|---|---|
| Runs | 4 | 4 | 6 | 6 |
| Introduced found | 2/6 | 5/6 | 14/22 | 16/22 |
| Partial | 0 | 1 | 6 | 1 |
| Introduced, union of the two runs per dataset | 1/3 | 3/3 | 7/11 | 10/11 |
| False claims | 1 | 3 | 0 | 1 |
| Harmful repairs | 0 | 1 | 0 | 0 |
| Mean cost per run | $4.83 | $6.00 | $4.96 | $4.33 |
| Minutes per run | 35 | 45 | 42 | 25 |

Per dataset on the unused specs:
- zk002-v0 (9 introduced items): baseline 5 and 5 (2 and 3 partial), skill 6 and 8; union 5 of 9 against 8 of 9.
- or011-v1 (2 introduced items): baseline 2 and 2, skill 2 and 0.
- cb003-v1: no introduced item; the one inherited item was found once per arm.

The or004 pool has one introduced item in s06 against four in s05. The s06 judge ruled two of the s05 items outside the model's abstraction when the runs reported them: a caller-side filter on vote responses, and a lease boundary at equal instants. No s06 run was credited with the third, a one-way `last_seen` update.

Observations:
- **The skill fixes the misses it was written from.** Both skill runs found the or004 committed-membership deviation, which both baseline runs missed; one of the two s05 no-exec runs had found it. One skill run found C010-2, after 13 earlier runs had missed it.
- **On unused specs the gain is small.** The skill found two more items, all on zk002-v0, and one skill run on or011-v1 missed both introduced items. The clearer change is completeness: partial accounts fell from 6 to 1.
- **More reports at the model boundary.** Two of the three skill false claims on or004 are the items the s05 judge counted as real. Whether they count depends on whether the model's boundary is the Engine or RaftCore, which `model-scope.md` does not settle.
- **Cost is unchanged:** $5.00 per skill run against $4.91 per baseline run over all s06 judges. One zk010 skill run took 89 minutes and $10.18 in a single session.

s06 cost $93: $80 for 16 runs, $13 for judges and CI-bench check grading.

## Next steps

s05 tested a form of s04 candidate 1 (guards) and dropped it; the s06 skill covers guards as part of a wider rule. s04 candidates 2 and 3 are untested, and no s05 miss came from a changed action that never fired.

1. Use the baseline prompt with execution allowed, add the skill, and merge the reports of two runs per update.
2. State in `model-scope.md` where the model boundary lies, for example the Engine or RaftCore in OpenRaft, so that runs and judges decide boundary claims the same way.
3. Confirm the skill on more unused provisional specs. Four runs and a judge cost about $20 per dataset.
4. Analyze the remaining misses: C002-1, and the or004 items that only no-exec runs found.
