# Action testing

Start with the [existing framework](../etcd-v0-v3/agent-runs/action-framework-final/). Its [runner](../etcd-v0-v3/agent-runs/action-framework-final/out/framework/runner.py) compares a single implementation call with a model action. Both sides must agree on the observed pre-state and input before comparing return values, state and messages. A failure to construct matching inputs is a separate outcome.

| Task | Where to start |
|---|---|
| Check the comparator without running either adapter | [Unit tests](../etcd-v0-v3/agent-runs/action-framework-final/out/framework/test_runner.py) |
| Run code-derived inputs or replay model-derived inputs | [Commands and prerequisites](../etcd-v0-v3/agent-runs/action-framework-final/README.md) |
| Adapt to another target | [Protocol](../etcd-v0-v3/agent-runs/action-framework-final/out/framework/protocol.schema.json) and [adapter instructions](../etcd-v0-v3/agent-runs/action-framework-final/out/framework/regenerate-adapters.md) |
| Inspect which seeded mistakes were detected | [V02 mutation evaluation](mutation-evaluation/) |
| Compare agent prompts on real update deviations | [Real-deviation recall](real-deviation-recall/) |
| Check a provisional spec against the new code with a goal-only prompt | [Faithfulness skill](spec-code-faithfulness/SKILL.md), appended to the baseline prompt of [real-deviation recall](real-deviation-recall/README.md#s06-a-faithfulness-skill) |

The [etcd Raft results](../etcd-v0-v3/agent-runs/action-framework-final/out/final-results.json) cover 479 code-derived and 174 model-derived instances per revision. The two sets overlap. A passing comparison establishes agreement on the tested observations. Global reachability and behavior across multiple steps require separate checks.
