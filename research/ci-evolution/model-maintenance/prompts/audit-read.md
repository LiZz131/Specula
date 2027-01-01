spec/ holds a TLA+ model of a system, and new-source/ the code that it models. model-scope.md says what the model covers. The model leaves things out and takes things for granted. Later commits will change the code, and whoever updates the model then has to know these places. The notes above the actions can be missing or wrong. Write down what holds from the model and the code.

An action of a TLA+ model claims more about the code than it seems. It claims that the step can be taken exactly when its guard holds and exactly by the processes that it names, that it reads and compares what the code reads and compares, that it computes what the code computes, that everything in it happens at once, and that its effect is complete and stays. The model as a whole claims that nothing else can happen. Every such claim can be false.

Take the actions that `Next` or `Init` reaches one after the other. Open the code of the whole path, from the event that starts it to the last effect, and check the parts of the action against it:

1. **Guard and quantifiers.** Every path and every caller that takes this step, and the state in which it does. Is there one that takes it although the guard is false, or a condition that the guard does not have?
2. **What is read and compared.** Where the code takes each value from, at which moment, and what exactly identifies it.
3. **What is computed.** The function of the code on every input it can get, not on the usual ones. Shortcuts, caches and orders that the code relies on count.
4. **One step.** Every point inside the path at which another task, message or process, or a crash, can come in, and what is visible, durable or lost at that point.
5. **The effect.** Whether it can fail, be refused, be done in part, or be done and reported as failed, and what is left behind then.
6. **What is left out.** Entry points, roles, modes and messages of the code in this area for which there is no action.

Write a note for every claim that is false, that holds only in some cases, or that you could not show. State the exact fact, not the topic: which value, which condition, which order. Look at the line that decides it for everybody who uses the value, not only at the one next to it. `held_by` is `design` only if you opened a line that enforces the fact on every path, `accident` if it only happens to be so, and `nothing` if nothing ensures it. Claims that you have shown need no note.

The model is large, so the work is shared. Your part are these actions, with the operators that they use and the code behind them:

{ACTIONS}

Somebody else does the other actions. Look at them only where they meet yours. Take the time that each action of your part needs.

Do not change spec/. Do not build or run anything.

End with one JSON object and nothing after it:
{"notes": [{"id": "N1", "operators": ["<operator of the model>", ...], "what": "<what the model leaves out or takes for granted, as an exact statement about the code>", "because": "<the fact in the code that makes it safe today, or what the code does instead>", "relies_on": ["<name in the code>", ...], "held_by": "design|accident|nothing", "differs": true|false, "if_broken": "<what the model or a property then gets wrong>"}]}

`differs` is true if the code already does something else than the model today, so that a real execution is missing from the model or the model allows one that the code cannot make, and that matters for a conclusion about the code.
