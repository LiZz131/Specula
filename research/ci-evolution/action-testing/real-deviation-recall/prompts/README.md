# Prompts

Each file is the exact prompt given to one run, named `<arm>-<dataset>.md`. Within an experiment and arm, the five datasets differ only in the system name, the language, and the build and tool lines.

| Arm | Summary |
|---|---|
| baseline | Goal-only action testing: decide whether the new spec faithfully models the new source, using any method. |
| v5-1 | Adapter-based framework: build a reusable bidirectional action-testing framework. The code-derived route runs real code and then the model action; the model-derived route generates cases with TLC and replays them on real code. Generation is directed by runtime coverage of the changed code, then the cases are perturbed. |
| v5-3 | v5-1 with the perturbation sentence replaced by directed multi-step exploration (s04 only). |
| no-exec | The baseline goal in an environment that cannot build or run the source; TLC still runs (s05 only). |
| guard | The baseline plus one sentence on checking guards at their boundary (s05 only). |
| skill | The baseline plus the text of the [spec-code-faithfulness](../../spec-code-faithfulness/SKILL.md) skill (s06 only). |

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

## s05

The baseline prompts are the s04 baseline prompts with the paths of the s05 sandbox: `/workspace` becomes `/home/ubuntu/work`, and the TLC jars are under `/home/ubuntu/work/tools/`. Rust prompts name the toolchain on `PATH` and the crate cache in `$CARGO_HOME` instead of `/opt/rust/bin` and vendored crates:

```diff
- Tools: Rust stable toolchain (cargo, rustc) in /opt/rust/bin; ...
+ Tools: Rust toolchain (cargo, rustc) on PATH; ...
- Cargo runs offline from vendored crates in /workspace/deps/vendor; ...
+ Cargo runs offline from the crate cache in $CARGO_HOME; ...
```

The held-out datasets have no s04 prompt. Their prompts are the or011 baseline prompt with the system name replaced. The Go datasets also replace the four Rust-specific phrases: build-only Go module configuration, `go test` with `-p 2`, the Go toolchain in `/usr/local/go/bin`, and the module cache in `$GOMODCACHE`.

no-exec changes four places in the baseline prompt:

```diff
- Both source snapshots are immutable except adding test files and build-only Cargo configuration.
+ Both source snapshots are read-only; this environment cannot compile or run them.
- Core requirement: determine whether the new spec faithfully models the behavior of new/source, using any method you choose.
+ Core requirement: determine whether the new spec faithfully models the behavior of new/source, using any method you choose. The source code cannot be built or executed here: read it, and run TLC on the specs.
- ... <=4GB heap. Cargo test commands need outer timeouts and --test-threads=2.
+ ... <=4GB heap.
- Tools: Rust toolchain (cargo, rustc) on PATH; Java /usr/bin/java; TLC ... Cargo runs offline from the crate cache in $CARGO_HOME; each source tree has a generated Cargo.lock.
+ Tools: a Java runtime for TLC only (java on PATH; no compiler, no build tools, no dependencies); TLC ...
```

The no-exec sandbox hides the JDKs, Maven, Cargo, rustup and Go, and puts on `PATH` a Java runtime built with `jlink` without the `jdk.compiler` module.

guard appends one paragraph to the baseline prompt:

```text
A changed or added guard counts as correct only when the real code has been checked at its boundary: a case the guard excludes is also refused by the code, and a case the code accepts is admitted by the guard.
```

## s06

The baseline prompts of the unused provisional specs are the s05 baseline prompts of the same update. The skill prompts append the body of [spec-code-faithfulness](../../spec-code-faithfulness/SKILL.md), without its front matter, to the baseline prompt.

## Judges

[judges/](judges/) holds the judge prompts:

| Prompt | Used for |
|---|---|
| [judge.md](judges/judge.md) | Datasets with an answer key, s05 |
| [judge-fc.md](judges/judge-fc.md) | The same, with a list of false claims, s06 |
| [judge-pool.md](judges/judge-pool.md) | Pooled judging of datasets without an answer key, s05 |
| [judge-pool-fc.md](judges/judge-pool-fc.md) | The same, with a list of false claims, s06 |
| [keygrade.md](judges/keygrade.md) | Grading the CI-bench checks against a provisional spec with TLC, before pooled judging |
