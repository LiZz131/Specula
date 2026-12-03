# 1. Agent traits in the registry; a hand-written matrix checked by a test

Date: 2026-12-03

## Context

Shared code decides per-agent behavior by comparing agent names, for example "only Codex writes its final answer to a separate file" or "these agents can compact their session natively". The agent registry (`src/specular/adapters/agents/`) gives each agent one agent spec, so shared code can read a fact from the spec instead.

`docs/agents/README.md` already has a matrix of 25 user-facing capabilities, with a support status (supported, partial, unsupported, pending) for each agent. Two questions follow: what the registry holds, and how the matrix stays in step with it.

## Decision

The registry holds **agent traits**: internal facts that shared code branches on. A trait is added by the change that first reads it, so the set starts empty. Traits are not capabilities. Most capabilities have no trait, because no shared code branches on them, and some traits (such as a last-message file) are mechanisms, not capabilities.

The matrix stays hand-written. A unit test checks it against the registry:

- the matrix columns equal the registered agents;
- for each trait that maps to a matrix row (the mapping lives in the test), a true trait means the cell is supported or partial, and a false trait means unsupported or pending.

Other rows are reviewed by hand.

## Alternatives considered

- **One shared capability set**: give every agent spec a field for each of the 25 capabilities and branch on those. Rejected: the capabilities are named by outcome for users and carry four statuses, while code needs yes/no facts about mechanisms. Most fields would never be read, and the facts code does need would have to be squeezed into user-facing names.
- **Generating the matrix from the registry**: rejected for the same reason. The registry knows only the traits code reads, so it cannot produce most rows, nor the partial and pending statuses, the footnotes or the wording, which come from reading the code and testing each agent. A generated table would either lose that content or force it into the registry as documentation data.

## Consequences

- Adding a trait is cheap and local: one field, its value in each agent spec, and, if it matches a matrix row, one entry in the test's mapping.
- The matrix can drift on rows that have no trait; review catches that, not the test.
- A change that flips a trait without updating the matrix (or the reverse) fails the test.
