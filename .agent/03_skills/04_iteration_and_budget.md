# Skill: iterating cheaply, and what to re-check when

Fusion runs one job at a time on one thread. Every build and every dense scan is
wall-clock time that nothing can parallelise. Spend it deliberately.

## Order of work

| Stage | Where | Typical cost |
|---|---|---|
| 1. Think: geometry math on paper, in the intent | nowhere | free |
| 2. Pure functions + offline tests | plain Python | seconds |
| 3. Isolated build of the one component | Fusion, scratch document | seconds to a minute |
| 4. Full build + full verify | Fusion | the family's normal time |
| 5. Render | Fusion | small |
| 6. Finale: deferred sweeps, all configurations | Fusion | the largest block; once |

Do not skip down the list. A bug caught at stage 2 costs seconds; the same bug at stage
4 costs a full build each try.

## Fast loop rules

- **Smallest reproducer.** One component, default parameters, the fewest features that
  show the problem ([isolated build](../02_actions/06_isolated_component_build.md)).
- **Shrink expensive parameters while iterating** when the family has them (a pattern
  count, a grid size), then restore them. Never ship or report the shrunk values.
- **One change per build.** Two edits per build means two suspects per failure.
- **Know the normal time.** Record how long each stage takes for this family, so a slow
  job is recognised as slow rather than assumed dead.
- **Never wait by resubmitting.** Poll `echoes result <id>`.
- **Use `progress()`** in long payloads so the stage is visible from outside.

## What must be re-verified after a change

| You changed | Re-run |
|---|---|
| One component's geometry | Isolated checks for it, then the full verify once |
| A parameter default or range | Offline sync test, full verify |
| A shared pure function used by several components | Offline tests, full verify |
| Anything under `driver/ops/` | Driver offline tests, and the verify of **every** family that imports the changed helper |
| Only the verify payload | The payload; and make it fail once on purpose to prove the new check can fail |
| Only the intent text | Offline sync test |
| Export or fabrication code | Its offline tests; no Fusion build needed unless it reads the built model |

## Verification budget for families with many variants

When a family has N variants or configurations, "rebuild everything after every edit"
grows as N². Instead:

1. **Guard, then spot-check.** If a shared-code edit is behind a branch that only the
   new variant takes, rebuild **one** existing variant and compare it with its recorded
   baseline (volume, bounding box, face count). The full sweep over all variants is
   owed once, in the finale.
2. **Coarse scans while iterating, only for scans that merely check.** A dense probe
   grid that verifies a result can run at a few hundred points during iteration and at
   full density in the finale. A scan whose result **feeds construction** (it picks a
   dimension) is part of the geometry: coarsening it changes the design. Never treat
   that as a verification shortcut.
3. **Coexistence is pairwise while iterating.** A new variant is checked against one
   neighbour; the all-together build runs once at the end.
4. **Final-quality builds and renders once per variant.** Iterate in the family's
   preview mode if it has one, labelled as preview, never handed over.
5. **The finale is mandatory.** Before the work is called done, pay every deferred
   sweep once and report it. Until then the report says exactly which sweeps are owed.

## Baselines

A baseline is a recorded measurement of a body you do **not** intend to change: volume,
bounding box, face count. Take it before you edit, compare after.

- Identical baseline after your change: you did not disturb that body.
- A difference: you did, whether you meant to or not. Find out why before continuing.
- Baselines are for regression only. They never replace a formula-derived expectation
  for the feature you are building ([verification design](03_verification_design.md)).

## When the driver is unavailable

Do stages 1 and 2 fully. Write the payload and compile it offline
(`python -c "compile(open('payload.py').read(), 'payload.py', 'exec')"`). Report that
the live stages are owed. Do not present offline results as a verified build.

## Stop signals

| Signal | Do |
|---|---|
| A job runs far past the family's normal time | One queue check, then stop and tell the person |
| The same failure three times with three different "fixes" | Stop editing. Reduce to the smallest reproducer and measure instead of guessing |
| The fix needs a locked part, a look change or more cost | Stop. It is the owner's decision |
| You are about to widen a tolerance or delete a check | Stop. That is changing the claim, not fixing the part |
