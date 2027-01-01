Update the TLA+ model in spec/ and its properties for the code change from old-source/ to new-source/, and find the bugs of new-source/ that the change brings in or touches.

list.json holds what an earlier reading found to be settled: steps that change or take something for granted that may no longer hold, promises of the new code, components that the model does not have, code outside the model that sees something new, and risks of the change. Three people wrote it, each from another point of view: what the model says, what the users of the changed code rely on, and what can happen to each new or changed thing. So entries overlap, and one situation can stand behind several of them. Put these together first and settle them in one run. The list is a lead, not a verdict: entries can be wrong, and it can be incomplete. Go through every entry and add what you find yourself.

Before you read the promises of the list, derive from new-source/, its documentation and its tests what the changed code must guarantee, also in the special cases: one process only, a setting switched off or on, an old peer, a refusal, a manual call. Add what the list does not have.

What settles an entry depends on what it says, not on its kind. Choose the cheapest evidence that really decides it:

- It says what the code reads, compares, computes or allows: the line of code that decides it for everybody who uses the value.
- It says that something happens at once, in some order, completely, only once or only by some process, or that nothing can come in between: a run of the real code in the situation that would break it, from a normal start, or the line of code that rules this situation out. What reading suggests about it is no evidence, neither for the code nor for the model.
- It says what has to hold from now on: a property that a configuration in spec/ enables says it, TLC reached the case it is about, and the same configuration reports a violation when you break a copy of the model in just that way. A run of the real code shows that it holds today. It does not replace the property, which has to notice when a later change breaks it. If a promise has several parts, such as an order, a choice among several, or an end that is reached without something else, each part needs a property that notices when only this part breaks.
- It is a step that you added or changed: its result was compared with a run of the real code, also on inputs that could tell the two apart.

If the model or a property is wrong, repair it together with whatever the repair makes outdated, and base the repair on the code. This holds for old mistakes as well as for those of this change. Never change a guard, a bound or a property just to make a check pass. If the code breaks a promise, keep the model and the property and report the bug.

Before you rely on an action that this change touches, compare the whole action with the code once, also the parts that the change left alone.

Keep the comments above the actions up to date.

{RATIONALE}

Leave an entry open only if you cannot decide it here.

{STORE}

At the end, think of the situations that are new with this change or matter more because of it, and of the promises, old and new ones, that have to hold there. A property that passes says nothing about a situation in which no configuration enables it, that no configuration reaches, or that its own condition leaves out. If you can name the configuration that gets there with the property enabled, go on to the next one. Only where you cannot, break a copy of the model so that the promise fails in just this situation, and see whether any configuration reports it. If none does, add a configuration, a wider condition or a property, until the copy is reported and the intact model passes. Most changes bring few such situations, and some bring none.

Write work/entries.json when you are done, with every entry of list.json under its id and your own ones under new ids:
{"entries": [{"id": "...", "what": "...", "status": "settled|open", "evidence": "reading|code run|TLC", "result": "<what is true now, with the line of code, run, or property and configuration; for a promise also the broken copy that was reported>", "kept_as": ["<only for `promises`: the entries of evidence/promises.json that say the same, not less, from now on>"], "needs": "<for open entries: what would settle it>"}]}

Report every bug in new-source/ that you found, however it was found. One root cause is one entry. Put bugs that this change brought in first, then the most serious ones. Say what goes wrong and how it gets there from a normal start, with file and line, and give the evidence: a run of the real code, a TLC trace, or reading only. Leave out missing documentation, behavior that the code intends, and states that no execution reaches. A failure behind a setting that only a test can turn on belongs into the notes, not among the bugs.
