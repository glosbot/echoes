# Skill: verification design

A check is a claim plus the evidence that would falsify it. Design checks so that the
wrong part **fails**, not so that the right part passes.

## The ladder (cheap to expensive)

| Level | Proves | Misses | Cost |
|---|---|---|---|
| 0. Offline test | Math, data, schema sync, validation | Anything the kernel does | seconds, no Fusion |
| 1. Build completes | Code runs for these parameters | Everything about shape | one build |
| 2. Body count and names | Structure: nothing merged, split or left over | Shape | free |
| 3. `isSolid`, lump count, volume | Closed, one piece, roughly right amount of material | Where the material is | free |
| 4. Bounding box vs formula | Overall size and position | Anything inside the box | free |
| 5. Point probes | Material or void at chosen points | Everything between the points | cheap |
| 6. Feature health (`faces.count`), profile areas | The feature acted; the sketch is what was drawn | Whether it acted in the right place | cheap |
| 7. Interference, minimum distance | Parts do not collide; gaps exist | Fit quality, flex, tolerance | moderate |
| 8. Motion sweep | A moving part clears along its travel | Dynamics, friction | slow |
| 9. Render | A person can see it is the right object | Dimensions | moderate |
| 10. Physical part | Reality | Nothing | days |

Use the lowest level that can falsify the claim. Never report a higher level than ran.

## Feature AND neighbours

A feature probe aimed at the intended location passes when the feature is there. It
also passes, for a void, when that spot was already empty; and it says nothing about
where a misplaced feature went. For every feature, probe three kinds of place:

| Probe | Expect | Catches |
|---|---|---|
| **In** the feature | void for a cut, material for a boss | Feature missing |
| **Just outside** each boundary of the feature | the opposite | Feature too big, shifted, wrong size |
| **Where a mis-mapped feature would land**: mirrored across each axis, rotated onto the other planes, on the neighbouring body | unchanged from before | Wrong plane, wrong sign, cross-body bleed |

Add one **control probe** in solid material far from every feature and one in open
space: if those fail, the probe helper or the coordinate frame is wrong, not the part.

## Worked example: a through-slot in a side wall

Slot of width `w`, height `h`, centred at `(y0, z0)` in the wall at `x = X`, wall
thickness `t`.

| # | Point | Expect | Proves |
|---|---|---|---|
| 1 | `(X, y0, z0)` | void | Slot exists at the centre |
| 2 | `(X, y0 + w/2 - 0.2, z0)` | void | Slot reaches its width |
| 3 | `(X, y0 + w/2 + 0.2, z0)` | material | Slot is not wider |
| 4 | `(X, y0, z0 + h/2 + 0.2)` | material | Slot is not taller |
| 5 | `(X - t/2 + 0.1, y0, z0)` and `(X + t/2 - 0.1, y0, z0)` | void | Slot goes all the way through |
| 6 | `(-X, y0, z0)` | material | It did not also cut the opposite wall |
| 7 | `(y0, X, z0)` (axes swapped) | material | It did not land on the other wall pair |
| 8 | `(X, y0, floor_z / 2)` | material | It did not cut the floor |

Probes 6 to 8 are the ones that catch the sketch-plane trap
([traps](02_sketch_and_feature_traps.md)).

## Expected values come from the intent, not from the build

- Compute expectations from the parameters with the formula in the intent.
- Never copy a number from a build into the check ("it measured 30.2, so expect 30.2").
  That turns a check into a snapshot of the bug. A recorded baseline is legitimate only
  for *regression* of parts you did not change, and it is labelled as such.
- Share pure functions between the component and the payload for derived values; do
  not retype the formula twice.

## Configurations

One default build is one point in the parameter space.

| Add | Because |
|---|---|
| Each boolean feature switched off | The part without the feature must still be valid (`hello_box` rebuilds with `lid_enabled=False`) |
| The range ends of parameters that drive fits or wall thickness | Thin walls and interferences appear at the ends |
| One combination that used to break | Regression |
| One invalid input | The validation message appears, not a kernel traceback |

Budget them: [iteration and budget](04_iteration_and_budget.md).

## Tolerances in checks

| Quantity | Typical tolerance | Note |
|---|---|---|
| Bounding box of prismatic geometry | 0.01 mm | Exact kernel; anything larger is a real difference |
| Bounding box with splines or many small arcs | 0.05 to 0.5 mm | State why |
| Volume | relative 1e-4 | |
| Probe offset from a face | 0.1 to 0.2 mm | Smaller risks "on" |

A tolerance is part of the claim. Widening it to pass is changing the claim: say so.

## The VERIFY line

```
VERIFY:{"pass": true, "errors": []}
```

- Exactly one per payload. Extra keys are allowed (`"info": {...}` with measured numbers).
- Each error is one self-contained sentence with the numbers:
  `"base width: got 59.8000 expected 60.0000"`.
- Collect all errors; do not stop at the first. One run should tell the whole story.
- Catch exceptions around the whole body and report them as an error, so the line is
  always printed.

## What a payload must not do

- Pass because a check could not run. A skipped check is an error entry.
- Depend on a previous job's state. It gets its own scratch document and builds fresh.
- Print a second `VERIFY:` line from a helper.

## Review questions for any check

1. What wrong part would still pass this? (If you can name one, add a probe.)
2. Does it use numbers that came from the build?
3. Would it fail if the feature moved by one wall thickness?
4. Would it fail if the feature were cut on the wrong plane?
5. Is the non-default case covered?
