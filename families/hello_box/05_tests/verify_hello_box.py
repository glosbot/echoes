# Verify payload for hello_box. Runs INSIDE Fusion through `echoes verify hello_box`.
# Injected globals: app, adsk, driver (the server: ensure_scratch / load_model / make_params), log.
import json
import traceback

errors = []


def check(condition, message):
    if not condition:
        errors.append(message)


def all_bodies(root):
    bodies = [root.bRepBodies.item(i) for i in range(root.bRepBodies.count)]
    for occ in root.allOccurrences:
        comp = occ.component
        bodies.extend(comp.bRepBodies.item(i) for i in range(comp.bRepBodies.count))
    return bodies


def bbox_mm(body):
    bb = body.boundingBox
    lo = (bb.minPoint.x * 10, bb.minPoint.y * 10, bb.minPoint.z * 10)
    hi = (bb.maxPoint.x * 10, bb.maxPoint.y * 10, bb.maxPoint.z * 10)
    return lo, hi


def inside(body, x, y, z):
    point = adsk.core.Point3D.create(x / 10.0, y / 10.0, z / 10.0)
    return body.pointContainment(point) == adsk.fusion.PointContainment.PointInsidePointContainment


def probe(body, x, y, z, expect_inside, label):
    check(inside(body, x, y, z) == expect_inside,
          "%s: (%.2f, %.2f, %.2f) expected %s" % (label, x, y, z, "material" if expect_inside else "void"))


def close(a, b, label, tol=0.01):
    check(abs(a - b) <= tol, "%s: got %.4f expected %.4f" % (label, a, b))


try:
    info = driver.ensure_scratch("hello_box_verify")    # never touches a user's document
    design = driver.scratch_design(info)                # the active design, proven to be that document
    root = design.rootComponent
    _mod, model_cls = driver.load_model("hello_box")    # reloads the family's modules
    p = driver.make_params("hello_box")                 # schema defaults
    w, d, h, t, cl = p.width, p.depth, p.height, p.wall, p.lid_clearance

    model = model_cls(root)
    check(model.build_artifact(p) is True, "build_artifact did not return True")
    bodies = {b.name: b for b in all_bodies(root)}
    check(sorted(bodies) == ["hello_box_base", "hello_box_lid"], "bodies: %s" % sorted(bodies))
    for name, body in bodies.items():
        check(body.isSolid, "%s is not solid" % name)

    base = bodies.get("hello_box_base")
    if base:
        lo, hi = bbox_mm(base)
        close(hi[0] - lo[0], w, "base width"); close(hi[1] - lo[1], d, "base depth")
        close(hi[2] - lo[2], h, "base height"); close(lo[2], 0.0, "base bottom z")
        probe(base, w / 2 - t / 2, 0, h / 2, True, "wall (+x)")
        probe(base, w / 2 - t / 2, d / 2 - t / 2, h / 2, True, "corner wall")
        probe(base, 0, 0, t / 2, True, "floor")
        probe(base, 0, 0, t + (h - t) / 2, False, "cavity")
        probe(base, 0, 0, h - 0.5, False, "open top")
        probe(base, 0, 0, h + 1.0, False, "above the box")

    lid = bodies.get("hello_box_lid")
    if lid:
        cx = w + 10.0
        lo, hi = bbox_mm(lid)
        close(hi[0] - lo[0], w, "lid width"); close(hi[2] - lo[2], 2 * t, "lid height")
        close((lo[0] + hi[0]) / 2, cx, "lid centre x")
        lip_half = (w - 2 * t - 2 * cl) / 2
        probe(lid, cx, 0, t / 2, True, "lid plate")
        probe(lid, cx + lip_half - 0.2, 0, 1.5 * t, True, "lip inside edge")
        probe(lid, cx + lip_half + 0.2, 0, 1.5 * t, False, "just outside the lip")
        probe(lid, cx, 0, 2 * t + 1.0, False, "above the lid")
        check(lip_half < w / 2 - t, "lip does not fit the cavity")

    # Neighbouring configuration: without the lid there must be exactly one body.
    p2 = driver.make_params("hello_box", lid_enabled=False)
    model_cls(root).build_artifact(p2)
    names = sorted(b.name for b in all_bodies(root))
    check(names == ["hello_box_base"], "lid_enabled=false bodies: %s" % names)
except Exception:
    errors.append("exception: " + traceback.format_exc())

print("VERIFY:" + json.dumps({"pass": not errors, "errors": errors}))
