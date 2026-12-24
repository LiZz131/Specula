# TLC evidence

Work in this directory. Use `python3` for scripts. Put helpers under `work/` and let the launcher manage `.runs/`. Use the real module and configuration names, with the module last.

```sh
./tlc --watch work/scenarios.txt -simulate num=500 -depth 80 -config spec/Update.cfg spec/Update.tla
./tlc --report
```

Each line gives a label, invariant names and a pure single-line TLA+ state predicate. For an implication, include its enabling condition.

```text
arrived :: Safety,TypeOK :: phase = "ready"
```

Read `obligations.json` for the checks that each supplied configuration enables. If empty, read the supplied modules. Keep copies of all candidate modules together in `work/` when adding wrappers. Other module sets are marked `different-input`. So are earlier runs once you edit `spec/`, so run their checks again. Use `--audit` for global invariant returns without scenarios. Ordinary runs have no scenario evidence.

- EVALUATED means all named invariants returned together at least once. FALSE indicates a violation.
- NOT_OBSERVED means no match was seen in this search.
- NOT_ACTIVE means a matching state was seen but a named invariant was outside the runtime list.
- NO_JOINT_RESULT means no single matching visit produced all the returns.
- UNVERIFIED means instrumentation or execution failed.

`./tlc --report` lists unresolved groups. Cite `.runs/evidence.csv` for the predicates, joint visits and failures. Full records are in `.runs/report.json` and each `.runs/NNN/` directory, including snapshots, logs and available traces. Matching state sequences alone cannot certify replay. Check action and temporal properties separately.

A call stops after 30 seconds by default. Set `--seconds N` to run as long as the check needs. There is no total limit. Runs with `--watch` or `--audit` use one worker. Add `-workers N` to other runs. TLC gets the default Java heap. Set `TLC_JAVA_OPTS`, for example to `-Xmx8g`, to change it. Timeouts give partial evidence. Add `--check-deadlock` to retain TLC's configured deadlock behavior.
