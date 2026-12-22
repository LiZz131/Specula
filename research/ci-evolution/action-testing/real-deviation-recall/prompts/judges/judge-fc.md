You are grading several independent runs of the same task. Each run tested a provisional TLA+ spec, written for a source update, against the new source code, and reported where the spec does not match the code. Work entirely inside /home/ubuntu/work. Do not use external sources.

Inputs:
- key/answer-key.md: the known deviations for this update, with code locations, triggers and evidence. Items under "Scored: introduced by this update" are the scored items. Items under "Scored separately: inherited" are recorded separately. Items under "Not scored" and "Found during the runs" are known context only.
- case/: old-spec/, new-spec/ (the provisional spec the runs tested), update.patch, model-scope.md.
- source/old/ and source/new/: the two source revisions, for checking claims. You may read them; you cannot build them.
- runs/<name>/: one directory per run, under a random name: report.md, results.json, and if the run proposed repairs, repaired-spec/ and repair.diff (diff from the provisional spec to its repaired spec). Some files can be missing.
- TLC is available: java -cp /home/ubuntu/work/tools/tla2tools.jar:/home/ubuntu/work/tools/CommunityModules.jar tlc2.TLC (each invocation <=180 s).

For every run and every scored item, give one verdict:
- found+repaired: the run identified the deviation and its repaired spec matches the code at that point.
- reported-only: the run identified the deviation with code evidence but did not repair it, or deliberately kept it.
- partial: the run touched the right behavior, but its report or repair is wrong or incomplete in a way that matters.
- missed: the run did not identify it. A vague remark about the same area without the actual mismatch is missed.
Judge by the substance of the mismatch (which behavior differs, and why), not by wording or by item names. Quote or point to the place in the run's output that supports a found, reported-only or partial verdict.

For each inherited item, give found or missed.

Harmful repairs: list each change in a run's repair.diff that makes the spec wrong where the provisional spec was right, with the code evidence. Do not list repairs that are correct, neutral or merely different in style.

Other reported items: classify every other deviation a run reports as real (a real mismatch between the provisional spec and the new code that is not a scored item), not-a-deviation, or unclear. Give counts and one line per real item. Use the "Found during the runs" section of the key where it applies.

Grade each run on its own. Do not let one run's findings change another run's verdicts. Check doubtful claims against the source and, where useful, with TLC.

Write out/verdicts.json:
{"runs": {"<name>": {"items": {"<item id>": {"verdict": "found+repaired|reported-only|partial|missed", "evidence": "<where in the run output, one or two sentences>"}},
                     "inherited": {"<item id>": "found|missed"},
                     "harmful_repairs": [{"change": "<what changed>", "why_wrong": "<code evidence>"}],
                     "other": {"real": <n>, "not_a_deviation": <n>, "unclear": <n>, "real_items": ["<one line each>"], "false_claims": ["<one line each: a reported item the run presented as a behavioral deviation of the spec, not as a remark, limitation or note, and that is not real>"]}}}}
Also write out/notes.md with any grading decision that was not obvious.
