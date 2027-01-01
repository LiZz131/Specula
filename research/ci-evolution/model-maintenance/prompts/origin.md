Say for every bug whether this change brought it in. The question is whether the failure was possible before, not how often it showed.

- `INTRODUCED`: the change added the faulty step, or broke something that other code relies on. Also if the change promises something new that does not hold because of an older fault. Then name the older fault.
- `NEWLY_EXPOSED`: the fault is older, and this change opened the first way to it.
- `PRE_EXISTING`: the same failure was possible before.
- `UNKNOWN`: the evidence does not tell.

Decide it from the code and from what your runs and TLC showed. old-spec/ is the model of the old code. Run old-source/ only if this does not decide it, and then look whether the run got to the step that goes wrong: a pass that never got there says nothing. If there is a main-source/, it is the target branch without this change, and old-source/ is older. Then "before" means main-source/: run the test there, and that version decides.
