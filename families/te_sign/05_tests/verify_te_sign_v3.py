# Verify payload for te_sign_v3. Runs INSIDE Fusion: `echoes exec --file families/te_sign/05_tests/verify_te_sign_v3.py`
# (or POST /api/exec). It builds the TE iceberg sign in a driver-owned scratch document and
# checks the result against the stack math in 01_components/te_sign_v3_stack.py.
#
# Injected globals (any of these may exist):
#   app, adsk            the Fusion application and API modules (always)
#   driver               the Echoes server object (ensure_scratch / load_model / make_params)
#   ECHOES_FAMILY_DIR    absolute path of families/te_sign (the runner may inject it
#   FAMILY_DIR           under either name); only needed when `driver` is absent
#
# Modes (edit the two constants below, or define them as globals before running):
#   ISOLATED_LAYER = None            FULL build of every enabled layer (~8 minutes at the
#                                    default size; submit with wait=false and poll).
#   ISOLATED_LAYER = "back_panel"    FAST: build ONE layer only (seconds to a minute).
#                                    One of back_panel, ribs, outer_wall, panels_base,
#                                    top_design, latch_guides. (front_panel needs the
#                                    holder and wall bodies as cut tools, so it is only
#                                    checked in the FULL build.)
#   PARAM_OVERRIDES = {}             schema keys to override on top of the defaults.
#
# The scratch document is never cleared by anything except this payload's own model
# build, and only because the driver created and tagged that document.
#
# Output: exactly one line  VERIFY:{"pass": bool, "errors": [...], ...}
import importlib
import json
import math
import os
import sys
import traceback

if "ISOLATED_LAYER" not in globals():
    ISOLATED_LAYER = None            # e.g. "back_panel" for the fast variant
if "PARAM_OVERRIDES" not in globals():
    PARAM_OVERRIDES = {}

SCRATCH_NAME = "te_sign_v3_verify"
TOL_MM = 0.5                         # bounding-box / z-span tolerance
LAYER_IDS = ("back_panel", "ribs", "outer_wall", "panels_base", "front_panel",
             "top_design", "latch_guides")
ISOLATABLE = ("back_panel", "ribs", "outer_wall", "panels_base", "top_design",
              "latch_guides")

# Expected body counts at the schema defaults (custom seam, n = 5). The 45-body total
# is the sum of the per-layer counts below.
EXPECT_DEFAULT_TOTAL_BODIES = 45
EXPECT_PANEL_COUNT = 11              # polycarb panels (GT panels[])
EXPECT_PB_SPLICES = 6                # panels_base underside splice plates (custom seam)


# ---------------------------------------------------------------------------------
# Pure helpers (no Fusion): importable offline so they can be tested without Fusion.
# ---------------------------------------------------------------------------------
def point_in_polygon(pt, poly):
    """Even-odd point-in-polygon. pt = (x, y); poly = [(x, y), ...]."""
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xin > x:
                inside = not inside
    return inside


def dist_to_segment(pt, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 == 0.0:
        return math.hypot(pt[0] - ax, pt[1] - ay)
    t = max(0.0, min(1.0, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / L2))
    return math.hypot(pt[0] - (ax + t * dx), pt[1] - (ay + t * dy))


def dist_to_boundary(pt, poly):
    n = len(poly)
    return min(dist_to_segment(pt, poly[i], poly[(i + 1) % n]) for i in range(n))


def pick_probe_edge(poly, deep_mm=60.0, band_mm=14.0):
    """Choose an outline edge whose midpoint can be probed inward.

    Returns (mid_xy, inward_unit_xy) such that the point `deep_mm` inside the outline
    is at least `deep_mm - 5` from the boundary (open cavity / mid-panel material) and
    the point `band_mm` inside is at least `band_mm - 0.5` from it (inside the wall
    band, clear of the dowel / fastener axes). Longest edges are tried first so the
    choice is deterministic. Raises ValueError if the outline offers none (loud).
    """
    pts = [(float(x), float(y)) for (x, y) in poly]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    edges = []
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        edges.append((math.hypot(b[0] - a[0], b[1] - a[1]), a, b))
    edges.sort(key=lambda e: -e[0])
    for length, a, b in edges:
        if length < 150.0:
            break
        mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        for nx, ny in ((-uy, ux), (uy, -ux)):
            probe = (mid[0] + 1.0 * nx, mid[1] + 1.0 * ny)
            if not point_in_polygon(probe, pts):
                continue
            deep = (mid[0] + deep_mm * nx, mid[1] + deep_mm * ny)
            band = (mid[0] + band_mm * nx, mid[1] + band_mm * ny)
            if (point_in_polygon(deep, pts) and dist_to_boundary(deep, pts) >= deep_mm - 5.0
                    and point_in_polygon(band, pts)
                    and dist_to_boundary(band, pts) >= band_mm - 0.5):
                return mid, (nx, ny)
    raise ValueError("no outline edge allows the inward probe points")


def expected_layers(stack, n, top_thk, poly_thk):
    """{layer_id: (z0, z1)} expected z-span of each layer's MAIN bodies (mm)."""
    flush = stack.flush_top_z_mm(n)
    return {
        "back_panel": (stack.BACK_PANEL_Z0_MM, stack.BACK_PANEL_Z1_MM),
        "ribs": (stack.RIBS_Z0_MM, stack.RIBS_Z1_MM),
        "outer_wall": (stack.WALL_Z0, stack.wall_z1_mm(n)),
        "panels_base": stack.panel_base_z_span_mm(n),
        "front_panel": stack.panel_rebate_z(n, poly_thk),
        "top_design": (flush, flush + top_thk),
    }


# ---------------------------------------------------------------------------------
# Fusion-side payload
# ---------------------------------------------------------------------------------
def _family_dir():
    for name in ("ECHOES_FAMILY_DIR", "FAMILY_DIR"):
        if name in globals() and globals()[name]:
            return os.path.abspath(globals()[name])
    raise RuntimeError("FAMILY_DIR / ECHOES_FAMILY_DIR was not injected and no `driver` "
                       "object exists: cannot locate families/te_sign")


def _reload_family(family_dir):
    """Fallback loader used when no `driver` object exists: put the ops and family dirs
    on sys.path and reload every module under them (Fusion caches Python)."""
    ops_dir = os.path.normpath(os.path.join(family_dir, "..", "..", "driver", "ops"))
    comp_dir = os.path.join(family_dir, "01_components")
    model_dir = os.path.join(family_dir, "02_models")
    for d in (model_dir, comp_dir, ops_dir):
        if d not in sys.path:
            sys.path.insert(0, d)
    for d in (ops_dir,):
        for name, mod in list(sys.modules.items()):
            f = getattr(mod, "__file__", None)
            if f and os.path.normcase(os.path.abspath(f)).startswith(os.path.normcase(d)):
                importlib.reload(mod)
    for d in (comp_dir,):
        for name, mod in sorted(list(sys.modules.items())):
            f = getattr(mod, "__file__", None)
            if f and os.path.normcase(os.path.abspath(f)).startswith(os.path.normcase(d)):
                importlib.reload(mod)
    model = importlib.import_module("te_sign_v3_model")
    importlib.reload(model)         # re-executes the model's own component reload list
    return model


def _scratch_document(family_dir):
    """Create / reuse the driver-owned scratch document and return its design, proven to be
    the ACTIVE one. Never touches a user's design: a failed activation raises here, before
    anything is built."""
    if "driver" in globals() and driver is not None:
        return driver.scratch_design(driver.ensure_scratch(SCRATCH_NAME))
    ops_dir = os.path.normpath(os.path.join(family_dir, "..", "..", "driver", "ops"))
    if ops_dir not in sys.path:
        sys.path.insert(0, ops_dir)
    import document_ops
    importlib.reload(document_ops)
    info = document_ops.ensure_owned_document(
        app, document_ops.DEFAULT_GROUP, "scratch-" + SCRATCH_NAME, SCRATCH_NAME)
    return document_ops.require_owned_active(app, info["group"], info["token"])[0]


class _Params(object):
    pass


def _schema_params(model, overrides):
    """Params object = schema defaults + overrides (never hand-rolled defaults)."""
    if "driver" in globals() and driver is not None:
        return driver.make_params("te_sign_v3", **overrides)
    p = _Params()
    for comp in model.get_model_schema()["components"]:
        for prm in comp["params"]:
            if "key" in prm and "default" in prm:
                setattr(p, prm["key"], prm["default"])
    unknown = [k for k in overrides if not hasattr(p, k)]
    if unknown:
        raise ValueError("unknown parameter keys: %s" % unknown)
    for k, v in overrides.items():
        setattr(p, k, v)
    return p


def _layer_of(occ):
    """Layer id of an occurrence from its path 'TE_Sign_v3:1+<layer>:1+...'."""
    names = [part.rsplit(":", 1)[0] for part in occ.fullPathName.split("+")]
    return names[1] if len(names) > 1 else None


def _collect_bodies(root):
    """{layer_id: [body proxies in root context]} for everything under TE_Sign_v3."""
    out = {}
    for occ in root.allOccurrences:
        layer = _layer_of(occ)
        if layer is None:
            continue
        bodies = occ.bRepBodies
        for i in range(bodies.count):
            out.setdefault(layer, []).append(bodies.item(i))
    return out


def _bbox_mm(bodies):
    lo = [1e18, 1e18, 1e18]
    hi = [-1e18, -1e18, -1e18]
    for b in bodies:
        bb = b.boundingBox
        for k, (a, c) in enumerate(((bb.minPoint.x, bb.maxPoint.x),
                                    (bb.minPoint.y, bb.maxPoint.y),
                                    (bb.minPoint.z, bb.maxPoint.z))):
            lo[k] = min(lo[k], a * 10.0)
            hi[k] = max(hi[k], c * 10.0)
    return lo, hi


def _inside(bodies, x, y, z):
    pt = adsk.core.Point3D.create(x / 10.0, y / 10.0, z / 10.0)
    for b in bodies:
        if b.pointContainment(pt) == adsk.fusion.PointContainment.PointInsidePointContainment:
            return True
    return False


def _run():
    errors = []
    info = {}

    def check(cond, msg):
        if not cond:
            errors.append(msg)

    def close(a, b, label, tol=TOL_MM):
        check(abs(a - b) <= tol, "%s: got %.3f expected %.3f (tol %.2f)" % (label, a, b, tol))

    family_dir = None
    if not ("driver" in globals() and driver is not None):
        family_dir = _family_dir()
    isolated = ISOLATED_LAYER
    if isolated is not None and isolated not in ISOLATABLE:
        raise ValueError("ISOLATED_LAYER %r must be None or one of %s" % (isolated, ISOLATABLE))

    design = _scratch_document(family_dir)
    root = design.rootComponent
    if "driver" in globals() and driver is not None:
        model_mod, model_cls = driver.load_model("te_sign_v3")
    else:
        model_mod = _reload_family(family_dir)
        model_cls = model_mod.TeSignV3Model if hasattr(model_mod, "TeSignV3Model") else None
        if model_cls is None:
            import base_model
            for _n, obj in vars(model_mod).items():
                if isinstance(obj, type) and issubclass(obj, base_model.BaseModel) \
                        and obj is not base_model.BaseModel:
                    model_cls = obj
                    break
    stack = sys.modules["te_sign_v3_stack"]
    outline = sys.modules["te_sign_v3_outline"]

    p = _schema_params(model_mod, dict(PARAM_OVERRIDES))
    pd = vars(p)
    n = int(pd.get("wall_layer_count", stack.WALL_LAYER_COUNT_DEFAULT))
    top_thk = float(pd.get("top_design_thickness_mm", stack.TOP_DESIGN_THICKNESS_MM))
    poly_thk = float(pd.get("pb_poly_thickness_mm", stack.PANEL_POLY_THICKNESS_MM))
    width_mm, height_mm = stack.sign_size_mm(
        pd["width_feet"], pd["width_inches"], pd["height_feet"], pd["height_inches"])
    flush = stack.flush_top_z_mm(n)
    info.update({"mode": "isolated:" + isolated if isolated else "full", "n": n,
                 "width_mm": round(width_mm, 3), "height_mm": round(height_mm, 3),
                 "flush_plane_mm": flush})
    # the stack math itself must hold before anything is compared against it
    stack.assert_flush(n)
    if n == stack.WALL_LAYER_COUNT_DEFAULT and abs(top_thk - stack.TOP_DESIGN_THICKNESS_MM) < 1e-9:
        close(flush, 114.3, "flush plane at n=5", 1e-6)
        close(stack.total_depth(n, top_thk), 133.35, "total depth at n=5", 1e-6)

    model = model_cls(root)
    if isolated is None:
        # Per-layer progress goes to the driver (job status, palette, UI pump between layers).
        _report = globals().get("progress")
        if callable(_report):
            try:
                setattr(p, "_progress", _report)
            except Exception:
                pass
        check(model.build_artifact(p) is True, "build_artifact did not return True")
    else:
        _build_isolated(model, model_mod, p, pd, isolated, n, width_mm, height_mm,
                        flush, top_thk, errors)

    by_layer = _collect_bodies(root)
    all_bodies = [b for bl in by_layer.values() for b in bl]
    info["bodies_by_layer"] = {k: len(v) for k, v in sorted(by_layer.items())}
    info["bodies"] = len(all_bodies)
    for b in all_bodies:
        check(b.isSolid, "body %s is not solid" % b.name)

    wanted = [isolated] if isolated else [
        lid for lid in LAYER_IDS
        if pd.get("enable_" + lid, lid not in ("ribs",))]
    exp = expected_layers(stack, n, top_thk, poly_thk)
    for lid in wanted:
        check(lid in by_layer and by_layer[lid], "layer %s built no bodies" % lid)

    # ---- per-layer counts (defaults only: the numbers assume the schema defaults) ----
    default_run = not PARAM_OVERRIDES
    names = {lid: sorted(b.name for b in by_layer.get(lid, [])) for lid in by_layer}
    if default_run:
        if "back_panel" in wanted:
            check(names["back_panel"] == sorted(["BP_A", "BP_B"] + [
                "back_brace_%02d" % (k + 1) for k in range(int(pd["back_brace_count"]))]),
                "back_panel bodies: %s" % names["back_panel"])
        if "outer_wall" in wanted:
            check(names["outer_wall"] == sorted(
                "wall_L%d_%s" % (i, s) for i in range(1, n + 1) for s in "AB"),
                "outer_wall bodies: %s" % names["outer_wall"])
        if "panels_base" in wanted:
            nm = names["panels_base"]
            check("panels_base_A" in nm and "panels_base_B" in nm, "panels_base halves: %s" % nm)
            check(sum(1 for x in nm if x.startswith("pb_splice_")) == EXPECT_PB_SPLICES,
                  "pb_splice count != %d: %s" % (EXPECT_PB_SPLICES, nm))
        if "front_panel" in wanted:
            check(sum(1 for x in names["front_panel"] if x.startswith("panel_P"))
                  == EXPECT_PANEL_COUNT and len(names["front_panel"]) == EXPECT_PANEL_COUNT,
                  "front_panel bodies: %s" % names["front_panel"])
        if "top_design" in wanted:
            check(names["top_design"] == ["top_design_A", "top_design_B"],
                  "top_design bodies: %s" % names["top_design"])
        if "latch_guides" in wanted:
            check(len(names["latch_guides"]) == int(pd["latch_count"]),
                  "latch_guides count %d != %s" % (len(names["latch_guides"]), pd["latch_count"]))
        if isolated is None:
            check(len(all_bodies) == EXPECT_DEFAULT_TOTAL_BODIES,
                  "total bodies %d != %d (45-body cascade at default size)"
                  % (len(all_bodies), EXPECT_DEFAULT_TOTAL_BODIES))

    # ---- z-spans against the stack math ----
    def main_bodies(lid):
        bl = by_layer.get(lid, [])
        if lid == "back_panel":
            return [b for b in bl if b.name in ("BP_A", "BP_B")]
        if lid == "panels_base":
            return [b for b in bl if b.name.startswith("panels_base")]
        return bl

    for lid in wanted:
        if lid in exp and by_layer.get(lid):
            lo, hi = _bbox_mm(main_bodies(lid))
            z0, z1 = exp[lid]
            close(lo[2], z0, "%s z0" % lid)
            close(hi[2], z1, "%s z1" % lid)
    if "latch_guides" in wanted and by_layer.get("latch_guides"):
        lo, hi = _bbox_mm(by_layer["latch_guides"])
        close(hi[2], flush + top_thk, "latch_guides top z")
        close(lo[2], flush - 60.0, "latch_guides bottom z (60 mm below the wall top)")

    # ---- footprint vs the silhouette polygon ----
    poly = [(float(x), float(y)) for (x, y) in outline.outline_polygon_mm(width_mm, height_mm)]
    pxs = [q[0] for q in poly]
    pys = [q[1] for q in poly]
    for lid in ("back_panel", "outer_wall", "top_design"):
        if lid in wanted and by_layer.get(lid):
            lo, hi = _bbox_mm(main_bodies(lid))
            close(lo[0], min(pxs), "%s min x" % lid)
            close(hi[0], max(pxs), "%s max x" % lid)
            close(lo[1], min(pys), "%s min y" % lid)
            close(hi[1], max(pys), "%s max y" % lid)
    if isolated is None and all_bodies:
        lo, hi = _bbox_mm(all_bodies)
        close(hi[2], stack.total_depth(n, top_thk), "whole-fixture top z (total depth)")

    # ---- pointContainment probes: material where it must exist, void where it must not ----
    mid, nrm = pick_probe_edge(poly)
    info["probe_edge_mid_mm"] = [round(mid[0], 2), round(mid[1], 2)]

    def at(depth):
        return mid[0] + depth * nrm[0], mid[1] + depth * nrm[1]

    bx, by = at(14.0)            # inside the wall band, clear of dowel and screw axes
    dx, dy = at(60.0)            # deep inside: cavity / mid-panel
    L1 = stack.wall_layer_z_span_mm(1, n)
    LN = stack.wall_layer_z_span_mm(n, n)
    if "back_panel" in wanted:
        bp = main_bodies("back_panel")
        check(_inside(bp, dx, dy, 9.5), "back panel: mid-thickness material missing at deep probe")
        check(not _inside(bp, dx, dy, -30.0), "back panel: material found below the rear face")
        check(not _inside(bp, dx, dy, 30.0), "back panel: material found above the front face")
    if "outer_wall" in wanted:
        w = by_layer["outer_wall"]
        check(_inside(w, bx, by, (L1[0] + L1[1]) / 2.0), "wall layer 1: band material missing")
        check(_inside(w, bx, by, (LN[0] + LN[1]) / 2.0), "wall top (lip) layer: band material missing")
        check(not _inside(w, bx, by, flush + 5.0), "wall: material above the flush plane")
        check(not _inside(w, dx, dy, 57.0), "wall: material in the open cavity")
        check(not _inside(w, bx, by, 10.0), "wall: material inside the back panel's z-span")
    if "top_design" in wanted:
        t = by_layer["top_design"]
        check(_inside(t, bx, by, flush + top_thk / 2.0), "top design: border-strip material missing")
        check(not _inside(t, bx, by, flush + top_thk + 5.0), "top design: material above its face")
        check(not _inside(t, bx, by, flush - 5.0), "top design: material below the flush plane")
    if "panels_base" in wanted:
        pb = main_bodies("panels_base")
        check(not _inside(pb, dx, dy, flush + 5.0), "panels_base: material above the flush plane")
        check(not _inside(pb, dx, dy, 50.0), "panels_base: material in the open cavity")
    if "front_panel" in wanted:
        fp = by_layer["front_panel"]
        check(not _inside(fp, bx, by, flush - poly_thk / 2.0),
              "front panels: polycarb inside the wall band (panel-wall overlap must be zero)")
        check(not _inside(fp, dx, dy, flush + 5.0), "front panels: material above the flush plane")
    if isolated is None and {"outer_wall", "top_design", "back_panel"} <= set(wanted):
        everything = all_bodies
        check(_inside(everything, bx, by, flush + top_thk / 2.0),
              "assembly: nothing at the top-design band probe")
        check(not _inside(everything, dx, dy, 57.0),
              "assembly: material in the open cavity (z 57 mm, 60 mm inside the outline)")
        check(not _inside(everything, dx, dy, flush + top_thk + 20.0),
              "assembly: material above the whole fixture")

    return errors, info


def _build_isolated(model, model_mod, p, pd, layer_id, n, width_mm, height_mm,
                    flush, top_thk, errors):
    """FAST variant: clear the scratch design (model.start_generation) and build ONE
    layer through the same parameter routing the full build uses
    (te_sign_v3_model.compute_layer_params)."""
    cls = None
    for (lid, _title, _ek, _ed, _tip, c) in model_mod.LAYER_CARDS:
        if lid == layer_id:
            cls = c
    if cls is None:
        raise ValueError("layer %s is not in LAYER_CARDS" % layer_id)
    artifact_comp, _is_assembly = model.start_generation("TE_Sign_v3")
    pb_defaults = sys.modules["te_sign_v3_panels_base"].TeSignV3PanelsBase.get_defaults()
    groove = None
    if layer_id == "outer_wall":
        groove = float(pd.get("pb_border_width_mm", pb_defaults["pb_border_width_mm"])) + \
            float(pd.get("pb_fit_clearance_mm", pb_defaults["pb_fit_clearance_mm"]))
    layer_params = model_mod.compute_layer_params(
        layer_id, cls, pd, n, pb_defaults=pb_defaults, reconciled_groove_width_mm=groove)
    if layer_id == "top_design":
        layer_params["z0_mm"] = flush
    if layer_id == "latch_guides":
        layer_params["z_top1_mm"] = flush + top_thk
    identity = adsk.core.Matrix3D.create()
    layer_occ = artifact_comp.occurrences.addNewComponent(identity)
    layer_occ.component.name = layer_id
    res = cls(layer_occ.component).build(width_mm=width_mm, height_mm=height_mm, **layer_params)
    bodies = res.get("bodies") or ([res["body"]] if res.get("body") else [])
    if not bodies:
        errors.append("%s: the layer returned no bodies" % layer_id)
    # The full build moves named halves into sub-occurrences; do the same so the body
    # names and counts are directly comparable with the FULL variant.
    layers_common = sys.modules["te_sign_v3_layers_common"]
    sub = None
    if layer_id in model.__class__._SUB_OCC_BODY_NAMES:
        sub = model.__class__._SUB_OCC_BODY_NAMES[layer_id]
    if layer_id == "outer_wall":
        sub = {b.name for b in bodies if b.name.startswith("wall_")}
    if sub:
        layers_common.split_bodies_into_sub_occurrences(layer_occ, sub)


if "app" in globals() and "adsk" in globals():
    _errors = []
    _info = {}
    try:
        _errors, _info = _run()
    except Exception:
        _errors = _errors + ["exception: " + traceback.format_exc()]
    _info["pass"] = not _errors
    _info["errors"] = _errors
    print("VERIFY:" + json.dumps(_info))
