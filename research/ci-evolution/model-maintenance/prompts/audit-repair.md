spec/ is a TLA+ model of new-source/. verdicts.json holds claims that this model makes about the code, each with the verdict of a check against the code, its evidence and what the model has to say instead. The files of the runs are in evidence/. The claims were checked by several people who each saw a part of the model, so entries can overlap or contradict each other, and one repair can answer several.

Repair spec/ for every entry with `matters` true: there the model lacks a real execution, or allows one that the code cannot make. Some sessions wrote the verdict `true` where they meant that the reading had found a real difference, so go by `matters`, `execution` and `model`, not by the word. Think about the model as a whole first: which steps have to be split, which state is missing, which behavior is absent altogether. Then change the actions, and the properties, configurations and comments that become outdated with them. Open the code behind every repair. The verdicts say what is wrong, the code says what is right. If the code itself has a defect, the model reproduces it; keep the property that it breaks and report it. Keep the size of the model such that TLC still gets through its configurations: a detail that no conclusion depends on stays out.

Then make sure of the repairs. Every repaired or new step is reached by a configuration, and its result agrees with a run of the real code (the runs in evidence/ can serve). What has to hold from now on needs a property that a configuration enables and that reports a violation when you break a copy of the model in just that way. A property asks for no more than the code or its documentation promises. Never change a guard, a bound or a property just to make a check pass.

Keep the comments above the actions up to date: they say which step of the code an action is, and where.

{RATIONALE}

Most of these facts are in verdicts.json.

Write work/verdicts.json when you are done, with every entry of verdicts.json whose `matters` is true under its id: {"claims": [{"id": "...", "status": "repaired|note|refuted|open", "where": "<action, property or configuration>", "why": "<one sentence>"}]}. End with a report: what changed in spec/, the defects of the code, and what stays open.
