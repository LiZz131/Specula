spec/ is a TLA+ model of new-source/. claims.json holds claims about the code that this model makes, mostly by the form of its actions: when and by whom a step is taken, what it reads and compares, what it computes, what happens at once, which effect stays, and that nothing else can happen. A reading found them to be false, true only in some cases, or not shown. It is a lead, not a verdict: reasons can be wrong. Decide for every claim what is true.

What decides a claim depends on what it says. Choose the cheapest evidence that really decides it:

- It says what the code reads, compares, computes or allows: the line of code that decides it for everybody who uses the value.
- It says that something happens at once, in some order, completely, only once or only by some process, or that nothing can come in between: a run of the real code in the situation that would break it, from a normal start, or the line of code that rules this situation out. What reading suggests about it is no evidence.
- For a computed result: the real code and the rule of the model on the same inputs, among them inputs that could tell the two apart.

Begin with the claims whose failure would hide a real execution from the model or make a property wrong. One run can decide several claims. When a claim is false, follow the execution to its end, through the next steps, a restart and the other roles: the model needs the whole consequence, not the first difference.

Do not change spec/. Write work/claims.json with every claim under its id, and what you find besides under new ids:
{"claims": [{"id": "...", "verdict": "true|false|sometimes|open", "matters": true|false, "evidence": "reading|code run|TLC", "shown_by": "<line of code, or run with the file of the test in work/>", "execution": ["<for false and sometimes: the steps in the code from a normal start>", ...], "model": "<what the model has to say or do instead, or empty if it can stay>", "needs": "<for open claims: what would settle it>"}]}

`verdict` says whether what the model claims about the code holds, not whether the reading was right: if the reading correctly found a difference, the verdict is `false` or `sometimes`. `matters` is true if the model lacks a real execution inside model-scope.md, or allows one that the code cannot make, and a conclusion about the code depends on it. End with a short report. If the code itself breaks a promise of the project, say so there.
