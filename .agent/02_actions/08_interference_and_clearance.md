# Action: interference and clearance

Point probes miss collisions between bodies. These checks find them. Run them inside an
exec payload ([action 04](04_exec_payload.md)) after the build, with mock hardware
(boards, screws, batteries, tools) built alongside the real parts.

None of these is wrapped by a driver helper; they are plain Fusion API. The reference
implementation of method B in this repository is
`families/icefinder/01_components/icefinder_v0_fx.py` (`intersect_volume`) and
`icefinder_v0_checks.py` (`static_interference`).

## A. Fusion's interference analysis (all bodies at once)

```python
def interference_mm3(design, bodies, include_coincident=False):
    """[(name_a, name_b, volume_mm3)] for every pair of `bodies` that overlap."""
    coll = adsk.core.ObjectCollection.create()
    for b in bodies:
        coll.add(b)
    inp = design.createInterferenceInput(coll)
    inp.areCoincidentFacesIncluded = include_coincident
    results = design.analyzeInterference(inp)
    out = []
    for i in range(results.count):
        r = results.item(i)
        out.append((r.entityOne.name, r.entityTwo.name, r.interferenceBody.volume * 1000.0))
    return out

hits = interference_mm3(design, all_bodies(root))
check(not hits, "interference: %s" % hits[:6])
```

Status: this is standard Fusion API, but no family in this repository calls it, so it
has not been exercised through this driver. Confirm it on a known-colliding pair first.

## B. Exact overlap volume of one pair (no change to the model)

```python
def intersect_volume_mm3(a, b):
    tbm = adsk.fusion.TemporaryBRepManager.get()
    x = tbm.copy(a)
    tbm.booleanOperation(x, tbm.copy(b), adsk.fusion.BooleanTypes.IntersectionBooleanType)
    return x.volume * 1000.0
```

Skip pairs whose bounding boxes do not overlap. An **empty** intersection makes the
boolean raise on some kernel versions; the reference implementation handles that
explicitly with a union-volume comparison. Do not wrap it in a bare `except`.

## C. Minimum distance between two bodies (clearance)

```python
def min_distance_mm(a, b):
    return app.measureManager.measureMinimumDistance(a, b).value * 10.0

close_enough = min_distance_mm(lid, base)
check(close_enough >= 0.2 - 1e-6, "lid/base gap %.3f < 0.2" % close_enough)
```

A distance of 0 means touching **or** overlapping; pair it with A or B to tell which.

By name, without a payload (bodies in the root component, or occurrences and bodies one
level below it, of the active design):

```
python -c "import sys, json; sys.path.insert(0, 'driver/client'); import echoes_client as ec; print(json.dumps(ec.call('POST', '/api/measure', {'target1': 'hello_box_base', 'target2': 'hello_box_lid'}, timeout=70), indent=2))"
```

Returns `result.distance_mm` in the job view. It measures whatever document is active.

## Which to use

| Question | Method |
|---|---|
| Does anything collide anywhere? | A over all bodies |
| How much do these two overlap; is it above a threshold? | B |
| Is the designed gap really there? | C |
| Does a moving part clear along its travel? | Move a temporary copy (or the occurrence) to stepped poses; B or C at each pose ([skill 10](../03_skills/10_assemblies_and_mechanisms.md)) |
| Can a tool reach? | Build a mock tool body on the approach axis; A or B against the parts |

## Rules

- **Designed contact is not a collision.** Press fits, heat-set inserts and glued faces
  overlap or touch on purpose. Keep an explicit allow-list of pairs with the reason, as
  `icefinder` does; never a blanket tolerance that hides real hits.
- **Use a small volume threshold** (for example 0.001 mm³) so numerical noise on
  coincident faces is not reported, and state the threshold in the result.
- **Mock bodies must be real size.** A mock that is `[EST]` proves only an estimate;
  say so.
- Pairwise checks grow with the square of the body count. Filter by bounding-box
  overlap first.
