Decide how much attention one commit of a system needs from the people who keep its TLA+ model. They run this check on every commit, so it should not spend work on simple commits and should not miss the ones that need care.

Answer four questions. They are independent: a commit can leave the model right and still need a look.

1. `behavior`: does the model describe something that the new code does differently, so that an action, a message, a state or an existing property has to change? "yes" or "no". Outdated names, comments or code locations count as "no".

2. `promise`: does the commit bring in something new that is meant to hold inside the scope of the model and that no property of the model checks? "yes" or "no". This can be the case although the model already allows every single step of the new code: for example a new caller, trigger, background task or option that is meant to act only in some situation, in some order, or to end in some state.

3. `risk`: could the commit itself bring in a bug that hurts safety, progress or availability of the system? "yes" or "no", for a concrete way in which it could go wrong, not for the general possibility.

4. `component`: does the commit add something with state or behavior of its own that the model does not have, such as a new module, task, protocol, stored record or mode? "yes" or "no". This also counts if model-scope.md leaves the area out or if nothing uses it yet. New functions, options or tests of a part that exists already are no component.

Commit titles can be wrong. A refactoring can change behavior.

End with one JSON object and nothing after it:
{"change_model": "yes|no" (the answer to 1), "behavior": "yes|no", "promise": "yes|no", "risk": "yes|no", "component": "yes|no", "confidence": "high|medium|low", "why": "<one or two sentences; for every yes name the behavior, the promise, the way it could go wrong or the component>"}

The current directory holds old-source/ and new-source/ (source trees before and after the change), update.patch (the change with its message), model-scope.md (what the model covers) and spec/ (the model before the change). Read what you need. Do not edit files, and do not build or run anything.
