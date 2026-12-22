---
name: property-update
description: Update the safety and progress properties of a TLA+ suite after a code change. Use once the behavior model describes the new version.
---

## Acceptance criteria

Account for changed, retained and missing guarantees. Give a basis for each affected guarantee independent of the behavior being checked. The enabled checks taken together must admit an intended example and reject a nearby forbidden one when the evidence supports that distinction. Preserve genuine violations and identify any gaps or unresolved requirements.

For every new kind of value or state the update introduces, clears, reorders or reuses, follow it into unchanged consumers as well. Check the premise each consumer needs at the first point of use, including paths that never reach the usual outcome.
