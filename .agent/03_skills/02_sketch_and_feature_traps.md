# Skill: sketch and feature traps

Each of these produced a build that **reported healthy and was wrong**. The common
thread: Fusion does not fail when geometry lands in the wrong place.

## 1. Never assume a sketch plane's axis mapping

On the XZ and YZ planes, and on offset or face-based planes, sketch `(u, v)` does not
map to model axes the way you would guess, and the sign of one axis may be flipped.
A slot drawn "along Z" can land along Y, inside the part, as a hidden tunnel, while
every probe you aimed at the intended spot still passes.

**Rule:** compute every point in model space, convert it, then draw.

```python
def sk_pt(sketch, x_mm, y_mm, z_mm):
    """Model-space mm -> a point in this sketch's own coordinates."""
    return sketch.modelToSketchSpace(adsk.core.Point3D.create(x_mm / 10.0, y_mm / 10.0, z_mm / 10.0))

p0 = sk_pt(sk, 0, y0, z0)
p1 = sk_pt(sk, 0, y1, z0)
sk.sketchCurves.sketchLines.addByTwoPoints(p0, p1)
```

For shapes with an orientation (slots, rectangles, text), build them from converted
points; do not use "width along u" helpers on a non-XY plane. Reference:
`families/te_sign/01_components/te_sign_v3_layers_common.py`.

Only the plain XY plane at the component origin can be trusted to match model X and Y.

## 2. A cut that lands in empty space does not fail

The feature is created, reports healthy, and changes nothing.

- Check `feature.faces.count > 0` for every cut and join that matters.
- Probe the place the cut should be (void) **and** the places it might have gone:
  the mirrored position, the other two axes, the neighbouring body
  ([verification design](03_verification_design.md)).

## 3. Overlapping sketch shapes fragment into many profiles

A rounded slot drawn as a rectangle plus two circles becomes many small profiles
(dozens per sketch when repeated), and the boolean that follows is several times slower.

**Rule:** one closed outline per shape. For a slot: two lines and two three-point arcs,
with the shared endpoints taken from the **same** computed points so the loop closes
exactly. One shape, one profile.

## 4. Closed loops: share points, do not chain end points

Chaining curves through `curve.endSketchPoint` can produce a crossed ("bow-tie") loop:
Fusion may re-orient a three-point arc, so its end point is the point you passed as the
start. The build stays healthy and the feature lands in the wrong place.

- Compute every vertex independently; pass the same point value to both curves that
  meet there.
- Before extruding, assert the sketch's **profile count** and compare each profile's
  **area** with the closed-form value:
  `sketch.profiles.item(i).areaProperties().area * 100.0` is mm².

## 5. A closed stroke also encloses a big profile

A thin engraved line drawn as a closed ring of overlapping shapes creates the thin
profiles you want **and** one large profile for everything the ring encloses. Cutting
"all profiles" removes the whole enclosed area.

- Never extrude `get_all_profiles()` blindly.
- Select profiles by a property you can compute: area within an expected band, loop
  count, or a point known to be inside.

## 6. Profile index is not stable

`sketch.profiles.item(0)` is whatever Fusion numbered first. It is only safe when the
sketch has exactly one profile. With several, select by area, loop count or centroid.
`SketchOps.get_profile(i)` returns `None` past the end rather than raising: check it.

## 7. Bounding boxes include everything attached

A rail, boss, lip or rib that rises above a nominal surface is part of the body's
bounding box. Derive expected sizes from the formula that includes add-ons, and when a
box is "wrong" by a small fixed amount, look for the add-on before the bug.

## 8. Cross-body bleed

After two or more bodies exist, an unscoped cut goes through all of them. Scope every
late cut with `participant_bodies=[...]`. Then probe the neighbour body at the place the
cut would have hit it and expect material.

## 9. Coincident faces

- A cut ending exactly on the exit face can leave a sliver: cut 1 mm past.
- A join whose face only touches the target can stay a separate lump or leave an
  internal face: overlap by a fraction of a millimetre.
- A probe exactly on a face answers "on": keep probes 0.1 mm or more off every face.

## 10. Moving parts: occurrences, not bodies

To reposition a part without rebuilding (exploded view, travel check), build it as its
own occurrence and set the occurrence transform. The transform can only be set on an
occurrence addressed from the root context (the artifact occurrence's
`childOccurrences`, not the component's `occurrences`).

## 11. Python is cached, dialogs freeze, direct mode forgets

| Trap | Effect | Counter |
|---|---|---|
| Fusion caches imported modules | Your edit does not run | `driver.load_model(...)` first; for modules it does not watch, pop them from `sys.modules` |
| `ui.messageBox` in a build path | Fusion and the driver freeze until a person clicks | Raise or print the traceback |
| Direct-modelling design | No timeline: groups, feature checks and `clear_all`'s timeline sweep behave differently | Scratch documents are parametric by default; keep it so |
| Two Fusion instances | A dialog, and two drivers fighting for one port | Never launch Fusion |

## Quick self-check before you trust a build

- [ ] Every non-XY sketch point went through `modelToSketchSpace`
- [ ] Every repeated cut is one closed outline per shape
- [ ] Profile count and areas asserted where a loop was hand-built
- [ ] Every important cut and join checked for `faces.count > 0`
- [ ] Every late cut scoped to its bodies
- [ ] Probes cover the feature, its neighbours and the wrong-axis positions
