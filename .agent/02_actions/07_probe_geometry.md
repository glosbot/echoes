# Action: probe geometry

Snippets for use inside an exec payload ([action 04](04_exec_payload.md)). All inputs
and outputs are millimetres; the conversions to Fusion's centimetres are inside the
helpers. The first five are the helpers of
`families/hello_box/05_tests/verify_hello_box.py`.

## Helpers (paste at the top of a payload)

```python
errors = []

def check(condition, message):
    if not condition:
        errors.append(message)

def close(a, b, label, tol=0.01):
    check(abs(a - b) <= tol, "%s: got %.4f expected %.4f" % (label, a, b))

def all_bodies(root):
    bodies = [root.bRepBodies.item(i) for i in range(root.bRepBodies.count)]
    for occ in root.allOccurrences:
        comp = occ.component
        bodies.extend(comp.bRepBodies.item(i) for i in range(comp.bRepBodies.count))
    return bodies

def bbox_mm(body):
    bb = body.boundingBox
    return ((bb.minPoint.x * 10, bb.minPoint.y * 10, bb.minPoint.z * 10),
            (bb.maxPoint.x * 10, bb.maxPoint.y * 10, bb.maxPoint.z * 10))

def inside(body, x, y, z):
    point = adsk.core.Point3D.create(x / 10.0, y / 10.0, z / 10.0)
    return body.pointContainment(point) == adsk.fusion.PointContainment.PointInsidePointContainment

def probe(body, x, y, z, expect_inside, label):
    check(inside(body, x, y, z) == expect_inside,
          "%s: (%.2f, %.2f, %.2f) expected %s" % (label, x, y, z, "material" if expect_inside else "void"))

def volume_mm3(body):
    return body.volume * 1000.0          # Fusion reports cm^3

def area_mm2(face_or_body):
    return face_or_body.area * 100.0     # Fusion reports cm^2
```

## Recipes

| Claim | Code |
|---|---|
| Exactly these bodies exist | `names = sorted(b.name for b in all_bodies(root)); check(names == [...], "bodies: %s" % names)` |
| Body is a closed solid | `check(body.isSolid, "%s is not solid" % body.name)` |
| Body is one piece | `check(body.lumps.count == 1, "%s has %d lumps" % (body.name, body.lumps.count))` |
| Outer size | `lo, hi = bbox_mm(body); close(hi[0] - lo[0], width, "width")` |
| Position | `close(lo[2], 0.0, "sits on z=0")` |
| Material here | `probe(body, x, y, z, True, "floor")` |
| Opening stays open | `probe(body, x, y, z, False, "cavity")` |
| Wall thickness t at a known wall centre `c` along x | `probe(body, c, y, z, True, "mid wall"); probe(body, c - t/2 - 0.1, y, z, False, "inner side"); probe(body, c + t/2 + 0.1, y, z, False, "outer side")` |
| Feature did something | `check(feature.faces.count > 0, "%s made no faces" % feature.name)` (needs the feature object; do it inside the component or return the feature from `build()`) |
| Untouched body unchanged | `close(volume_mm3(body), baseline_mm3, "volume", tol=0.01)` plus the bounding box |
| Sketch is what you drew | `check(sketch.profiles.count == n, ...)` and `close(sketch.profiles.item(i).areaProperties().area * 100.0, expected_mm2, "profile area", tol=...)` |

## Scene summary without a payload

```
python -c "import sys, json; sys.path.insert(0, 'driver/client'); import echoes_client as ec; print(json.dumps(ec.call('GET', '/api/introspect', timeout=70), indent=2))"
```

Returns, for the **active** design: design type, body count, and per body its name,
parent component, volume (cm³), bounding-box size and min/max points (mm), plus joints.
It is a quick look, not a check; it reads whatever document is in front.

## Coordinates: the trap

`all_bodies` above returns each component's **native** bodies, in that component's own
coordinates. That equals model coordinates only while the occurrence has not been
moved. For a moved or rotated occurrence, probe the occurrence's proxy bodies instead
(`occ.bRepBodies.item(i)`), which are in assembly coordinates.

## Probe placement rules

- Keep probes at least 0.1 mm away from any face. A point exactly on a face answers
  "on", which is neither inside nor outside.
- Compute probe coordinates from the parameters, never from numbers read off a build.
- One probe proves one point. For a claim about a region, place probes at its centre
  and near each boundary, on both sides ([skill 03](../03_skills/03_verification_design.md)).
- Dense scans (hundreds of points) are slow on Fusion's main thread. Keep them coarse
  while iterating ([skill 04](../03_skills/04_iteration_and_budget.md)).
