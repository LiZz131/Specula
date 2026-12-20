# Drawing a diagram for one finding

## Goal

Draw what helps a maintainer understand one model-checking finding: how the violation comes about, and whatever a single counterexample does not show on its own (other routes, what every route has in common, what the fix or a missing fault removes, the loop a liveness violation is stuck in). A maintainer who does not read TLA+ should be able to follow it within a minute or two.

How to get there is your call: the abstraction, how many pictures, whether to merge repeated steps into a loop, whether to slice, whether to show the counterexample's path, whether a control picture helps, how to lay it out. Adapt to the finding; nothing about its kind (liveness, counters, long traces, big state spaces) rules a picture out.

## The two fixed rules

1. Faithful. Every node, edge and highlight comes from a TLC run: the graph recorded by `PADSynth`, or a TLC trace overlaid with `overlay_trace.py`. Box text is computed from the state, so it says what the state is. An edge label must be true of every step it names. Anything you add by hand (a note, a grouping, an "×N") is visibly marked as an annotation and explained in the caption.
2. Honest about coverage. The caption says what the picture covers: which config and bounds, whether the search was exhaustive (all routes within the bounds) or only explored part of the state space (then: "routes seen", not "all routes"), and what the abstraction hides.

## Inputs (in your directory)

The TLA+ model, the config that reproduces the finding, the TLC output with the counterexample, and the bug description (`BUG.md`).

## Tools (in `{{tools_dir}}`; copy `PADSynth.tla` next to your module)

- `PADSynth.tla`: TLC records an abstract graph while it explores.
  - `SynthNodes(name, Alpha, Bad)` (CONSTRAINT conjunct): nodes are the values of `Alpha`, a string you compute from the state (`"\\n"` for line breaks); nodes where `Bad` holds are red. Make `Bad` a function of `Alpha`.
  - `SynthEdges(name, Alpha, Labels, AL)` (ACTION_CONSTRAINT conjunct): one edge per step between different nodes, labelled by every label `l` whose action `AL(l)` the step satisfies ("?" if none).
  - `SynthEdgesV(name, Alpha, V, Labels, AL)`: same, but any step that changes `V` (which should contain `Alpha`) is recorded, so a step that changes `V` but not `Alpha` becomes a self-loop. Use it to fold repetition (a counter, an attempt number) into a loop on one node.
  - `SynthWrite(name)` (POSTCONDITION): writes `<name>.dot`, prints node/edge counts and whether the search was exhaustive. Note: a CONSTRAINT that cuts the search still reports exhaustive; say so if you add one.
- `run_pad.py <dir> <Module.tla> <cfg> <name> [-m heap] [-M offheap] [-w workers] [-t minutes]`: runs TLC, writes `<name>.tlc.out`, renders `<name>.png`, the slice `<name>-slice.png` (nodes on some path from an initial node to a red node; everything if nothing is red) and `<name>.json` (nodes and edges, for your own processing).
  - Choose memory and workers within the remaining Specular run budget. Heap and off-heap count together. If rejected, reduce the request or wait for another TLC run to finish.
- `overlay_trace.py <diagram.dot> <tlc.out> <out.dot>`: draws a TLC counterexample on the diagram (path bold blue; a liveness lasso's loop bold red with its nodes red). Use `PD_Alias == SynthAlias(Alpha, Labels, AL)` for `SynthEdges` or `PD_Alias == SynthAliasV(Alpha, V, Labels, AL)` for `SynthEdgesV`, with the same arguments as in the diagram. Run TLC on the finding's own config with `ALIAS PD_Alias`. Then `slice_dot.py` / `dot -Tpng` as you like. An abstract graph can contain loops that no real behaviour takes; the overlaid lasso is a real one.
- Graphviz `dot` is installed; you may restyle the DOT (layout, ranks, clusters, colours, HTML labels, a subset of the recorded graph) as long as rule 1 holds.
- `check_faithful.py <final.dot> <name>.json [...]`: checks rule 1 on a finished picture. Every visible box must carry a recorded node's text or be marked as an annotation (dashed or borderless, or text starting with "annotation"/"legend"/"note"); every arrow between recorded boxes must be a recorded edge with its recorded label. Run it on each delivered DOT; it must report 0 problems.
- `{{example_dir}}`: a worked example for an unrelated bug (mechanics only).

## Technical notes

- Prefix your definitions (e.g. `PD_`): the models define many names. `\o` needs `Sequences`.
- Under SYMMETRY, `Alpha` must be symmetric (talk about "the thread in release()", not a fixed thread), or drop the SYMMETRY line.
- History variables are cumulative; if `Bad` uses one, reflect it in `Alpha`.
- Liveness: the diagram run checks no temporal property (use the safety spec, e.g. `MCSpec`); the counterexample run keeps the original `SPECIFICATION`/`PROPERTY` plus the ALIAS.
- Re-running TLC with an ALIAS (or from another root module) usually yields an equivalent counterexample, not the recorded one state for state: independent steps may be ordered differently, and a liveness lasso may differ. Use the rerun and say in the caption how it relates to the recorded one; matching it exactly is not worth extra runs.

## Deliver

The picture(s) (PNG and DOT), your module(s) and cfg(s), and `CAPTION.md` (for the maintainer, plain language: how to read it, what it shows, what it covers). Report back: the files, the counts, TLC run times, how many TLC runs you made, the `check_faithful.py` output, and anything that could mislead a reader.
