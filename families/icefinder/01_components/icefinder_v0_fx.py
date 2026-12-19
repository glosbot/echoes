"""IceFinder_v0 - small LOCAL Fusion helpers (TemporaryBRepManager solids, base features, probes).

Why local: the family carries its own small helpers, so it does not depend on the shared ops modules and
imports no base-part module at build time.  The technique is the house
TBM pattern (temporary boxes / cylinders / half-spaces, booleans, ONE base feature per part).

Units: every argument here is in MILLIMETRES; conversion to Fusion's centimetres happens only inside.
adsk is imported inside the functions only, so this module imports offline (pure helpers are testable).
Loud: every failed boolean / transform / empty result raises FxError.
"""
import math


class FxError(RuntimeError):
    pass


# ----------------------------------------------------------------------------------------------
# pure frame helpers (mm)
# ----------------------------------------------------------------------------------------------
def frame(deg):
    """Radial frame at angle deg: er along the ray, et = CCW normal (s direction)."""
    a = math.radians(deg)
    return (math.cos(a), math.sin(a), 0.0), (-math.sin(a), math.cos(a), 0.0)


def rs_xyz(deg, r, s, z):
    er, et = frame(deg)
    return (er[0] * r + et[0] * s, er[1] * r + et[1] * s, z)


DRAWER_DEG = 60.0   # the drawer frame: d along the 60-deg ray, t toward 150 deg (= the CCW normal) [BASE]


def dt_xyz(d, t, z):
    return rs_xyz(DRAWER_DEG, d, t, z)


def rect_obb(poly):
    """Rectangle polygon (4 xy points, any orientation) -> (centre xy, unit length dir, unit width dir, L, W).
    Raises if the 4 points are not a rectangle (1e-6 relative)."""
    if len(poly) != 4:
        raise FxError("rect_obb: %d points, expected 4" % len(poly))
    p0, p1, p2, p3 = poly
    ux, uy = p1[0] - p0[0], p1[1] - p0[1]
    vx, vy = p3[0] - p0[0], p3[1] - p0[1]
    L, W = math.hypot(ux, uy), math.hypot(vx, vy)
    if L < 1e-9 or W < 1e-9:
        raise FxError("rect_obb: degenerate rectangle %r" % (poly,))
    # tolerances admit 0.001-rounded plan polygons (angle error <= ~0.03 deg, corner <= 3 um)
    if abs(ux * vx + uy * vy) > 5e-4 * L * W:
        raise FxError("rect_obb: not a rectangle (corner not square) %r" % (poly,))
    d2 = math.hypot(p2[0] - (p1[0] + vx), p2[1] - (p1[1] + vy))
    if d2 > 3e-3:
        raise FxError("rect_obb: 4th corner off by %.3g" % d2)
    c = ((p0[0] + p2[0]) / 2.0, (p0[1] + p2[1]) / 2.0)
    return c, (ux / L, uy / L), (vx / W, vy / W), L, W


# ----------------------------------------------------------------------------------------------
# adsk wrappers (mm in, cm inside)
# ----------------------------------------------------------------------------------------------
def tbm():
    import adsk.fusion
    return adsk.fusion.TemporaryBRepManager.get()


def p3(x, y, z):
    import adsk.core
    return adsk.core.Point3D.create(x / 10.0, y / 10.0, z / 10.0)


def v3(x, y, z):
    import adsk.core
    return adsk.core.Vector3D.create(x, y, z)


def obb(center_xyz, ldir, wdir, L, W, H):
    import adsk.core
    o = adsk.core.OrientedBoundingBox3D.create(p3(*center_xyz), v3(*ldir), v3(*wdir), L / 10.0, W / 10.0, H / 10.0)
    b = tbm().createBox(o)
    if b is None:
        raise FxError("createBox failed (L %.3f W %.3f H %.3f)" % (L, W, H))
    return b


def box_rs(deg, r0, r1, s0, s1, z0, z1):
    """Box in the radial frame of deg: r0..r1 along the ray, s0..s1 across, z0..z1."""
    if not (r1 > r0 and s1 > s0 and z1 > z0):
        raise FxError("box_rs: empty box %r" % ((deg, r0, r1, s0, s1, z0, z1),))
    er, et = frame(deg)
    c = rs_xyz(deg, 0.5 * (r0 + r1), 0.5 * (s0 + s1), 0.5 * (z0 + z1))
    return obb(c, er, et, r1 - r0, s1 - s0, z1 - z0)


def box_dt(d0, d1, t0, t1, z0, z1):
    return box_rs(DRAWER_DEG, d0, d1, t0, t1, z0, z1)


def box_rect(poly, z0, z1):
    c, u, v, L, W = rect_obb(poly)
    return obb((c[0], c[1], 0.5 * (z0 + z1)), (u[0], u[1], 0.0), (v[0], v[1], 0.0), L, W, z1 - z0)


def cyl_z(x, y, z0, z1, r, r1=None):
    b = tbm().createCylinderOrCone(p3(x, y, z0), r / 10.0, p3(x, y, z1), (r if r1 is None else r1) / 10.0)
    if b is None:
        raise FxError("createCylinderOrCone (z) failed at (%.3f, %.3f)" % (x, y))
    return b


def cyl_axis(pa, pb, ra, rb=None):
    b = tbm().createCylinderOrCone(p3(*pa), ra / 10.0, p3(*pb), (ra if rb is None else rb) / 10.0)
    if b is None:
        raise FxError("createCylinderOrCone failed %r -> %r" % (pa, pb))
    return b


def ellip_cyl(pa, major, minor, pb, major_dir):
    b = tbm().createEllipticalCylinderOrCone(p3(*pa), major / 10.0, minor / 10.0, p3(*pb), major / 10.0, v3(*major_dir))
    if b is None:
        raise FxError("createEllipticalCylinderOrCone failed")
    return b


def sphere(c, r):
    b = tbm().createSphere(p3(*c), r / 10.0)
    if b is None:
        raise FxError("createSphere failed")
    return b


def halfspace(p0, n, big=200.0):
    """Big box = the half-space {p : (p - p0) . n >= 0}; n unit (mm frame)."""
    nx, ny, nz = n
    h = math.hypot(nx, ny)
    w = (-ny / h, nx / h, 0.0) if h > 1e-9 else (1.0, 0.0, 0.0)
    c = (p0[0] + nx * big / 2.0, p0[1] + ny * big / 2.0, p0[2] + nz * big / 2.0)
    return obb(c, (nx, ny, nz), w, big, big, big)


def annulus(r0, r1, z0, z1):
    ring = cyl_z(0.0, 0.0, z0, z1, r1)
    if r0 > 0.0:
        boolean(ring, cyl_z(0.0, 0.0, z0 - 1.0, z1 + 1.0, r0), "difference")
    return ring


def boolean(target, tool, kind):
    import adsk.fusion
    kinds = {"union": adsk.fusion.BooleanTypes.UnionBooleanType,
             "difference": adsk.fusion.BooleanTypes.DifferenceBooleanType,
             "intersection": adsk.fusion.BooleanTypes.IntersectionBooleanType}
    if not tbm().booleanOperation(target, tool, kinds[kind]):
        raise FxError("temporary %s failed" % kind)
    return target


def copy(body):
    c = tbm().copy(body)
    if c is None:
        raise FxError("TemporaryBRepManager.copy failed")
    return c


def translate(body, dx, dy, dz):
    import adsk.core
    m = adsk.core.Matrix3D.create()
    m.translation = adsk.core.Vector3D.create(dx / 10.0, dy / 10.0, dz / 10.0)
    if not tbm().transform(body, m):
        raise FxError("TemporaryBRepManager.transform (translate) failed")
    return body


def volume_mm3(body):
    return body.volume * 1000.0


def bbox_mm(body):
    b = body.boundingBox
    return [b.minPoint.x * 10.0, b.minPoint.y * 10.0, b.minPoint.z * 10.0,
            b.maxPoint.x * 10.0, b.maxPoint.y * 10.0, b.maxPoint.z * 10.0]


def bbox_overlap(a, b, gap=0.0):
    return all(a[i] <= b[i + 3] + gap and b[i] <= a[i + 3] + gap for i in range(3))


def contains(body, xyz):
    """'inside' | 'on' | 'outside' (Fusion pointContainment, tolerance of the modeler)."""
    import adsk.fusion
    c = body.pointContainment(p3(*xyz))
    if c == adsk.fusion.PointContainment.PointInsidePointContainment:
        return "inside"
    if c == adsk.fusion.PointContainment.PointOnPointContainment:
        return "on"
    if c == adsk.fusion.PointContainment.PointOutsidePointContainment:
        return "outside"
    return "unknown"


def intersect_volume(a, b):
    """mm3 of a ^ b on temporary copies (a, b untouched); 0.0 when they do not meet."""
    if not bbox_overlap(bbox_mm(a), bbox_mm(b)):
        return 0.0
    x = copy(a)
    try:
        boolean(x, copy(b), "intersection")
    except FxError:
        # an empty intersection makes some kernels report failure: decide with a union volume check (explicit)
        u = copy(a)
        boolean(u, copy(b), "union")
        return max(0.0, volume_mm3(a) + volume_mm3(b) - volume_mm3(u))
    return volume_mm3(x)


def rod(points, r):
    """Union of cylinders + joint spheres along a polyline (mm)."""
    if len(points) < 2:
        raise FxError("rod: need >= 2 points")
    body = None
    for i in range(len(points) - 1):
        a, b = points[i], points[i + 1]
        if math.dist(a, b) < 1e-6:
            continue
        seg = cyl_axis(a, b, r)
        body = seg if body is None else boolean(body, seg, "union")
        if i + 1 < len(points) - 1:
            boolean(body, sphere(b, r), "union")
    if body is None:
        raise FxError("rod: all segments degenerate")
    return body


def add_bodies(comp, temps, name):
    """Temporary bodies -> real bodies through ONE base feature (parametric design). Returns the bodies."""
    bf = comp.features.baseFeatures.add()
    bf.name = name
    bf.startEdit()
    try:
        for tb in temps:
            comp.bRepBodies.add(tb, bf)
    finally:
        bf.finishEdit()
    out = [bf.bodies.item(i) for i in range(bf.bodies.count)]
    if len(out) != len(temps):
        raise FxError("base feature %s holds %d bodies, expected %d" % (name, len(out), len(temps)))
    return out


def new_component(parent, name):
    import adsk.core
    occ = parent.occurrences.addNewComponent(adsk.core.Matrix3D.create())
    occ.component.name = name
    return occ


def prism_poly(comp, poly, z0, z1, name):
    """NewBody extrude of ONE closed polygon (xy mm) from Z z0 to z1 on an offset XY construction plane.
    Every point goes through sketch.modelToSketchSpace (no axis-mapping assumption).  Raises unless the sketch
    has exactly one profile and the body's Z span is [z0, z1]."""
    import adsk.core
    import adsk.fusion
    cpi = comp.constructionPlanes.createInput()
    cpi.setByOffset(comp.xYConstructionPlane, adsk.core.ValueInput.createByReal(z0 / 10.0))
    pl = comp.constructionPlanes.add(cpi)
    pl.name = name + " plane"
    sk = comp.sketches.add(pl)
    sk.name = name + " sketch"
    sk.isComputeDeferred = True
    clean = []
    for q in poly:                      # drop consecutive (near) duplicates of a rounded polygon
        if not clean or math.hypot(q[0] - clean[-1][0], q[1] - clean[-1][1]) > 1e-4:
            clean.append(q)
    if math.hypot(clean[0][0] - clean[-1][0], clean[0][1] - clean[-1][1]) <= 1e-4:
        clean.pop()
    if len(clean) < 3:
        raise FxError("%s: polygon has < 3 distinct points" % name)
    pts = [sk.modelToSketchSpace(p3(x, y, z0)) for x, y in clean]
    lines = sk.sketchCurves.sketchLines
    first = prev = None
    for i in range(len(pts)):
        a = prev.endSketchPoint if prev else pts[0]
        b = first.startSketchPoint if i == len(pts) - 1 else pts[i + 1]
        ln = lines.addByTwoPoints(a, b)
        first = first or ln
        prev = ln
    sk.isComputeDeferred = False
    if sk.profiles.count != 1:
        raise FxError("%s: sketch gave %d profiles, expected 1" % (name, sk.profiles.count))
    ei = comp.features.extrudeFeatures.createInput(sk.profiles.item(0),
                                                   adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    ei.setDistanceExtent(False, adsk.core.ValueInput.createByReal((z1 - z0) / 10.0))
    ex = comp.features.extrudeFeatures.add(ei)
    ex.name = name + " extrude"
    if ex.bodies.count != 1:
        raise FxError("%s: extrude gave %d bodies" % (name, ex.bodies.count))
    body = ex.bodies.item(0)
    bb = bbox_mm(body)
    if abs(bb[2] - z0) > 1e-3 or abs(bb[5] - z1) > 1e-3:
        raise FxError("%s: extrude Z span %.4f..%.4f != %.4f..%.4f (direction?)" % (name, bb[2], bb[5], z0, z1))
    body.name = name
    return body


def paint(body, rgb, name):
    """Cosmetic colour (copy of a library appearance).  Never aborts a build; returns (ok, error) so the job
    records a failure instead of hiding it."""
    try:
        import adsk.core
        design = body.parentComponent.parentDesign
        app_ = None
        for i in range(design.appearances.count):
            if design.appearances.item(i).name == name:
                app_ = design.appearances.item(i)
                break
        if app_ is None:
            libs = adsk.core.Application.get().materialLibraries
            base = None
            for li in range(libs.count):
                lib = libs.item(li)
                for ai in range(lib.appearances.count):
                    cand = lib.appearances.item(ai)
                    if "Generic" in cand.name or "Opaque" in cand.name:
                        base = cand
                        break
                if base:
                    break
            if base is None:
                return False, "no library appearance"
            app_ = design.appearances.addByCopy(base, name)
            for pi in range(app_.appearanceProperties.count):
                prop = app_.appearanceProperties.item(pi)
                if isinstance(prop, adsk.core.ColorProperty):
                    prop.value = adsk.core.Color.create(int(rgb[0]), int(rgb[1]), int(rgb[2]), 255)
                    break
        body.appearance = app_
        return True, None
    except Exception as e:   # cosmetic only; the caller records the error string in the job metrics
        return False, repr(e)
