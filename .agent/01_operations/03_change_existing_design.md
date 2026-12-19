# Operation: change an existing design

Goal: one requested change, landed in intent, code, schema and checks, with nothing else
moved.

## Before touching anything

1. Read `families/<family>/intent.md` and the family `README.md` (normal build time,
   special run instructions).
2. Check **locks** (intent section "Locks") and status. If the change touches a locked
   or already-made part: stop, tell the owner the cost (remake), wait for a decision.
3. Read the component code for the feature. Work out the existing geometry math before
   editing: the sketch plane plus the extrude distance gives each feature's span.
4. Classify the change:

| Kind | Touches |
|---|---|
| New or changed **parameter** | intent table + `get_model_schema()` + component default, same change |
| Changed **geometry rule** (formula, feature added or removed) | intent rule text + component + verify payload expectations |
| New **ground truth** from the owner | intent first (dated, tagged `[GT]`, the old value kept as superseded), then code |
| **Bug**: code disagrees with intent | code only; the intent was right |
| Shared helper in `driver/ops/` | every family that imports it must be re-verified |

## Loop

| Step | Do | Tool |
|---|---|---|
| 1 | Record a **baseline** before editing: the current `VERIFY:` line and, for bodies you will not touch, volume and bounding box | [05](../02_actions/05_run_verify.md), [07](../02_actions/07_probe_geometry.md) |
| 2 | Edit intent, then component, then schema | |
| 3 | Add or update probes for the changed feature **and its neighbours** | [skill 03](../03_skills/03_verification_design.md) |
| 4 | Iterate on the smallest build that shows the feature | [06](../02_actions/06_isolated_component_build.md) |
| 5 | Run offline tests | [13](../02_actions/13_offline_tests.md) |
| 6 | Run the full verify once | [05](../02_actions/05_run_verify.md) |
| 7 | Compare untouched bodies to the baseline. They must be identical | [07](../02_actions/07_probe_geometry.md) |
| 8 | Render if the change is visible | [09](../02_actions/09_render.md) |
| 9 | Update intent "Verification" and "Status"; report | [skill 12](../03_skills/12_reporting.md) |

## Guard rails

- **Keep old recipes valid.** If a part was made with the previous defaults, the intent
  must say which parameter values regenerate exactly that part, and a check should
  still build it.
- **New behaviour behind a parameter** when an existing made part depends on the old
  behaviour. Default it to whatever the owner decides, and record that decision.
- **A mis-scoped cut eats neighbours.** Any cut added after several bodies exist must
  name its `participant_bodies`.
- **Bounding boxes move** when you add a feature that sticks out (rail, boss, lip).
  Update the expected numbers from the formula, not from what the build happened to give.
- **Do not widen a tolerance to make a check pass.** Find the cause.
- **Do not tidy unrelated code** in the same change. It hides the real diff and can
  shift geometry you did not verify.

## Done when

- [ ] Intent, schema and component agree
- [ ] Full `echoes verify` passes after the last edit; the line is reported
- [ ] Untouched bodies match the baseline
- [ ] Offline tests pass (or the ones that could not run are named)
- [ ] The report says what changed, what was verified, what was not
