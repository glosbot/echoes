"""Return-path cross-check for the `icefinder` family: the board data the CAD side reads back
(`families/icefinder/00_contract/inputs/*.json`) against the limits the adapter derives from the published contract.

Forward path: contract -> limits (`icefinder.py`). Return path: the CAD family reads placement files that were derived
from the boards (`brain_outline.json`, `brain_placed.json`, `light_placement.json`,
`light_zones.json`, `led_positions.json`) to build its PCB mock bodies and, through the contract generator, the next
contract. This module compares the two sides number by number and reports EVERY mismatch with its numbers. It never
repairs, rounds away or skips a mismatch; a value it cannot read is itself a mismatch.

Offline: no KiCad, no Fusion, no git, nothing written. The limits are mapped in memory from the contract (the same
code path `pcbsys limits` uses); when `<design>/01_limits/current.json` exists its `cad_constraints` are also compared
with that mapping.

Run: `pcbsys cad-roundtrip --family icefinder` (exit 1 on any mismatch), or `check(root)` from Python.
Part checks use the COURTYARD polygons and the stated `height_mm` of the placement files (the only part geometry they
carry): conservative, a body is smaller than its courtyard. Parts the CAD mocks build from the real body are checked
through the contract's `body_exception` zones (receiving feature + clearance numbers); cables through their 3D sweep. What it does not check is listed in `NOT_CHECKED` and in `pcb/docs/cad-pcb-round-trip.md`.
"""

import hashlib
import json
import math
import pathlib
import re

from .. import limits_contract
from ..limits_contract import (ContractError, clean_polygon, dist_to_boundary, max_dist_to_boundary,
                               point_in_polygon, polygons_overlap, signed_area)
from ..util import sha256_file
from . import icefinder

FAMILY_REL = "families/icefinder"
XY_TOL = 2e-3            # mm: inputs carry 4 decimals; the contract drawer frame uses 0.86603 for sin 60
Z_TOL = 1e-6             # mm: Z values are stated, not computed
OUTLINE_ROUND = 1e-3     # mm added to the limits' own outline tessellation chord (4-decimal rounding on both sides)
AREA_REL_TOL = 2e-4      # outline area, relative (same tolerance as the adapter)
EDGE_EPS = 1e-2          # mm: a courtyard vertex this far outside the outline counts as outside
INSET = 1e-3             # mm: height samples stay this far inside the courtyard (4-decimal rounding of touching parts)
GRID = 0.25              # mm: height samples on this grid inside every courtyard (plus the inset corners)
CABLE_CLEARANCE = 0.10   # mm: part body to cable surface (height_limits.rule clearance)

# Reference designators of the anchored parts in the placement files (KiCad refs; the contract names J4 / J102 in
# interconnect.pair, the others are the board's own refs). `origin_is_datum`: the anchor datum is the footprint origin
# (position compared within tol_xy_mm); False: the datum is elsewhere on the part (USB mouth centre), so only the
# lateral offset from the ray is compared and the radial distance is reported, not judged.
ROLE_REFS = {
    "brain": {"USB_C": ("J1", False), "CONN_J4": ("J4", True), "STANDOFF_H1": ("H1", True),
              "STANDOFF_H2": ("H2", True), "STANDOFF_H3": ("H3", True)},
    "light": {"MODE_SW": ("SW101", True), "SLIDE_SW": ("SW102", True), "CONN_J102": ("J102", True)},
}
# Parts that span the board-to-board gap by design: their height IS the stack (standoff length), so the per-side
# height envelope does not apply to them. Listed in the report under `height_exempt`, never dropped silently.
PLACED_BRAIN_REL = "00_contract/inputs/brain_placed.json"
GENERATOR_FILES = {"make_contract.py": "00_contract/make_contract.py", "make_contract_v03.py": "00_contract/make_contract_v03.py",
                   **{m: "01_components/" + m for m in ("icefinder_v0_optics.py", "icefinder_v0_mocks.py",    # mocks: the CAD
                                                        "icefinder_v0_pcb_mocks.py", "icefinder_v0_geom.py",  # coax routes
                                                        "icefinder_v0_shapes.py", "icefinder_v0_fx.py")}}
STACK_SPANNING = {"brain": ("H1", "H2", "H3"), "light": ()}
LIGHT_HOLE_NAMES = {"H101": "H1", "H102": "H2", "H103": "H3"}
CLASSES = ("stale_source", "mapping", "representation", "owner_decision", "open_engineering")
CLASS_MEANING = {
    "stale_source": "the contract (and so the limits) is bound to an older source than the one the CAD mocks read",
    "mapping": "comes from how the contract is turned into limits, not from the parts (none expected since contract 0.4)",
    "representation": "the CAD mocks model the real body where this check uses the courtyard and no contract "
                      "body_exception proves the receiving feature (none expected since contract 0.4)",
    "owner_decision": "a rule only the owner can settle (is it mandatory, is it approved): never counted as resolved",
    "open_engineering": "a disagreement between the placement and the limits, or a datum the data does not hold",
}

NOT_CHECKED = [
    "the KiCad board files themselves (no board file ships; the placement JSON is taken as the read-back it says it is)",
    "pad / pin-level positions, pin 1 orientation and connector mating polarity",
    "anchor z_axis (the placement files carry body Z ranges, no axis Z)",
    "routing, copper keep-outs (copper / tracks / vias / pours), DRC, ERC",
    "3D interference in Fusion (body-level fit); courtyard prisms, stated heights and the cable centrelines are compared",
    "cable bend radius, straight exit length and slack (reported as open rows, never claimed)",
    "RF, optical, thermal and acoustic behaviour",
    "whether the stated part heights are the real parts' heights (datasheet values are not re-read)",
]

_DT_COEF = re.compile(r"x\s*=\s*([-+]?[\d.]+)\s*d\s*([-+])\s*([\d.]+)\s*t\s*,\s*y\s*=\s*([-+]?[\d.]+)\s*d\s*([-+])\s*([\d.]+)\s*t")
_PAGE_A = re.compile(r"x_k\s*=\s*x\s*\+\s*([\d.]+)\s*,\s*y_k\s*=\s*([\d.]+)\s*-\s*y")
_PAGE_B = re.compile(r"x_k\s*=\s*x\s*\+\s*([\d.]+)\s*,\s*y_k\s*=\s*-\s*y\s*\+\s*([\d.]+)")


class Report:
    def __init__(self):
        self.checks = []          # {"board", "id", "what", "compared", "mismatches", "worst"}
        self.mismatches = []      # {"board", "check", "item", "msg", ...numbers}
        self.notes = []
        self.skipped = []         # {"board", "file", "ref", "why"}: listed, never counted as compared or passed

    def start(self, board, cid, what):
        row = {"board": board, "id": cid, "what": what, "compared": 0, "mismatches": 0, "worst": None}
        self.checks.append(row)
        return row

    def bad(self, row, item, msg, **numbers):
        row["mismatches"] += 1
        self.mismatches.append(dict({"board": row["board"], "check": row["id"], "item": item, "msg": msg}, **numbers))

    @staticmethod
    def seen(row, value=None):
        row["compared"] += 1
        if value is not None and (row["worst"] is None or value > row["worst"]):
            row["worst"] = round(value, 6)


def _load(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def _centroid(poly):
    return (sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly))


def _samples(poly):
    """Points covering the courtyard: its centre, every corner pulled INSET toward the centre, and a GRID lattice of
    interior points at least INSET from the boundary (a touching neighbour's envelope never counts)."""
    c = _centroid(poly)
    out = [c] if point_in_polygon(c, poly) else []
    n = len(poly)
    for i, p in enumerate(poly):
        d = _dist(p, c)
        k = min(1.0, 2.0 * INSET / d) if d > 0 else 0.0
        q = (p[0] + (c[0] - p[0]) * k, p[1] + (c[1] - p[1]) * k)
        if not point_in_polygon(q, poly):     # concave corner: step along the inward bisector instead
            a_, b_ = poly[i - 1], poly[(i + 1) % n]
            u = [(a_[0] - p[0]) / (_dist(a_, p) or 1), (a_[1] - p[1]) / (_dist(a_, p) or 1)]
            v = [(b_[0] - p[0]) / (_dist(b_, p) or 1), (b_[1] - p[1]) / (_dist(b_, p) or 1)]
            w = [u[0] + v[0], u[1] + v[1]]
            L = math.hypot(*w) or 1.0
            q = None
            for sg in (1, -1):
                t = (p[0] + sg * 2.0 * INSET * w[0] / L, p[1] + sg * 2.0 * INSET * w[1] / L)
                if point_in_polygon(t, poly):
                    q = t
                    break
        if q is not None:
            out.append(q)
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    y = min(ys) + GRID / 2
    while y < max(ys):
        x = min(xs) + GRID / 2
        while x < max(xs):
            if point_in_polygon((x, y), poly) and dist_to_boundary((x, y), poly) >= INSET:
                out.append((x, y))
            x += GRID
        y += GRID
    return out


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _ang_diff(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _inner_radius(poly, centre):
    return dist_to_boundary(centre, poly)


def map_boards(root, family_rel=FAMILY_REL):
    """{board: {"design", "psi", "cc", "kicad", "block"}} mapped in memory from the contract (no git, no files)."""
    root = pathlib.Path(root)
    out, contract, info = {}, None, None
    for design, board in sorted(icefinder.DESIGN_BOARDS.items(), key=lambda kv: kv[1]):
        psi_path = root / "pcb" / design / "01_limits" / "pcb_side_inputs.json"
        if not psi_path.is_file():
            raise ContractError("missing %s" % psi_path)
        psi = _load(psi_path)
        if psi.get("cad_family") != family_rel:
            raise ContractError("%s cad_family %r != %r" % (psi_path.name, psi.get("cad_family"), family_rel))
        contract, info = limits_contract.load_contract(root, family_rel, psi["contract"])
        cc, frames, kicad, block = icefinder.build_v2(contract, info, psi, icefinder.FAMILY, board)
        out[board] = {"design": design, "psi": psi, "cc": cc, "kicad": kicad, "block": block, "frames": frames}
    return out, contract, info


# --------------------------------------------------------------------------- the checks

def _tz(contract, kind=None):
    return [z for z in icefinder.typed_zones(contract) if kind is None or z["kind"] == kind]


def _check_courtyard_frame(rep, board, name, parts, dt2xy):
    """Every courtyard vertex: (d, t) -> (x, y) through the contract drawer frame equals the stated courtyard_xy (the
    stack check below works in the drawer frame; this proves the two representations are the same polygon)."""
    row = rep.start(board, "courtyard_frame:" + name, "courtyard_dt -> courtyard_xy through the contract drawer frame")
    for p in parts:
        cd, cx = p.get("courtyard_dt"), p.get("courtyard_xy")
        if not cd or not cx or len(cd) != len(cx):
            rep.bad(row, p["ref"], "courtyard_dt / courtyard_xy missing or of different length")
            continue
        dev = max(_dist(dt2xy(*a), b) for a, b in zip(cd, cx))
        rep.seen(row, dev)
        if dev > XY_TOL:
            rep.bad(row, p["ref"], "courtyard_dt does not map to courtyard_xy", deviation_mm=round(dev, 5))


def _check_stack_gap(rep, contract, brain_parts, light_parts):
    """The physical question behind the paired height envelopes, asked of the two placements directly: every populated
    brain-top part and every populated light-underside part whose courtyards overlap must fit the standoff gap,
    h_brain + h_light + 2 x solder + clearance <= S_min (the contract's height_limits rule and tuned chain).
    Overlap is decided on courtyard_dt, the canonical drawer frame both read-backs are built in (their xy copies are
    each rounded to 4 decimals, so touching courtyards can overlap by ~5e-5 mm in xy); courtyard_frame proves dt == xy."""
    row = rep.start("stack", "stack_gap", "brain-top part + light-underside part with overlapping courtyards (drawer "
                                          "frame) vs the standoff gap S_min - 2 x 0.05 solder - 0.10 clearance")
    s_min = float(icefinder.get(contract, "height_limits.chains.tuned")["standoff_gap_S"][0])
    budget = s_min - 2 * 0.05 - 0.10
    row["budget_mm"] = round(budget, 4)
    pair = icefinder.val(icefinder.get(contract, "interconnect.pair"), "interconnect.pair")
    mating = {(pair["brain"]["ref"], pair["light"]["ref"])}
    span = set(STACK_SPANNING["brain"]) | set(STACK_SPANNING["light"])
    tops = [p for p in brain_parts if p["side"] == "top" and not p.get("dnp") and p["ref"] not in span
            and p.get("courtyard_dt") and "height_mm" in p]
    unders = [p for p in light_parts if p["side"] == "bottom" and not p.get("dnp") and p["ref"] not in span
              and p.get("courtyard_dt") and "height_mm" in p]
    margins = []
    for a in tops:
        for b in unders:
            if (a["ref"], b["ref"]) in mating:
                continue
            if not polygons_overlap(a["courtyard_dt"], b["courtyard_dt"]):
                continue
            total = float(a["height_mm"]) + float(b["height_mm"])
            rep.seen(row, max(0.0, total - budget))
            margins.append(["%s / %s" % (a["ref"], b["ref"]), round(budget - total, 3)])
            if total > budget + 1e-6:
                rep.bad(row, "%s / %s" % (a["ref"], b["ref"]), "the two parts overlap in plan and do not fit the gap",
                        brain_ref=a["ref"], light_ref=b["ref"], brain_height_mm=a["height_mm"],
                        light_height_mm=b["height_mm"], budget_mm=round(budget, 3), excess_mm=round(total - budget, 3))
    row["pair_margins_mm"] = sorted(margins, key=lambda m: m[1])


# every check kind -> its class when it reports a row, and why (heights rows are refined by the zone behind the envelope;
# rows a check classifies itself carry their own class)
CHECK_CLASS = {
    "units": ("mapping", "the limits frame units are not the contract's"),
    "inputs_sha256": ("stale_source", "an input changed since the contract was generated"),
    "inputs_bound": ("stale_source", "the contract does not bind a placement file the CAD mocks read"),
    "placement_canonical": ("stale_source", "the contract does not bind the placement the CAD mocks read"),
    "generator_sha256": ("stale_source", "the contract was not written by the generator in the tree"),
    "mic_port": ("mapping", "the mic port of the read-back is not the contract's / not under the mic"),
    "bank_reserves": ("stale_source", "the contract's copy of the bank caps is not the placement read-back"),
    "zone_evidence": ("stale_source", "a zone is not what the data it stands for gives: regenerate the contract"),
    "exported_limits": ("stale_source", "the exported limits are not this contract's mapping"),
    "frame_statement": ("mapping", "a file's frame statement is not the contract's frame"),
    "outline": ("mapping", "a stated outline differs from the limits outline"),
    "outline_source": ("mapping", "the placement's outline source is not the contract's"),
    "outline_simplification": ("mapping", "the limits outline is not within its recorded simplification of the source"),
    "drawer_frame": ("mapping", "(d, t) does not map to (x, y) through the contract frame"),
    "courtyard_frame": ("mapping", "courtyard_dt does not map to courtyard_xy through the contract frame"),
    "kicad_xy": ("mapping", "page coordinates are not transforms.kicad of (x, y)"),
    "z": ("mapping", "a board Z plane of the file is not the limits'"),
    "holes": ("mapping", "a hole or its keep-out of the file is not the limits'"),
    "design_id": ("mapping", "the placement names another design"),
    "body_exceptions": ("representation", "the real body / receiving feature does not prove the part where its courtyard is out"),
    "inside_outline": ("open_engineering", "placement and limits disagree: courtyard outside the outline"),
    "keepouts": ("open_engineering", "placement and limits disagree: courtyard on a keep-out"),
    "heights": ("open_engineering", "placement and limits disagree: part taller than its envelope"),
    "unresolved_heights": ("open_engineering", "no receiving geometry is published where these parts stand"),
    "z_range": ("open_engineering", "the part's Z range is not on its board face"),
    "anchor_position": ("open_engineering", "an anchored part is off its anchor"),
    "anchor_rotation": ("open_engineering", "an anchored part's rotation differs from the anchor"),
    "anchor_orientation": ("open_engineering", "the derived actuator direction / anchor rotation disagrees"),
    "leds": ("open_engineering", "LED positions disagree"),
    "stack_alignment": ("open_engineering", "the two boards' stack axes disagree"),
    "stack_gap": ("open_engineering", "two opposing parts do not fit the standoff gap"),
    "cable_sweep": ("open_engineering", "a part or the route violates the cable sweep"),
    "mating": ("open_engineering", "the mated plug does not fit"),
    "cable_rules": ("open_engineering", "cable bend / exit rules not met"),
    "bank_rule": ("owner_decision", "bank rule condition"),
}


def _poly_dev(a, b):
    return max(_dist(p, q) for p, q in zip(a, b)) if len(a) == len(b) else float("inf")


LID_FEATURE = "Lid keep-out under the brain + deletions"     # support_geometry.json feature holding the Lid tops
# the electrical statement of the bank, strict: every clause that names the bulk caps must be exactly this
_BULK_CLAUSE = re.compile(r"\s*bulk C(\d+)-C(\d+) (\d+) x [A-Z0-9]+ \+ C(\d+) DNP reservation \([^()]*\)\s*")
_BANK_REF = re.compile(r"(C\d+)( \(DNP\))?")


def _bank_membership(inp):
    """-> ({ref: populated} from bulk_bank.json caps (explicit list), {ref: populated} from electrical.json, errors).
    Every bulk_bank ref must be 'C<n>' or 'C<n> (DNP)'; every electrical clause mentioning 'bulk' must match the strict
    grammar (an extra or unrecognised capacitor clause is an error, never skipped)."""
    errs = []
    bb = {}
    for c in _load(inp / "bulk_bank.json").get("caps", []):
        m = _BANK_REF.fullmatch(str(c.get("ref", "")))
        if not m:
            errs.append("bulk_bank.json cap ref %r is not 'C<n>' or 'C<n> (DNP)'" % c.get("ref"))
            continue
        bb[m.group(1)] = not m.group(2)
    el = {}
    clauses = []

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and re.search(r"\bbulk\b", o):
            clauses.extend(q for q in o.split(";") if re.search(r"\bbulk\b", q))
    walk(_load(inp / "electrical.json"))
    for q in clauses:
        m = _BULK_CLAUSE.fullmatch(q)
        if not m:
            errs.append("electrical.json bulk clause %r is not 'bulk C<a>-C<b> <n> x <part> + C<d> DNP reservation (...)'" % q.strip())
            continue
        a, b, n, d = (int(x) for x in m.groups())
        if b - a + 1 != n:
            errs.append("electrical.json bulk clause %r: C%d-C%d is %d caps, not %d" % (q.strip(), a, b, b - a + 1, n))
        el.update({"C%d" % i: True for i in range(a, b + 1)})
        el["C%d" % d] = False
    if len(clauses) != 1:
        errs.append("electrical.json has %d clauses naming the bulk caps (need exactly 1)" % len(clauses))
    return bb, el, errs


def _check_zone_evidence(rep, fam, contract, brain_parts, light_parts):
    """Zones whose numbers stand for other data, re-derived here from that data (not from the contract's copy):
    - BRAIN_BOTTOM_LID_<ref>: polygon == the placed courtyard of <ref>; height == brain bottom - per_part_max_lid_top_Z
      - the lid_deletions rule terms; one zone per published part, nothing else;
    - BRAIN_BOTTOM_UNPUBLISHED bound == bare-board Lid limit gap - rule terms (>= 0);
    - BANK membership == electrical.json (bulk caps + DNP reservation), BANK required height == the light_zones rule
      'allowed >= N', BRAIN_UNDER_BANK_RESERVE == S_min - 2 x solder - clearance (height_map rule) - that, over exactly
      the reserved caps' placed courtyards."""
    row = rep.start("contract", "zone_evidence", "Lid-carve and bank zones vs the data they stand for (courtyards, "
                                                 "lid_deletions rule, electrical bank, height_map rule)")
    tz = {z["id"]: z for z in _tz(contract)}
    inp = fam / "00_contract" / "inputs"
    # the Lid evidence is the ORIGINAL support input (hash-bound), not the contract's edge_parts copy
    feats = [f for f in _load(inp / "support_geometry.json").get("features", []) if f.get("name") == LID_FEATURE]
    rep.seen(row)
    if len(feats) != 1 or "keep_out" not in feats[0].get("geometry", {}):
        rep.bad(row, "lid_deletions", "support_geometry.json has %d %r features with a keep_out (need exactly 1)" % (len(feats), LID_FEATURE))
        return
    kd = feats[0]["geometry"]["keep_out"]
    kc = icefinder.val(icefinder.get(contract, "edge_parts.supports"), "edge_parts.supports")["lid_deletions"]["keep_out"]
    rep.seen(row)
    if kc != kd:
        rep.bad(row, "lid_deletions", "contract edge_parts.supports.lid_deletions.keep_out is not support_geometry.json's %r "
                                      "keep_out" % LID_FEATURE)
    terms = dict((w, float(n)) for n, w in re.findall(r"([\d.]+)\s+(solder|clearance|print)", kd["rule"]))
    mb = re.search(r"bare board:\s*<=\s*([\d.]+)", kd["rule"])
    zb = float(contract["boards"]["brain"]["z"]["v"][0])
    rep.seen(row)
    if set(terms) != {"solder", "clearance", "print"} or not mb:
        rep.bad(row, "lid_deletions", "the lid_deletions rule has no solder / clearance / print terms or bare-board limit")
        return
    tsum = sum(terms.values())
    pub = kd["per_part_max_lid_top_Z"]
    have = {zid[len("BRAIN_BOTTOM_LID_"):]: z for zid, z in tz.items() if zid.startswith("BRAIN_BOTTOM_LID_")}
    for ref in sorted(set(pub) | set(have)):
        rep.seen(row)
        z, p = have.get(ref), brain_parts.get(ref)
        if ref not in pub or z is None or p is None:
            rep.bad(row, "BRAIN_BOTTOM_LID_" + ref, "Lid zone / published Lid top / placed part do not all exist (%s %s %s)"
                    % (ref in pub, z is not None, p is not None))
            continue
        polys = z["geometry"]["polygons"]
        dev = _poly_dev(polys[0], p["courtyard_xy"]) if len(polys) == 1 else float("inf")
        want = zb - float(pub[ref]) - tsum
        rep.seen(row, min(dev, 1e9))
        if dev > XY_TOL:
            rep.bad(row, z["id"], "Lid zone polygon is not %s's placed courtyard (deviation %s)" % (ref, "n/a" if dev == float("inf")
                                                                                                  else round(dev, 4)))
        if abs(float(z["max_height_mm"]) - want) > 1e-4:
            rep.bad(row, z["id"], "Lid zone height %s != brain bottom %s - Lid top %s - rule terms %s = %.4f"
                    % (z["max_height_mm"], zb, pub[ref], tsum, want))
    u = tz.get("BRAIN_BOTTOM_UNPUBLISHED", {})
    want = round(max(0.0, zb - float(mb.group(1)) - tsum), 4)
    rep.seen(row)
    if u.get("established_bound_mm") != want or abs(float(u.get("max_height_mm", -1)) - want) > 1e-9:
        rep.bad(row, "BRAIN_BOTTOM_UNPUBLISHED", "bound %s / max height %s != bare-board gap %s - rule terms %s -> %s"
                % (u.get("established_bound_mm"), u.get("max_height_mm"), round(zb - float(mb.group(1)), 4), tsum, want))
    for zid in ("LIGHT_BOTTOM_UNPUBLISHED", "BRAIN_TOP_UNPUBLISHED"):
        z = tz.get(zid, {})
        rep.seen(row)
        if z.get("precedence") != "unresolved" or z.get("established_bound_mm") is not None or float(z.get("max_height_mm", -1)) != 0.0:
            rep.bad(row, zid, "no bound is published for this region: it must be unresolved with max height 0 and no bound")
    # bank: explicit membership (bulk_bank.json caps) == the strict electrical statement == the placed DNP flags
    bb_m, el_m, errs = _bank_membership(inp)
    rep.seen(row)
    for e_ in errs:
        rep.bad(row, "BANK", e_)
    if bb_m != el_m:
        rep.bad(row, "BANK", "bulk_bank.json caps %s != electrical.json bank %s" % (bb_m, el_m))
    me = bool(bb_m) and not errs and bb_m == el_m
    lz = _load(inp / "light_zones.json")["zones"]
    rule = next((z_.get("rule", "") for z_ in lz.values() if isinstance(z_, dict) and str(z_.get("rule", "")).startswith("electrical:")), "")
    ma = re.search(r"allowed\s*>=\s*([\d.]+)", rule)
    hm = _load(inp / "height_map.json")
    mr = re.search(r"solder\s+([\d.]+)\s*-\s*([\d.]+)\s+clearance", hm.get("allowed_height_rule", ""))
    bank, res_ = tz.get("BANK"), tz.get("BRAIN_UNDER_BANK_RESERVE")
    rep.seen(row)
    if not (me and ma and mr and bank and res_):
        rep.bad(row, "BANK", "bank evidence missing (electrical bulk caps %s, rule 'allowed >= N' %s, height_map rule %s, zones %s)"
                % (bool(me), bool(ma), bool(mr), bool(bank and res_)))
        return
    want_m = bb_m
    for r_, pop in sorted(want_m.items()):
        rep.seen(row)
        lp_ = light_parts.get(r_)
        if lp_ is None or bool(lp_.get("dnp")) == pop:
            rep.bad(row, "BANK", "%s: light_placement.json %s, the bank lists it %s" % (
                r_, "missing" if lp_ is None else ("DNP" if lp_.get("dnp") else "populated"), "populated" if pop else "DNP"))
    got_m = {c["ref"]: c["populated"] for c in bank["reserves"]}
    rep.seen(row)
    if got_m != want_m:
        rep.bad(row, "BANK", "reserved caps %s != bulk_bank.json / electrical.json bank %s (bulk + DNP reservation)" % (got_m, want_m))
    if abs(float(bank["required_available_height_mm"]) - float(ma.group(1))) > 1e-9:
        rep.bad(row, "BANK", "required_available_height_mm %s != light_zones electrical rule 'allowed >= %s'"
                % (bank["required_available_height_mm"], ma.group(1)))
    S = float(hm["chains"]["tuned"]["standoff_gap_S"][0])
    want_h = S - 2 * float(mr.group(1)) - float(mr.group(2)) - float(ma.group(1))
    rep.seen(row)
    if abs(float(res_["max_height_mm"]) - want_h) > 1e-4:
        rep.bad(row, "BRAIN_UNDER_BANK_RESERVE", "max height %s != S_min %s - 2 x solder %s - clearance %s - rule %s = %.4f"
                % (res_["max_height_mm"], S, mr.group(1), mr.group(2), ma.group(1), want_h))
    caps = [light_parts.get(r) for r in sorted(want_m)]
    got_p = res_["geometry"]["polygons"]
    ok_p = len(got_p) == len(caps) and all(c is not None for c in caps) and all(
        any(_poly_dev(g, c["courtyard_xy"]) <= XY_TOL for g in got_p) for c in caps)
    rep.seen(row)
    if not ok_p:
        rep.bad(row, "BRAIN_UNDER_BANK_RESERVE", "polygons are not exactly the placed courtyards of %s" % sorted(want_m))


def _classify(rep, contract, boards, parts):
    """Give every mismatch row a `class` (CLASSES) and a one-line `class_why`. Nothing is removed. The class comes from
    data: the typed zone behind the envelope, the check kind, or the row's own `class` when its check set one."""
    zones = {z["id"]: z for z in _tz(contract)}
    above = icefinder.get(contract, "height_limits.above_light_board")
    for x in rep.mismatches:
        if "class" in x:
            continue
        chk = x["check"]
        kind = chk.split(":")[0]
        if kind not in CHECK_CLASS:
            raise limits_contract.ContractError("check %r has no class in CHECK_CLASS (every check is classified explicitly)" % chk)
        cls, why = CHECK_CLASS[kind]
        if kind == "heights" and "envelope" in x:
            env = x.get("envelope") or ""
            zid = env[len("scoped:"):] if env.startswith("scoped:") else boards[x["board"]]["block"]["envelope_zones"].get(env)
            x["zone"] = zid
            z = zones.get(zid, {})
            if zid == "BRAIN_UNDER_BANK_RESERVE":
                bank = zones["BANK"]
                cy = [tuple(q) for q in parts[x["board"]][x["item"]]["courtyard_xy"]]
                over = [c["ref"] + ("" if c["populated"] else " (DNP)") for c in bank["reserves"]
                        if polygons_overlap(cy, [tuple(q) for q in c["courtyard_xy"]])]
                x["under_reserved_caps"] = over
                dnp_only = over and all(o.endswith("(DNP)") for o in over)
                cls, why = "owner_decision", ("%sbank reservation: %s mm available under every bank capacitor (BANK %s) "
                                              "leaves %s over %s; the real opposing-part gap is in stack_gap. Owner: %s"
                                              % ("DNP-reservation conflict, " if dnp_only else "", bank["required_available_height_mm"],
                                                 zid, z["max_height_mm"], over, bank["owner_decisions_open"][0]))
            elif zid == "LIGHT_TOP_MIC_POCKET":
                mic = [r for r in above if str(r.get("item", "")).startswith("mic")]
                if not mic:
                    raise limits_contract.ContractError("height_limits.above_light_board has no mic row")
                pen = mic[0]["z_worst_high"] - z["obstacle_z"]
                need = pen + float(z["includes_clearance_mm"])
                x["penetration_mm"], x["extra_depth_needed_mm"] = round(pen, 3), round(need, 3)
                cls, why = "owner_decision", ("mic pocket ceiling Z %s vs worst-high mic top Z %s (height_limits."
                                              "above_light_board): %.2f penetration worst case; restoring the %s clearance "
                                              "needs %.2f more pocket depth, a printed-part change" % (
                                                  z["obstacle_z"], mic[0]["z_worst_high"], pen, z["includes_clearance_mm"], need))
            else:
                why = "the part is taller than the typed zone %s allows (%s)" % (zid, z.get("derives_from", {}).get(
                    "max_height_mm") if isinstance(z.get("derives_from"), dict) else "")
        x["class"], x["class_why"] = cls, why


def _check_inputs(rep, root, family_rel, contract):
    row = rep.start("contract", "inputs_sha256", "contract sources.inputs sha256 vs the files in 00_contract/inputs")
    fam = pathlib.Path(root) / family_rel
    listed = set()
    for name, ent in sorted(contract["sources"]["inputs"].items()):
        p = fam / ent["path"]
        listed.add(pathlib.PurePosixPath(ent["path"]).name)
        rep.seen(row)
        if not p.is_file():
            rep.bad(row, name, "input file missing: %s" % ent["path"])
        elif sha256_file(p) != ent["sha256"]:
            rep.bad(row, name, "input changed since the contract was generated: %s" % ent["path"],
                    recorded=ent["sha256"], current=sha256_file(p))
    row2 = rep.start("contract", "inputs_bound", "every placement file the CAD side reads is bound by the contract")
    for fname in ("brain_outline.json", "brain_placed.json", "light_placement.json", "light_zones.json",
                  "led_positions.json"):
        rep.seen(row2)
        if fname not in listed:
            rep.bad(row2, fname, "read by the CAD side (PCB mock bodies) but not listed in contract sources.inputs: "
                                 "its sha256 is not covered by the contract identity, so the limits do not go stale "
                                 "when it changes")
    # ONE canonical brain placement: the contract's placement record, the CAD plan and the mocks name the same file
    row3 = rep.start("contract", "placement_canonical", "boards.brain.placement == the read-back the CAD mocks read "
                                                        "(file, sha256, count) == cad_plan_v03 brain.placement")
    pl = contract["boards"]["brain"]["placement"]["v"]
    p = fam / pl["file"]
    rep.seen(row3)
    if pl["file"] != PLACED_BRAIN_REL:                 # the full family-relative path, as the operator compares it
        rep.bad(row3, "file", "the contract's brain placement is %s, the CAD mocks read %s" % (pl["file"], PLACED_BRAIN_REL))
    elif not p.is_file() or sha256_file(p) != pl["sha256"]:
        rep.bad(row3, "sha256", "boards.brain.placement sha256 is not the file's", recorded=pl["sha256"])
    else:
        doc = _load(p)
        if len(doc["parts"]) != pl["count"] or sorted(q["ref"] for q in doc["parts"] if q.get("dnp")) != pl["dnp"]:
            rep.bad(row3, "count", "placement count / DNP list differ", contract=[pl["count"], pl["dnp"]],
                    file=[len(doc["parts"]), sorted(q["ref"] for q in doc["parts"] if q.get("dnp"))])
    plan = fam / "00_contract" / "cad_plan_v03.json"
    rep.seen(row3)
    pd = _load(plan)["brain"] if plan.is_file() else {}
    if pd.get("placement") != pl["file"] or pd.get("placement_sha256") != pl["sha256"]:
        rep.bad(row3, "cad_plan", "cad_plan_v03 brain.placement is not the contract's", plan=[pd.get("placement"),
                                                                                              pd.get("placement_sha256")])
    for name, ent in contract["sources"]["inputs"].items():
        rep.seen(row3)
        if "/history/" in "/" + ent["path"]:
            rep.bad(row3, name, "a history file is bound as a contract input: %s" % ent["path"])
    # the generator that wrote the contract is the one in the tree (a contract regenerated from these files is the same)
    row4 = rep.start("contract", "generator_sha256", "contract sources.generator sha256 vs the generator files in the family")
    gen = contract["sources"]["generator"]["v"]
    for fname in sorted(set(gen) | set(GENERATOR_FILES)):
        rep.seen(row4)
        rel = GENERATOR_FILES.get(fname)
        f = fam / rel if rel else None
        if rel is None or fname not in gen:
            rep.bad(row4, fname, "generator file list differs: contract %s, expected %s" % (sorted(gen), sorted(GENERATOR_FILES)))
        elif not f.is_file():
            rep.bad(row4, fname, "generator file missing: %s" % rel)
        elif sha256_file(f) != gen[fname]:
            rep.bad(row4, fname, "the contract was written by another %s than the one in the tree (stale generator hash): "
                                 "re-run make_contract.py" % rel, recorded=gen[fname], current=sha256_file(f))


def _check_frame_text(rep, board, name, text, dt2xy, kicad, need_page):
    row = rep.start(board, "frame_statement:" + name, "the file's stated frame vs contract drawer frame / limits "
                                                      "transforms.kicad")
    m = _DT_COEF.search(text or "")
    rep.seen(row)
    if not m:
        if "d along 60 deg" not in (text or "") or "t along 150 deg" not in (text or ""):
            rep.bad(row, name, "frame text states no drawer frame: %r" % (text or "")[:120])
    else:
        a, b = float(m.group(1)), float(m.group(3)) * (1 if m.group(2) == "+" else -1)
        c, e = float(m.group(4)), float(m.group(6)) * (1 if m.group(5) == "+" else -1)
        for probe in ((1.0, 0.0), (0.0, 1.0)):
            want = dt2xy(*probe)
            got = (a * probe[0] + b * probe[1], c * probe[0] + e * probe[1])
            dev = _dist(want, got)
            rep.seen(row, dev)
            if dev > 1e-4:
                rep.bad(row, name, "drawer frame coefficients differ from the contract", file=[a, b, c, e],
                        deviation_per_mm=round(dev, 7))
    if need_page:
        m = _PAGE_A.search(text or "") or _PAGE_B.search(text or "")
        rep.seen(row)
        if not m:
            rep.bad(row, name, "frame text states no KiCad page transform (x_k = x + ox, y_k = oy - y)")
        else:
            got = [float(m.group(1)), float(m.group(2))]
            if got != kicad["origin_offset_mm"]:
                rep.bad(row, name, "KiCad page origin differs from limits transforms.kicad.origin_offset_mm",
                        file=got, limits=kicad["origin_offset_mm"])


def _source_ring(fam, contract, board, dt2xy):
    """The canonical outline ring a board's outline_xy was simplified from (contract outline_simplification.source)."""
    simp = contract["boards"][board]["outline_simplification"]["v"]
    path, field = simp["source"].split()
    doc = _load(pathlib.Path(fam) / path)
    err = 0.0
    if field.endswith("_dt"):
        pts = [dt2xy(*q) for q in doc[field]]
        c60, s60 = 0.5, math.sqrt(3.0) / 2.0
        err = max(_dist(dt2xy(d, t), (c60 * d - s60 * t, s60 * d + c60 * t)) for d, t in doc[field])
    else:
        pts = [tuple(q) for q in doc[field]]
    return clean_polygon(pts, simp["source"]), simp, err


def _check_outline_simplification(rep, board, cc, src, simp, frame_err=0.0):
    """limits outline vs the canonical source ring, with the tolerance the contract derived from the simplification:
    distance <= recorded max deviation + the drawer-frame rounding of a (d, t) source (`frame_err`: the contract states
    sin 60 as 0.86603, the generator used the exact value), area within perimeter x that distance."""
    row = rep.start(board, "outline_simplification:" + board, "limits outline vs the canonical source ring "
                                                              "(contract outline_simplification)")
    lim = cc["outline"]["polygon"]
    dev = max(max_dist_to_boundary(lim, src), max_dist_to_boundary(src, lim))
    rep.seen(row, dev)
    row["frame_rounding_mm"] = round(frame_err, 6)
    if dev > float(simp["max_deviation_mm"]) + frame_err + 1e-6 or float(simp["max_deviation_mm"]) > float(simp["tolerance_mm"]) + 1e-4:
        rep.bad(row, board, "the limits outline is further from its source than the recorded simplification",
                deviation_mm=round(dev, 6), recorded_mm=simp["max_deviation_mm"], dp_tolerance_mm=simp["tolerance_mm"])
    da = abs(signed_area(lim) - signed_area(src))
    rep.seen(row)
    if da > float(simp["area_tolerance_mm2"]) + float(simp["source_perimeter_mm"]) * frame_err + 1e-6:
        rep.bad(row, board, "outline area differs from the source beyond perimeter x max deviation",
                limits_mm2=round(signed_area(lim), 3), source_mm2=round(signed_area(src), 3),
                tolerance_mm2=simp["area_tolerance_mm2"])
    row["deviation_mm"], row["area_difference_mm2"] = round(dev, 6), round(da, 4)


def _check_outline(rep, board, name, verts_xy, cc, src, area_stated=None):
    """An input outline vs the canonical source ring (both ways, the limits' own tessellation chord + rounding); the
    limits outline is tied to that ring by _check_outline_simplification."""
    row = rep.start(board, "outline:" + name, "input outline vs the canonical source ring of the limits outline "
                                              "(both ways)")
    try:
        poly = clean_polygon(verts_xy, name)
    except ContractError as exc:
        rep.bad(row, name, str(exc))
        return
    tol = float(cc["outline"]["tessellation_chord_mm"]) + OUTLINE_ROUND
    worst_a = max_dist_to_boundary(src, poly)
    worst_b = max_dist_to_boundary(poly, src)
    rep.seen(row, worst_a)
    rep.seen(row, worst_b)
    if worst_a > tol:
        rep.bad(row, name, "a source outline vertex is off the input outline", max_deviation_mm=round(worst_a, 4),
                tolerance_mm=round(tol, 4))
    if worst_b > tol:
        rep.bad(row, name, "an input outline vertex is off the source outline", max_deviation_mm=round(worst_b, 4),
                tolerance_mm=round(tol, 4))
    a_src, a_in = signed_area(src), signed_area(poly)
    rep.seen(row)
    if abs(a_src - a_in) > max(0.05, AREA_REL_TOL * a_in):
        rep.bad(row, name, "outline areas differ", source_mm2=round(a_src, 3), input_mm2=round(a_in, 3))
    if area_stated is not None:
        rep.seen(row)
        if abs(a_in - area_stated) > max(0.05, AREA_REL_TOL * area_stated):
            rep.bad(row, name, "input outline area differs from the area the input states",
                    input_mm2=round(a_in, 3), stated_mm2=area_stated)


def _check_dt_xy(rep, board, name, rows, dt2xy):
    row = rep.start(board, "drawer_frame:" + name, "every (d, t) -> (x, y) through the contract drawer frame")
    for label, dt, xy in rows:
        dev = _dist(dt2xy(dt[0], dt[1]), xy)
        rep.seen(row, dev)
        if dev > XY_TOL:
            rep.bad(row, label, "(d, t) does not map to the stated (x, y)", dt=list(dt), xy=list(xy),
                    deviation_mm=round(dev, 4))


def _first_envelope(cc, side, pt):
    for e in cc["height_envelopes"]:
        if e["side"] == side and point_in_polygon(pt, e["polygon"]):
            return e
    return None


def _rs_rect(theta, r0, r1, h):
    th = math.radians(theta)
    c, s_ = math.cos(th), math.sin(th)
    return [(r * c - q * s_, r * s_ + q * c) for r, q in ((r0, -h), (r1, -h), (r1, h), (r0, h))]


def _anchor_dev(a, p, origin_is_datum):
    con = a["constraint"]
    xy = (p["x"], p["y"])
    if con["type"] == "point":
        return _dist(xy, con["xy"])
    th = math.radians(con["angle_deg"])
    radial = xy[0] * math.cos(th) + xy[1] * math.sin(th)
    lateral = -xy[0] * math.sin(th) + xy[1] * math.cos(th)
    return math.hypot(radial - con["radius_mm"], lateral) if origin_is_datum else abs(lateral)


def _resolve(ctx, path):
    """'a.b.0.*.c' in ctx -> list of values ('*' expands a list); '@.k' = ctx['@'][k]."""
    vals = [ctx]
    for seg in path.split("."):
        nxt = []
        for v in vals:
            if seg == "*":
                nxt.extend(v)
            elif isinstance(v, list):
                nxt.append(v[int(seg)])
            else:
                nxt.append(v[seg])
        vals = nxt
    return vals


AGG = {"max": max, "min": min, "maxabs": lambda q: max(abs(a) for a in q), "minabs": lambda q: min(abs(a) for a in q)}


def eval_terms(ctx, terms):
    """sum of coef x value over [coef, contract path(, aggregate)] terms, read from the contract itself."""
    tot = 0.0
    for t in terms:
        agg = t[2] if len(t) > 2 else None
        vals = [float(y) for x in _resolve(ctx, t[1]) for y in (x if isinstance(x, list) and agg else [x])]
        if agg is None and len(vals) != 1:
            raise limits_contract.ContractError("body_exception term %s gives %d values and no aggregate" % (t[1], len(vals)))
        tot += t[0] * (AGG[agg](vals) if agg else vals[0])
    return tot


def _rs_box(theta, r0, r1, s0, s1):
    th = math.radians(theta)
    c, s_ = math.cos(th), math.sin(th)
    return [(r * c - q * s_, r * s_ + q * c) for r, q in ((r0, s0), (r1, s0), (r1, s1), (r0, s1))]


def _outside(poly, outline, allow):
    worst = 0.0
    for v in poly:
        if point_in_polygon(v, outline) or any(point_in_polygon(v, q) for q in allow):
            continue
        worst = max(worst, min([dist_to_boundary(v, outline)] + [dist_to_boundary(v, q) for q in allow]))
    return worst


# ---- swept volumes of the body exceptions, rebuilt here from edge_parts (the generator records the same model; this
# copy is the checker's own, and its minimums are the checker's own table: a contract that lowers a minimum, drops a
# pair or edits a box is reported). Boxes in the frame rotated to the part ray: R along it, s across, z up (mm).
SWEPT_WALL_MM = 3.0
SWEPT_MIN = {("*", "wall"): 0.30, ("*", "crown"): 0.30, ("board_tab", "crown"): 0.50, ("*", "lid_block"): 0.40,
             ("*", "post"): 0.10, ("board_tab", "post"): 0.30, ("*", "cheek"): 0.0, ("board_tab", "cheek"): 0.30,
             ("*", "roof"): 0.0, ("*", "skin"): "edge_parts.usb_c.v.pull_stop_gap", ("*", "shelf"): 0.0}
SWEPT_KIND = {"BODY_USB": "usb_c", "BODY_MODE_SW": "mode", "BODY_SLIDE_SW": "slide"}
# functional checks: name -> (terms, minimum mm), the checker's own formulas and minimums. The contract must carry each
# with these exact terms and minimum (a weakened formula or minimum is reported), and no other.
REQUIRED_FUNCTIONAL = {
    "usb_c": {"receptacle bottom above the aperture bottom":
              ([[1, "edge_parts.usb_c.v.receptacle_z.0"], [-1, "edge_parts.usb_c.v.aperture.z.0"]], 0.0),
              "receptacle top below the aperture top":
              ([[1, "edge_parts.usb_c.v.aperture.z.1"], [-1, "edge_parts.usb_c.v.receptacle_z.1"]], 0.0)},
    "mode": {"actuator proud of the shell OD": ([[1, "edge_parts.mode.v.knob.R.1"], [-1, "@.shell_r_outer"]], 0.50),
             "push actuator proud of the shell OD at full travel":
             ([[1, "edge_parts.mode.v.knob.R.1"], [-1, "edge_parts.mode.v.knob.travel"], [-1, "@.shell_r_outer"]], 0.0)},
    "slide": {"actuator proud of the shell OD": ([[1, "edge_parts.slide.v.knob.R.1"], [-1, "@.shell_r_outer"]], 0.50)}}
# the source of each switch: (controls_usb part, control_poses pose, windows_and_stops key); actuator along local +y,
# i.e. outward on the ray, so the actuator R span is origin_R + act_y
SWITCH_SOURCE = {"mode": ("EVQPUB02K", "MODE", "MODE"), "slide": ("SSSS810701", "POWER", "POWER")}
_TRAVEL = re.compile(r"\s*([\d.]+)\s*(?:\+([\d.]+)\s*/\s*-[\d.]+)?\s*")


def edge_from_source(fam):
    """-> ({kind: edge_parts fields re-derived from the source inputs}, {shell_r_bore, shell_r_outer}). The inputs are
    hash-bound (inputs_sha256 row), so these values, not the contract's copies, are the truth the swept volumes and the
    functional checks use. Raises ContractError when a source field is missing or unparseable."""
    if fam is None:
        raise limits_contract.ContractError("body exceptions need the family folder (source inputs) to re-derive their geometry")
    inp = fam / "00_contract" / "inputs"
    try:
        cu, cp, lz = (_load(inp / f) for f in ("controls_usb.json", "control_poses.json", "light_zones.json"))
        ref = _load(fam / "00_contract" / "base_reference.json")
        u, rc = cu["designs"]["USB"]["candidates"]["Ub"], cu["designs"]["USB"]["receptacle"]
        z_lu = float(lz["z"]["light_underside_nominal"])
        out = {"usb_c": {"receptacle_R": u["receptacle_t"], "receptacle_z": u["receptacle_z"], "receptacle_w": rc["body_w"],
                         "skin_R": u["skin_t"], "pull_stop_gap": u["pull_stop_gap"], "aperture": u["aperture"],
                         "pocket": u["pocket"], "lid_shelf": u["lid_shelf"], "mouth_R": u["mouth_R"], "axis_z": u["axis_z"]}}
        for kind, (part, pose, ws) in SWITCH_SOURCE.items():
            a, c, w = cu["parts"][part], cp[pose], cp["windows_and_stops_tuned_lid"][ws]
            t = _TRAVEL.fullmatch(str(a["travel_mm"]))
            if not t:
                raise limits_contract.ContractError("controls_usb %s travel_mm %r is not 'N' or 'N +a/-b'" % (part, a["travel_mm"]))
            knob = {"w": a["act_w"], "z": [round(z_lu - a["act_z"][1], 4), round(z_lu - a["act_z"][0], 4)],
                    "R": [round(c["origin_R"] + a["act_y"][0], 4), round(c["origin_R"] + a["act_y"][1], 4)],
                    "travel": round(float(t.group(1)) + float(t.group(2) or 0.0), 4), "body_s_half": a["body_x"]}
            if "knob_pos" in a:
                knob["pos"] = [-a["knob_pos"], a["knob_pos"]]
            out[kind] = {"theta_deg": c["theta_deg"], "origin_R": c["origin_R"], "body_R": c["body_R"], "body_z": c["body_Z_nominal"],
                         "knob_tip_R": c["knob_tip_R"], "tab_edge_R": c["tab_edge_ray_R"], "tab_half": c["tab_half"],
                         "window_crown_z": w["window_crown_Z"], "lid_block_top_z": w["lid_block_top_Z"],
                         "post_top_z": w["post_top_Z_under_tab_root"], "knob": knob}
        shell = {"shell_r_bore": float(ref["shell"]["r_bore"]["value"]), "shell_r_outer": float(ref["shell"]["r_outer"]["value"])}
    except (KeyError, IndexError, TypeError, ValueError, OSError) as ex:
        raise limits_contract.ContractError("swept-volume source inputs unreadable: %r" % (ex,))
    return out, shell


def _source_overlay(contract, src):
    """The contract with the source-derived edge_parts fields put in (the boxes and checks then use the source)."""
    c = dict(contract)
    c["edge_parts"] = {k: (dict(v, v=dict(v["v"], **src[k])) if k in src else v) for k, v in contract["edge_parts"].items()}
    return c


def _check_source_binding(rep, row, z, kind, contract, src, shell):
    """Every edge_parts field of this part that has a source equals it; the two sources of the actuator tip agree;
    receiving_geometry is base_reference.json. True when all hold."""
    ok = True
    have = contract["edge_parts"][kind]["v"]

    def walk(path, want, got):
        nonlocal ok
        if isinstance(want, dict):
            for k_, w_ in want.items():
                walk(path + "." + k_, w_, got.get(k_) if isinstance(got, dict) else None)
            return
        rep.seen(row)
        if json.dumps(want) != json.dumps(got) and not (isinstance(want, (int, float)) and isinstance(got, (int, float))
                                                        and abs(want - got) < 1e-6):
            ok = False
            rep.bad(row, z["ref"], "%s edge_parts %s %s is not the source value %s" % (z["id"], path, got, want))
    walk(kind, src[kind], have)
    if kind != "usb_c":
        tip = src[kind]["knob"]["R"][1]
        rep.seen(row)
        if abs(src[kind]["knob_tip_R"] - tip) > 1e-6:
            ok = False
            rep.bad(row, z["ref"], "%s: control_poses knob_tip_R %s is not origin_R + controls_usb act_y max = %.4f (the two "
                                   "sources disagree on the actuator tip)" % (z["id"], src[kind]["knob_tip_R"], tip))
    rg = z.get("receiving_geometry", {})
    for k_ in (("shell_r_bore",) if kind == "usb_c" else ("shell_r_bore", "shell_r_outer")):
        rep.seen(row)
        if k_ not in rg or abs(float(rg[k_]) - shell[k_]) > 1e-9:
            ok = False
            rep.bad(row, z["ref"], "%s receiving_geometry %s %s is not base_reference.json %s" % (z["id"], k_, rg.get(k_), shell[k_]))
    return ok


def box_sep(a, b):
    """Box clearance: Euclidean gap when apart, minus the smallest penetration depth when they overlap."""
    g = [max(a[k][0] - b[k][1], b[k][0] - a[k][1]) for k in ("R", "s", "z")]
    if all(x < 0 for x in g):
        return max(g)
    return math.sqrt(sum(max(x, 0.0) ** 2 for x in g))


def swept_boxes(kind, contract, rb, ro):
    """-> ({moving name: box}, {solid name: (kind, box)}) from the contract's edge_parts and boards.light.z."""
    e = {k: v["v"] for k, v in contract["edge_parts"].items() if isinstance(v, dict) and "v" in v}
    W = SWEPT_WALL_MM

    def bx(R, s, z):
        return {"R": [R[0], R[1]], "s": [min(s), max(s)], "z": [z[0], z[1]]}
    if kind == "usb_c":
        u = e["usb_c"]
        pk, ap, sh = u["pocket"], u["aperture"], u["lid_shelf"]
        hw, hn, zt = pk["half_wide"], pk["half_narrow"], pk["z"][1] + W
        mv = {"receptacle": bx(u["receptacle_R"], [-u["receptacle_w"] / 2, u["receptacle_w"] / 2], u["receptacle_z"])}
        so = {"pocket_roof": ("roof", bx([math.sqrt(rb ** 2 - hw ** 2), pk["narrow_to_t"]], [-hw, hw], [pk["z"][1], zt])),
              "skin_below": ("skin", bx(u["skin_R"], [-hw, hw], [pk["z"][0], ap["z"][0]])),
              "skin_above": ("skin", bx(u["skin_R"], [-hw, hw], [ap["z"][1], zt])),
              "lid_shelf": ("shelf", bx(sh["t"], [-sh["half"], sh["half"]], [pk["z"][0], sh["top_z"]]))}
        for sg, nm in ((-1, "neg"), (1, "pos")):
            so["pocket_wide_" + nm] = ("wall", bx([math.sqrt(rb ** 2 - (hw + W) ** 2), pk["wide_to_t"]], [sg * hw, sg * (hw + W)], pk["z"]))
            so["pocket_narrow_" + nm] = ("wall", bx([pk["wide_to_t"], pk["narrow_to_t"]], [sg * hn, sg * (hn + W)], pk["z"]))
            so["skin_side_" + nm] = ("skin", bx(u["skin_R"], [sg * ap["w"] / 2, sg * hw], ap["z"]))
        return mv, so
    c, w, sp = e[kind], e["windows"][kind], e["supports"][kind]
    k = c["knob"]
    pos = k.get("pos", [0.0])
    push = "pos" not in k
    h, z0, zc = w["half"], w["z"][0], w["z"][1]
    lz = contract["boards"]["light"]["z"]["v"]
    mv = {"body": bx(c["body_R"], [-k["body_s_half"], k["body_s_half"]], c["body_z"]),
          "actuator": bx([k["R"][0] - (k["travel"] if push else 0.0), k["R"][1]], [min(pos) - k["w"] / 2, max(pos) + k["w"] / 2], k["z"]),
          "board_tab": bx([0.0, c["tab_edge_R"]], [-c["tab_half"], c["tab_half"]], lz)}
    so = {"lid_block": ("lid_block", bx(sp["block_R"], [-sp["block_s_half"], sp["block_s_half"]], [z0, sp["block_top_z"]])),
          "crown": ("crown", bx([math.sqrt(rb ** 2 - h ** 2), ro], [-h, h], [zc, zc + W]))}
    for i, q in enumerate(sp["post"]):
        so["post_%d" % i] = ("post", bx(q["R"], [-sp["post_s_half"], sp["post_s_half"]], q["z"]))
    for i, cs in enumerate(sp.get("cheeks", {}).get("s", [])):
        so["cheek_%d" % i] = ("cheek", bx(sp["cheeks"]["R"], cs, sp["cheeks"]["z"]))
    for sg, nm in ((-1, "neg"), (1, "pos")):
        so["wall_" + nm] = ("wall", bx([math.sqrt(rb ** 2 - (h + W) ** 2), ro], [sg * h, sg * (h + W)], [z0, zc + W]))
    return mv, so


def _swept_check(rep, row, z, contract, fam):
    """Every moving box (body, actuator over its whole travel, board tab / receptacle) against every receiving solid,
    with the checker's own minimums; the moving boxes and the shell come from the source inputs (fam), the contract's
    boxes, clearance list and source-bound fields must be this model. True when all hold."""
    kind = SWEPT_KIND.get(z["id"])
    if kind is None:
        rep.bad(row, z["ref"], "%s: no swept-volume model for this body exception" % z["id"])
        return False
    try:
        src, shell = edge_from_source(fam)
    except limits_contract.ContractError as ex:          # reported as a row (the inputs_sha256 row names the file)
        rep.bad(row, z["ref"], "%s: %s" % (z["id"], ex))
        return False
    ok = _check_source_binding(rep, row, z, kind, contract, src, shell)
    contract = _source_overlay(contract, src)
    mv, so = swept_boxes(kind, contract, shell["shell_r_bore"], shell["shell_r_outer"])
    sw = z.get("swept") or {}
    cm = {b["name"]: b for b in sw.get("moving", [])}
    cs = {b["name"]: b for b in sw.get("solids", [])}
    for name, box in list(mv.items()) + [(n, kb[1]) for n, kb in so.items()]:
        got = cm.get(name) or cs.get(name)
        rep.seen(row)
        if got is None or any(abs(got[k][i] - box[k][i]) > 1e-4 for k in ("R", "s", "z") for i in (0, 1)):
            ok = False
            rep.bad(row, z["ref"], "%s swept box %s %s is not the edge_parts geometry %s" % (z["id"], name, got and {k: got[k] for k in "Rsz"},
                                                                                              {k: [round(v, 4) for v in box[k]] for k in "Rsz"}))
    extra = sorted((set(cm) | set(cs)) - set(mv) - set(so))
    if extra:
        rep.bad(row, z["ref"], "%s swept boxes %s are not in the model" % (z["id"], extra))
        ok = False
    rec = {(c["moving"], c["solid"]): c for c in sw.get("clearances", [])}
    worst = []
    for mn, mb in mv.items():
        for sn, (sk, sb) in so.items():
            need = SWEPT_MIN.get((mn, sk), SWEPT_MIN[("*", sk)])
            if isinstance(need, str):
                need = float(_resolve(contract, need)[0])
            v = box_sep(mb, sb)
            worst.append((round(v - need, 4), mn, sn))
            rep.seen(row, max(0.0, need - v))
            if v < need - 1e-6:
                ok = False
                rep.bad(row, z["ref"], "%s: %s %s %s: clearance %.3f mm%s, minimum %s, margin %.3f" % (
                    z["id"], mn, "overlaps" if v < 0 else "is too close to", sn, v,
                    " (physical penetration %.3f)" % -v if v < 0 else "", need, v - need),
                    moving=mn, solid=sn, clearance_mm=round(v, 4), minimum_mm=need, margin_mm=round(v - need, 4))
            c = rec.get((mn, sn))
            if c is None:
                ok = False
                rep.bad(row, z["ref"], "%s: the contract has no clearance %s vs %s (every moving part is checked against "
                                       "every receiving solid)" % (z["id"], mn, sn))
            elif abs(float(c["min_mm"]) - need) > 1e-9 or abs(float(c["value_mm"]) - v) > 1e-4:
                ok = False
                rep.bad(row, z["ref"], "%s: clearance %s vs %s recorded %s (min %s), the model gives %.4f (min %s)"
                        % (z["id"], mn, sn, c["value_mm"], c["min_mm"], v, need))
    if kind != "usb_c":                  # fields edge_parts states twice must agree (the CAD reads the supports copy)
        e = {k_: v_["v"] for k_, v_ in contract["edge_parts"].items() if isinstance(v_, dict) and "v" in v_}
        c_, sp_, w_ = e[kind], e["supports"][kind], e["windows"][kind]
        for label, x, y in (("lid_block_top_z", c_.get("lid_block_top_z"), sp_["block_top_z"]),
                            ("post_top_z", c_.get("post_top_z"), sp_["post_top_z"]),
                            ("supports post_top_z", sp_["post_top_z"], max(q["z"][1] for q in sp_["post"])),
                            ("window_crown_z", c_.get("window_crown_z"), w_["z"][1])):
            rep.seen(row)
            if x is None or abs(float(x) - float(y)) > 1e-9:
                ok = False
                rep.bad(row, z["ref"], "%s: edge_parts %s %s disagrees with the modelled geometry %s" % (z["id"], label, x, y))
    have = {c["name"]: c for c in z.get("checks", [])}
    ctx = dict(contract, **{"@": shell})
    for n, (terms, need) in REQUIRED_FUNCTIONAL[kind].items():
        rep.seen(row)
        v = eval_terms(ctx, terms)
        if v < need - 1e-6:
            ok = False
            rep.bad(row, z["ref"], "%s: %s: %.4f < %s (checker formula over the source inputs)" % (z["id"], n, v, need),
                    value=round(v, 4), minimum=need)
        c = have.get(n)
        if c is None:
            ok = False
            rep.bad(row, z["ref"], "%s: required check %r missing" % (z["id"], n))
        elif c.get("terms") != terms or abs(float(c.get("min", -1e9)) - need) > 1e-9:
            ok = False
            rep.bad(row, z["ref"], "%s: check %r is not the checker's formula %s >= %s (contract: %s >= %s)"
                    % (z["id"], n, terms, need, c.get("terms"), c.get("min")))
    for n in sorted(set(have) - set(REQUIRED_FUNCTIONAL[kind])):
        ok = False
        rep.bad(row, z["ref"], "%s: check %r is not in the checker's functional table" % (z["id"], n))
    if kind != "usb_c":
        a = z.get("actuator")
        k = contract["edge_parts"][kind]["v"]["knob"]
        rep.seen(row)
        want = {"R": k["R"], "half_w": k["w"] / 2, "z": k["z"], "travel": k["travel"], "positions_s": k.get("pos", [0.0])}
        if not a or any(json.dumps(a.get(f)) != json.dumps(v_) and not (isinstance(v_, float) and isinstance(a.get(f), (int, float))
                                                                        and abs(a[f] - v_) < 1e-6) for f, v_ in want.items()):
            ok = False
            rep.bad(row, z["ref"], "%s actuator descriptor %s is not the source actuator %s" % (z["id"], a, want))
    row.setdefault("swept_worst_margin", {})[z["ref"]] = sorted(worst)[:3]
    return ok


def _body_exception(rep, row, board, z, p, cc, contract, fam):
    """The contract's body_exception for part p, every number re-derived here from the contract geometry:
    - the body equals the edge_parts fields it names (body_src) and lies inside the part's placed courtyard (so the
      body stands where the read-back puts the part: J1's radial datum, the switch bodies);
    - body and actuator, the actuator at every slide stop (positions_s), inside the outline or the role's overhang;
    - body Z inside the part's Z range with the same far face; the part on its anchor pose;
    - every receiving-feature clearance recomputed from its formula over the contract (pocket, aperture, window,
      Lid block, post, cheeks, shell OD) >= its minimum; a recorded value that differs is reported as stale.
    True when all hold (the courtyard rows it replaces are then not raised)."""
    ok = True
    try:
        src, _shell = edge_from_source(fam)
    except limits_contract.ContractError as ex:
        rep.bad(row, z["ref"], "%s: %s" % (z["id"], ex))
        return False
    ctx = dict(_source_overlay(contract, src), **{"@": z.get("receiving_geometry", {})})
    role = z.get("role") or {r: role for role, (r, _) in ROLE_REFS[board].items()}.get(z["ref"])
    outline = cc["outline"]["polygon"]
    allow = [o["polygon"] for o in cc["overhang_allowances"] if o["side"] == z["side"] and role in o["allowed_roles"]]
    b = z["body"]
    for k, src in z["body_src"].items():
        want = eval_terms(ctx, [src]) if isinstance(src, list) else _resolve(ctx, src)[0]
        rep.seen(row)
        if json.dumps(want) != json.dumps(b[k]) and not (isinstance(want, float) and abs(want - b[k]) < 1e-6):
            ok = False
            rep.bad(row, z["ref"], "%s body.%s %s is not the contract's %s (%s)" % (z["id"], k, b[k], src, want))
    body = _rs_rect(b["theta_deg"], b["R"][0], b["R"][1], b["half_w"])
    cy = [tuple(q) for q in p["courtyard_xy"]]
    out_cy = max([dist_to_boundary(v, cy) for v in body if not point_in_polygon(v, cy)] or [0.0])
    rep.seen(row, out_cy)
    row.setdefault("body_outside_courtyard_mm", {})[z["ref"]] = round(out_cy, 4)
    if out_cy > XY_TOL:
        ok = False
        rep.bad(row, z["ref"], "%s body is not inside the placed %s courtyard (%.3f outside): the contract body is not "
                               "where the read-back puts the part" % (z["id"], z["ref"], out_cy), outside_by_mm=round(out_cy, 3))
    shapes = [("body", body)]
    if z.get("actuator"):
        a = z["actuator"]
        src = a.get("positions_src", "")
        rep.seen(row)
        want = [float(v) for v in _resolve(ctx, src)[0]] if src.startswith("edge_parts.") else [0.0]
        if [float(v) for v in a["positions_s"]] != want:
            ok = False
            rep.bad(row, z["ref"], "%s actuator positions %s are not the contract's slide stops %s (%s)" % (z["id"], a["positions_s"], want, src))
        for s0 in a["positions_s"]:
            shapes.append(("actuator at s %+.2f" % s0, _rs_box(b["theta_deg"], a["R"][0], a["R"][1], s0 - a["half_w"], s0 + a["half_w"])))
    for what, poly in shapes:
        worst = _outside(poly, outline, allow)
        rep.seen(row, worst)
        if worst > EDGE_EPS:
            ok = False
            rep.bad(row, z["ref"], "%s %s leaves the outline and the %s overhang allowance" % (z["id"], what, role),
                    outside_by_mm=round(worst, 3))
    zr = [float(v) for v in p["z_range"]]
    far = 1 if z["side"] == "top" else 0
    rep.seen(row)
    if b["z"][0] < zr[0] - 1e-6 or b["z"][1] > zr[1] + 1e-6 or abs(b["z"][far] - zr[far]) > 1e-6:
        ok = False
        rep.bad(row, z["ref"], "%s body Z %s is not inside the part z_range %s with the same far face" % (z["id"], b["z"], zr))
    an = [x for x in cc["anchors"] if x["role"] == role]
    rep.seen(row)
    if len(an) != 1 or _anchor_dev(an[0], p, ROLE_REFS[board][role][1]) > an[0]["tol_xy_mm"]:
        ok = False
        rep.bad(row, z["ref"], "%s: the part is not on its anchor pose (%s), the contract body is not where the part is"
                % (z["id"], role))
    vals = []
    for c in z["checks"]:
        v = eval_terms(ctx, c["terms"])
        vals.append([c["name"], round(v, 4), c["min"]])
        rep.seen(row, max(0.0, c["min"] - v))
        if v < c["min"] - 1e-6:
            ok = False
            rep.bad(row, z["ref"], "%s: %s %.4f < %s (recomputed from the contract geometry)" % (z["id"], c["name"], v, c["min"]),
                    value=round(v, 4), minimum=c["min"])
        if abs(v - c["value"]) > 1e-4:
            ok = False
            rep.bad(row, z["ref"], "%s: %s recorded %s, the contract geometry gives %.4f (stale record)"
                    % (z["id"], c["name"], c["value"], v))
    row.setdefault("clearances", {})[z["ref"]] = vals
    return _swept_check(rep, row, z, contract, fam) and ok


def _check_parts(rep, board, name, parts, m, to_k=None, contract=None, fam=None):
    """Courtyards inside the outline (or an allowed overhang), clear of component keep-outs, under the height
    envelopes, Z ranges on the board faces, and (when the file carries them) the KiCad page coordinates. A part with a
    contract body_exception is checked through it (real body + receiving feature) for the checks it `allows`."""
    cc = m["cc"]
    exc = {z["ref"]: z for z in _tz(contract, "body_exception") if z["board"] == board} if contract else {}
    r_be = rep.start(board, "body_exceptions:" + name, "contract body_exception parts: real body inside the outline / "
                                                       "overhang, height, anchor pose, receiving-feature clearances")
    be_ok = {}
    outline = cc["outline"]["polygon"]
    zb, zt = cc["board"]["z_bottom"], cc["board"]["z_top"]
    ref_role = {ref: role for role, (ref, _) in ROLE_REFS[board].items()}
    r_out = rep.start(board, "inside_outline:" + name, "part courtyards inside the limits outline or an overhang "
                                                       "allowance of their own role")
    r_ko = rep.start(board, "keepouts:" + name, "part courtyards vs limits keep-outs that forbid components on "
                                                "that side")
    r_h = rep.start(board, "heights:" + name, "part height vs the first-listed limits height envelope under it")
    r_u = rep.start(board, "unresolved_heights:" + name, "populated parts over a face region with no published receiving "
                                                          "geometry (typed zone precedence unresolved), grouped by zone")
    unres = {u["zone"]: u for u in m["block"].get("unresolved_height_zones", [])}
    env_zone = m["block"]["envelope_zones"]
    on_unres = {}
    r_z = rep.start(board, "z_range:" + name, "part z_range vs the limits board faces and the part height")
    r_k = rep.start(board, "kicad_xy:" + name, "KiCad page coordinates vs limits transforms.kicad") if to_k else None
    exempt = []
    for p in parts:
        ref, side = p["ref"], p["side"]
        if p.get("dnp"):                      # the CAD mocks build no body for a DNP part: nothing to compare
            rep.skipped.append({"board": board, "file": name, "ref": ref, "why": "DNP (not populated)"})
            continue
        if side not in ("top", "bottom"):
            rep.bad(r_z, ref, "side %r is neither top nor bottom" % side)
            continue
        cy = p.get("courtyard_xy")
        if not cy or len(cy) < 3:
            rep.bad(r_out, ref, "no courtyard_xy polygon")
            continue
        if ref in exc:
            be_ok[ref] = _body_exception(rep, r_be, board, exc[ref], p, cc, contract, fam)
        allows = set(exc[ref]["allows"]) if be_ok.get(ref) else set()
        # outline / overhang
        allow = [o["polygon"] for o in cc["overhang_allowances"]
                 if o["side"] == side and ref_role.get(ref) in o["allowed_roles"]]
        worst = 0.0
        for v in cy:
            if point_in_polygon(v, outline) or any(point_in_polygon(v, a) for a in allow):
                continue
            worst = max(worst, min([dist_to_boundary(v, outline)] + [dist_to_boundary(v, a) for a in allow]))
        rep.seen(r_out, worst)
        if worst > EDGE_EPS and "inside_outline" in allows:
            exempt.append((ref, "inside_outline", exc[ref]["id"]))
        elif worst > EDGE_EPS:
            rep.bad(r_out, ref, "courtyard leaves the board outline%s" % (" and its overhang allowance" if allow
                                                                         else " (no overhang allowance for this part)"),
                    side=side, outside_by_mm=round(worst, 3), footprint=p.get("footprint"))
        # keep-outs
        want = "components_" + side
        samples = _samples(cy)
        for k in cc["keepouts"]:
            if want not in k["forbids"]:
                continue
            rep.seen(r_ko)
            if polygons_overlap([list(q) for q in cy], k["polygon"]):
                depth = max([dist_to_boundary(q, k["polygon"]) for q in cy if point_in_polygon(q, k["polygon"])]
                            or [0.0])
                rep.bad(r_ko, ref, "courtyard overlaps keep-out %s (%s)" % (k["id"], want), side=side,
                        deepest_vertex_inside_mm=round(depth, 3), footprint=p.get("footprint"))
        # heights
        if "height_mm" not in p:
            rep.bad(r_h, ref, "no height_mm")
        elif ref in STACK_SPANNING[board]:
            exempt.append((ref, "heights", "spans the board-to-board gap by design"))
        else:
            h = float(p["height_mm"])
            avail, env_id, uncovered, n_unres = None, None, 0, 0
            sc = [a for a in m["block"].get("scoped_height_allowances", []) if a["ref"] == ref and a["side"] == side]
            rep.seen(r_u)
            for s in samples:
                if not point_in_polygon(s, outline):
                    continue                  # off the board face: inside_outline / body_exceptions own it
                hit = [a for a in sc if any(point_in_polygon(s, pg) for pg in a["polygons"])]
                if hit:
                    a_, eid_ = float(hit[0]["max_height_mm"]), "scoped:" + hit[0]["zone"]
                else:
                    e = _first_envelope(cc, side, s)
                    if e is None:
                        uncovered += 1
                        continue
                    a_, eid_ = e["available_height_mm"], e["id"]
                    zid_ = env_zone.get(eid_)
                    if zid_ in unres:          # no receiving geometry: never an allowance, listed unless the bound holds
                        n_unres += 1
                        if "heights" not in allows:
                            b_ = unres[zid_]["established_bound_mm"]
                            if b_ is None or h > float(b_) + 1e-6:
                                on_unres.setdefault(zid_, {})[ref] = h
                        continue
                if avail is None or a_ < avail:
                    avail, env_id = a_, eid_
            if uncovered:
                rep.bad(r_h, ref, "%d of %d height samples of the courtyard lie in no envelope on the %s side"
                        % (uncovered, len(samples), side), side=side, samples_outside_any_envelope=uncovered)
            if avail is None:
                if not n_unres:
                    rep.bad(r_h, ref, "no height envelope covers the part on the %s side" % side)
            elif h > avail + 1e-6 and "heights" in allows:
                exempt.append((ref, "heights", exc[ref]["id"]))
            else:
                rep.seen(r_h, max(0.0, h - avail))
                if h > avail + 1e-6:
                    rep.bad(r_h, ref, "part is taller than the envelope under it", side=side, height_mm=h,
                            available_mm=avail, excess_mm=round(h - avail, 3), envelope=env_id,
                            samples_outside_any_envelope=uncovered, footprint=p.get("footprint"))
        # z range
        zr = p.get("z_range")
        if not zr or "height_mm" not in p:
            rep.bad(r_z, ref, "no z_range / height_mm")
        else:
            want_z = [zt, zt + float(p["height_mm"])] if side == "top" else [zb - float(p["height_mm"]), zb]
            dev = max(abs(zr[0] - want_z[0]), abs(zr[1] - want_z[1]))
            rep.seen(r_z, dev)
            if dev > 1e-3:
                rep.bad(r_z, ref, "z_range is not the board face +- the part height", z_range=zr,
                        expected=[round(v, 4) for v in want_z], side=side)
        # KiCad page coordinates
        if r_k is not None:
            bm = p.get("board_mm")
            if not bm:
                rep.bad(r_k, ref, "no board_mm block")
            else:
                k = to_k((p["x"], p["y"]))
                dev = _dist(k, (bm["x_k"], bm["y_k"]))
                rep.seen(r_k, dev)
                if dev > XY_TOL:
                    rep.bad(r_k, ref, "x_k / y_k is not transforms.kicad of (x, y)", file=[bm["x_k"], bm["y_k"]],
                            expected=[round(k[0], 4), round(k[1], 4)], deviation_mm=round(dev, 4))
                lay = {"top": "F.Cu", "bottom": "B.Cu"}[side]
                if bm.get("layer") != lay:
                    rep.bad(r_k, ref, "layer %r does not match side %s (limits side_map)" % (bm.get("layer"), side))
    r_h["exempt"] = sorted(exempt)
    for zid_, refs in sorted(on_unres.items()):
        u = unres[zid_]
        rep.bad(r_u, zid_, "%d populated parts stand on %s, where no receiving geometry is published (bound: %s)"
                % (len(refs), zid_, u["bound_src"]), side=u["side"], parts=sorted(refs), heights_mm=dict(sorted(refs.items())),
                established_bound_mm=u["established_bound_mm"],
                **{"class": "open_engineering", "class_why": "missing datum: %s" % u["missing_datum"]})
    r_be["passed"] = sorted(r for r, v in be_ok.items() if v)
    missing = sorted(set(exc) - {p["ref"] for p in parts})
    for ref in missing:
        rep.bad(r_be, ref, "contract body_exception names a part that is not in %s" % name)


def _page_rot(board, name, p):
    """KiCad orientation of the part in the limits page frame, deg. brain_placed carries it (board_mm.rot_k);
    light_placement states rot_k in the drawer-frame board, which is turned +60 deg into the page frame."""
    if "board_mm" in p:
        return float(p["board_mm"]["rot_k"])
    return (float(p["rot_k"]) + 60.0) % 360.0


def _check_anchors(rep, board, name, parts, m):
    cc = m["cc"]
    by_ref = {p["ref"]: p for p in parts}
    r_p = rep.start(board, "anchor_position:" + name, "anchored parts vs limits anchors (position, tol_xy_mm)")
    r_r = rep.start(board, "anchor_rotation:" + name, "anchored parts vs limits anchors (rot_deg through "
                                                      "transforms.kicad rotation_top / rotation_bottom, tol_deg)")
    for a in cc["anchors"]:
        role = a["role"]
        if role not in ROLE_REFS[board]:
            rep.bad(r_p, role, "limits anchor role has no reference designator in the cross-check table")
            continue
        ref, origin_is_datum = ROLE_REFS[board][role]
        p = by_ref.get(ref)
        if p is None:
            rep.bad(r_p, role, "anchored part %s is not in %s" % (ref, name))
            continue
        con = a["constraint"]
        xy = (p["x"], p["y"])
        if con["type"] == "point":
            dev = _dist(xy, con["xy"])
            rep.seen(r_p, dev)
            if dev > a["tol_xy_mm"]:
                rep.bad(r_p, role, "%s is off the anchor point" % ref, part_xy=list(xy), anchor_xy=con["xy"],
                        deviation_mm=round(dev, 4), tol_xy_mm=a["tol_xy_mm"])
        else:
            th = math.radians(con["angle_deg"])
            radial = xy[0] * math.cos(th) + xy[1] * math.sin(th)
            lateral = -xy[0] * math.sin(th) + xy[1] * math.cos(th)
            if origin_is_datum:
                dev = math.hypot(radial - con["radius_mm"], lateral)
                rep.seen(r_p, dev)
                if dev > a["tol_xy_mm"]:
                    rep.bad(r_p, role, "%s origin is off the anchor ray point" % ref, part_xy=list(xy),
                            radial_mm=round(radial, 4), anchor_radius_mm=con["radius_mm"],
                            lateral_mm=round(lateral, 4), deviation_mm=round(dev, 4), tol_xy_mm=a["tol_xy_mm"])
            else:
                rep.seen(r_p, abs(lateral))
                if abs(lateral) > a["tol_xy_mm"]:
                    rep.bad(r_p, role, "%s origin is beside the anchor ray" % ref, lateral_mm=round(lateral, 4),
                            tol_xy_mm=a["tol_xy_mm"])
                rep.notes.append("%s %s: the anchor datum (radius %s on the %s deg ray) is not the footprint origin "
                                 "(%s origin at radius %.4f): radial position not judged, it needs the part's "
                                 "datum offset (manufacturer_facts)" % (board, role, con["radius_mm"],
                                                                        con["angle_deg"], ref, radial))
        # rotation: top rot_kicad = rot_cad ; bottom rot_kicad = (-rot_cad) mod 360
        rot_k = _page_rot(board, name, p)
        rot_cad = rot_k if p["side"] == "top" else (-rot_k) % 360.0
        if a["tol_deg"] >= 180.0:
            continue                                  # round part: rotation free
        dev = _ang_diff(rot_cad, con["rot_deg"])
        rep.seen(r_r, dev)
        if dev > a["tol_deg"]:
            rep.bad(r_r, role, "%s orientation differs from the anchor rot_deg" % ref, side=p["side"],
                    kicad_rot_page_deg=round(rot_k, 4), as_cad_rot_deg=round(rot_cad, 4),
                    anchor_rot_deg=con["rot_deg"], difference_deg=round(dev, 4), tol_deg=a["tol_deg"],
                    rule=m["kicad"]["rotation_top" if p["side"] == "top" else "rotation_bottom"][:60])


BOTTOM_CONVENTION = "bottom (Flip L/R): local +x -> rot, local +y(KiCad) -> rot + 90"


def _check_orientation(rep, fam, contract, m, by_ref):
    """The two switches' orientation derived without the read-back angle: the actuator points along the part's local +y
    (controls_usb act_y > 0), the placement states that a bottom part's local +y(KiCad) lies at rot + 90, so the actuator
    direction rot + 90 must be the contract ray theta (outward), and the anchor rot_deg must be (90 - theta) mod 360.
    Assumes the controls_usb part axes are the footprint's local axes (no footprint file ships). J102: no data derives
    its orientation (the J4 / J102 pin correspondence is not in the repository): an open row."""
    row = rep.start("light", "anchor_orientation:light_placement.json", "switch actuator direction (controls_usb act_y + "
                                                                       "placement convention) vs the contract ray; anchor rot_deg")
    cpath = fam / "00_contract" / "inputs" / "controls_usb.json"
    if not cpath.is_file():
        rep.bad(row, "controls_usb.json", "missing: the switch orientation cannot be derived")
        return
    cu = _load(cpath)["parts"]
    an = {a["role"]: a for a in m["cc"]["anchors"]}
    for role, part in (("MODE_SW", "mode"), ("SLIDE_SW", "slide")):
        ed = icefinder.val(icefinder.get(contract, "edge_parts." + part), "edge_parts." + part)
        ref = ROLE_REFS["light"][role][0]
        p = by_ref.get(ref)
        mpn = ed["part"].split()[0]
        rep.seen(row)
        if p is None or mpn not in cu:
            rep.bad(row, role, "%s or controls_usb part %s missing" % (ref, mpn))
            continue
        ay = cu[mpn].get("act_y")
        if not ay or not (0 < ay[0] < ay[1]):
            rep.bad(row, role, "controls_usb %s act_y %r: the actuator is not along local +y" % (mpn, ay))
            continue
        if p["side"] != "bottom" or BOTTOM_CONVENTION not in str(p.get("rotation_convention")):
            rep.bad(row, role, "%s: side %s / rotation convention %r is not the stated bottom convention" % (ref, p["side"], p.get("rotation_convention")))
            continue
        rot_xy = (float(p["rot_k"]) + 60.0) % 360.0
        act = (rot_xy + 90.0) % 360.0
        dev = _ang_diff(act, float(ed["theta_deg"]))
        want = (90.0 - float(ed["theta_deg"])) % 360.0
        dev_a = _ang_diff(want, float(an[role]["constraint"]["rot_deg"])) if role in an else 999.0
        tol = an[role]["tol_deg"] if role in an else 1.0
        rep.seen(row, max(dev, dev_a))
        row.setdefault("derived", {})[role] = {"actuator_dir_deg": round(act, 4), "ray_deg": ed["theta_deg"],
                                               "expected_rot_deg": round(want, 4)}
        if dev > tol:
            rep.bad(row, role, "%s actuator points at %.2f deg, the contract ray is %s (not outward)" % (ref, act, ed["theta_deg"]),
                    difference_deg=round(dev, 4))
        if dev_a > tol:
            rep.bad(row, role, "anchor rot_deg %s != derived %.2f" % (an.get(role, {}).get("constraint", {}).get("rot_deg"), want),
                    difference_deg=round(dev_a, 4))
    rep.seen(row)
    rep.bad(row, "CONN_J102", "J102 orientation is a regression baseline taken from the placement being checked "
                              "(rot_deg 30.0); it is not derived independently",
            **{"class": "open_engineering", "class_why": "missing datum: the J4 / J102 footprint pin positions (mating "
                                                         "pin correspondence) needed to derive J102's orientation"})


def _check_brain(rep, root, fam, contract, m, dt2xy, to_k):
    inp = fam / "00_contract" / "inputs"
    cc = m["cc"]
    bo = _load(inp / "brain_outline.json")
    placed = _load(inp / "brain_placed.json")
    _check_frame_text(rep, "brain", "brain_outline.json", bo.get("frame"), dt2xy, m["kicad"], False)
    _check_frame_text(rep, "brain", "brain_placed.json", placed.get("frame"), dt2xy, m["kicad"], True)
    src, simp, ferr = _source_ring(fam, contract, "brain", dt2xy)
    _check_outline_simplification(rep, "brain", cc, src, simp, ferr)
    _check_outline(rep, "brain", "brain_outline.json vertices_xy", bo["vertices_xy"], cc, src, bo.get("area_mm2_per_face"))
    _check_dt_xy(rep, "brain", "brain_outline.json vertices", [("vertex %d" % i, dt, xy) for i, (dt, xy) in
                                                               enumerate(zip(bo["vertices_dt"], bo["vertices_xy"]))],
                 dt2xy)
    # holes: standoff spigot holes and USB pegs live in anchors, not in limits holes
    row = rep.start("brain", "holes:brain_outline.json", "H1..H3 / USB pegs of the input vs the limits anchors")
    an = {a["role"]: a for a in cc["anchors"]}
    for n in ("H1", "H2", "H3"):
        h = bo["holes"].get(n)
        a = an.get("STANDOFF_" + n)
        if h is None or a is None:
            rep.bad(row, n, "hole missing on one side (input %s, limits anchor %s)" % (h is not None, a is not None))
            continue
        dev = _dist(dt2xy(*h["dt"]), a["constraint"]["xy"])
        rep.seen(row, dev)
        if dev > XY_TOL:
            rep.bad(row, n, "hole centre differs", input_xy=[round(v, 4) for v in dt2xy(*h["dt"])],
                    limits_xy=a["constraint"]["xy"], deviation_mm=round(dev, 4))
        if abs(float(h["d"]) - float(a["constraint"]["extra"]["hole_d"])) > 1e-9:
            rep.bad(row, n, "hole diameter differs", input_d=h["d"], limits_d=a["constraint"]["extra"]["hole_d"])
        edge = dist_to_boundary(a["constraint"]["xy"], cc["outline"]["polygon"])
        need = float(h["d"]) / 2.0 + cc["clearances"]["copper_to_edge_mm"]
        if not point_in_polygon(a["constraint"]["xy"], cc["outline"]["polygon"]) or edge < need:
            rep.bad(row, n, "hole is not inside the outline with d/2 + copper_to_edge", edge_distance_mm=round(edge, 3),
                    needed_mm=round(need, 3))
    pegs_in = bo["holes"].get("J1_pegs")
    pegs_lim = an["USB_C"]["constraint"]["extra"]["peg_holes"] if "USB_C" in an else None
    if not pegs_in or not pegs_lim or len(pegs_in["dt"]) != len(pegs_lim):
        rep.bad(row, "J1_pegs", "USB peg holes missing or counted differently")
    else:
        for i, dt in enumerate(pegs_in["dt"]):
            dev = min(_dist(dt2xy(*dt), q["xy"]) for q in pegs_lim)
            rep.seen(row, dev)
            if dev > XY_TOL:
                rep.bad(row, "J1_peg_%d" % i, "peg hole centre differs", deviation_mm=round(dev, 4))
            if any(abs(float(q["d"]) - float(pegs_in["d"])) > 1e-9 for q in pegs_lim):
                rep.bad(row, "J1_peg_%d" % i, "peg hole diameter differs", input_d=pegs_in["d"])
    # Z
    row = rep.start("brain", "z:brain_placed.json", "stated board Z vs limits board / z_levels")
    for label, got, want in (("brain_bottom", placed["z"].get("brain_bottom"), cc["board"]["z_bottom"]),
                             ("brain_top", placed["z"].get("brain_top"), cc["board"]["z_top"]),
                             ("board_thickness", placed["z"].get("board_thickness"), cc["board"]["thickness_mm"]),
                             ("light_board_underside", placed["z"].get("light_board_underside"),
                              cc["z_levels"]["other_board_bottom"])):
        rep.seen(row)
        if got is None or abs(float(got) - float(want)) > Z_TOL:
            rep.bad(row, label, "Z differs", file=got, limits=want)
    # outline source binding of the read-back
    row = rep.start("brain", "outline_source:brain_placed.json", "the read-back names the outline file it was "
                                                                 "placed against")
    src = placed.get("outline_dt_source") or {}
    rep.seen(row)
    if src.get("sha256") != sha256_file(inp / "brain_outline.json"):
        rep.bad(row, "outline_dt_source", "brain_placed.json was placed against another brain_outline.json",
                recorded=src.get("sha256"), current=sha256_file(inp / "brain_outline.json"))
    parts = placed["parts"]
    _check_dt_xy(rep, "brain", "brain_placed.json parts", [(p["ref"], (p["d"], p["t"]), (p["x"], p["y"]))
                                                           for p in parts], dt2xy)
    _check_courtyard_frame(rep, "brain", "brain_placed.json", parts, dt2xy)
    _check_parts(rep, "brain", "brain_placed.json", parts, m, to_k, contract, fam)
    _check_anchors(rep, "brain", "brain_placed.json", parts, m)
    return {p["ref"]: p for p in parts}


def _check_light(rep, root, fam, contract, m, dt2xy, to_k):
    inp = fam / "00_contract" / "inputs"
    cc = m["cc"]
    lp = _load(inp / "light_placement.json")
    lz = _load(inp / "light_zones.json")
    leds = _load(inp / "led_positions.json")
    _check_frame_text(rep, "light", "light_placement.json", "%s ; %s" % (lp.get("frame"),
                                                                        lp.get("delivered_board_frame")),
                      dt2xy, m["kicad"], True)
    _check_frame_text(rep, "light", "light_zones.json", lz.get("frame"), dt2xy, m["kicad"], False)
    src, simp, ferr = _source_ring(fam, contract, "light", dt2xy)
    _check_outline_simplification(rep, "light", cc, src, simp, ferr)
    _check_outline(rep, "light", "light_placement.json outline_dt", [dt2xy(*p) for p in lp["outline_dt"]], cc, src)
    _check_outline(rep, "light", "light_zones.json light_outline_dt", [dt2xy(*p) for p in lz["light_outline_dt"]], cc, src)
    # holes
    row = rep.start("light", "holes:light_placement.json", "holes of the read-back vs limits holes and their keep-outs")
    holes = {h["id"]: h for h in cc["holes"]}
    kos = {k["id"]: k for k in cc["keepouts"]}
    seen = set()
    for h in lp["holes"]:
        n = LIGHT_HOLE_NAMES.get(h["name"])
        lim = holes.get("HOLE_%s" % n) if n else None
        if lim is None:
            rep.bad(row, h["name"], "hole has no counterpart in the limits")
            continue
        seen.add(lim["id"])
        dev = max(_dist(h["xy"], lim["xy"]), _dist(dt2xy(h["d"], h["t"]), lim["xy"]))
        rep.seen(row, dev)
        if dev > XY_TOL:
            rep.bad(row, h["name"], "hole centre differs", file_xy=h["xy"], limits_xy=lim["xy"],
                    deviation_mm=round(dev, 4))
        if abs(float(h["dia_mm"]) - lim["drill_mm"]) > 1e-9:
            rep.bad(row, h["name"], "hole diameter differs", file_mm=h["dia_mm"], limits_mm=lim["drill_mm"])
        if ("NPTH" in str(h.get("kind"))) == bool(lim["plated"]):
            rep.bad(row, h["name"], "plating differs", file_kind=h.get("kind"), limits_plated=lim["plated"])
        for key, zid, what in (("top_head_keepout_dia_mm", "HEAD_%s" % n, "screw head keep-out (top)"),
                               ("underside_no_parts_dia_mm", "STANDOFF_%s" % n, "standoff contact keep-out (underside)")):
            z = [q for q in _tz(contract, "solid_exclusion") if q["id"] == zid]
            k = kos.get("KO_" + zid)
            rep.seen(row)
            if len(z) != 1 or k is None or key not in h:
                rep.bad(row, h["name"], "%s missing on one side" % what)
                continue
            z = z[0]
            # the standoff keep-out was corrected from the read-back: the read-back's own number stays beside it, with a
            # corrected-rule status, and it is the documented read-back formula (body OD max + 1 x radial clearance)
            if key == "underside_no_parts_dia_mm":
                hist = h.get(key + "_as_read_back")
                was = float(z["body_od_max_mm"]) + float(z["radial_clearance_mm"])
                rep.seen(row)
                row.setdefault("corrected", []).append([h["name"], key, hist, h[key]])
                if not str(h.get("underside_no_parts_dia_status", "")).startswith("corrected"):
                    rep.bad(row, h["name"], "%s %s has no corrected-rule status beside its read-back %s" % (key, h[key], hist))
                if not isinstance(hist, (int, float)) or abs(float(hist) - was) > 1e-6:
                    rep.bad(row, h["name"], "%s_as_read_back %r is not the read-back value (body OD max %s + 1 x radial %s = %.2f)"
                            % (key, hist, z["body_od_max_mm"], z["radial_clearance_mm"], was))
            # nominal: the read-back's diameter is the contract's (which covers body OD max + 2 x radial clearance)
            if abs(float(h[key]) - float(z["keepout_diameter_mm"])) > 1e-9:
                rep.bad(row, h["name"], "%s diameter differs from the contract" % what, file_mm=h[key],
                        contract_mm=z["keepout_diameter_mm"], typed_zone=zid)
            need = float(z["body_od_max_mm"]) + 2 * float(z["radial_clearance_mm"])
            if need > float(z["keepout_diameter_mm"]) + 1e-9:
                rep.bad(row, h["name"], "%s: body OD max + 2 x radial clearance %.3f > keep-out d %s" % (
                    what, need, z["keepout_diameter_mm"]))
            # polygon approximation: contains the circle, and stays within the tessellation chord of it
            r = float(z["keepout_diameter_mm"]) / 2.0
            r_in = _inner_radius(k["polygon"], z["centre_xy"])
            r_out = max(_dist(q, z["centre_xy"]) for q in k["polygon"])
            chord = float(cc["outline"]["tessellation_chord_mm"])
            rep.seen(row, max(0.0, r - r_in))
            if r_in < r - 1e-6 or r_out > r + chord + 1e-6:
                rep.bad(row, h["name"], "%s polygon does not approximate d%s (inscribed %.4f, circumscribed %.4f, chord "
                        "%s)" % (what, z["keepout_diameter_mm"], 2 * r_in, 2 * r_out, chord), limits_keepout=k["id"])
    for hid in sorted(set(holes) - seen):
        rep.bad(row, hid, "limits hole has no counterpart in light_placement.json")
    # the microphone port: the read-back's port == the contract's (edge_parts.mic_pocket.port), (d, t) maps to its xy,
    # and the port circle lies inside the mic body footprint and the board outline (a bottom-port mic over its hole)
    row = rep.start("light", "mic_port:light_placement.json", "mic port of the read-back vs the contract port, the mic "
                                                              "body footprint and the outline")
    mp = lp.get("mic_port")
    mc = icefinder.val(icefinder.get(contract, "edge_parts.mic_pocket"), "edge_parts.mic_pocket")
    rep.seen(row)
    if not mp or not mc.get("port"):
        rep.bad(row, "mic_port", "no mic port in the read-back or the contract")
    else:
        cp = mc["port"]
        dev = max(_dist(mp["xy"], cp["xy"]), _dist(dt2xy(mp["d"], mp["t"]), mp["xy"]))
        rep.seen(row, dev)
        if dev > XY_TOL or abs(float(mp["dia_mm"]) - float(cp["dia_mm"])) > 1e-9:
            rep.bad(row, "mic_port", "port %s d%s differs from the contract port %s d%s / its (d, t)"
                    % (mp["xy"], mp["dia_mm"], cp["xy"], cp["dia_mm"]), deviation_mm=round(dev, 4))
        # the port is the mic's footprint origin (bottom-port LGA: the hole under the sound inlet), a positive hole
        mic = next((p for p in lp.get("parts", []) if p.get("ref") == MIC_REF), None)
        rep.seen(row)
        if mic is None:
            rep.bad(row, "mic_port", "the mic %s is not in the read-back" % MIC_REF)
        else:
            dev_o = max(_dist(mp["xy"], (mic["x"], mic["y"])), abs(float(mp["d"]) - float(mic["d"])), abs(float(mp["t"]) - float(mic["t"])))
            rep.seen(row, dev_o)
            if dev_o > XY_TOL:
                rep.bad(row, "mic_port", "port %s (d %s, t %s) is not %s's footprint origin %s (d %s, t %s): off by %.3f"
                        % (mp["xy"], mp["d"], mp["t"], MIC_REF, [mic["x"], mic["y"]], mic["d"], mic["t"], dev_o),
                        deviation_mm=round(dev_o, 4))
        if "R" in mp and abs(float(mp["R"]) - math.hypot(*mp["xy"])) > XY_TOL:
            rep.bad(row, "mic_port", "port R %s is not |xy| %.4f" % (mp["R"], math.hypot(*mp["xy"])))
        if not float(mp["dia_mm"]) > 0.0:
            rep.bad(row, "mic_port", "port diameter %s is not positive" % mp["dia_mm"])
        r_ = float(mp["dia_mm"]) / 2.0
        body = [tuple(q) for q in mc["body_poly_xy"]]
        for what, poly in (("the mic body footprint (edge_parts.mic_pocket.body_poly_xy)", body),
                           ("the board outline", [tuple(q) for q in cc["outline"]["polygon"]])):
            inside = point_in_polygon(tuple(mp["xy"]), poly) and dist_to_boundary(tuple(mp["xy"]), poly) >= r_ - 1e-9
            rep.seen(row)
            if not inside:
                rep.bad(row, "mic_port", "port d%s at %s is not inside %s" % (mp["dia_mm"], mp["xy"], what))
    # Z
    row = rep.start("light", "z:light_placement.json", "stated board Z vs limits board")
    for label, got, want in (("underside", lp["board_z"].get("underside"), cc["board"]["z_bottom"]),
                             ("top", lp["board_z"].get("top"), cc["board"]["z_top"]),
                             ("thickness", lp["board_z"].get("thickness"), cc["board"]["thickness_mm"]),
                             ("light_zones underside", lz["z"].get("light_underside_nominal"), cc["board"]["z_bottom"]),
                             ("light_zones standoff_gap_min", lz["z"].get("standoff_gap_min"),
                              cc["z_levels"]["standoff_gap_S_min"])):
        rep.seen(row)
        if got is None or abs(float(got) - float(want)) > Z_TOL:
            rep.bad(row, label, "Z differs", file=got, limits=want)
    row = rep.start("light", "design_id:light_placement.json", "the read-back names the design it was read from")
    rep.seen(row)
    if lp.get("design") != m["design"]:
        rep.bad(row, "design", "light_placement.json design %r != %r" % (lp.get("design"), m["design"]))
    parts = lp["parts"]
    _check_dt_xy(rep, "light", "light_placement.json parts", [(p["ref"], (p["d"], p["t"]), (p["x"], p["y"]))
                                                              for p in parts], dt2xy)
    _check_courtyard_frame(rep, "light", "light_placement.json", parts, dt2xy)
    _check_parts(rep, "light", "light_placement.json", parts, m, None, contract, fam)
    _check_anchors(rep, "light", "light_placement.json", parts, m)
    _check_orientation(rep, fam, contract, m, {p["ref"]: p for p in parts})
    # LEDs: led_positions.json == light_placement.json == contract optics.leds
    row = rep.start("light", "leds", "led_positions.json vs light_placement.json vs contract optics.leds")
    by_ref = {p["ref"]: p for p in parts}
    opt = contract["optics"]["leds"]["v"]
    con = {}
    for grp in opt.values():
        if isinstance(grp, dict) and isinstance(grp.get("positions"), list):
            for r in grp["positions"]:
                con[r["ref"]] = r
    for led in leds["leds"]:
        p = by_ref.get(led["ref"])
        if p is None:
            rep.bad(row, led["ref"], "LED is not placed in light_placement.json")
            continue
        dev = _dist((led["x"], led["y"]), (p["x"], p["y"]))
        rep.seen(row, dev)
        if dev > XY_TOL:
            rep.bad(row, led["ref"], "LED position differs between led_positions.json and light_placement.json",
                    led_positions=[led["x"], led["y"]], light_placement=[p["x"], p["y"]], deviation_mm=round(dev, 4))
        if p["side"] != "top":
            rep.bad(row, led["ref"], "LED is not on the top side", side=p["side"])
        c = con.get(led["ref"])
        if c is None:
            rep.bad(row, led["ref"], "LED is not in contract optics.leds")
        else:
            dev = _dist((led["x"], led["y"]), c["xy"])
            rep.seen(row, dev)
            if dev > XY_TOL:
                rep.bad(row, led["ref"], "LED position differs from the contract", led_positions=[led["x"], led["y"]],
                        contract=c["xy"], deviation_mm=round(dev, 4))
    for ref in sorted(set(con) - {l["ref"] for l in leds["leds"]}):
        rep.bad(row, ref, "contract LED is not in led_positions.json")
    return by_ref


def _pt_prism(q, poly, z0, z1):
    """3D distance from point q to the prism poly x [z0, z1] (poly convex or not: lateral = distance to the polygon)."""
    dxy = 0.0 if point_in_polygon((q[0], q[1]), poly) else dist_to_boundary((q[0], q[1]), poly)
    dz = max(0.0, z0 - q[2], q[2] - z1)
    return math.hypot(dxy, dz)


def _seg_prism(a, b, poly, z0, z1):
    """min over the segment a-b of the point-to-prism distance (convex in the segment parameter for a convex prism:
    ternary search, then a 64-step scan as a guard for non-convex courtyards)."""
    f = lambda t: _pt_prism([a[k] + t * (b[k] - a[k]) for k in range(3)], poly, z0, z1)  # noqa: E731
    best = min(f(i / 64.0) for i in range(65))
    lo, hi = 0.0, 1.0
    for _ in range(60):
        m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        if f(m1) <= f(m2):
            hi = m2
        else:
            lo = m1
    return min(best, f((lo + hi) / 2))


CABLE_ENDS = {"CABLE_WIFI": ("brain", "U1"), "CABLE_GNSS": ("light", "J101")}   # the connector each cable plugs into
CABLE_ROUTE = {"CABLE_WIFI": "wifi", "CABLE_GNSS": "gnss"}                       # reservations.rf.cad_routes key
CABLE_EXEMPT_CEILING_MM = 5.0   # hard ceiling on the own-connector exemption: a U.FL-class plug body is <= 4 mm long
ROUTE_LENGTH_TOL_MM, FEED_Z_TOL_MM, FEED_DEG_TOL = 0.5, 0.01, 1.5
# the receptacle's mounting face per cable (explicit, never from footprint spelling) and the footprints recognised for
# each face: sha256[:16] of the exact placed footprint identifier; an unrecognised footprint fails
CABLE_DATUM = {"CABLE_WIFI": "module_face", "CABLE_GNSS": "board_face"}
RECEPTACLE_FOOTPRINTS = {"board_face": ("c45cdf74bf07d3e5",), "module_face": ("c416180a769a5cfa",)}
# the far end: the antenna each cable feeds (rf_reservations.json items), its feed at the antenna's first angle; the
# cable axis ends inside the bore, clear of the flex inner face and within FEED_R_REACH_MM of it
CABLE_ANTENNA = {"CABLE_WIFI": "WIFI_antenna", "CABLE_GNSS": "GNSS_antenna"}
FEED_R_REACH_MM = 1.5
MIC_REF = "U105"           # the bottom-port microphone whose footprint origin is the mic port


def _ufl_sourcing(fam):
    """(mated height max, plug W, plug L) of the U.FL row in sourcing.json, read here (not from the contract)."""
    def walk(o):
        if isinstance(o, dict):
            yield o
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)
    for it in walk(_load(fam / "00_contract" / "inputs" / "sourcing.json")):
        if "U.FL" in str(it.get("mpn", "")) and "mated_height_mm" in it:
            mh = re.search(r"([\d.]+)\s*max", str(it["mated_height_mm"]))
            w = re.search(r"([\d.]+)\s*W", str(it.get("size_mm", "")))
            l_ = re.search(r"([\d.]+)\s*L", str(it.get("size_mm", "")))
            if mh and w and l_:
                return float(mh.group(1)), float(w.group(1)), float(l_.group(1))
    return None


def _after(pts, length):
    """The polyline beyond arclength `length` from its start (empty when shorter)."""
    out, run = [], 0.0
    for a, b in zip(pts, pts[1:]):
        seg = math.dist(a, b)
        if run + seg <= length:
            run += seg
            continue
        if not out:
            f = (length - run) / seg if seg > 0 else 0.0
            out.append([a[k] + f * (b[k] - a[k]) for k in range(3)])
        out.append(list(b))
        run += seg
    return out


def _gap(path, poly, z0, z1, r):
    xs, ys = [q[0] for q in poly], [q[1] for q in poly]
    gap = None
    for a, b in zip(path, path[1:]):
        if max(a[0], b[0]) < min(xs) - r - 1.0 or min(a[0], b[0]) > max(xs) + r + 1.0 or \
                max(a[1], b[1]) < min(ys) - r - 1.0 or min(a[1], b[1]) > max(ys) + r + 1.0 or \
                max(a[2], b[2]) < z0 - r - 1.0 or min(a[2], b[2]) > z1 + r + 1.0:
            continue
        d = _seg_prism(a, b, poly, z0, z1) - r
        gap = d if gap is None else min(gap, d)
    return gap


def _check_cables(rep, contract, brain_parts, light_parts, fam=None):
    """Every populated part body (courtyard prism over its z_range) vs every cable_sweep of the contract in 3D: surface
    gap >= CABLE_CLEARANCE. The connector the cable plugs into is named here (CABLE_ENDS) and must be the contract's;
    the route must start inside its courtyard, on its side, inside its body + mated-plug Z span. Only the first plug
    length (plug_l_mm) of the route is exempt from that connector's clearance: a route that comes back into it fails."""
    parts = [("brain", p) for p in brain_parts.values()] + [("light", p) for p in light_parts.values()]
    for z in _tz(contract, "cable_sweep"):
        row = rep.start("stack", "cable_sweep:" + z["id"], "part bodies vs the 3D cable sweep (centreline + d %s), "
                                                           "surface gap >= %s" % (z["diameter_mm"], CABLE_CLEARANCE))
        r = float(z["diameter_mm"]) / 2.0
        pts = z["path_xyz"]
        t = z["terminates_at"]
        near = []
        want = CABLE_ENDS.get(z["id"])
        rep.seen(row)
        if want is None or (t["board"], t["ref"]) != want:
            rep.bad(row, t["ref"], "%s terminates at %s %s in the contract, it plugs into %s" % (z["id"], t["board"], t["ref"], want))
        end = next((p for b_, p in parts if want and b_ == want[0] and p["ref"] == want[1]), None)
        src = _ufl_sourcing(fam) if fam is not None else None
        exempt = 0.0
        rep.seen(row)
        if src is None:
            rep.bad(row, z["id"], "sourcing.json has no U.FL row with mated height / plug size: the plug cannot be bounded")
        else:
            mh, pw, pl = src
            exempt = min(pl, CABLE_EXEMPT_CEILING_MM)
            for k, v in (("mated_height_max_mm", mh), ("plug_w_mm", pw), ("plug_l_mm", pl)):
                if abs(float(t[k]) - v) > 1e-9:
                    rep.bad(row, z["id"], "terminates_at.%s %s != sourcing U.FL %s" % (k, t[k], v))
            if pl > CABLE_EXEMPT_CEILING_MM:
                rep.bad(row, z["id"], "sourcing plug length %s exceeds the exemption ceiling %s" % (pl, CABLE_EXEMPT_CEILING_MM))
        if end is None:
            rep.bad(row, str(want), "%s plugs into %s, which is not placed" % (z["id"], want))
        elif src is not None:
            # mated height counts from the receptacle's mounting face: the board face for a board-mounted U.FL, the
            # module's outer face for one integrated on a module (U1)
            zr = [float(v) for v in end["z_range"]]
            bz = contract["boards"][want[0]]["z"]["v"]
            datum = CABLE_DATUM.get(z["id"])
            fp_id = hashlib.sha256(str(end.get("footprint")).encode("utf-8")).hexdigest()[:16]
            rep.seen(row)
            if datum is None or fp_id not in RECEPTACLE_FOOTPRINTS[datum]:
                rep.bad(row, end["ref"], "%s: %s footprint %r is not a recognised %s receptacle: the mated-height datum "
                                         "is unknown" % (z["id"], end["ref"], end.get("footprint"), datum))
            if t.get("mating_datum") != datum:
                rep.bad(row, end["ref"], "%s terminates_at.mating_datum %r, the checker's datum is %r" % (z["id"], t.get("mating_datum"), datum))
            if datum == "board_face":
                face = float(bz[0]) if end["side"] == "bottom" else float(bz[1])
            else:
                face = zr[0] if end["side"] == "bottom" else zr[1]
            zlo, zhi = (face - mh, face) if end["side"] == "bottom" else (face, face + mh)
            if not point_in_polygon(pts[0][:2], [tuple(q) for q in end["courtyard_xy"]]) or end["side"] != t["side"]:
                rep.bad(row, end["ref"], "%s does not start inside %s's courtyard on its %s side" % (z["id"], end["ref"], t["side"]))
            if not zlo - 1e-6 <= pts[0][2] <= zhi + 1e-6:
                rep.bad(row, end["ref"], "%s starts at Z %s, outside the mated plug envelope Z [%s, %s] (mated height %s from "
                        "the mounting face Z %s)" % (z["id"], pts[0][2], round(zlo, 4), round(zhi, 4), mh, face), start_z=pts[0][2])
            if abs(float(t.get("mating_face_z", 1e9)) - face) > 1e-6 or any(abs(float(a) - b) > 1e-4 for a, b in zip(t.get("start_z_window", [1e9, 1e9]), (zlo, zhi))):
                rep.bad(row, end["ref"], "%s terminates_at mating face / window %s %s != %s [%s, %s]"
                        % (z["id"], t.get("mating_face_z"), t.get("start_z_window"), face, round(zlo, 4), round(zhi, 4)))
        # the route is the CAD route, complete: its recorded length, inside the cable length, ending at the antenna feed
        key = CABLE_ROUTE.get(z["id"])
        rf = contract.get("reservations", {}).get("rf", {}).get("cad_routes", {})
        cr, lr = rf.get(key or "", {}), rf.get("lead_rules", {}).get(key or "", {})
        L = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
        row["route_length_mm"] = round(L, 3)
        rep.seen(row)
        if not cr or pts != cr.get("pts_xyz"):
            rep.bad(row, z["id"], "path_xyz is not reservations.rf.cad_routes.%s.pts_xyz (the CAD route)" % key)
        if not cr or abs(L - float(cr.get("length_mm", -1e9))) > ROUTE_LENGTH_TOL_MM or L > float(cr.get("cable_mm", 0.0)) + 1e-9:
            rep.bad(row, z["id"], "route length %.3f != the recorded CAD route length %s (+-%s) or > cable %s"
                    % (L, cr.get("length_mm"), ROUTE_LENGTH_TOL_MM, cr.get("cable_mm")), route_length_mm=round(L, 3))
        if not lr or abs(pts[-1][2] - float(lr.get("feed_z_EST", 1e9))) > FEED_Z_TOL_MM or \
                _ang_diff(math.degrees(math.atan2(pts[-1][1], pts[-1][0])) % 360.0, float(lr.get("feed_deg", 1e9)) % 360.0) > FEED_DEG_TOL:
            rep.bad(row, z["id"], "route end %s is not at the antenna feed (lead_rules.%s feed_deg %s +-%s, feed_z %s)"
                    % ([round(v, 3) for v in pts[-1]], key, lr.get("feed_deg"), FEED_DEG_TOL, lr.get("feed_z_EST")))
        # the far end against the antenna in the source input (not the contract's lead rules)
        ant = None
        if fam is not None:
            ant = _load(fam / "00_contract" / "inputs" / "rf_reservations.json").get("items", {}).get(CABLE_ANTENNA.get(z["id"], ""))
        rep.seen(row)
        if not ant or not ant.get("polygon_xy") or not ant.get("angle_deg"):
            rep.bad(row, z["id"], "rf_reservations.json has no antenna %s (polygon_xy, angle_deg): the route end cannot be "
                                  "checked" % CABLE_ANTENNA.get(z["id"]))
        else:
            inner = min(math.hypot(q[0], q[1]) for q in ant["polygon_xy"])
            r_end = math.hypot(pts[-1][0], pts[-1][1])
            a_end = math.degrees(math.atan2(pts[-1][1], pts[-1][0])) % 360.0
            row.setdefault("route_end", {})[z["id"]] = {"R": round(r_end, 4), "deg": round(a_end, 3), "antenna_inner_R": round(inner, 4)}
            if r_end + r > inner + 1e-6 or inner - r_end > FEED_R_REACH_MM:
                rep.bad(row, z["id"], "route ends at R %.3f: the cable axis must end clear of the %s inner face R %.3f "
                                      "(cable radius %s) and within %s of it" % (r_end, CABLE_ANTENNA[z["id"]], inner, r, FEED_R_REACH_MM),
                        end_R=round(r_end, 4))
            if _ang_diff(a_end, float(ant["angle_deg"][0]) % 360.0) > FEED_DEG_TOL:
                rep.bad(row, z["id"], "route ends at %.2f deg, the %s feed is at %s deg (+-%s)" % (a_end, CABLE_ANTENNA[z["id"]],
                                                                                              ant["angle_deg"][0], FEED_DEG_TOL))
            r_rule = lr.get("R_high", lr.get("R")) if lr else None
            if r_rule is None or abs(r_end - float(r_rule)) > FEED_Z_TOL_MM:
                rep.bad(row, z["id"], "route ends at R %.3f, lead_rules.%s gives R %s" % (r_end, key, r_rule))
        rest = _after(pts, exempt)

        for board, p in parts:
            if p.get("dnp") or not p.get("courtyard_xy") or not p.get("z_range"):
                continue
            poly = [tuple(q) for q in p["courtyard_xy"]]
            z0, z1 = float(p["z_range"][0]), float(p["z_range"][1])
            own = p is end
            gap = _gap(rest if own else pts, poly, z0, z1, r) if (rest or not own) else None
            rep.seen(row)
            if gap is None:
                continue
            near.append([board, p["ref"] + (" (after the first %s mm)" % exempt if own else ""), round(gap, 3)])
            if gap < CABLE_CLEARANCE - 1e-9:
                rep.bad(row, p["ref"], "%s body comes within %.3f of the cable surface (need %s)%s" % (
                    board, gap, CABLE_CLEARANCE, " beyond the first plug length of its own connector" if own else ""),
                        gap_mm=round(gap, 3), cable=z["id"], part_z=p["z_range"])
        row["nearest_mm"] = sorted(near, key=lambda q: q[2])[:12]


def _check_mating(rep, contract, brain_parts, light_parts):
    """The mated plug at each cable's terminating connector. J-type receptacle on a board face: a body of the mated
    height below / above that face over a disc of radius = the plug diagonal around the receptacle origin (any plug
    orientation that keeps the mating axis inside the plug), vs the opposing board's populated parts (stack budget).
    A receptacle on a module (not on a board face) is an open datum: where it sits and which face the height counts
    from are not in the data."""
    s_min = float(icefinder.get(contract, "height_limits.chains.tuned")["standoff_gap_S"][0])
    budget = s_min - 2 * 0.05 - 0.10
    boards = {"brain": brain_parts, "light": light_parts}
    for z in _tz(contract, "cable_sweep"):
        t = z["terminates_at"]
        row = rep.start("stack", "mating:" + t["ref"], "mated %s plug (mated height <= %s) at %s vs the opposing board"
                        % (z["id"], t["mated_height_max_mm"], t["ref"]))
        p = boards[t["board"]].get(t["ref"])
        rep.seen(row)
        if p is None:
            rep.bad(row, t["ref"], "terminating part not placed")
            continue
        face = {"light": {"bottom": "board_face"}, "brain": {}}.get(t["board"], {}).get(t["side"])
        if face is None:
            rep.bad(row, t["ref"], "missing datum: %s is a %s-side %s part (z %s); the receptacle position on it and the face "
                                   "the %s mm mated height counts from are not in the data, so the mated plug volume "
                                   "cannot be placed" % (t["ref"], t["side"], t["board"], t["part_z"],
                                                         t["mated_height_max_mm"]),
                    **{"class": "open_engineering", "class_why": "missing datum: receptacle position on %s and its "
                                                                 "mounting face Z (mated height %s from that face)"
                       % (t["ref"], t["mated_height_max_mm"])})
            continue
        rad = math.hypot(float(t["plug_w_mm"]), float(t["plug_l_mm"]))
        ctr = (p["x"], p["y"])
        disc = [(ctr[0] + rad * math.cos(2 * math.pi * i / 72), ctr[1] + rad * math.sin(2 * math.pi * i / 72))
                for i in range(72)]
        own = [tuple(v) for v in p["courtyard_xy"]]
        worst, worst_cy, bad = None, None, []
        for q in brain_parts.values():
            if q["side"] != "top" or q.get("dnp") or q["ref"] in STACK_SPANNING["brain"]:
                continue
            qc = [tuple(v) for v in q["courtyard_xy"]]
            if not polygons_overlap(qc, disc):
                continue
            m = budget - float(t["mated_height_max_mm"]) - float(q["height_mm"])
            worst = m if worst is None else min(worst, m)
            if polygons_overlap(qc, own):
                worst_cy = m if worst_cy is None else min(worst_cy, m)
            rep.seen(row, max(0.0, -m))
            if m < -1e-6:
                bad.append([q["ref"], round(m, 3)])
        row["disc_radius_mm"], row["worst_margin_mm"] = round(rad, 3), None if worst is None else round(worst, 3)
        row["courtyard_only_margin_mm"] = None if worst_cy is None else round(worst_cy, 3)
        if bad:
            rep.bad(row, t["ref"], "mated plug (any orientation, disc r %.2f) does not fit over %s; over the receptacle "
                                   "courtyard alone the margin is %s" % (rad, bad, row["courtyard_only_margin_mm"]),
                    failing_mm=bad, courtyard_only_margin_mm=row["courtyard_only_margin_mm"],
                    **{"class": "open_engineering", "class_why": "missing datum: the %s plug orientation / cable exit "
                       "direction (plug %s x %s, mated height %s): only that decides whether the plug reaches over %s"
                       % (t["ref"], t["plug_w_mm"], t["plug_l_mm"], t["mated_height_max_mm"], [b_[0] for b_ in bad])})


def _check_cable_rules(rep, contract):
    """Bend radius / straight exit: stated in the inputs as estimates, not checkable on the CAD polyline (it has corners
    and no bend radii): one open row per cable, never a pass."""
    for z in _tz(contract, "cable_sweep"):
        row = rep.start("stack", "cable_rules:" + z["id"], "cable bend radius / straight exit (not checked)")
        pts = z["path_xyz"]
        turn = 0.0
        for a, b, c in zip(pts, pts[1:], pts[2:]):
            u = [b[k] - a[k] for k in range(3)]
            v = [c[k] - b[k] for k in range(3)]
            nu, nv = math.sqrt(sum(x * x for x in u)), math.sqrt(sum(x * x for x in v))
            if nu > 1e-9 and nv > 1e-9:
                turn = max(turn, math.degrees(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(u, v)) / nu / nv)))))
        rep.seen(row)
        rep.bad(row, z["id"], "bend radius %r / straight exit not verified: the CAD route is a polyline (sharpest corner "
                              "%.0f deg) with no bend radii" % (z["bend_radius_min_mm"], turn),
                **{"class": "open_engineering", "class_why": "missing datum: a routed harness geometry with bend radii "
                                                             "(rule %r) and the straight exit at the connector"
                   % z["bend_radius_min_mm"]})


def _check_bank(rep, contract, brain_parts, light_parts, outline_brain):
    """The bank rule's own conditions on the placed caps: inside the candidate area, over the named board, within the
    rule reach of its connector. A failed condition is an owner decision (the rule or the study value), never resolved
    here; the mechanical fit of the populated caps is stack_gap."""
    for z in _tz(contract, "placement_candidate"):
        row = rep.start("light", "bank_rule:" + z["id"], "placed bank caps vs the bank rule (area, board, reach)")
        conn = light_parts.get(z["reach_from"])
        r_bind = rep.start("light", "bank_reserves:" + z["id"], "the bank's reserved courtyards (contract) == the placement "
                                                                "read-back (courtyard, populated, height, side)")
        for c in z["reserves"]:
            q = light_parts.get(c["ref"])
            rep.seen(r_bind)
            if q is None:
                rep.bad(r_bind, c["ref"], "reserved bank cap %s is not in the placement read-back" % c["ref"])
                continue
            dev = max(_dist(a, b) for a, b in zip(c["courtyard_xy"], q["courtyard_xy"])) \
                if len(c["courtyard_xy"]) == len(q["courtyard_xy"]) else float("inf")
            r_bind["worst"] = max(r_bind["worst"] or 0.0, round(min(dev, 1e9), 6))
            diff = [k for k, a, b in (("courtyard", dev > XY_TOL, False), ("populated", c["populated"], not q.get("dnp")),
                                      ("height", c["height_mm"], q.get("height_mm")), ("side", c["side"], q["side"])) if a != b]
            if diff:
                rep.bad(r_bind, c["ref"], "the contract's reserve differs from the read-back in %s: re-run make_contract.py" % diff,
                        courtyard_deviation_mm=None if dev == float("inf") else round(dev, 4))
        for c in z["reserves"]:
            cy = [tuple(q) for q in c["courtyard_xy"]]
            rep.seen(row)
            out_area = max([min(dist_to_boundary(v, pg) for pg in z["geometry"]["polygons"]) for v in cy
                            if not any(point_in_polygon(v, pg) for pg in z["geometry"]["polygons"])] or [0.0])
            out_board = max([dist_to_boundary(v, outline_brain) for v in cy if not point_in_polygon(v, outline_brain)]
                            or [0.0])
            reach = None
            if conn is not None:
                reach = min(min(dist_to_boundary(v, [tuple(q) for q in conn["courtyard_xy"]]) for v in cy),
                            min(dist_to_boundary(tuple(v), cy) for v in conn["courtyard_xy"]))
            why = []
            if out_board > EDGE_EPS:
                why.append("courtyard %.3f outside the %s outline (rule: over the %s only)" % (out_board, z["over_board"],
                                                                                            z["over_board"]))
            if reach is not None and reach > float(z["rule_reach_mm"]) + 1e-6:
                why.append("%.2f from %s courtyard > rule reach %s (study reach %s)" % (reach, z["reach_from"],
                                                                                      z["rule_reach_mm"], z["study_reach_mm"]))
            if out_area > EDGE_EPS:
                why.append("courtyard %.3f outside the study candidate area" % out_area)
            if why:
                qs = []
                if reach is not None and reach > float(z["rule_reach_mm"]) + 1e-6:
                    qs.append(z["owner_decisions_open"][1])
                if out_board > EDGE_EPS or out_area > EDGE_EPS:
                    qs.append("accept a reserved cap %.3f outside the brain outline / %.3f outside the study candidate "
                              "area (approving the reach alone does not settle this)" % (out_board, out_area))
                rep.bad(row, c["ref"], "; ".join(why), populated=c["populated"], reach_mm=None if reach is None
                        else round(reach, 3), outside_board_mm=round(out_board, 3), outside_area_mm=round(out_area, 3),
                        **{"class": "owner_decision", "class_why": "bank rule, owner: " + "; ".join(qs)})


BLOCK_VOLATILE = ()      # describes-block keys not compared with the exported file (none: the mapping is deterministic)


def check(root, family_rel=FAMILY_REL):
    """The cross-check report (dict). `pass` is True only when no mismatch was found."""
    root = pathlib.Path(root)
    fam = root / family_rel
    rep = Report()
    boards, contract, info = map_boards(root, family_rel)
    dt2xy = icefinder.drawer_frame(contract)
    row = rep.start("contract", "units", "contract units and the limits frame units")
    rep.seen(row)
    if contract.get("units") != "mm":
        rep.bad(row, "units", "contract units %r, the limits are mm" % contract.get("units"))
    for b, m in boards.items():
        fr = m["frames"]["cad"]
        if (fr["length_unit"], fr["angle_unit"], fr["board_top_is"]) != ("mm", "deg", "+z"):
            rep.bad(row, b, "limits frame units are not mm / deg / board top +z")
    _check_inputs(rep, root, family_rel, contract)

    def to_k_for(m):
        ox, oy = m["kicad"]["origin_offset_mm"]
        return lambda p: (p[0] + ox, oy - p[1])

    brain_parts = _check_brain(rep, root, fam, contract, boards["brain"], dt2xy, to_k_for(boards["brain"]))
    light_parts = _check_light(rep, root, fam, contract, boards["light"], dt2xy, to_k_for(boards["light"]))

    # the stack: mating connectors and fixing stations of the two read-backs on the same axes
    row = rep.start("stack", "stack_alignment", "brain_placed.json vs light_placement.json: mating connector and "
                                                "standoff / screw-hole axes")
    pairs = [("J4 / J102", brain_parts.get("J4"), light_parts.get("J102"))]
    lp_holes = {LIGHT_HOLE_NAMES.get(h["name"]): h for h in
                _load(fam / "00_contract" / "inputs" / "light_placement.json")["holes"]}
    for n in ("H1", "H2", "H3"):
        h = lp_holes.get(n)
        pairs.append(("%s standoff / light hole" % n, brain_parts.get(n), {"x": h["xy"][0], "y": h["xy"][1]} if h
                      else None))
    for label, a, b in pairs:
        if a is None or b is None:
            rep.bad(row, label, "one of the two parts is missing")
            continue
        dev = _dist((a["x"], a["y"]), (b["x"], b["y"]))
        rep.seen(row, dev)
        if dev > 0.1:
            rep.bad(row, label, "axes differ between the two boards", deviation_mm=round(dev, 4), tolerance_mm=0.1)
    if boards["brain"]["kicad"]["origin_offset_mm"] != boards["light"]["kicad"]["origin_offset_mm"]:
        rep.bad(row, "page origin", "the two boards use different KiCad page origins")

    # an exported limits file, when present, must be this mapping
    for b, m in boards.items():
        cur = root / "pcb" / m["design"] / "01_limits" / "current.json"
        row = rep.start(b, "exported_limits", "01_limits/current.json cad_constraints == the contract mapping")
        if not cur.is_file():
            rep.notes.append("%s: no 01_limits/current.json (not exported in this tree); compared against the "
                             "in-memory mapping of the contract" % m["design"])
            continue
        doc = _load(cur)
        rep.seen(row)
        blk, err = limits_contract.describes_block(doc)
        got_sha = ((blk or {}).get("contract") or {}).get("sha256")
        if err or got_sha != info["sha256"]:
            rep.bad(row, m["design"] + " contract sha256", "current.json was exported from another contract: re-run "
                    "`pcbsys limits --design %s`" % m["design"], exported_sha256=got_sha, contract_sha256=info["sha256"],
                    block_error=err)
        mapped_blk = json.loads(json.dumps(m["block"]))
        diff_keys = sorted(k for k in set(mapped_blk) | set(blk or {}) if k not in BLOCK_VOLATILE
                           and (blk or {}).get(k) != mapped_blk.get(k))
        row["block_keys_differing"] = diff_keys
        if doc.get("cad_constraints") != json.loads(json.dumps(m["cc"])) or diff_keys or \
                doc.get("transforms", {}).get("kicad") != m["kicad"]:
            rep.bad(row, m["design"], "current.json differs from the mapping of today's contract (stale export): "
                                      "re-run `pcbsys limits --design %s`" % m["design"])
    _check_stack_gap(rep, contract, list(brain_parts.values()), list(light_parts.values()))
    _check_cables(rep, contract, brain_parts, light_parts, fam)
    _check_mating(rep, contract, brain_parts, light_parts)
    _check_cable_rules(rep, contract)
    _check_bank(rep, contract, brain_parts, light_parts, boards["brain"]["cc"]["outline"]["polygon"])
    _check_zone_evidence(rep, fam, contract, brain_parts, light_parts)
    _classify(rep, contract, boards, {"brain": brain_parts, "light": light_parts})
    by_class = {k: sum(1 for x in rep.mismatches if x["class"] == k) for k in CLASSES}
    return {
        "kind": "cad_pcb_roundtrip", "family": family_rel, "by_class": by_class, "class_meaning": CLASS_MEANING,
        "skipped": rep.skipped,
        "contract": {"path": info["path"], "sha256": info["sha256"], "version": contract["contract_version"],
                     "status": contract["status"]},
        "fit_status": boards["brain"]["block"]["fit_status"],
        "designs": {b: m["design"] for b, m in boards.items()},
        "checks": rep.checks, "mismatches": rep.mismatches, "notes": rep.notes, "not_checked": NOT_CHECKED,
        "checks_executed": sum(1 for c in rep.checks if c["compared"] > 0),
        "checks_not_executed": sorted("%s %s" % (c["board"], c["id"]) for c in rep.checks if c["compared"] == 0),
        "pass": not rep.mismatches,
    }
