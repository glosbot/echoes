"""IceFinder_v0 - STEP import helpers: hash check, STEP parsing, print-pose -> assembly pose (PHASE 2a).

Two layers in one module:

* PURE python (module level, no adsk): sha256 of the base files against the base manifest, a small STEP
  reader (length unit, CARTESIAN_POINT / VERTEX_POINT / CIRCLE + AXIS2_PLACEMENT_3D), and the pose
  maths (print pose -> assembly frame).  Used offline by 05_tests and at build time (the job reads the
  frozen poses from 00_contract/base_reference.json -> "import").
* Fusion side (adsk imported INSIDE the functions only): STEP import of ONE file into a scratch
  component through app.importManager, temporary copies of its bodies, the pose transform, then the
  scratch occurrence is deleted.  Loud: any missing body, unit / volume mismatch or hash mismatch raises.

How the base export made its print poses: a TemporaryBRep copy of the assembly body, optionally rotated 180 deg about the X axis through
the origin ("flipped_about_x"), then translated by (-bbox centre x, -bbox centre y, -bbox min z).  So

    not flipped:  print = (x - cx, y - cy, z - z_min)          assembly = print + (cx, cy, z_min)
    flipped:      print = (x - cx, cy - y, z_max - z)          assembly = (xp + cx, cy - yp, z_max - zp)

cx, cy are NOT taken from Fusion's bounding box (it can be loose on curved faces): they are read from the
STEP itself = the centre of the CIRCLE entities that lie on the pendant axis (R 38.50 OD / the bore / the
bolt arcs / the drawer door arc R 38.50).  z_min / z_max are the documented datum planes of
orientation.json (Lid rear -5.70, drawer floor -3.90, shell front 17.08453, bolt Face side -1.30) and are
verified against the STEP vertex Z range.  The five LOCKED parts (Face, sleeve, bridge, seat 3, diffuser 3)
are byte copies already in the ASSEMBLY frame (their lobes / pins sit at the plan xy; Z ranges = the
plan): identity.  Evidence + numbers: base_reference.json["import"].
"""
import hashlib
import json
import math
import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))
FAMILY_DIR = os.path.dirname(_HERE)
REF_PATH = os.path.join(FAMILY_DIR, "00_contract", "base_reference.json")
# the base solids shipped with the family (STEP files + their sha256 manifest), found relative to this file
BASE_DIR = os.path.join(FAMILY_DIR, "00_base_parts")
BASE_MANIFEST = os.path.join(BASE_DIR, "manifest.json")
INCH_MM = 25.4


class ImportError_(RuntimeError):
    """Loud failure of the IceFinder_v0 import layer (hash, unit, pose, body count)."""


# ----------------------------------------------------------------------------------------------
# hashes
# ----------------------------------------------------------------------------------------------
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def base_manifest_hashes(manifest_path=BASE_MANIFEST):
    return dict(load_json(manifest_path)["files_sha256"])


def verify_hash(path, expected):
    got = sha256_file(path)
    if got != expected:
        raise ImportError_("sha256 mismatch for %s: got %s, expected %s" % (path, got, expected))
    return got


# ----------------------------------------------------------------------------------------------
# STEP reader (enough for Fusion-written AP214 files)
# ----------------------------------------------------------------------------------------------
_ENT = re.compile(r"#(\d+)\s*=\s*(.*?);\s*(?=#\d+\s*=|ENDSEC)", re.S)
_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[Ee][-+]?\d+)?")
_REF = re.compile(r"#(\d+)")


def _nums(s):
    return [float(x) for x in _NUM.findall(s)]


def read_step(path):
    """-> {"unit": "inch"|"mm", "scale": mm per file unit, "ents": {id: text}}"""
    with open(path, "rb") as f:
        raw = f.read().decode("latin-1")
    i = raw.find("\nDATA;")
    if i < 0:
        raise ImportError_("%s: no DATA section" % path)
    data = raw[i:]
    flat = re.sub(r"\s+", "", data)
    if "CONVERSION_BASED_UNIT('inch'" in flat or "CONVERSION_BASED_UNIT('INCH'" in flat:
        unit, scale = "inch", INCH_MM
    elif "SI_UNIT(.MILLI.,.METRE.)" in flat:
        unit, scale = "mm", 1.0
    else:
        raise ImportError_("%s: length unit not recognised (neither inch nor mm)" % path)
    ents = {int(m.group(1)): m.group(2).strip() for m in _ENT.finditer(data)}
    return {"path": path, "unit": unit, "scale": scale, "ents": ents}


def _point(st, eid):
    e = st["ents"][eid]
    if not e.startswith("CARTESIAN_POINT"):
        raise ImportError_("#%d is not a CARTESIAN_POINT: %s" % (eid, e[:60]))
    v = _nums(e[e.index("("):])
    return tuple(c * st["scale"] for c in v[-3:])


def _direction(st, eid):
    e = st["ents"][eid]
    v = _nums(e[e.index("("):])
    return tuple(v[-3:])


def vertices(st):
    out = []
    for eid, e in st["ents"].items():
        if e.startswith("VERTEX_POINT"):
            out.append(_point(st, int(_REF.findall(e)[-1])))
    return out


def counts(st):
    c = {"ADVANCED_FACE": 0, "MANIFOLD_SOLID_BREP": 0, "BREP_WITH_VOIDS": 0, "VERTEX_POINT": 0, "CIRCLE": 0}
    for e in st["ents"].values():
        for k in c:
            if e.startswith(k + "(") or e.startswith(k + " ("):
                c[k] += 1
    return c


def circles(st):
    """[(radius_mm, centre_mm (x, y, z), axis (x, y, z))] of every CIRCLE."""
    out = []
    for eid, e in st["ents"].items():
        if not e.startswith("CIRCLE"):
            continue
        refs = [int(r) for r in _REF.findall(e)]
        rad = _nums(e.split(",")[-1])[-1] * st["scale"]
        ax = st["ents"][refs[0]]
        ar = [int(r) for r in _REF.findall(ax)]
        out.append((rad, _point(st, ar[0]), _direction(st, ar[1])))
    return out


def axis_centre(st, radii, tol_r=1e-3, tol_xy=1e-3, axis_z_only=True):
    """The common XY centre of every CIRCLE whose radius is in `radii` (mm) and whose axis is +-Z.
    Raises unless at least one circle matches and all matching centres agree within tol_xy."""
    hits = []
    for rad, c, ax in circles(st):
        if axis_z_only and not (abs(ax[0]) < 1e-6 and abs(ax[1]) < 1e-6 and abs(abs(ax[2]) - 1.0) < 1e-6):
            continue
        if any(abs(rad - r) <= tol_r for r in radii):
            hits.append((rad, c))
    if not hits:
        raise ImportError_("%s: no CIRCLE with radius in %s and axis +-Z" % (st["path"], radii))
    x0, y0 = hits[0][1][0], hits[0][1][1]
    spread = max(math.hypot(c[0] - x0, c[1] - y0) for _, c in hits)
    if spread > tol_xy:
        raise ImportError_("%s: the axis circles disagree (spread %.6f mm)" % (st["path"], spread))
    n = len(hits)
    return (sum(c[0] for _, c in hits) / n, sum(c[1] for _, c in hits) / n), n, spread


# ----------------------------------------------------------------------------------------------
# pose maths (mm)
# ----------------------------------------------------------------------------------------------
def pose_matrix(pose):
    """4x4 row-major list, millimetres, print -> assembly."""
    t = pose["translation_mm"]
    if pose["flipped_about_x"]:
        r = [[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]]
    else:
        r = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    m = [r[0] + [t[0]], r[1] + [t[1]], r[2] + [t[2]], [0.0, 0.0, 0.0, 1.0]]
    rest = pose.get("rest_from_locked")
    if rest:
        # base rest pose (bolt A): the locked pose turned by rz_rad about the pendant axis (+Z), then translated
        # (assembly mm): M = T(rest) . Rz(a) . M_locked
        a = float(rest["rz_rad"])
        c, s = math.cos(a), math.sin(a)
        rz = [[c, -s, 0.0, rest["translate_mm"][0]], [s, c, 0.0, rest["translate_mm"][1]], [0.0, 0.0, 1.0, rest["translate_mm"][2]],
              [0.0, 0.0, 0.0, 1.0]]
        m = [[sum(rz[i][k] * m[k][j] for k in range(4)) for j in range(4)] for i in range(4)]
    return m


def apply_pose(pose, p):
    m = pose_matrix(pose)
    return tuple(m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] + m[i][3] for i in range(3))


def derive_pose(st, axis_radii, flipped, z_datum, datum_is="z_min"):
    """Pose print -> assembly from the axis circles + the documented Z datum.
    not flipped: t = (-xc, -yc, z_min); flipped: t = (-xc, yc, z_max) with (xc, yc) the axis in print."""
    (xc, yc), n, spread = axis_centre(st, axis_radii)
    if flipped:
        if datum_is != "z_max":
            raise ImportError_("a flipped part is located by its z_max (the face on the bed)")
        t = (-xc, yc, z_datum)
    else:
        if datum_is != "z_min":
            raise ImportError_("a non-flipped part is located by its z_min (the face on the bed)")
        t = (-xc, -yc, z_datum)
    return {"flipped_about_x": bool(flipped), "translation_mm": [round(v, 6) + 0.0 for v in t],
            "axis_in_print_mm": [round(xc, 6), round(yc, 6)], "axis_circles": n, "axis_spread_mm": spread,
            "z_datum": z_datum, "datum_is": datum_is}


IDENTITY_POSE = {"flipped_about_x": False, "translation_mm": [0.0, 0.0, 0.0]}


def assembly_vertices(st, pose):
    return [apply_pose(pose, p) for p in vertices(st)]


def vbox(pts):
    return ([min(p[k] for p in pts) for k in range(3)], [max(p[k] for p in pts) for k in range(3)])


def polar(p):
    return math.hypot(p[0], p[1]), math.degrees(math.atan2(p[1], p[0])) % 360.0


# ----------------------------------------------------------------------------------------------
# frozen poses (base_reference.json["import"])
# ----------------------------------------------------------------------------------------------
def import_table(ref_path=REF_PATH):
    ref = load_json(ref_path)
    if "import" not in ref:
        raise ImportError_("base_reference.json has no 'import' block (run 05_tests/derive_base_poses.py)")
    return ref["import"]


# ----------------------------------------------------------------------------------------------
# Fusion side (adsk inside the functions)
# ----------------------------------------------------------------------------------------------
def fusion_matrix(pose):
    """adsk.core.Matrix3D (cm) for a pose dict."""
    import adsk.core
    m = pose_matrix(pose)
    arr = []
    for i in range(4):
        for j in range(4):
            v = m[i][j]
            if j == 3 and i < 3:
                v = v / 10.0
            arr.append(float(v))
    mx = adsk.core.Matrix3D.create()
    if not mx.setWithArray(arr):
        raise ImportError_("Matrix3D.setWithArray refused %r" % arr)
    return mx


def import_step_temp(app, root, path, expected_sha, label):
    """Import ONE STEP file through app.importManager into a scratch occurrence of `root`, return
    TemporaryBRep copies of its bodies (print pose, cm) and delete the scratch occurrence.

    Raises on: hash mismatch, import returning False, no new occurrence, != 1 body (the base prints are one
    solid each), non-solid body.  Records what it saw in the returned dict."""
    import adsk.core
    import adsk.fusion
    verify_hash(path, expected_sha)
    im = app.importManager
    opts = im.createSTEPImportOptions(path)
    before = set(root.occurrences.item(i).entityToken for i in range(root.occurrences.count))
    api = "importToTarget2" if hasattr(im, "importToTarget2") else "importToTarget"
    if api == "importToTarget2":
        res = im.importToTarget2(opts, root)
        ok = res is not None and res.count > 0
    else:
        ok = bool(im.importToTarget(opts, root))
    if not ok:
        raise ImportError_("%s: STEP import (%s) returned nothing for %s" % (label, api, path))
    new = [root.occurrences.item(i) for i in range(root.occurrences.count)
           if root.occurrences.item(i).entityToken not in before]
    if len(new) != 1:
        raise ImportError_("%s: expected 1 new occurrence after the STEP import, got %d" % (label, len(new)))
    occ = new[0]
    bodies = []
    ident = adsk.core.Matrix3D.create()
    nested = []

    def walk(o, depth):
        c = o.component
        for i in range(c.bRepBodies.count):
            bodies.append(c.bRepBodies.item(i))
            if depth > 0:
                nested.append(o)
        for i in range(o.childOccurrences.count):
            walk(o.childOccurrences.item(i), depth + 1)
    walk(occ, 0)
    if len(bodies) != 1:
        names = [b.name for b in bodies]
        occ.deleteMe()
        raise ImportError_("%s: the STEP holds %d bodies (%s), expected exactly 1" % (label, len(bodies), names))
    for o in nested:   # a body one level down is accepted only under an identity child transform (nothing implicit)
        t2 = o.transform2 if hasattr(o, "transform2") else o.transform
        if not t2.isEqualTo(ident):
            occ.deleteMe()
            raise ImportError_("%s: the body sits in a nested occurrence with a non-identity transform" % label)
    b = bodies[0]
    if not b.isSolid:
        occ.deleteMe()
        raise ImportError_("%s: the imported body is not solid" % label)
    tb = adsk.fusion.TemporaryBRepManager.get()
    # the body proxy in the occurrence context carries the occurrence transform (identity for a fresh import);
    # copy the NATIVE body and re-apply the occurrence transform explicitly so nothing is implicit
    nat = b.nativeObject or b
    t = tb.copy(nat)
    ot = occ.transform2 if hasattr(occ, "transform2") else occ.transform
    seen = {"api": api, "nested": len(nested), "occurrence_name": occ.name, "component_name": occ.component.name, "body_name": b.name,
            "faces": b.faces.count, "volume_mm3": b.volume * 1000.0,
            "occ_transform_identity": ot.isEqualTo(ident)}
    if not seen["occ_transform_identity"]:
        tb.transform(t, ot)
    occ.deleteMe()
    return t, seen


def place_temp(temp, pose):
    """Apply the print -> assembly pose to a TemporaryBRep body in place."""
    import adsk.fusion
    if not adsk.fusion.TemporaryBRepManager.get().transform(temp, fusion_matrix(pose)):
        raise ImportError_("TemporaryBRepManager.transform failed")
    return temp
