"""Contract adapter helpers: the fit-status model and the contract-reading primitives shared by CAD-limits adapters
(INTERFACE.md, "CAD-limits adapters").

A CAD family may PUBLISH one versioned JSON contract (`<family>/00_contract/mechanical_interface.json`, its JSON
schema and a `.sha256` sidecar) that both the CAD side and the PCB side consume. This module holds what every such
adapter needs and nothing family-specific:

- `load_contract`: reads the contract READ-ONLY (no import of family code), verifies the sidecar sha256, the Draft
  2020-12 schema, the accepted version and the contract status;
- the contract identity block carried in `describes.source_function` after the fixed prefix `contract_adapter/1 `
  (covered by describes_sha256 -> input_id -> limits_id), and the FIT STATUS: contract status `draft` ->
  `plan_only`; `published` -> `contract_published`; `superseded` is refused. limits_validate rule V15 turns
  `plan_only` into a blocker of G4/G6/G10/G11: geometry may be evaluated against plan-only limits, it can never PASS
  a gate that means physical fit.

The geometry mapping of a particular contract (frames, outline, holes, keep-outs, anchors) is the adapter's job:
`pcbsys/adapters/<family>.py` (one ships: `adapters/icefinder.py`), registered through `adapters/__init__.py`. The 2D
geometry helpers adapters share (polygons, circles, containment, overlap) are at the end of this module's helpers.
"""

import json
import math
import pathlib
import re

from .util import check_relpath, sha256_bytes, sha256_file, to_rel

ADAPTER = "contract_adapter/1"
DESCRIBES_PREFIX = ADAPTER + " "
FIT_PLAN_ONLY = "plan_only"
FIT_CONTRACT_PUBLISHED = "contract_published"
FIT_BY_STATUS = {"draft": FIT_PLAN_ONLY, "published": FIT_CONTRACT_PUBLISHED}
FIT_STATUSES = (FIT_PLAN_ONLY, FIT_CONTRACT_PUBLISHED)
FIT_BLOCKS = ["G4", "G6", "G10", "G11"]           # gates whose PASS would mean "fits the enclosure"
# Contract schema ids this installation accepts; an adapter adds its own with register_schema().
SUPPORTED_SCHEMAS = []
CIRCLE_SEGMENTS = 64                               # circumscribed n-gon of a round keep-out
BLOCK_KEYS = ("adapter", "family", "contract", "plan", "source_sha256", "cad_reference", "fit_status",
              "fit_status_rule", "unresolved_items", "unresolved_values", "checks", "transform")
CONTRACT_KEYS = ("path", "schema", "version", "status", "date", "review_status", "sha256", "sha256_sidecar",
                 "schema_path", "schema_sha256")


class ContractError(RuntimeError):
    pass


def register_schema(schema_id):
    """Accept contracts whose schema id is `schema_id` (called by an adapter module)."""
    if schema_id not in SUPPORTED_SCHEMAS:
        SUPPORTED_SCHEMAS.append(schema_id)


def r4(v):
    v = round(float(v) + 0.0, 4)
    return 0.0 if v == 0 else v


def xy4(p):
    return [r4(p[0]), r4(p[1])]


# --------------------------------------------------------------------------- contract values

def val(node, where):
    """The `v` of a provenance value {v, p[, src, tol, note]}; a missing / malformed value is a ContractError."""
    if not isinstance(node, dict) or "v" not in node or "p" not in node:
        raise ContractError("contract %s is not a {v, p} value" % where)
    return node["v"]


def get(doc, path):
    cur = doc
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            raise ContractError("contract has no %s" % path)
        cur = cur[k]
    return cur


def unresolved_values(obj, path="$"):
    """Paths of every {v, p: unresolved} value (a placeholder that blocks a fit claim)."""
    out = []
    if isinstance(obj, dict):
        if obj.get("p") == "unresolved":
            out.append(path)
        for k, v in obj.items():
            out += unresolved_values(v, "%s.%s" % (path, k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += unresolved_values(v, "%s[%d]" % (path, i))
    return out


# --------------------------------------------------------------------------- load + verify

def _family_file(fam_dir, rel, what):
    err = check_relpath(rel)
    if err:
        raise ContractError("pcb_side_inputs contract.%s: %s" % (what, err))
    p = fam_dir / rel
    if not p.is_file():
        raise ContractError("contract %s missing: %s" % (what, p))
    return p


def load_contract(root, family_rel, cspec):
    """(contract dict, info) after the sidecar, schema and version checks. Raises ContractError."""
    for k in ("path", "schema_path", "sha256_path", "expected_schema_id", "accepted_versions"):
        if k not in (cspec or {}):
            raise ContractError("pcb_side_inputs.json contract.%s missing" % k)
    root = pathlib.Path(root)
    fam = root / family_rel
    cpath = _family_file(fam, cspec["path"], "path")
    spath = _family_file(fam, cspec["schema_path"], "schema_path")
    hpath = _family_file(fam, cspec["sha256_path"], "sha256_path")
    data = cpath.read_bytes()
    sha = sha256_bytes(data)
    side = hpath.read_text(encoding="utf-8").split()
    if len(side) != 2 or side[1] != cpath.name or not re.fullmatch(r"[0-9a-fA-F]{64}", side[0]):
        raise ContractError("%s is not '<sha256>  %s'" % (hpath.name, cpath.name))
    if side[0].lower() != sha:
        raise ContractError("contract sha256 mismatch: %s says %s, the file hashes to %s (contract edited without "
                            "re-publishing, or a partial write)" % (hpath.name, side[0][:12], sha[:12]))
    try:
        doc = json.loads(data.decode("utf-8"))
        schema = json.loads(spath.read_bytes().decode("utf-8"))
    except ValueError as exc:
        raise ContractError("contract or contract schema is not JSON: %s" % exc)
    sid = cspec["expected_schema_id"]
    if sid not in SUPPORTED_SCHEMAS:
        raise ContractError("contract schema %r is not supported by %s (known: %s)" % (sid, ADAPTER, SUPPORTED_SCHEMAS))
    if schema.get("$id") != sid:
        raise ContractError("contract schema $id %r != expected %r" % (schema.get("$id"), sid))
    if not isinstance(doc, dict) or doc.get("schema") != sid:
        raise ContractError("contract `schema` %r != expected %r" % (doc.get("schema") if isinstance(doc, dict)
                                                                     else None, sid))
    import jsonschema
    try:
        jsonschema.Draft202012Validator.check_schema(schema)
    except jsonschema.SchemaError as exc:
        raise ContractError("contract schema is not a valid Draft 2020-12 schema: %s" % exc.message[:300])
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    if errs:
        raise ContractError("contract fails its schema (%d error(s)): %s" % (len(errs), "; ".join(
            "%s: %s" % ("/".join(str(p) for p in e.absolute_path) or "$", e.message[:160]) for e in errs[:5])))
    if doc["contract_version"] not in cspec["accepted_versions"]:
        raise ContractError("contract version %s is not accepted by pcb_side_inputs.json (accepted %s): a new "
                            "contract version needs a deliberate PCB-side acceptance" % (doc["contract_version"],
                                                                                         cspec["accepted_versions"]))
    if doc["status"] not in FIT_BY_STATUS:
        raise ContractError("contract status %r cannot feed limits (superseded contracts are never exported)"
                            % doc["status"])
    info = {"path": to_rel(cpath, root), "sha256": sha, "schema_path": to_rel(spath, root),
            "schema_sha256": sha256_file(spath), "sha256_sidecar": to_rel(hpath, root), "schema_id": sid}
    return doc, info


# --------------------------------------------------------------------------- geometry helpers

def signed_area(poly):
    a = 0.0
    for i in range(len(poly)):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % len(poly)]
        a += x0 * y1 - x1 * y0
    return a / 2.0


def point_in_polygon(pt, poly):
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            if x0 + (y - y0) * (x1 - x0) / (y1 - y0) > x:
                inside = not inside
    return inside


def _seg_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def dist_to_boundary(p, poly):
    return min(_seg_dist(p, poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly)))


def max_dist_to_boundary(points, poly):
    """max over `points` of dist_to_boundary(p, poly), the same number, computed faster: a segment whose bounding box
    is already farther than the best distance found for the point is skipped, and the search for each point starts
    at the segment that was nearest to the previous one (outline vertices come in order)."""
    n = len(poly)
    segs = []
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        segs.append((a, b, min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1])))
    worst, start = 0.0, 0
    for p in points:
        px, py = p[0], p[1]
        best, bi = _seg_dist(p, segs[start][0], segs[start][1]), start
        for i, (a, b, x0, x1, y0, y1) in enumerate(segs):
            if x0 - px >= best or px - x1 >= best or y0 - py >= best or py - y1 >= best:
                continue
            d = _seg_dist(p, a, b)
            if d < best:
                best, bi = d, i
        start = bi
        if best > worst:
            worst = best
    return worst


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def segments_cross(p1, p2, q1, q2):
    d1, d2, d3, d4 = _cross(q1, q2, p1), _cross(q1, q2, p2), _cross(p1, p2, q1), _cross(p1, p2, q2)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4)


OVERLAP_EPS = 1e-6      # mm: how far a probe is moved off a boundary; overlaps thinner than this are "touching"


def _strictly_inside(p, poly, eps=OVERLAP_EPS / 4):
    return point_in_polygon(p, poly) and dist_to_boundary(p, poly) > eps


def _edge_probes(a, b):
    """Points just inside polygon `a`, one beside every piece of every edge of `a` between the places where a vertex
    of `b` lies on that edge (so an edge that runs partly along `b` and partly beside it is probed on each part)."""
    sign = 1.0 if signed_area(a) > 0 else -1.0
    for i in range(len(a)):
        p, q = a[i], a[(i + 1) % len(a)]
        dx, dy = q[0] - p[0], q[1] - p[1]
        L = math.hypot(dx, dy)
        if L == 0:
            continue
        nx, ny = -dy / L * sign, dx / L * sign                      # inward normal of a
        ts = {0.0, 1.0}
        for v in b:
            if _seg_dist(v, p, q) <= 1e-9:
                ts.add(max(0.0, min(1.0, ((v[0] - p[0]) * dx + (v[1] - p[1]) * dy) / (L * L))))
        ts = sorted(ts)
        for t0, t1 in zip(ts, ts[1:]):
            if (t1 - t0) * L <= 2 * OVERLAP_EPS:
                continue
            t = (t0 + t1) / 2.0
            yield (p[0] + t * dx + nx * OVERLAP_EPS, p[1] + t * dy + ny * OVERLAP_EPS)


def polygons_overlap(a, b):
    """True when the INTERIORS of two simple polygons overlap; polygons that only touch (a shared vertex, a shared
    edge or part of one) do not. Three tests, any one is enough:
      1. two edges cross properly;
      2. a vertex of one lies strictly inside the other (containment, partial overlap);
      3. a point just inside one polygon, next to one of its edges, lies strictly inside the other. This is the
         case the first two miss: identical polygons, and polygons whose crossing runs through vertices or along
         collinear edges, have no proper crossing and no strictly contained vertex.
    Without a proper crossing the boundaries meet only at vertices or along collinear pieces, so the interiors
    overlap exactly when the inner side of some edge piece of one is inside the other: test 3 probes every piece.
    Polygons whose bounding boxes do not overlap by more than OVERLAP_EPS are rejected first (speed only)."""
    ax0, ax1 = min(p[0] for p in a), max(p[0] for p in a)
    ay0, ay1 = min(p[1] for p in a), max(p[1] for p in a)
    bx0, bx1 = min(p[0] for p in b), max(p[0] for p in b)
    by0, by1 = min(p[1] for p in b), max(p[1] for p in b)
    if min(ax1, bx1) - max(ax0, bx0) <= 0 or min(ay1, by1) - max(ay0, by0) <= 0:
        return False
    for i in range(len(a)):
        for j in range(len(b)):
            if segments_cross(a[i], a[(i + 1) % len(a)], b[j], b[(j + 1) % len(b)]):
                return True
    if any(_strictly_inside(p, b) for p in a) or any(_strictly_inside(p, a) for p in b):
        return True
    if any(_strictly_inside(p, b) for p in _edge_probes(a, b)):
        return True
    return any(_strictly_inside(p, a) for p in _edge_probes(b, a))


def clean_polygon(pts, where):
    """Rounded, de-duplicated (consecutive + closing vertex), CCW. A degenerate polygon is a ContractError."""
    out = []
    for p in pts:
        if not (isinstance(p, (list, tuple)) and len(p) == 2):
            raise ContractError("%s: vertex %r is not [x, y]" % (where, p))
        q = xy4(p)
        if not out or q != out[-1]:
            out.append(q)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    if len(out) < 3 or abs(signed_area(out)) < 1e-9:
        raise ContractError("%s: degenerate polygon (%d distinct vertices)" % (where, len(out)))
    if signed_area(out) < 0:
        out.reverse()
    return out


def circle(xy, r, n=CIRCLE_SEGMENTS):
    """Circumscribed n-gon, CCW (contains the circle: conservative for a keep-out)."""
    rr = r / math.cos(math.pi / n)
    return [xy4((xy[0] + rr * math.cos(2 * math.pi * i / n), xy[1] + rr * math.sin(2 * math.pi * i / n)))
            for i in range(n)]


def rs_point(a_deg, r, s):
    a = math.radians(a_deg)
    return (r * math.cos(a) - s * math.sin(a), r * math.sin(a) + s * math.cos(a))


def rs_poly(a_deg, rs_pts):
    return [xy4(rs_point(a_deg, r, s)) for r, s in rs_pts]


def ray_exit_radius(a_deg, poly):
    """Largest radius where the ray from the origin at a_deg crosses the polygon boundary."""
    a = math.radians(a_deg)
    ux, uy = math.cos(a), math.sin(a)
    best = None
    for i in range(len(poly)):
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % len(poly)]
        ex, ey = x1 - x0, y1 - y0
        den = ux * ey - uy * ex
        if abs(den) < 1e-12:
            continue
        t = (x0 * ey - y0 * ex) / den            # radius along the ray
        s = (x0 * uy - y0 * ux) / den            # parameter along the edge
        if t > 0 and -1e-12 <= s <= 1 + 1e-12:
            best = t if best is None else max(best, t)
    if best is None:
        raise ContractError("ray at %.3f deg never leaves the board outline" % a_deg)
    return best


def run_id(family_name, contract, board=None):
    base = "%s_contract_%s" % (re.sub(r"[^a-z0-9]+", "_", family_name.lower()).strip("_"),
                               re.sub(r"[^0-9A-Za-z]+", "_", contract["contract_version"]))
    return base if board is None else "%s_%s" % (base, board)


def source_function(block):
    return DESCRIBES_PREFIX + json.dumps(block, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def source_check(root, family_rel, block):
    """Recorded plan-source sha256s vs the family files today (export report only: the limits follow the CONTRACT,
    a family that moved past its published contract is a warning for the contract owner, not a limits input)."""
    comp = pathlib.Path(root) / family_rel
    out = []
    for name, sha in sorted(block["source_sha256"].items()):
        hits = [p for p in (comp / "01_components" / name, comp / "00_contract" / name) if p.is_file()]
        cur = sha256_file(hits[0]) if hits else None
        out.append({"file": name, "recorded": sha, "current": cur, "match": cur == sha})
    return out


# --------------------------------------------------------------------------- reading a limits document

def describes_block(doc):
    """(block, error): the contract-adapter block of a limits document, (None, None) for any other export."""
    try:
        sf = doc["describes"]["source_function"]
    except (KeyError, TypeError):
        return None, None
    if not isinstance(sf, str) or not sf.startswith(DESCRIBES_PREFIX):
        return None, None
    try:
        blk = json.loads(sf[len(DESCRIBES_PREFIX):])
    except ValueError as exc:
        return None, "describes.source_function: %s block is not JSON: %s" % (ADAPTER, exc)
    if not isinstance(blk, dict):
        return None, "describes.source_function: %s block is not an object" % ADAPTER
    return blk, None


def block_problems(blk, doc):
    """Structural + consistency problems of a contract-adapter block inside a limits document (V15)."""
    out = []
    miss = [k for k in BLOCK_KEYS if k not in blk]
    if miss:
        return ["contract block lacks %s" % miss]
    if blk["adapter"] != ADAPTER:
        out.append("adapter %r != %r" % (blk["adapter"], ADAPTER))
    con = blk["contract"] if isinstance(blk["contract"], dict) else {}
    cmiss = [k for k in CONTRACT_KEYS if k not in con]
    if cmiss:
        return out + ["contract block lacks contract.%s" % cmiss]
    if blk["fit_status"] not in FIT_STATUSES:
        out.append("fit_status %r not in %s" % (blk["fit_status"], FIT_STATUSES))
    elif FIT_BY_STATUS.get(con["status"]) != blk["fit_status"]:
        out.append("fit_status %r contradicts contract status %r (expected %r)"
                   % (blk["fit_status"], con["status"], FIT_BY_STATUS.get(con["status"])))
    if doc.get("describes", {}).get("claim") != "parameters_only":
        out.append("a contract export claims %r; only parameters_only is allowed (nothing was built or probed)"
                   % doc.get("describes", {}).get("claim"))
    mods = {m.get("path"): m.get("sha256") for m in doc.get("identity", {}).get("modules", [])}
    for key, sha_key in (("path", "sha256"), ("schema_path", "schema_sha256")):
        if mods.get(con[key]) != con[sha_key]:
            out.append("contract %s %s (sha256 %s) is not an identity module with that hash"
                       % (key, con[key], str(con[sha_key])[:12]))
    fam = pathlib.PurePosixPath(str(doc.get("cad_family", ""))).name
    if fam != blk["family"]:
        out.append("block family %r != cad_family %r" % (blk["family"], fam))
    return out


FIT_NOT_DECLARED = "not_declared"


def fit_status(doc):
    """The declared fit status of a limits document: plan_only | contract_published | None (not declared: a
    layout-module export, whose fit meaning is unchanged)."""
    blk, err = describes_block(doc)
    if err or not blk:
        return None
    return blk.get("fit_status")


def limits_fit_status(validation):
    """Gate-record field `limits_fit_status` from a limits_validate result dict: plan_only | contract_published |
    not_declared (layout-module export)."""
    return (validation or {}).get("fit_status") or FIT_NOT_DECLARED
