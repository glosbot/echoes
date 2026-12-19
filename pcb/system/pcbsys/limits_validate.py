"""Limits validation: schema (draft 2020-12, strict date formats) + x-validator-rules + provenance.

Implemented rules: V0, V1, V2, V3, V4, V5, V06, V7, V9, V12 (source/exporter/pcb-side freshness for
generated files), V14, and the pcbsys rule V15 (a contract-adapter export's identity block in
describes.source_function: consistent with its modules, fit_status matches the contract status; fit_status
plan_only is a blocker of G4/G6/G10/G11 - limits_contract.py). V8 fails closed (a `matches_built_document` claim is refused until the
evidence reader exists). V10, V11 and V13 are reported as downstream blockers (they gate
G4/G6/G10/G11, not G1). Every result lists what was and was not checked.
"""

import datetime
import math
import pathlib
import re

from . import identity as ident_mod
from . import limits_contract
from .util import SYS_REL, check_relpath, load_json, repo_root, sha256_file

VALIDATOR_VERSION = "limits_validate 0.2.0"      # 0.2.0: V15 contract-adapter block + fit status
SUPPORTED_SCHEMA_VERSIONS = ("2.1.0",)
IMPLEMENTED = ("V0", "V1", "V2", "V3", "V4", "V5", "V06", "V7", "V9", "V12", "V14", "V15")
LAYERS = {2: ["F.Cu", "B.Cu"], 4: ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"],
          6: ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"]}

# --------------------------------------------------------------------------- formats

_DT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(\.\d+)?([Zz]|[+-]\d{2}:\d{2})$")


def strict_date(value):
    if not isinstance(value, str):
        return True
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def strict_date_time(value):
    """RFC 3339 with mandatory offset and real calendar values (no leap seconds)."""
    if not isinstance(value, str):
        return True
    m = _DT_RE.match(value)
    if not m or not strict_date(m.group(1)):
        return False
    hh, mm, ss = int(m.group(2)), int(m.group(3)), int(m.group(4))
    if hh > 23 or mm > 59 or ss > 59:
        return False
    off = m.group(6)
    if off not in ("Z", "z"):
        oh, om = int(off[1:3]), int(off[4:6])
        if oh > 23 or om > 59:
            return False
    return True


def format_checker():
    import jsonschema
    fc = jsonschema.FormatChecker()
    fc.checks("date")(strict_date)
    fc.checks("date-time")(strict_date_time)
    # V0: assert our strict checkers are the registered ones (jsonschema may otherwise skip).
    assert fc.checkers["date-time"][0] is strict_date_time
    assert fc.checkers["date"][0] is strict_date
    return fc


def schema_validator(schema):
    import jsonschema
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema, format_checker=format_checker())


# --------------------------------------------------------------------------- geometry

def signed_area(poly):
    a = 0.0
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        a += x0 * y1 - x1 * y0
    return a / 2.0


def _orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_seg(a, b, p, eps=1e-12):
    return (min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps and
            min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps)


def segments_intersect(p1, p2, q1, q2, eps=1e-12):
    d1, d2 = _orient(q1, q2, p1), _orient(q1, q2, p2)
    d3, d4 = _orient(p1, p2, q1), _orient(p1, p2, q2)
    if ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and \
       ((d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)):
        return True
    if abs(d1) <= eps and _on_seg(q1, q2, p1):
        return True
    if abs(d2) <= eps and _on_seg(q1, q2, p2):
        return True
    if abs(d3) <= eps and _on_seg(p1, p2, q1):
        return True
    if abs(d4) <= eps and _on_seg(p1, p2, q2):
        return True
    return False


def _edges(poly):
    n = len(poly)
    return [(poly[i], poly[(i + 1) % n]) for i in range(n)]


def polygon_problems(poly):
    """V2 structure: first != last, no zero-length edge, CCW, simple."""
    out = []
    if len(poly) < 3:
        return ["fewer than 3 vertices"]
    if list(poly[0]) == list(poly[-1]):
        out.append("first vertex repeats last (closing edge must be implicit)")
    edges = _edges(poly)
    for i, (a, b) in enumerate(edges):
        if math.hypot(b[0] - a[0], b[1] - a[1]) <= 1e-9:
            out.append("zero-length edge at vertex %d" % i)
    if signed_area(poly) <= 0:
        out.append("not counter-clockwise (signed area %.6f)" % signed_area(poly))
    n = len(edges)
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            if segments_intersect(edges[i][0], edges[i][1], edges[j][0], edges[j][1]):
                out.append("self-intersection between edges %d and %d" % (i, j))
                return out
    return out


def point_in_polygon(pt, poly):
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            xc = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
            if xc > x:
                inside = not inside
    return inside


def point_seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def dist_to_boundary(p, poly):
    return min(point_seg_dist(p, a, b) for a, b in _edges(poly))


def strictly_inside(inner, outer):
    """Every vertex strictly inside, no boundary crossing (V3)."""
    for p in inner:
        if not point_in_polygon(p, outer) or dist_to_boundary(p, outer) <= 1e-9:
            return False
    for a, b in _edges(inner):
        for c, d in _edges(outer):
            if segments_intersect(a, b, c, d):
                return False
    return True


# --------------------------------------------------------------------------- result

class Result(object):
    def __init__(self, path=None):
        self.path = str(path) if path else None
        self.errors = []       # {"rule", "msg"} - the document is invalid / not acceptable
        self.freshness = []    # {"rule", "msg"} - generated sources moved since export
        self.blockers = []     # {"rule", "msg", "blocks"} - downstream gates BLOCKED
        self.checked = []
        self.not_checked = []
        self.fit_status = None  # contract exports: plan_only | contract_published (V15); None = not declared

    def err(self, rule, msg):
        self.errors.append({"rule": rule, "msg": msg})

    @property
    def valid(self):
        return not self.errors

    @property
    def fresh(self):
        return not self.freshness

    def to_dict(self):
        return {"path": self.path, "validator": VALIDATOR_VERSION, "valid": self.valid,
                "fresh": self.fresh, "fit_status": self.fit_status, "errors": self.errors, "freshness": self.freshness,
                "blockers": self.blockers, "rules_checked": self.checked,
                "rules_not_checked": self.not_checked}


# --------------------------------------------------------------------------- rules

def _walk_numbers(obj, path="$"):
    if isinstance(obj, bool):
        return
    if isinstance(obj, float):
        if not math.isfinite(obj):
            yield path
    elif isinstance(obj, dict):
        for k, v in obj.items():
            for p in _walk_numbers(v, "%s.%s" % (path, k)):
                yield p
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            for p in _walk_numbers(v, "%s[%d]" % (path, i)):
                yield p


def _profiles(root):
    p = pathlib.Path(root) / SYS_REL / "fab_rules/profiles.json"
    if not p.is_file():
        return None
    return {row["id"]: row for row in load_json(p)["profiles"]}


def _assembly_sides(doc):
    for ch in doc.get("pcb_choices", []):
        if ch.get("key") == "assembly_side":
            v = ch.get("value")
            return {"top": ["top"], "bottom": ["bottom"], "both": ["top", "bottom"]}.get(v, ["top", "bottom"])
    return ["top", "bottom"]


def _sample_points(poly, cutouts, step=1.0):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    pts = []
    y = min(ys) + step / 2
    while y < max(ys):
        x = min(xs) + step / 2
        while x < max(xs):
            if point_in_polygon((x, y), poly) and not any(point_in_polygon((x, y), c) for c in cutouts):
                pts.append((x, y))
            x += step
        y += step
    return pts


def check_rules(doc, res, root, file_name=None):
    cc = doc["cad_constraints"]
    board = cc["board"]

    # V1 ------------------------------------------------------------------
    bad = list(_walk_numbers(doc))
    if bad:
        res.err("V1", "non-finite numbers at %s" % bad[:5])
    if abs((board["z_top"] - board["z_bottom"]) - board["thickness_mm"]) > 1e-6:
        res.err("V1", "z_top - z_bottom = %.6f != thickness_mm %.6f"
                % (board["z_top"] - board["z_bottom"], board["thickness_mm"]))
    if board["thickness_mm"] not in board["thickness_options_mm"]:
        res.err("V1", "thickness_mm %s not in thickness_options_mm" % board["thickness_mm"])
    profiles = _profiles(root)
    if profiles is None:
        res.err("V1", "fab_rules/profiles.json missing: fabrication profile cannot be checked")
    else:
        prof = profiles.get(board["fabrication_profile_id"])
        if prof is None:
            res.err("V1", "fabrication profile %r not in profiles.json" % board["fabrication_profile_id"])
        else:
            if board["layer_count"] != prof["layer_count"]:
                res.err("V1", "layer_count %s != profile %s" % (board["layer_count"], prof["layer_count"]))
            if board["thickness_mm"] not in prof["thickness_set_mm"]:
                res.err("V1", "thickness %s not in profile thickness set" % board["thickness_mm"])
    for h in cc["holes"]:
        if h["keepout_dia_mm"] < h["drill_mm"]:
            res.err("V1", "hole %s keepout %s < drill %s" % (h["id"], h["keepout_dia_mm"], h["drill_mm"]))
    res.checked.append("V1")

    # V2 ------------------------------------------------------------------
    polys = [("outline", cc["outline"]["polygon"])]
    for sec in ("cutouts", "keepouts", "height_envelopes", "overhang_allowances"):
        for item in cc[sec]:
            polys.append(("%s.%s" % (sec, item["id"]), item["polygon"]))
    for name, poly in polys:
        for prob in polygon_problems(poly):
            res.err("V2", "%s: %s" % (name, prob))
    res.checked.append("V2")

    # V3 ------------------------------------------------------------------
    outline = cc["outline"]["polygon"]
    for c in cc["cutouts"]:
        if not strictly_inside(c["polygon"], outline):
            res.err("V3", "cutout %s not strictly inside the outline" % c["id"])
    res.checked.append("V3")

    # V4 ------------------------------------------------------------------
    for e in cc["height_envelopes"]:
        exp = (e["z_limit_abs"] - board["z_top"]) if e["side"] == "top" else (board["z_bottom"] - e["z_limit_abs"])
        if abs(exp - e["available_height_mm"]) > 1e-6:
            res.err("V4", "envelope %s available_height_mm %s != recomputed %.6f"
                    % (e["id"], e["available_height_mm"], exp))
    samples = _sample_points(outline, [c["polygon"] for c in cc["cutouts"]])
    for side in _assembly_sides(doc):
        # (polygon, bounding box): a point outside the box by 1e-9 or more is neither inside nor on the boundary,
        # so the exact tests run only for the envelopes whose box holds the point (same result, far fewer tests)
        envs = [(e["polygon"], min(q[0] for q in e["polygon"]) - 1e-9, max(q[0] for q in e["polygon"]) + 1e-9,
                 min(q[1] for q in e["polygon"]) - 1e-9, max(q[1] for q in e["polygon"]) + 1e-9)
                for e in cc["height_envelopes"] if e["side"] == side]
        miss = [p for p in samples
                if not any(x0 < p[0] < x1 and y0 < p[1] < y1 and (point_in_polygon(p, e) or dist_to_boundary(p, e) < 1e-9)
                           for e, x0, x1, y0, y1 in envs)]
        if miss:
            res.err("V4", "%s envelopes leave %d of %d substrate sample points uncovered (e.g. %s)"
                    % (side, len(miss), len(samples), [round(v, 3) for v in miss[0]]))
    res.checked.append("V4 (height recompute; coverage sampled on a 1 mm grid)")

    # V5 ------------------------------------------------------------------
    allowed = set(LAYERS[board["layer_count"]])
    for k in cc["keepouts"]:
        extra = set(k["layers"]) - allowed
        if extra:
            res.err("V5", "keepout %s uses layers %s absent from a %d-layer board"
                    % (k["id"], sorted(extra), board["layer_count"]))
    res.checked.append("V5")

    # V06 ------------------------------------------------------------------
    for sec in ("cutouts", "holes", "keepouts", "height_envelopes", "overhang_allowances"):
        ids = [i["id"] for i in cc[sec]]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            res.err("V06", "duplicate ids in %s: %s" % (sec, dup))
    roles = [a["role"] for a in cc["anchors"]]
    dup = sorted({r for r in roles if roles.count(r) > 1})
    if dup:
        res.err("V06", "duplicate anchor roles %s" % dup)
    holes = {h["id"]: h for h in cc["holes"]}
    for a in cc["anchors"]:
        c = a["constraint"]
        if c["type"] == "point" and ("xy" not in c or "rot_deg" not in c):
            res.err("V06", "anchor %s point needs xy and rot_deg" % a["role"])
        if c["type"] == "ray" and not all(k in c for k in ("angle_deg", "radius_mm", "rot_deg")):
            res.err("V06", "anchor %s ray needs angle_deg, radius_mm, rot_deg" % a["role"])
        if a["kind"] == "hole":
            h = holes.get(a["role"])
            if h is None:
                res.err("V06", "hole anchor %s has no matching holes[].id" % a["role"])
            elif c["type"] != "point" or max(abs(u - v) for u, v in zip(c["xy"], h["xy"])) > 1e-9:
                res.err("V06", "hole anchor %s pose differs from holes[] entry" % a["role"])
    res.checked.append("V06")

    # V7 ------------------------------------------------------------------
    ident = doc["identity"]
    exp = ident_mod.expected_identity(doc)
    for k, v in exp.items():
        if ident.get(k) != v:
            res.err("V7", "identity.%s is %s, recomputed %s" % (k, ident.get(k), v))
    try:
        sp = schema_path_for(root)
        actual_schema = sha256_file(sp)
        if ident["schema_sha256"] != actual_schema:
            res.err("V7", "identity.schema_sha256 %s != sha256(schema bytes) %s"
                    % (ident["schema_sha256"][:12], actual_schema[:12]))
    except OSError as exc:
        res.err("V7", "cannot hash schema: %s" % exc)
    if file_name and doc["artifact_kind"] == "generated" and file_name != "current.json":
        if file_name != ident["limits_id"] + ".json":
            res.err("V7", "file basename %s != limits_id %s.json" % (file_name, ident["limits_id"]))
    res.checked.append("V7")

    # V9 ------------------------------------------------------------------
    flat = dict(board)
    for k, v in cc.items():
        flat.setdefault(k, v)
    for ch in doc["pcb_choices"]:
        key = ch["key"]
        if key in flat and flat[key] != ch["value"]:
            res.err("V9", "pcb_choices %s: %s=%r contradicts cad_constraints value %r"
                    % (ch["id"], key, ch["value"], flat[key]))
    res.checked.append("V9")

    # V14 -----------------------------------------------------------------
    paths = [m["path"] for m in ident["modules"]]
    if isinstance(ident.get("exporter"), dict):
        paths.append(ident["exporter"]["path"])
    snap = ident.get("source_snapshot")
    if isinstance(snap, dict):
        paths += [snap["archive_path"], snap["manifest_path"]]
    fe = doc["describes"].get("fusion_evidence")
    if isinstance(fe, dict):
        paths += [fe["build_report_path"], fe["probe_report_path"]]
    for p in paths:
        e = check_relpath(p)
        if e:
            res.err("V14", e)
    mod_paths = [m["path"] for m in ident["modules"]]
    if mod_paths != sorted(mod_paths) or len(set(mod_paths)) != len(mod_paths):
        res.err("V14", "modules[] must be unique and sorted by path")
    res.checked.append("V14")

    # V15 (pcbsys rule, INTERFACE.md "CAD-limits adapters") ----------------
    blk, berr = limits_contract.describes_block(doc)
    if berr:
        res.err("V15", berr)
    elif blk is not None:
        for prob in limits_contract.block_problems(blk, doc):
            res.err("V15", prob)
        res.fit_status = blk.get("fit_status")
        con = blk.get("contract") if isinstance(blk.get("contract"), dict) else {}
        if res.fit_status != limits_contract.FIT_CONTRACT_PUBLISHED:
            res.blockers.append({"rule": "V15", "msg": "limits fit_status %s: %s contract %s status %s (sha256 %s), "
                                                       "plan %s gates %s, unresolved %s: not fit approval"
                                 % (res.fit_status, blk.get("family"), con.get("version"), con.get("status"),
                                    str(con.get("sha256"))[:12], (blk.get("plan") or {}).get("run_id"),
                                    (blk.get("plan") or {}).get("gates"), blk.get("unresolved_items")),
                                 "blocks": list(limits_contract.FIT_BLOCKS)})
    res.checked.append("V15 (contract-adapter identity block + fit status; plan_only blocks %s)"
                       % "/".join(limits_contract.FIT_BLOCKS))

    # V8 / V10 / V11 / V13 ------------------------------------------------
    if doc["describes"]["claim"] == "matches_built_document":
        res.err("V8", "matches_built_document claimed but the evidence reader is not implemented; "
                "refused (fail closed)")
    res.not_checked.append("V8 (evidence reader not implemented; claim refused when present)")
    cal = doc["transforms"]["calibration"]
    if cal["status"] != "verified" or doc["transforms"]["step"]["measured_step_z_of_board_top_mm"] is None:
        res.blockers.append({"rule": "V10", "msg": "transform calibration %s / STEP z offset %s"
                             % (cal["status"], doc["transforms"]["step"]["measured_step_z_of_board_top_mm"]),
                             "blocks": ["G4", "G6", "G10", "G11"]})
    res.not_checked.append("V10 (calibration evidence reader not implemented; reported as blocker)")
    unv = [f["role"] for f in doc["manufacturer_facts"] if f["verified_by"] == "unverified"]
    if unv:
        res.blockers.append({"rule": "V11", "msg": "unverified manufacturer facts: %s" % unv,
                             "blocks": ["checks using those datums"]})
    res.not_checked.append("V11 (drawing/footprint evidence not re-read; unverified roles reported)")
    if ident.get("source_snapshot") is None:
        res.blockers.append({"rule": "V13", "msg": "no source snapshot captured", "blocks": ["G11"]})
    res.not_checked.append("V13 (snapshot archive verification not implemented)")


def schema_path_for(root):
    return pathlib.Path(root) / SYS_REL / "schemas/limits.schema.json"


def check_sources(doc, res, root):
    """V12: generated exports must match current exporter / CAD sources / pcb-side inputs."""
    ident = doc["identity"]
    if doc["artifact_kind"] != "generated":
        return
    root = pathlib.Path(root)
    for m in ident["modules"]:
        p = root / m["path"]
        if not p.is_file():
            res.freshness.append({"rule": "V12", "msg": "CAD source missing: %s" % m["path"]})
        elif sha256_file(p) != m["sha256"]:
            kind = "adapter / mapping code" if m["path"].startswith(SYS_REL + "/") else "CAD source"
            res.freshness.append({"rule": "V12", "msg": "%s changed since export: %s" % (kind, m["path"])})
    ex = ident["exporter"]
    p = root / ex["path"]
    if not p.is_file() or sha256_file(p) != ex["sha256"]:
        res.freshness.append({"rule": "V12", "msg": "exporter changed or missing: %s" % ex["path"]})
    psi = root / "pcb" / doc["design_id"] / "01_limits/pcb_side_inputs.json"
    if not psi.is_file() or sha256_file(psi) != ident["pcb_side_inputs_sha256"]:
        res.freshness.append({"rule": "V12", "msg": "pcb_side_inputs.json changed or missing"})
    blk, _ = limits_contract.describes_block(doc)
    if doc["describes"]["claim"] == "parameters_only" and "check=True" not in doc["describes"]["source_function"] \
            and not (blk and "schema Draft 2020-12" in (blk.get("checks") or [])):
        res.err("V12", "generated export records neither derive_layout(check=True) nor a schema-checked contract")
    if blk and isinstance(blk.get("contract"), dict):
        side = blk["contract"].get("sha256_sidecar")
        p = root / side if isinstance(side, str) and not check_relpath(side) else None
        words = p.read_text(encoding="utf-8").split() if p is not None and p.is_file() else []
        if not words or words[0].lower() != blk["contract"].get("sha256"):
            res.freshness.append({"rule": "V12", "msg": "contract sha256 sidecar %s missing or no longer names the "
                                                        "exported contract sha256 %s" % (side, str(blk["contract"].get(
                                                            "sha256"))[:12])})
    res.checked.append("V12 (source, exporter and pcb-side hashes vs current files; contract sidecar)")


def validate_doc(doc, file_name=None, operational=False, root=None, sources=True):
    root = pathlib.Path(root or repo_root())
    res = Result(file_name)
    try:
        schema = load_json(schema_path_for(root))
    except (OSError, ValueError) as exc:
        res.err("V0", "cannot load schema: %s" % exc)
        return res
    v = schema_validator(schema)
    errs = sorted(v.iter_errors(doc), key=lambda e: list(e.absolute_path))
    for e in errs:
        res.err("schema", "%s: %s" % ("/".join(str(p) for p in e.absolute_path) or "$", e.message[:300]))
    res.checked.append("schema (Draft202012Validator + strict date/date-time)")
    if isinstance(doc, dict) and doc.get("schema_version") not in SUPPORTED_SCHEMA_VERSIONS:
        res.err("V0", "unsupported schema_version %r" % doc.get("schema_version"))
    if operational and isinstance(doc, dict) and doc.get("artifact_kind") != "generated":
        res.err("V0", "artifact_kind %r is not an operational limits input (template masquerading "
                "as a CAD export)" % doc.get("artifact_kind"))
    res.checked.append("V0")
    if errs:
        res.not_checked.append("V1-V14 skipped: schema-invalid document")
        return res
    check_rules(doc, res, root, file_name=file_name)
    if sources:
        check_sources(doc, res, root)
    if operational and not res.fresh:
        res.err("V12", "operational limits are stale against current sources (%d findings)"
                % len(res.freshness))
    return res


def validate_file(path, operational=False, root=None, sources=True):
    path = pathlib.Path(path)
    try:
        doc = load_json(path)
    except (OSError, ValueError) as exc:
        r = Result(path)
        r.err("V0", "unreadable JSON: %s" % exc)
        return r
    res = validate_doc(doc, file_name=path.name, operational=operational, root=root, sources=sources)
    res.path = str(path)
    return res


def validate_design_current(design, root=None):
    """Operational check of <design>/01_limits/current.json incl. its byte-copy source."""
    root = pathlib.Path(root or repo_root())
    lim = root / "pcb" / design / "01_limits"
    cur = lim / "current.json"
    if not cur.is_file():
        r = Result(cur)
        r.err("V0", "no current.json: limits not exported")
        return r
    res = validate_file(cur, operational=True, root=root)
    if res.valid:
        doc = load_json(cur)
        src = lim / (doc["identity"]["limits_id"] + ".json")
        if not src.is_file():
            res.err("V7", "current.json names %s which does not exist" % src.name)
        elif src.read_bytes() != cur.read_bytes():
            res.err("V7", "current.json is not an exact byte copy of %s" % src.name)
        if doc["design_id"] != design:
            res.err("V0", "design_id %s != %s" % (doc["design_id"], design))
    return res
