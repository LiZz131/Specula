The model says what it rests on, in two places.

At the head of base.tla, a section `What this model rests on` has one line for each aspect below. The usual abstraction is:

- Network: a message can be lost, delayed, overtaken by another one and delivered twice, but not altered or invented.
- Storage: what the code has waited for stays, what it has not waited for can be lost in a crash, and a crash can come between any two writes. Stored data does not rot.
- Clock: a timeout can fire at any moment, and the clocks of two processes say nothing about each other.
- Processes: each can stop at any point, loses its memory and starts again. None of them lies.
- Concurrency: tasks run in any order, and one action is only what no other task can see or change halfway.
- Callers and configuration: every public call can come at any time, also twice, with every argument and setting that the documentation allows. Callers do what the documentation demands of them.
- Versions: there is no usual abstraction. Say whether nodes and data of older versions are covered.
- Data: contents, sizes and encodings are left out.

Where model and code both follow the usual abstraction, the line says `as usual` and nothing more. Otherwise it says only what is different, and why that is right. What matters most is where the model is more optimistic than usual, because there it can hide a real execution. Look into the code before you write `as usual`.

What concerns one action or property stands above it, in one or two lines that start with `Rationale:`. Write such a line only for a fact that neither the action nor the code that it describes shows, and whose loss would hide a real execution or make the property wrong: a behavior that is left out, several steps of the code joined in one, a simpler condition or computation in the place of the real one, or a property that checks something else than what users rely on. Say why it holds. Use names of the code, not line numbers or runs.

Do not pile up. The comments describe the model as it is now, not how it came to be. When something changes, rewrite the line that is already there or remove it, instead of putting another one next to it, and do not tell what was true before. The model has a limited number of actions, so its comments do not grow with the number of updates. Say nothing twice, and keep it short: what the comments of the model already say about these things moves to its place or goes. The lines help the next reader to find a place. They are no evidence, and no reason to call a situation impossible. What users may rely on is a property, not a rationale.
