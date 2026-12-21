# Prompts

Each file is the exact prompt given to one run, named `<arm>-<dataset>.md`. Within an experiment and arm, the five datasets differ only in the system name, the language, and the build and tool lines.

| Arm | Summary |
|---|---|
| baseline | Goal-only action testing: decide whether the new spec faithfully models the new source, using any method. |
| v5-1 | Adapter-based framework: build a reusable bidirectional action-testing framework. The code-derived route runs real code and then the model action; the model-derived route generates cases with TLC and replays them on real code. Generation is directed by runtime coverage of the changed code, then the cases are perturbed. |
| v5-3 | v5-1 with the perturbation sentence replaced by directed multi-step exploration (s04 only). |

## s03

The baseline and v5-1 prompts are the ones used for etcd Raft in the earlier experiments, with only the system, language and tool lines substituted, and `model-scope.md` added to the inputs.

## s04

s04 replaces one sentence in every prompt of both s03 arms:

```diff
- Read the source diff and affected model surfaces.
+ Read the source diff, the old/spec-to-new/spec diff, and the affected model surfaces.
+ Give a code-backed verdict for every model action that changed between old/spec and
+ new/spec, and for each of its guards and simplification comments, even where the code
+ did not change.
```

In s03, both arms missed deviations in spec lines that the update wrote although the code did not change. The new sentence asks for a verdict on every changed action, guard and simplification comment.

v5-3 starts from the s04 v5-1 prompt and replaces only the perturbation sentence:

```diff
- Then perturb the cases: vary the fields of each case's pre-state and input, one or
- several at a time, across the values the model allows, and keep the perturbed cases
- that are valid for the system.
+ Then explore beyond single steps: for each changed model action, build cases that
+ reach it through real API sequences after other actions have changed the state it
+ depends on, with concurrent or reordered events where the code allows them, and run
+ each discarded or invalid-looking case once on the real code.
```

In s03, perturbation produced between 111 and about 400,000 variants per v5-1 run but no scored item. The v5-1 misses came from single-step cases built from canonical or hand-made pre-states, from quiescing away timing, and from validity filters that discarded the triggering cases. The difference between v5-3 and v5-1 measures the replacement as a whole; it does not separate removing perturbation from adding exploration.
