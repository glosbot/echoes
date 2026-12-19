"""CAD-limits adapter for the `icefinder` family (`families/icefinder`): published mechanical contract -> limits.

The family publishes ONE versioned JSON contract, `00_contract/mechanical_interface.json` (schema
`echoes.icefinder_v0.mechanical_interface/2`, a `.sha256` sidecar beside it). It describes two boards stacked on a
board-to-board connector pair and three standoffs: `boards.brain` and `boards.light`. One limits document maps ONE
board; the board is chosen by `pcb_side_inputs.json` `contract.board` and pinned per design in `DESIGN_BOARDS`.

Nothing of the family is imported and nothing is written under `families/`: the contract is read as data
(limits_contract.load_contract: sidecar sha256, Draft 2020-12 schema, accepted version, status), every number the
mapping needs is read from it, and a missing or inconsistent number is a ContractError (reported as an ExportError).
There is no fallback value anywhere in this module.

What is bound to the CAD contract identity (SYSTEM_DESIGN 4, INTERFACE.md "CAD-limits adapters"):
- the contract file and its schema are `identity.modules` (path + sha256), so any contract edit makes the limits STALE
  (limits_validate V12), and so does a sidecar that no longer names the exported sha256;
- the contract version, status, sha256, schema sha256, the generator source hashes it records and the hashes of its
  data inputs go into one JSON block in `describes.source_function` (prefix `contract_adapter/1 `), which is covered by
  `describes_sha256` -> `input_id` -> `limits_id`;
- the FIT STATUS follows the contract status: `draft` -> `plan_only` (V15 blocks G4 / G6 / G10 / G11),
  `published` -> `contract_published`.

Mapping notes (all recorded in the describes block of every export):
- `frames.pcb` is prose ("KiCad page origin (100, 100) = pendant axis, y_k = -y_cad, F.Cu faces +Z"), no matrix and no
  landmarks: the transform is parsed from that sentence (anything else is refused) and the drawer frame is
  cross-checked on every (dt, xy) pair the contract states (holes, interconnect).
- heights and round keep-outs come from the contract `typed_zones` (0.4): `height_limit` zones (polygons + max height
  per board face, with a precedence), `solid_exclusion` circles. Nothing is parsed from zone names or notes. Envelopes
  of one side OVERLAP: the FIRST-listed envelope covering a point applies (override, specific in ascending height,
  bare, unresolved): `height_envelope_rule` in the block. An `unresolved` zone has no published receiving geometry:
  its envelope carries only the independently established bound (0 when there is none) and is listed in
  `unresolved_height_zones`. Zones scoped to one part (applies_to_ref) are listed apart (`scoped_height_allowances`).
  A face its zones do not cover (exact edge-split test, no grid), a missing required zone, or an override zone
  overlapping a lower zone it does not name is refused.
- the SMT standoffs carry the brain H1..H3 holes in their footprint and the USB receptacle footprint carries its pegs:
  they become anchors / anchor extras, never limits holes (a limits hole forbids every component in its keep-out
  circle, G4).

Not validated: see `pcb/docs/cad-pcb-round-trip.md`.
"""

import json
import math
import pathlib
import re

from .. import limits_contract
from ..util import SYS_REL
from ..limits_contract import (FIT_BLOCKS, FIT_BY_STATUS, ADAPTER, ContractError, circle, clean_polygon,
                               dist_to_boundary, get, point_in_polygon, polygons_overlap, r4, ray_exit_radius,
                               rs_poly, signed_area, unresolved_values, val, xy4)

FAMILY = "icefinder"                                       # last path component of pcb_side_inputs cad_family
SCHEMA_ID = "echoes.icefinder_v0.mechanical_interface/2"   # the contract schema this adapter maps
BOARDS = ("brain", "light")
# A registered design maps exactly one contract board (pcb_side_inputs contract.board must name it; re-pointing is a
# code change, never a silent edit of pcb_side_inputs.json).
DESIGN_BOARDS = {"IceFinderPCB": "brain", "IceFinderLightPCB": "light"}
BOARD_DESIGNS = {b: d for d, b in DESIGN_BOARDS.items()}
REGION_MATCH_TOL = 2e-3                            # mm, regions carry 4 decimals (+ the 0.86603 frame constant)

limits_contract.register_schema(SCHEMA_ID)

_DRAWER = re.compile(r"x\s*=\s*([-+]?[\d.]+)\s*d\s*([-+])\s*([\d.]+)\s*t\s*,\s*y\s*=\s*([-+]?[\d.]+)\s*d\s*([-+])\s*"
                     r"([\d.]+)\s*t")


def drawer_frame(c):
    """(d, t) -> (x, y) from frames.cad.v.drawer_frame 'x = a d +- b t, y = c d +- e t'."""
    s = (val(get(c, "frames.cad"), "frames.cad") or {}).get("drawer_frame")
    m = _DRAWER.search(s or "")
    if not m:
        raise ContractError("frames.cad.v.drawer_frame %r is not 'x = a d +- b t, y = c d +- e t'" % s)
    a, b = float(m.group(1)), float(m.group(3)) * (1 if m.group(2) == "+" else -1)
    cc, e = float(m.group(4)), float(m.group(6)) * (1 if m.group(5) == "+" else -1)
    return lambda d, t: (a * d + b * t, cc * d + e * t)


def _ident(prefix, name, used):
    s = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")
    s = (prefix + "_" + s)[:60].rstrip("_")
    if not re.match(r"^[A-Za-z]", s):
        s = "R_" + s
    base, i = s, 2
    while s in used:
        s = "%s_%d" % (base, i)
        i += 1
    used.add(s)
    return s


# --------------------------------------------------------------------------- mapping

AREA_REL_TOL_V2 = 2e-4      # /2 outlines are Douglas-Peucker 0.005 simplifications; area_mm2 is the source's area
BOARD_ROLES = {"brain": ("USB_C", "CONN_J4", "STANDOFF_H1", "STANDOFF_H2", "STANDOFF_H3"),
                  "light": ("MODE_SW", "SLIDE_SW", "CONN_J102")}
_PAGE = re.compile(r"origin\s*\(\s*([-+]?[\d.]+)\s*,\s*([-+]?[\d.]+)\s*\)\s*=\s*pendant axis\s*,\s*y_k\s*=\s*-\s*y_cad\s*,"
                   r"\s*F\.Cu faces \+Z")


def _rect_rot(center, L, W, rot_deg):
    a = math.radians(rot_deg)
    return [(center[0] + sx * L / 2 * math.cos(a) - sy * W / 2 * math.sin(a),
             center[1] + sx * L / 2 * math.sin(a) + sy * W / 2 * math.cos(a))
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def _kicad_frame_v2(c, board):
    """((ox, oy), report, to_k) from the schema /2 prose frames.pcb.<board> (light may say 'same page convention')."""
    pcb = val(get(c, "frames.pcb"), "frames.pcb")
    brain = str(pcb.get("brain", ""))
    m = _PAGE.search(brain)
    if not m:
        raise ContractError("frames.pcb.v.brain %r is not 'KiCad page origin (ox, oy) = pendant axis, y_k = -y_cad, "
                            "F.Cu faces +Z' (a rotated or mirrored board frame is refused)" % brain)
    ox, oy = float(m.group(1)), float(m.group(2))
    text = brain
    if board == "light":
        text = str(pcb.get("light", ""))
        if not (text.startswith("same page convention") or _PAGE.search(text)):
            raise ContractError("frames.pcb.v.light %r neither repeats the brain convention nor says 'same page "
                                "convention'" % text)
        if _PAGE.search(text) and (float(_PAGE.search(text).group(1)), float(_PAGE.search(text).group(2))) != (ox, oy):
            raise ContractError("frames.pcb.v.light names another page origin than the brain")
        if "B.Cu" in text and "-Z" not in text:
            raise ContractError("frames.pcb.v.light %r: B.Cu must face -Z" % text)

    def to_k(p):
        return (p[0] + ox, oy - p[1])
    return (ox, oy), {"board_to_cad": "x_cad = x_k - %s, y_cad = %s - y_k (parsed from frames.pcb.%s: %r)"
                      % (ox, oy, board, text), "origin_offset_mm": [ox, oy], "landmarks_checked": 0}, to_k


def _check_dt(dt2xy, dt, xy, where):
    p = dt2xy(dt[0], dt[1])
    dev = math.hypot(p[0] - xy[0], p[1] - xy[1])
    if dev > REGION_MATCH_TOL:
        raise ContractError("%s: dt %s maps to %s through frames.cad drawer_frame, the contract says xy %s (%.4f mm off): "
                            "mirrored or mis-transformed drawer frame" % (where, dt, [round(v, 4) for v in p], xy, dev))
    return dev


HEIGHT_PRECEDENCE = ("override", "specific", "bare", "unresolved")
COVERAGE_EPS_MM = 0.001         # exact coverage test: probes 1 um beside every edge piece (slivers thinner are ignored)
# zones the mapping cannot do without (an independent inventory: a contract that drops one is refused, whatever it labels)
REQUIRED_ZONES = {
    "brain": {"height_limit": {"top": {"BRAIN_UNDER_LIGHT_BARE", "BRAIN_TOP_UNPUBLISHED", "BRAIN_UNDER_BANK_RESERVE",
                                       "BRAIN_UNDER_LIGHT_J102_MATE"},
                               "bottom": {"BRAIN_BOTTOM_UNPUBLISHED", "BRAIN_BOTTOM_LID_U1"}},
              "other": {"BODY_USB", "CABLE_WIFI"}},
    "light": {"height_limit": {"top": {"LIGHT_TOP_UNDER_DIFFUSER", "LIGHT_TOP_MIC_POCKET", "LIGHT_TOP_WINDOW_MODE",
                                       "LIGHT_TOP_WINDOW_SLIDE"},
                               "bottom": {"LIGHT_OVER_BRAIN_BARE", "LIGHT_BOTTOM_UNPUBLISHED", "LIGHT_UNDER_PACK",
                                          "LIGHT_UNDER_DRAWER", "LIGHT_OVER_BRAIN_J4_MATE"}},
              "other": {"BANK", "CABLE_GNSS", "BODY_MODE_SW", "BODY_SLIDE_SW", "STANDOFF_H1", "STANDOFF_H2",
                        "STANDOFF_H3", "HEAD_H1", "HEAD_H2", "HEAD_H3"}},
}

# precedence of every height zone, fixed here (never taken from the contract: precedence decides which envelope wins,
# i.e. how strict the height check is). (id pattern, board, side, precedence); a height zone matching no row fails.
HEIGHT_PRECEDENCE_TABLE = (
    (r"BRAIN_UNDER_LIGHT_BARE", "brain", "top", "bare"),
    (r"BRAIN_UNDER_LIGHT_J102_MATE", "brain", "top", "scoped"),
    (r"BRAIN_UNDER_LIGHT_PARTS_\d{3}", "brain", "top", "specific"),
    (r"BRAIN_UNDER_BANK_RESERVE", "brain", "top", "specific"),
    (r"BRAIN_TOP_UNPUBLISHED", "brain", "top", "unresolved"),
    (r"CABLE_[A-Z]+_BRAIN_TOP", "brain", "top", "specific"),
    (r"BRAIN_BOTTOM_LID_[A-Z]+\d+", "brain", "bottom", "specific"),
    (r"BRAIN_BOTTOM_UNPUBLISHED", "brain", "bottom", "unresolved"),
    (r"LIGHT_TOP_UNDER_DIFFUSER", "light", "top", "bare"),
    (r"LIGHT_TOP_MIC_POCKET", "light", "top", "override"),
    (r"LIGHT_TOP_WINDOW_(MODE|SLIDE)", "light", "top", "specific"),
    (r"LIGHT_OVER_BRAIN_BARE", "light", "bottom", "bare"),
    (r"LIGHT_OVER_BRAIN_J4_MATE", "light", "bottom", "scoped"),
    (r"LIGHT_OVER_BRAIN_PARTS_\d{3}", "light", "bottom", "specific"),
    (r"LIGHT_UNDER_(PACK|DRAWER)", "light", "bottom", "specific"),
    (r"LIGHT_BOTTOM_UNPUBLISHED", "light", "bottom", "unresolved"),
    (r"CABLE_[A-Z]+_LIGHT_BOTTOM", "light", "bottom", "specific"),
)


def check_precedence(tz, board):
    """Each height zone of the board has the precedence the table fixes for its id."""
    for z in tz:
        if z.get("kind") != "height_limit" or z.get("board") != board:
            continue
        rows = [r for r in HEIGHT_PRECEDENCE_TABLE if re.fullmatch(r[0], z["id"])]
        if len(rows) != 1:
            raise ContractError("typed_zones: height zone %s is not in the precedence table (%d rows match)" % (z["id"], len(rows)))
        _, b, side, prec = rows[0]
        if (z["board"], z["side"], z.get("precedence")) != (b, side, prec):
            raise ContractError("typed_zones: height zone %s is %s %s precedence %r; the precedence table fixes %s %s %r"
                                % (z["id"], z["board"], z["side"], z.get("precedence"), b, side, prec))


def typed_zones(c):
    """contract typed_zones (0.4): the list, with unique ids (the schema already enforces each kind's fields)."""
    tz = c.get("typed_zones")
    if not isinstance(tz, list) or not tz:
        raise ContractError("contract has no typed_zones (contract 0.4+): heights / keep-outs cannot be mapped")
    ids = [z["id"] for z in tz]
    if len(ids) != len(set(ids)):
        raise ContractError("typed_zones ids are not unique: %s" % sorted({i for i in ids if ids.count(i) > 1}))
    return tz


def height_order(zones):
    """The listing order of one face's height zones: override, then specific in ascending max height, then bare, then
    unresolved (first covering envelope applies). Scoped zones (applies_to_ref) are not envelopes: they are listed apart."""
    for z in zones:
        if z["precedence"] not in HEIGHT_PRECEDENCE + ("scoped",):
            raise ContractError("typed_zones.%s precedence %r" % (z["id"], z["precedence"]))
        if (z["precedence"] == "scoped") != ("applies_to_ref" in z):
            raise ContractError("typed_zones.%s: precedence scoped <=> applies_to_ref" % z["id"])
    out = []
    for p in HEIGHT_PRECEDENCE:
        grp = [z for z in zones if z["precedence"] == p]
        out += sorted(grp, key=lambda z: (float(z["max_height_mm"]), z["id"])) if p == "specific" else grp
    return out


def check_overrides(zones):
    """An override zone outranks only the zones it names: it must not overlap any other lower zone of its face (that
    zone would lose its smaller allowance), and every zone it names must exist on that face."""
    ids = {z["id"]: z for z in zones}
    for o in zones:
        if o["precedence"] != "override":
            continue
        names = set(o.get("overrides") or [])
        if not names or not names <= set(ids):
            raise ContractError("typed_zones.%s overrides %s: unknown on its face or empty" % (o["id"], sorted(names)))
        for z in zones:
            if z is o or z["id"] in names or z["precedence"] == "scoped":
                continue
            if float(z["max_height_mm"]) < float(o["max_height_mm"]) and any(
                    polygons_overlap(a, b) for a in o["geometry"]["polygons"] for b in z["geometry"]["polygons"]):
                raise ContractError("typed_zones.%s (%s) overlaps the lower zone %s (%s) it does not name in overrides"
                                    % (o["id"], o["max_height_mm"], z["id"], z["max_height_mm"]))


def _seg_params(a, b, c, d, tol=1e-9):
    """Parameters along a->b where segment c-d meets it (crossing, touching, T-junction or collinear overlap ends)."""
    rx, ry = b[0] - a[0], b[1] - a[1]
    sx, sy = d[0] - c[0], d[1] - c[1]
    den = rx * sy - ry * sx
    L2 = rx * rx + ry * ry
    out = []
    if abs(den) > tol * max(1.0, L2):
        t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / den
        u = ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / den
        if -tol <= t <= 1 + tol and -tol <= u <= 1 + tol:
            out.append(min(1.0, max(0.0, t)))
        return out
    for q in (c, d):                       # parallel: endpoints of c-d lying on a-b
        t = ((q[0] - a[0]) * rx + (q[1] - a[1]) * ry) / L2 if L2 else 0.0
        if 0.0 <= t <= 1.0 and abs((q[0] - a[0]) * ry - (q[1] - a[1]) * rx) <= tol * max(1.0, math.sqrt(L2)):
            out.append(t)
    return out


def uncovered_points(outline, polys, eps=COVERAGE_EPS_MM, cell=2.0):
    """Exact coverage test of `outline` by the union of `polys` (no grid). An uncovered region inside the outline is
    bounded by pieces of polygon or outline edges; every edge is split where any other edge meets it, and the points
    `eps` to both sides of each piece's midpoint are tested. Returns the test points inside the outline that lie in no
    polygon (empty = covered, up to slivers thinner than eps)."""
    rings = [outline] + list(polys)
    edges = []
    for ri, pg in enumerate(rings):
        n = len(pg)
        for i in range(n):
            a, b = tuple(pg[i]), tuple(pg[(i + 1) % n])
            if a != b:
                edges.append((a, b))
    grid = {}
    for k, (a, b) in enumerate(edges):
        for gx in range(int(math.floor(min(a[0], b[0]) / cell)), int(math.floor(max(a[0], b[0]) / cell)) + 1):
            for gy in range(int(math.floor(min(a[1], b[1]) / cell)), int(math.floor(max(a[1], b[1]) / cell)) + 1):
                grid.setdefault((gx, gy), []).append(k)
    boxes = [(min(q[0] for q in p), max(q[0] for q in p), min(q[1] for q in p), max(q[1] for q in p)) for p in polys]

    def covered(q):
        return any(bx[0] <= q[0] <= bx[1] and bx[2] <= q[1] <= bx[3] and point_in_polygon(q, p) for p, bx in zip(polys, boxes))
    miss = []
    for k, (a, b) in enumerate(edges):
        cand = set()
        for gx in range(int(math.floor(min(a[0], b[0]) / cell)), int(math.floor(max(a[0], b[0]) / cell)) + 1):
            for gy in range(int(math.floor(min(a[1], b[1]) / cell)), int(math.floor(max(a[1], b[1]) / cell)) + 1):
                cand.update(grid.get((gx, gy), ()))
        ts = {0.0, 1.0}
        for j in cand:
            if j != k:
                ts.update(_seg_params(a, b, *edges[j]))
        ts = sorted(ts)
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        nx, ny = -(b[1] - a[1]) / L, (b[0] - a[0]) / L
        for t0, t1 in zip(ts, ts[1:]):
            if (t1 - t0) * L < 2 * eps:
                continue
            m = (a[0] + (b[0] - a[0]) * (t0 + t1) / 2, a[1] + (b[1] - a[1]) * (t0 + t1) / 2)
            for sg in (1, -1):
                q = (m[0] + sg * eps * nx, m[1] + sg * eps * ny)
                if point_in_polygon(q, outline) and not covered(q):
                    miss.append([round(q[0], 4), round(q[1], 4)])
    return miss


def check_coverage(board, side, outline, polys):
    """The face is covered by its envelope polygons, exactly (uncovered_points), not on a sampling grid."""
    miss = uncovered_points(outline, polys)
    if miss:
        raise ContractError("typed_zones: %d boundary probes of the %s %s face lie in no height zone (missing coverage), "
                            "e.g. %s" % (len(miss), board, side, miss[:3]))


def check_inventory(tz, board):
    have = {(z["kind"], z.get("side")) for z in tz}
    ids = {z["id"]: z for z in tz}
    req = REQUIRED_ZONES[board]
    for side, names in req["height_limit"].items():
        for n in sorted(names):
            z = ids.get(n)
            if z is None or z["kind"] != "height_limit" or z["board"] != board or z["side"] != side:
                raise ContractError("typed_zones: required %s %s height zone %s missing (zone inventory)" % (board, side, n))
    for n in sorted(req["other"]):
        if n not in ids:
            raise ContractError("typed_zones: required zone %s missing (zone inventory)" % n)
    check_precedence(tz, board)
    return have


def circle_cover(xy, r, chord):
    """Polygon that CONTAINS the circle (vertices at r / cos(pi/n)), n chosen so the sagitta of the circumscribed polygon
    stays within `chord`."""
    n = max(8, int(math.ceil(math.pi / math.acos(1.0 - min(chord, r * 0.5) / (r + chord)))))
    rc = r / math.cos(math.pi / n)
    return [[round(xy[0] + rc * math.cos(2 * math.pi * (i + 0.5) / n), 6), round(xy[1] + rc * math.sin(2 * math.pi * (i + 0.5) / n), 6)]
            for i in range(n)]


def _check_superseded(c):
    """A light zone marked superseded must name a zone that exists; none of them is mapped (typed_zones carry the
    heights)."""
    lz = get(c, "reservations.light_zones")
    for k, z in lz.items():
        sb = z.get("superseded_by")
        if sb is not None and sb not in lz:
            raise ContractError("reservations.light_zones.%s superseded_by %r, which the contract does not list" % (k, sb))


def build_v2(contract, info, psi, family_name, board):
    """Schema /2: cad_constraints + frames.cad + transforms.kicad + the describes block for ONE board."""
    c = contract
    if board not in BOARDS:
        raise ContractError("contract board %r not in %s" % (board, BOARDS))
    if c.get("pending"):
        raise ContractError("contract lists pending inputs %s: a contract with pending sections never feeds limits"
                            % c["pending"])
    ep = psi["export_parameters"]
    for k in ("board", "clearances", "tolerances", "overhang_margin_mm", "outline_tessellation_chord_mm", "anchors",
              "holes"):
        if k not in ep:
            raise ContractError("pcb_side_inputs export_parameters.%s missing (schema /2)" % k)
    other = "light" if board == "brain" else "brain"
    b = get(c, "boards.%s" % board)
    if "pending" in b:
        raise ContractError("boards.%s is pending: %s" % (board, b["pending"]))
    (ox, oy), freport, to_k = _kicad_frame_v2(c, board)
    dt2xy = drawer_frame(c)
    gaps = []
    checks = ["sha256 sidecar", "schema Draft 2020-12", "accepted version", "pending == []",
              "frames.pcb.%s prose parsed: x_k = x_cad + %s, y_k = %s - y_cad (no landmarks in schema /2)"
              % (board, ox, oy)]

    # ---- board
    t = float(val(b["thickness"], "boards.%s.thickness" % board))
    zb, zt = [float(v) for v in val(b["z"], "boards.%s.z" % board)]
    if abs((zt - zb) - t) > 1e-6:
        raise ContractError("boards.%s.z %s..%s does not span thickness %s" % (board, zb, zt, t))
    lay = b["layers"]
    if lay["p"] == "unresolved" or not isinstance(lay["v"], int):
        opts = [int(x) for x in re.findall(r"\d+", str(lay["v"]).split("(")[0])]
        layers = ep["board"]["layer_count"]
        if layers not in opts:
            raise ContractError("boards.%s.layers %r (unresolved): pcb_side_inputs layer_count %s is not one of %s"
                                % (board, lay["v"], layers, opts))
        gaps.append("boards.%s.layers unresolved %r: layer_count %s taken from pcb_side_inputs" % (board, lay["v"],
                                                                                                 layers))
    else:
        layers = int(lay["v"])
        if ep["board"].get("layer_count", layers) != layers:
            raise ContractError("pcb_side_inputs board.layer_count %s != contract boards.%s.layers %s"
                                % (ep["board"]["layer_count"], board, layers))
    if "thickness_mm" in ep["board"] and abs(float(ep["board"]["thickness_mm"]) - t) > 1e-9:
        raise ContractError("pcb_side_inputs board.thickness_mm %s != contract boards.%s.thickness %s"
                            % (ep["board"]["thickness_mm"], board, t))
    bd = {"z_bottom": r4(zb), "z_top": r4(zt), "thickness_mm": r4(t), "thickness_options_mm": [r4(t)],
          "layer_count": layers, "fabrication_profile_id": ep["board"]["fabrication_profile_id"]}
    all_cu = {2: ["F.Cu", "B.Cu"], 4: ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"],
              6: ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"]}[layers]

    # ---- outline
    raw = val(b["outline_xy"], "boards.%s.outline_xy" % board)
    outline = clean_polygon(raw, "boards.%s.outline_xy" % board)       # CCW (schema /2 does not fix the orientation)
    if signed_area([xy4(p) for p in raw]) <= 0:
        checks.append("boards.%s.outline_xy published clockwise: vertex order reversed to CCW" % board)
    area = signed_area(outline)
    a_c = float(val(b["area_mm2"], "boards.%s.area_mm2" % board))
    if abs(area - a_c) > max(0.05, AREA_REL_TOL_V2 * a_c):           # area_mm2 is the unsimplified outline's area
        raise ContractError("boards.%s.outline_xy area %.3f != area_mm2 %s" % (board, area, a_c))
    checks.append("outline area %.3f vs area_mm2 %s (%.3f mm2, tolerance %.0e relative)" % (area, a_c, area - a_c,
                                                                                         AREA_REL_TOL_V2))
    derived = ["contract boards.%s.outline_xy (%s, %d vertices, area %.2f mm2, CCW in the CAD frame)"
               % (board, b["outline_xy"].get("src", "-"), len(outline), area),
               "KiCad frame = transforms.kicad (x_k = x_cad + %s, y_k = %s - y_cad) from frames.pcb.%s"
               % (ox, oy, board),
               "tessellation chord %s mm = pcb_side_inputs export_parameters.outline_tessellation_chord_mm (the "
               "contract states the outline as vertices only)" % ep["outline_tessellation_chord_mm"]]

    # ---- the stack: both boards' holes on the same stations, drawer frame on every (dt, xy)
    bh = {h["name"]: h for h in val(get(c, "boards.brain.holes"), "boards.brain.holes")}
    lh = {h["name"]: h for h in val(get(c, "boards.light.holes"), "boards.light.holes")}
    st = val(get(c, "interconnect.fixings"), "interconnect.fixings")
    stations = st["stations"]
    worst = 0.0
    for name, s in sorted(stations.items()):
        worst = max(worst, _check_dt(dt2xy, s["dt"], s["xy"], "interconnect.fixings.stations.%s" % name))
        for side, hh in (("brain", bh), ("light", lh)):
            if name not in hh or math.hypot(hh[name]["xy"][0] - s["xy"][0], hh[name]["xy"][1] - s["xy"][1]) > 1e-6:
                raise ContractError("boards.%s.holes.%s is not at fixing station %s %s" % (side, name, name, s["xy"]))
    for h in bh.values():
        if "dt" in h:
            worst = max(worst, _check_dt(dt2xy, h["dt"], h["xy"], "boards.brain.holes.%s" % h["name"]))
    pos = val(get(c, "interconnect.position"), "interconnect.position")
    conn_xy = dt2xy(*pos["dt"])
    cy = pos["courtyard_xy"]
    cen = (sum(p[0] for p in cy) / len(cy), sum(p[1] for p in cy) / len(cy))
    if math.hypot(cen[0] - conn_xy[0], cen[1] - conn_xy[1]) > 0.01:
        raise ContractError("interconnect.position dt %s -> %s is not the courtyard centre %s"
                            % (pos["dt"], [round(v, 4) for v in conn_xy], [round(v, 4) for v in cen]))
    checks.append("drawer frame vs %d stated (dt, xy) pairs (max %.4f mm); stations == both boards' holes; "
                  "interconnect dt == courtyard centre" % (len(stations) + sum(1 for h in bh.values() if "dt" in h), worst))

    # ---- tolerance chain + the typed zones (contract 0.4): every height and keep-out number is a contract field
    tuned = get(c, "height_limits.chains.tuned")
    s_min = float(tuned["standoff_gap_S"][0])
    rule = str(get(c, "height_limits.rule"))
    if "solder 0.05" not in rule or "0.10 clearance" not in rule:
        raise ContractError("height_limits.rule %r no longer states 'solder 0.05' and '0.10 clearance'" % rule)
    solder, clr = 0.05, 0.10
    tz = typed_zones(c)
    _check_superseded(c)

    envs, used_e, env_zone = [], set(), {}

    def env(side, tag, zone_id, poly, h, incl):
        h = max(0.0, h)
        zl = zt + h if side == "top" else zb - h
        eid = _ident("%s_%02d" % (side.upper(), len(envs)), tag, used_e)
        env_zone[eid] = zone_id
        envs.append({"id": eid, "polygon": poly, "side": side,
                     "z_limit_abs": r4(zl), "available_height_mm": 0.0, "includes_clearance_mm": r4(incl)})

    keepouts, used_k = [], set()

    def ko(tag, poly, layers, forbids, reason):
        keepouts.append({"id": _ident("KO", tag, used_k), "polygon": poly, "layers": layers, "forbids": forbids,
                         "reason": reason})

    chord = float(ep["outline_tessellation_chord_mm"])
    check_inventory(tz, board)
    scoped = []
    for side in ("top", "bottom"):
        zs = [z for z in tz if z["kind"] == "height_limit" and z["board"] == board and z["side"] == side]
        order = height_order(zs)
        check_overrides(zs)
        polys = []
        for z in order:
            for i, pg in enumerate(z["geometry"]["polygons"]):
                cp = clean_polygon(pg, "typed_zones.%s[%d]" % (z["id"], i))
                polys.append(cp)
                env(side, "%s_%d" % (z["id"], i), z["id"], cp,
                    float(z["max_height_mm"]), float(z["includes_solder_mm"]) + float(z["includes_clearance_mm"]))
        check_coverage(board, side, outline, polys)
        for z in zs:
            if z["precedence"] == "scoped":
                scoped.append({"zone": z["id"], "side": side, "ref": z["applies_to_ref"], "max_height_mm": z["max_height_mm"],
                               "polygons": [clean_polygon(pg, "typed_zones.%s" % z["id"]) for pg in z["geometry"]["polygons"]]})
        derived.append("%s envelopes: typed_zones %s (override, then specific in ascending height, then bare, then "
                       "unresolved); scoped (one part only, not envelopes): %s" % (side, ", ".join("%s %s" % (z["id"], z["max_height_mm"]) for z in order),
                                                                                 [z["id"] for z in zs if z["precedence"] == "scoped"]))
    for z in tz:
        if z["kind"] == "solid_exclusion" and z["board"] == board:
            lay, forb = ({"top": (["F.Cu"], ["components_top"]), "bottom": (["B.Cu"], ["components_bottom"])})[z["side"]]
            ko(z["id"], circle_cover(z["centre_xy"], float(z["keepout_diameter_mm"]) / 2.0, chord), lay, forb,
               "typed_zones.%s: d%s = body OD max %s + 2 x %s radial (polygon circumscribes the circle, chord %s)"
               % (z["id"], z["keepout_diameter_mm"], z["body_od_max_mm"], z["radial_clearance_mm"], chord))

    holes, anchors_raw, overhang = [], [], []
    an = ep["anchors"]
    margin = float(ep["overhang_margin_mm"])

    def tab_overhang(role, theta, r_tip, half, side, r_body=None, body_half=None):
        Rr = ray_exit_radius(theta, outline)
        tip = r_tip + margin
        if tip <= Rr:
            return None
        if r_body is None:
            pts = [(Rr - 1.0, -half), (tip, -half), (tip, half), (Rr - 1.0, half)]
        else:
            Rb = r_body + margin
            if not (Rr - 1.0 < Rb < tip and half < body_half):
                raise ContractError("%s overhang radii / widths are not nested" % role)
            pts = [(Rr - 1.0, -body_half), (Rb, -body_half), (Rb, -half), (tip, -half), (tip, half), (Rb, half),
                   (Rb, body_half), (Rr - 1.0, body_half)]
        return {"id": role + "_OVERHANG", "side": side, "allowed_roles": [role],
                "polygon": clean_polygon(rs_poly(theta, pts), role + " overhang"),
                "max_beyond_outline_mm": r4(tip - Rr)}

    if board == "brain":
        boss = st["lid_boss"]
        for name in sorted(stations):
            ko("LID_BOSS_" + name, circle(stations[name]["xy"], float(boss["d"]) / 2.0), ["B.Cu"], ["components_bottom"],
               "Lid boss d%s under %s (top Z %s = brain bottom datum, interconnect.fixings.lid_boss)"
               % (boss["d"], name, boss["top_z"]))
        usb = val(get(c, "edge_parts.usb_c"), "edge_parts.usb_c")
        sh = usb["lid_shelf"]
        hshelf = zb - float(sh["top_z"]) - solder - clr
        ko("USB_LID_SHELF", clean_polygon(rs_poly(usb["theta_deg"], [(sh["t"][0], -sh["half"]), (sh["t"][1], -sh["half"]),
                                                                     (sh["t"][1], sh["half"]), (sh["t"][0], sh["half"])]),
                                          "usb lid shelf"),
           ["B.Cu"], ["components_bottom"],
           "USB Lid shelf top Z %s under the brain USB tab (edge_parts.usb_c.lid_shelf): %.2f mm below the board, "
           "bottom parts would need %.2f mm" % (sh["top_z"], zb - float(sh["top_z"]), hshelf))
        # anchors
        pegs = [h for n, h in sorted(bh.items()) if n.startswith("J1_peg")]
        anchors_raw.append(("USB_C", {"type": "ray", "angle_deg": r4(usb["theta_deg"]), "radius_mm": r4(usb["mouth_R"]),
                                      "z_axis": r4(usb["axis_z"]), "extra": {
                                          "datum": "receptacle mouth centre on the 150 deg ray (edge_parts.usb_c mouth_R)",
                                          "part": usb["part"], "receptacle_R": usb["receptacle_R"],
                                          "receptacle_z": usb["receptacle_z"], "receptacle_w": usb["receptacle_w"],
                                          "skin_R": usb["skin_R"], "pull_stop_gap": usb["pull_stop_gap"],
                                          "peg_holes": [{"name": h["name"], "xy": xy4(h["xy"]), "d": h["d"]} for h in pegs]}}))
        anchors_raw.append(("CONN_J4", {"type": "point", "xy": xy4(conn_xy), "extra": {
            "datum": "connector centre = interconnect.position dt %s (drawer frame), rot_dt %s" % (pos["dt"], pos["rot_dt"]),
            "part": val(get(c, "interconnect.pair"), "interconnect.pair")["brain"], "courtyard_xy": cy,
            "z_brain_half": pos["z_brain_half"], "mated_height": val(get(c, "interconnect.mated_height"), "mated_height")}}))
        for name in sorted(stations):
            h = bh[name]
            anchors_raw.append(("STANDOFF_" + name, {"type": "point", "xy": xy4(h["xy"]), "extra": {
                "datum": "SMT standoff spigot hole centre (the footprint carries the d%s hole)" % h["d"],
                "standoff": st["standoff"], "hole_d": h["d"], "dt": h.get("dt")}}))
        o = tab_overhang("USB_C", float(usb["theta_deg"]), float(usb["mouth_R"]), float(usb["receptacle_w"]) / 2.0 + margin,
                         "top")
        if o:
            overhang.append(o)
        side_parts = "brain"
    else:
        diff = val(get(c, "optics.diffuser"), "optics.diffuser")
        gaps.append("light top: diffuser film thickness is chosen by coupon (optics.diffuser %r, z_worst %s); mask "
                    "retention unresolved (optics.mask p=%s)" % (diff.get("thickness"), diff["z_worst"],
                                                                 get(c, "optics.mask").get("p")))
        cu = float(ep["clearances"]["copper_to_edge_mm"])
        hm = ep["holes"]
        if sorted(hm) != sorted(lh):
            raise ContractError("pcb_side_inputs export_parameters.holes %s != contract boards.light.holes %s"
                                % (sorted(hm), sorted(lh)))
        for name, h in sorted(lh.items()):
            if not point_in_polygon(h["xy"], outline) or dist_to_boundary(h["xy"], outline) < float(h["d"]) / 2 + cu:
                raise ContractError("light hole %s is not inside the outline with d/2 + copper_to_edge" % name)
            holes.append({"id": _ident("HOLE", name, set()), "xy": xy4(h["xy"]), "drill_mm": r4(h["d"]),
                          "keepout_dia_mm": r4(float(h["d"]) + 2 * cu), "kind": hm[name]["kind"],
                          "plated": bool(hm[name]["plated"])})
            for kind in ("HEAD_", "STANDOFF_"):
                z = [q for q in tz if q["id"] == kind + name and q["kind"] == "solid_exclusion"]
                if len(z) != 1 or math.hypot(z[0]["centre_xy"][0] - h["xy"][0], z[0]["centre_xy"][1] - h["xy"][1]) > 1e-3:
                    raise ContractError("typed_zones %s%s missing or not centred on boards.light.holes.%s" % (kind, name, name))
        for role, part in (("MODE_SW", "mode"), ("SLIDE_SW", "slide")):
            ctl = val(get(c, "edge_parts.%s" % part), "edge_parts.%s" % part)
            anchors_raw.append((role, {"type": "ray", "angle_deg": r4(ctl["theta_deg"]), "radius_mm": r4(ctl["origin_R"]),
                                       "z_axis": r4(ctl["actuator_axis_z"]), "extra": {
                                           "datum": "part origin on the ray (edge_parts.%s origin_R); light underside" % part,
                                           "part": ctl["part"], "body_R": ctl["body_R"], "body_z": ctl["body_z"],
                                           "knob": ctl["knob"], "knob_tip_R": ctl["knob_tip_R"],
                                           "tab_edge_R": ctl["tab_edge_R"], "tab_half": ctl["tab_half"]}}))
            travel_s = max([abs(float(v)) for v in ctl["knob"].get("pos", [0.0])])      # slide stops either side
            o = tab_overhang(role, float(ctl["theta_deg"]), float(ctl["knob_tip_R"]),
                             float(ctl["knob"]["w"]) / 2.0 + travel_s + margin, "bottom", r_body=float(ctl["body_R"][1]),
                             body_half=float(ctl["knob"]["body_s_half"]) + margin)
            if o:
                overhang.append(o)
        anchors_raw.append(("CONN_J102", {"type": "point", "xy": xy4(conn_xy), "extra": {
            "datum": "connector centre = interconnect.position dt %s, rot_dt %s; light underside" % (pos["dt"], pos["rot_dt"]),
            "part": val(get(c, "interconnect.pair"), "interconnect.pair")["light"], "courtyard_xy": cy,
            "z_light_half": pos["z_light_half"]}}))
        gaps.append("GNSS_ground_reservation_request / touch_electrode_zone are net-level requests (no LED-net copper / "
                    "keep LED loops away): not expressible as limits keep-outs, left to the design rules")
        side_parts = "light"
    cables = [z for z in tz if z["kind"] == "cable_sweep"]
    gaps.append("cable sweeps %s are 3D (centreline + d, typed_zones): the limits carry their strip height envelopes on "
                "the faces they run along; the swept volume itself is checked by the CAD-PCB round trip"
                % [z["id"] for z in cables])
    for e in envs:                                     # V4 recomputes from the rounded numbers
        e["available_height_mm"] = r4(e["z_limit_abs"] - bd["z_top"] if e["side"] == "top"
                                      else bd["z_bottom"] - e["z_limit_abs"])
    checks.append("typed height zones: %d envelopes, S_min %s, every face covered exactly by its height zones"
                  % (len(envs), s_min))

    # ---- the pack must stay clear of the board band
    pk = val(get(c, "pack.pose"), "pack.pose")
    body = val(get(c, "pack.body"), "pack.body")
    if pk["z"][0] < zt and pk["z"][1] > zb:
        if polygons_overlap(clean_polygon(_rect_rot(pk["center_xy"], float(body[0]), float(body[1]), pk["rot_deg"]),
                                          "pack"), outline):
            raise ContractError("the pack crosses the %s board band Z %s..%s and overlaps its outline" % (board, zb, zt))
        checks.append("pack clear of the %s outline in its band" % board)

    # ---- anchors (positions from the contract, rotation + tolerances from pcb_side_inputs)
    want = set(BOARD_ROLES[board])
    if set(an) != want:
        raise ContractError("pcb_side_inputs anchors %s != the %s board's contract roles %s"
                            % (sorted(an), board, sorted(want)))
    anchors = []
    for role, con in anchors_raw:
        a = an[role]
        con = dict(con)
        con["rot_deg"] = r4(a["rot_deg"])
        order_c = ("type", "xy", "angle_deg", "radius_mm", "rot_deg", "z_axis", "extra")
        anchors.append({"role": role, "kind": a["kind"], "constraint": {k: con[k] for k in order_c if k in con},
                        "tol_xy_mm": a["tol_xy_mm"], "tol_deg": a["tol_deg"], "tol_z_mm": a["tol_z_mm"],
                        "datum": a["datum"]})

    tol = get(c, "tolerances")
    clearances = {"board_edge_to_wall_mm": r4(val(tol["part_to_plastic"], "tolerances.part_to_plastic")),
                  "part_to_ceiling_mm": r4(clr), "part_to_lid_mm": r4(clr),
                  "copper_to_edge_mm": r4(ep["clearances"]["copper_to_edge_mm"]),
                  "metal_part_to_antenna_mm": ep["clearances"]["metal_part_to_antenna_mm"]}
    tolerances = {"print_process_mm": r4(val(tol["fdm_key_fit_per_side"], "tolerances.fdm_key_fit_per_side")),
                  "board_outline_fab_mm": r4(val(tol["board_outline"], "tolerances.board_outline")),
                  "assembly_placement_mm": ep["tolerances"]["assembly_placement_mm"],
                  "assembly_rotation_deg": ep["tolerances"]["assembly_rotation_deg"],
                  "stackup_thickness_mm": r4(b["thickness"]["tol"])}
    z_levels = {"board_bottom": r4(zb), "board_top": r4(zt), "other_board_bottom": r4(val(get(c, "boards.%s.z" % other),
                                                                                         "z")[0]),
                "other_board_top": r4(val(get(c, "boards.%s.z" % other), "z")[1]), "standoff_gap_S_min": r4(s_min),
                "pack_bottom": r4(pk["z"][0]), "pack_top": r4(pk["z"][1])}
    parts = [{"name": "battery pack %s" % "x".join(str(v) for v in body), "kind": "battery", "required": True},
             {"name": "SMT standoff x%d (interconnect.fixings.standoff)" % len(stations), "kind": "other",
              "required": True},
             {"name": "fixing screw x%d (interconnect.fixings.screw)" % len(stations), "kind": "screw",
              "required": True},
             {"name": "%s board (%s)" % (other, BOARD_DESIGNS[other]),
              "kind": "other", "required": True}]
    parts += [dict(p) for p in ep.get("collision_participants", [])]
    cc = {"board": bd, "z_levels": z_levels,
          "outline": {"polygon": outline, "tessellation_chord_mm": r4(ep["outline_tessellation_chord_mm"]),
                      "derived_from": derived},
          "cutouts": [], "holes": holes, "keepouts": keepouts, "height_envelopes": envs,
          "overhang_allowances": overhang, "anchors": anchors, "clearances": clearances, "tolerances": tolerances,
          "collision_participants": parts}

    cad = val(get(c, "frames.cad"), "frames.cad")
    frames = {"cad": {"id": re.sub(r"[^a-z0-9]+", "_", family_name.lower()) + "_cad", "origin": cad["origin"],
                      "x": cad["x"], "y": cad["y"], "z": cad["z"], "handedness": "right",
                      "angle_convention": "CCW positive about +Z, 0 along +X, as seen looking toward -Z",
                      "length_unit": "mm", "angle_unit": "deg", "board_top_is": "+z"}}
    kicad = {"origin_offset_mm": [r4(ox), r4(oy)], "x": "x_kicad = x_cad + origin_offset_mm[0]",
             "y": "y_kicad = -y_cad + origin_offset_mm[1]",
             "rotation_top": "rot_kicad = rot_cad (KiCad displays the board from +Z with Y down; CCW on screen == CCW "
                             "in CAD)",
             "rotation_bottom": "rot_kicad = (-rot_cad) mod 360, footprint flipped to B.* (KiCad's bottom-side "
                                "rotation is measured mirrored)",
             "side_map": {"top": "F", "bottom": "B"},
             "note": "parsed from contract frames.pcb.%s (schema /2 states the page convention in prose, no landmarks); "
                     "aux origin (%s, %s)" % (board, ox, oy)}

    src = c.get("sources", {})
    gen = val(src["generator"], "sources.generator") if "generator" in src else {}
    ref = val(src["cad_reference"], "sources.cad_reference") if "cad_reference" in src else {}
    fit = FIT_BY_STATUS[c["status"]]
    block = {
        "adapter": ADAPTER, "family": family_name, "board": board, "schema_generation": 2,
        "contract": {"path": info["path"], "schema": info["schema_id"], "version": c["contract_version"],
                     "status": c["status"], "date": c["date"], "review_status": c.get("review_status"),
                     "sha256": info["sha256"], "sha256_sidecar": info["sha256_sidecar"],
                     "schema_path": info["schema_path"], "schema_sha256": info["schema_sha256"]},
        "plan": {"run_id": None, "gates": None, "ok": None,
                 "note": "schema /2 records no plan run; the CAD plan cad_plan_v03.json is bound to this contract sha"},
        "source_sha256": {k: v for k, v in sorted(gen.items()) if isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v)},
        "inputs": {k: {"path": v.get("path"), "status": v.get("status"), "sha256": v.get("sha256")}
                   for k, v in sorted(src.get("inputs", {}).items())},
        "cad_reference": {k: ref.get(k) for k in ("file", "sha256", "import", "import_sha256")},
        "fit_status": fit,
        "fit_status_rule": ("contract status draft -> plan_only: placement may be evaluated against these limits, they "
                            "are never fit approval (V15 blocks %s); published -> contract_published"
                            % "/".join(FIT_BLOCKS)),
        "height_envelope_rule": "envelopes of one side overlap: the FIRST-listed envelope covering a point applies. "
                                "Order (typed_zones precedence): override zones, then specific zones in ascending "
                                "available height (so the first covering one is the smallest of them), then the bare "
                                "face, then the unresolved zones (no published receiving geometry: only their established "
                                "bound, 0 when none; see unresolved_height_zones); the mapping refuses a face its zones do "
                                "not cover (exact edge-split test, probes %.3f mm beside every edge piece). A part named "
                                "in scoped_height_allowances may use that allowance where its courtyard lies inside the "
                                "scoped polygon, instead of the envelopes; a height checker (G10) must apply this order"
                                % COVERAGE_EPS_MM,
        "unresolved_height_zones": [{"zone": z["id"], "side": z["side"], "established_bound_mm": z["established_bound_mm"],
                                     "bound_src": z["bound_src"], "missing_datum": z["missing_datum"]}
                                    for z in tz if z["kind"] == "height_limit" and z["board"] == board
                                    and z["precedence"] == "unresolved"],
        "envelope_zones": env_zone,
        "scoped_height_allowances": scoped,
        "typed_zones": sorted(z["id"] for z in tz),
        "assembled_parts": side_parts,
        "unresolved_items": [u["id"] for u in c.get("unresolved", [])],
        "unresolved_values": unresolved_values(c),
        "contract_gaps": gaps,
        "checks": checks,
        "transform": {"board_to_cad": freport["board_to_cad"], "origin_offset_mm": freport["origin_offset_mm"],
                      "landmarks_checked": freport["landmarks_checked"]},
    }
    return cc, frames, kicad, block


# --------------------------------------------------------------------------- the adapter (limits_export.ADAPTERS)

# the mapping code whose sha256 goes into identity.modules (repo-relative)
SOURCE_RELS = tuple("%s/pcbsys/%s" % (SYS_REL, n) for n in ("adapters/icefinder.py", "limits_contract.py"))


def adapter(design, psi, overrides, root, family_rel):
    """(cad_constraints, frames, transforms, describes, run_id, dep_paths, report extra) for one icefinder board."""
    from ..limits_export import ExportError, family_name
    fam = family_name(family_rel)
    if overrides:
        raise ExportError("contract family %s takes no parameter overrides (got %s): the published contract is a fixed "
                          "artifact; change it through its owner and re-publish" % (fam, sorted(overrides)))
    for k in ("contract", "export_parameters", "transforms"):
        if k not in psi:
            raise ExportError("pcb_side_inputs.json of %s lacks `%s` (contract family %s)" % (design, k, fam))
    try:
        if psi["contract"].get("expected_schema_id") != SCHEMA_ID:
            raise ContractError("pcb_side_inputs.json contract.expected_schema_id %r: this adapter maps %s only"
                                % (psi["contract"].get("expected_schema_id"), SCHEMA_ID))
        contract, info = limits_contract.load_contract(root, family_rel, psi["contract"])
        board = psi["contract"].get("board")
        if board is None:
            raise ContractError("pcb_side_inputs.json contract.board missing: the contract publishes boards %s"
                                % (BOARDS,))
        if design in DESIGN_BOARDS and board != DESIGN_BOARDS[design]:
            raise ContractError("design %s is registered for contract board %s, pcb_side_inputs.json names %s"
                                % (design, DESIGN_BOARDS[design], board))
        cc, frames, kicad, block = build_v2(contract, info, psi, fam, board)
    except ContractError as exc:
        raise ExportError("contract %s: %s" % (fam, exc))
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise ExportError("contract %s: malformed contract or pcb_side_inputs (%s: %s)"
                          % (fam, type(exc).__name__, exc))
    tr = psi["transforms"]
    if set(tr) != {"step", "calibration"}:
        raise ExportError("pcb_side_inputs transforms of a contract family carry exactly `step` and `calibration` "
                          "(the KiCad transform comes from the contract), got %s" % sorted(tr))
    transforms = {"kicad": kicad, "step": tr["step"], "calibration": tr["calibration"]}
    describes = {"claim": "parameters_only", "source_function": limits_contract.source_function(block)}
    # identity.modules (V12 freshness): the contract, its schema (the mapping reads nothing else), and the mapping code
    # itself: a changed adapter makes existing limits stale like a changed contract does
    dep_paths = sorted({info["path"], info["schema_path"]} | set(SOURCE_RELS))
    missing = [p for p in SOURCE_RELS if not (pathlib.Path(root) / p).is_file()]
    if missing:
        raise ExportError("adapter sources %s are not in the repository at %s: the limits identity records their "
                          "sha256 (run the export from a checkout that holds pcb/system)" % (missing, root))
    report = {"family": fam, "fit_status": block["fit_status"], "board": block["board"],
              "contract": {k: block["contract"][k] for k in ("version", "status", "sha256", "path")},
              "plan": block["plan"], "unresolved_items": block["unresolved_items"],
              "contract_gaps": block["contract_gaps"],
              "contract_source_check": limits_contract.source_check(root, family_rel, block)}
    return cc, frames, transforms, describes, limits_contract.run_id(fam, contract, block["board"]), dep_paths, report


def register(adapters, design_families):
    """Called by limits_export: one adapter for the family, both designs pinned to it."""
    adapters[FAMILY] = adapter
    for d in DESIGN_BOARDS:
        design_families[d] = FAMILY
