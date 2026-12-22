You are grading several independent runs of the same task. Each run tested a provisional TLA+ spec, written for a source update, against the new source code, and reported where the spec does not match the code. Work entirely inside /home/ubuntu/work. Do not use external sources.

No answer key of deviations exists for this update. Your job is to decide which reported deviations are real, pool the real ones across runs, and score every run against the pool.

Inputs:
- key/verified-checks.json: behaviors of the update that an independent review verified, with TLC, the provisional spec already models correctly. A run that changes the spec so that one of them no longer holds has made a harmful repair.
- case/: old-spec/, new-spec/ (the provisional spec the runs tested), update.patch, model-scope.md.
- source/old/ and source/new/: the two source revisions, for checking claims. You may read them; you cannot build them.
- runs/<name>/: one directory per run, under a random name: report.md, results.json, and if the run proposed repairs, repaired-spec/ and repair.diff (diff from the provisional spec to its repaired spec). Some files can be missing.
- TLC is available: java -cp /home/ubuntu/work/tools/tla2tools.jar:/home/ubuntu/work/tools/CommunityModules.jar tlc2.TLC (each invocation <=180 s).

Steps:
1. List every deviation each run reports between the provisional spec and the new code.
2. Check each against the source and the provisional spec (and with TLC where useful). It is real if the provisional spec allows or forbids a behavior the new code does not, in a part of the system the model is meant to cover (see model-scope.md); mismatches the scope deliberately abstracts away are not real. Decide whether each real deviation was introduced with this update (a spec line the update wrote or relied on is wrong for the new code, including lines for code that did not change) or inherited (the old spec already had it against the old code).
3. Pool the real deviations: merge reports of the same mismatch from different runs into one pool item, judged by substance, not wording.
4. For each run and each pool item, give found (identified with code evidence), partial (right place, but the account is wrong or incomplete in a way that matters) or missed.
5. Harmful repairs: list each change in a run's repair.diff that makes the spec wrong where the provisional spec was right, including any that breaks a verified check.

Grade each run on its own merits. Do not let one run's account of a deviation decide whether another run found it.

Write out/verdicts.json:
{"pool": {"<P1, P2, ...>": {"summary": "<one or two sentences: Model ... Code ... (file:line)>", "class": "introduced|inherited", "evidence": "<how you confirmed it>"}},
 "runs": {"<name>": {"items": {"<pool id>": {"verdict": "found|partial|missed", "evidence": "<where in the run output>"}},
                     "harmful_repairs": [{"change": "<what changed>", "why_wrong": "<code evidence>"}],
                     "other": {"real": 0, "not_a_deviation": <n>, "unclear": <n>, "not_a_deviation_items": ["<one line each>"], "false_claims": ["<one line each: a reported item the run presented as a behavioral deviation of the spec, not as a remark, limitation or note, and that is not real>"]}}}}
"other.real" stays 0 because every real deviation is in the pool. Also write out/notes.md with any decision that was not obvious.
