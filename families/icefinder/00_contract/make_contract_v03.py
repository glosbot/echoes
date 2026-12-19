"""Contract 0.4 generator (schema echoes.icefinder_v0.mechanical_interface/2) - called by make_contract.py (default mode).

Writes, deterministically (no timestamps):
  00_contract/mechanical_interface.json      contract v0.4 (two boards: brain + light, typed zones), schema mechanical_interface_v2.schema.json
  00_contract/mechanical_interface.sha256    its sidecar
  00_contract/cad_plan_v03.json              the plain-number plan the CAD code consumes (icefinder_v0_layout.load_plan_v03),
                                              bound to the contract by sha256

Inputs are read BY PATH from 00_contract/inputs/ (INPUTS below).  If an input is missing the generator says so loudly on
stderr and writes the section as {"pending": "<file>"} (no silent default); a provisional file may be named per input.
Re-running after the inputs change updates the contract without code changes.
"""
import glob
import hashlib
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FAMILY = os.path.dirname(HERE)
COMP = os.path.join(FAMILY, "01_components")
sys.path.insert(0, COMP)
import icefinder_v0_geom as G  # noqa: E402
import icefinder_v0_optics as OPX  # noqa: E402

OUT_JSON = os.path.join(HERE, "mechanical_interface.json")
OUT_SHA = os.path.join(HERE, "mechanical_interface.sha256")
OUT_PLAN = os.path.join(HERE, "cad_plan_v03.json")
SCHEMA_V2 = "mechanical_interface_v2.schema.json"
SCHEMA_ID = "echoes.icefinder_v0.mechanical_interface/2"
REF_PATH = os.path.join(HERE, "base_reference.json")
# every family module whose code computes contract values (the CAD coax routes come from icefinder_v0_mocks): their
# sha256 go into sources.generator, so a changed route rule changes the contract
GENERATOR_MODULES = ("icefinder_v0_optics.py", "icefinder_v0_mocks.py", "icefinder_v0_pcb_mocks.py", "icefinder_v0_geom.py",
                     "icefinder_v0_shapes.py", "icefinder_v0_fx.py")


def generator_modules_bound():
    """Every family module the generator has loaded must be in GENERATOR_MODULES (else its code is outside the identity)."""
    loaded = sorted(os.path.basename(m.__file__) for m in list(sys.modules.values())
                    if getattr(m, "__file__", None) and os.path.dirname(os.path.abspath(m.__file__)) == os.path.abspath(COMP))
    extra = [f for f in loaded if f not in GENERATOR_MODULES]
    if extra:
        raise SystemExit("family modules %s computed contract values but are not in GENERATOR_MODULES (sources.generator)" % extra)

INP = os.path.join(HERE, "inputs")      # every generator input lives here (data only), found relative to this file

# name -> (file under inputs/, provisional file or None, what).  An input that is missing is reported loudly on stderr and the
# section is written as {"pending": ...}; nothing is defaulted silently.
INPUTS = {
    "electrical": (os.path.join(INP, "electrical.json"), None, "connector pair + contact map"),
    "brain_outline": (os.path.join(INP, "brain_outline.json"), None, "brain outline + H1-H3 + J1 pegs"),
    "brain_placed": (os.path.join(INP, "brain_placed.json"), None,
                     "brain board KiCad placement read-back (canonical placement; the repack study is history/)"),
    "height_map": (os.path.join(INP, "height_map.json"), None, "height limits / tolerance chain / pack budget"),
    "light_zones": (os.path.join(INP, "light_zones.json"), None, "light outline + underside zones"),
    "control_poses": (os.path.join(INP, "control_poses.json"), None, "MODE / slide poses at Z 7.93"),
    "bulk_bank": (os.path.join(INP, "bulk_bank.json"), None, "light bulk capacitor bank"),
    "support_geometry": (os.path.join(INP, "support_geometry.json"), None, "shell / Lid support geometry"),
    "rf_reservations": (os.path.join(INP, "rf_reservations.json"), None, "antenna envelopes, NFC coil, sensor zones"),
    "controls_usb": (os.path.join(INP, "controls_usb.json"), None, "USB-C outward pose Ub"),
    "base_screw_iceberg": (os.path.join(INP, "base_lid_screw_iceberg.json"), None,
                          "base Lid screw counterbore / pilot + SEAT_3 iceberg loops read from the base STEP"),
    "light_placement": (os.path.join(INP, "light_placement.json"), None, "light board KiCad placement (U105 mic pose -> the shell mic pocket)"),
    "led_positions": (os.path.join(INP, "led_positions.json"), None,
                      "light board LED positions: ring ids 0..59, centre ids 60..77 (replaces the centre-ring estimates)"),
    "sourcing": (os.path.join(INP, "sourcing.json"), None, "standoffs / screws / coil / antennas"),
}


# design decision : brass heat-set inserts at the three stations, set flush with the boss top (brain side).
# The boss can only be ~d6.0: the brain underside courtyards are 4.0 / 3.3 / 3.21 from H1 / H2 / H3 (U1, J5, R25, R18, C4, U2).
# REJECTED: standard-type M2.5 insert (L 4.0, D1 4.6, hole 4.0, min wall 1.6 -> boss d7.8): the d7.8 boss hit U1 5.59 mm3, U2, R18, J5,
# C5 ... in an earlier build.  CHOSEN: slim M2.5 x 4.0 knurled insert OD 3.55, listed hole d3.10 -> boss d6.0,
# wall 1.23 (>= the 1.2 rule); [confirm OD / hole with the seller drawing before ordering]
STATION_INSERT = {"part": "M2.5 x 4.0 brass knurled heat-set insert, OD 3.55 (slim type)",
                  "maker_spec": {"L": 4.0, "OD": 3.55, "hole": 3.10, "src": "supplier listing (search); confirm with the seller drawing"},
                  "rejected": "standard-type M2.5 insert (D1 4.6, hole 4.0, wall 1.6 -> boss d7.8): collides with brain underside parts",
                  "L": 4.0, "od": 3.55, "hole_d": 3.1, "hole_depth": 4.5, "min_wall": 1.2, "boss_d": 6.0,
                  "set": "flush with the Lid boss top (Z = brain bottom) from the brain-board side; 0.5 hole depth below the insert for "
                         "displaced melt; no through hole (Lid face Z -4.10, rear skin below)"}
# design decision : mock appearances so Fusion and the renders agree.  Family rules kept: focus markers green,
# mockups orange, drawer-fill purple, spring grey are NOT reused.
COLOURS = {"MOCK_COAX_WIFI": [30, 110, 235], "MOCK_ANT_WIFI_FLEX": [30, 110, 235],
           "MOCK_COAX_GNSS": [225, 40, 175], "MOCK_ANT_GNSS_FLEX": [225, 40, 175],
           "MOCK_NFC_COIL_146236": [235, 190, 25], "MOCK_PACK_LIPO_1000": [215, 30, 30],
           "MOCK_INSERT_M25_": [205, 160, 60]}
COLOUR_NAMES = {"MOCK_COAX_WIFI": "Wi-Fi blue", "MOCK_ANT_WIFI_FLEX": "Wi-Fi blue", "MOCK_COAX_GNSS": "GNSS magenta",
                "MOCK_ANT_GNSS_FLEX": "GNSS magenta", "MOCK_NFC_COIL_146236": "NFC gold", "MOCK_PACK_LIPO_1000": "battery red",
                "MOCK_INSERT_M25_": "brass"}


def sha_file(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def rel(p):
    """Path relative to the family folder (never an absolute path: the contract must hash the same on every machine)."""
    p = os.path.abspath(p)
    return os.path.relpath(p, FAMILY).replace("\\", "/")


def resolve():
    """-> {name: {"path", "status", "sha256", "final"}}; loud on stderr for every non-final input."""
    out = {}
    for name, (final, prov, what) in sorted(INPUTS.items()):
        hits = sorted(glob.glob(final)) if "*" in final else ([final] if os.path.isfile(final) else [])
        if len(hits) > 1:
            raise SystemExit("contract 0.3: %d files match %s - ambiguous input %s" % (len(hits), final, name))
        if hits:
            out[name] = {"path": rel(hits[0]), "abs": hits[0], "status": "final", "sha256": sha_file(hits[0]), "what": what}
            continue
        if prov and os.path.isfile(prov):
            sys.stderr.write("CONTRACT 0.3 INPUT MISSING: %s (%s) -> PROVISIONAL %s\n" % (rel(final), name, prov))
            out[name] = {"path": rel(prov), "abs": prov, "status": "provisional:" + rel(prov), "sha256": sha_file(prov),
                         "pending": "pending:" + rel(final), "what": what}
        else:
            sys.stderr.write("CONTRACT 0.3 INPUT MISSING: %s (%s) -> section pending\n" % (rel(final), name))
            out[name] = {"path": None, "abs": None, "status": "pending", "sha256": None, "pending": "pending:" + rel(final), "what": what}
    return out


def load(inp, name):
    a = inp[name]["abs"]
    if a is None:
        return None
    with open(a, encoding="utf-8") as f:
        return json.load(f)


def V(v, p, src=None, tol=None, note=None):
    d = {"v": v, "p": p}
    for k, x in (("src", src), ("tol", tol), ("note", note)):
        if x is not None:
            d[k] = x
    return d


def r4(x):
    return G.rnd(x, 4)


def poly4(pts):
    return [[round(float(a), 4), round(float(b), 4)] for a, b in pts]


def dt2xy_poly(pts):
    return [G.dt2xy(q[0], q[1]) for q in pts]


def ring(pts):
    out = []
    for q in pts:
        q = (float(q[0]), float(q[1]))
        if not out or math.hypot(q[0] - out[-1][0], q[1] - out[-1][1]) > 1e-6:
            out.append(q)
    if len(out) > 2 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1e-6:
        out.pop()
    return out


def simplify(pts, tol):
    import icefinder_v0_pcb_mocks as PM
    return PM.simplify([list(q) for q in pts], tol)


def pending_section(inp, *names):
    miss = [inp[n]["pending"] for n in names if inp[n]["status"] == "pending"]
    return {"pending": miss[0]} if miss else None


def status_of(inp, *names):
    st = [inp[n]["status"] for n in names]
    if all(s == "final" for s in st):
        return "final"
    return "; ".join(s for s in st if s != "final")


# ------------------------------------------------------------------------------------------------ geometry from the inputs
def light_ring(zones):
    """The light board outline source ring (CAD xy, CCW), unsimplified."""
    pts = ring(dt2xy_poly(zones["light_outline_dt"]))
    if G.area(pts) < 0:
        pts = pts[::-1]
    return pts


def light_outline(zones):
    """Light board outline (CAD xy, CCW) from the mechanical zone map: d63 core + MODE / slide tabs, simplified 0.01."""
    return simplify(light_ring(zones), 0.01)


def _seg_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    u = 0.0 if L2 < 1e-24 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - a[0] - u * dx, p[1] - a[1] - u * dy)


def _ring_dist(p, poly):
    return min(_seg_dist(p, poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly)))


def outline_simplification(src_ring, tol, source):
    """How outline_xy was made from its source ring, with the measured error (the roundtrip tolerance is derived from it)."""
    s = simplify(src_ring, tol)
    q = poly4(s)
    dev = max(max(_ring_dist(p, q) for p in src_ring), max(_ring_dist(p, src_ring) for p in q))
    per = sum(math.hypot(src_ring[i][0] - src_ring[i - 1][0], src_ring[i][1] - src_ring[i - 1][1]) for i in range(len(src_ring)))
    return {"source": source, "method": "Douglas-Peucker on the closed ring, then 4-decimal rounding", "tolerance_mm": tol,
            "source_vertices": len(src_ring), "vertices": len(q), "max_deviation_mm": round(dev, 6),
            "source_area_mm2": round(G.area(src_ring), 4), "area_mm2": round(G.area(q), 4),
            "source_perimeter_mm": round(per, 4),
            "area_tolerance_mm2": round(per * dev, 4),
            "area_tolerance_rule": "perimeter x max_deviation (every boundary point moves at most max_deviation)"}


BANK_ZONE = "bulk_bank_T520B_electrical_rule"


def bank_rule_row(z, src):
    """The bank rule zone with its own data (the generic copy kept only polygons_xy rows and dropped it)."""
    import re
    m = re.search(r"<=\s*~?\s*([\d.]+)\s*mm from (J\d+)", z["rule"])
    a = re.search(r"allowed\s*>=\s*([\d.]+)", z["rule"])
    if not m or not a:
        raise SystemExit("light_zones %s: rule text has no '<= ~N mm from J..' / 'allowed >= N': %r" % (BANK_ZONE, z["rule"]))
    polys = [poly4(ring(dt2xy_poly(ring(p)))) for p in z["zone_polygons_dt"]]
    ob = re.search(r"over the (\w+) only", z["rule"])
    if not ob:
        raise SystemExit("light_zones %s: rule text has no 'over the <board> only'" % BANK_ZONE)
    return {"rule": z["rule"], "required_available_height_mm": float(a.group(1)), "rule_reach_mm": float(m.group(1)),
            "over_board": ob.group(1),
            "reach_from": m.group(2), "study_reach_mm": float(z["reach_mm"]), "zone_area_mm2": z["zone_area_mm2"],
            "search_area_polygons_xy": polys, "study_caps": [c["ref"].split()[0] for c in z["caps"]],
            "study_result": z.get("result"), "src": "%s zones.%s (numbers read from its rule text and fields)" % (src, BANK_ZONE)}


def _grid_area(poly, clip, step=0.05):
    """Area of poly inside clip by a step grid (cross-check of derived polygons against stated areas)."""
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    n = 0
    y = min(ys) + step / 2
    while y < max(ys):
        x = min(xs) + step / 2
        while x < max(xs):
            if G.point_in_poly((x, y), poly) and G.point_in_poly((x, y), clip):
                n += 1
            x += step
        y += step
    return n * step * step


def _check_area(name, got, stated, rel=0.01):
    if abs(got - stated) > rel * stated:
        raise SystemExit("typed zone %s: derived area %.1f mm2 != stated %.1f mm2 (> %.0f %%)" % (name, got, stated, rel * 100))


def resolve_path(ctx, path):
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


def eval_terms(ctx, terms):
    tot = 0.0
    for t in terms:
        coef, path = t[0], t[1]
        agg = t[2] if len(t) > 2 else None
        raw = resolve_path(ctx, path)
        vals = [float(y) for x in raw for y in (x if isinstance(x, list) and agg else [x])]
        if agg is None:
            if len(vals) != 1:
                raise SystemExit("term %s gives %d values, no aggregate" % (path, len(vals)))
            x = vals[0]
        else:
            x = {"max": max, "min": min, "maxabs": lambda q: max(abs(a) for a in q), "minabs": lambda q: min(abs(a) for a in q)}[agg](vals)
        tot += coef * x
    return tot


# ---- body exceptions: swept volumes vs receiving solids (boxes in the frame rotated to the part's ray: R along the ray,
# s across it, z up; a translation of a box along one axis sweeps a box, so a slide / push travel is exact).
# The round trip (pcbsys adapters/icefinder_roundtrip.py) rebuilds the same boxes from edge_parts with its own code.
# recognised receptacle footprints per mounting datum: sha256[:16] of the exact placed footprint identifier (an exact
# match, never a substring test; an unrecognised footprint stops the generator)
RECEPTACLE_FOOTPRINTS = {"board_face": ("c45cdf74bf07d3e5",), "module_face": ("c416180a769a5cfa",)}
WALL_S_MM = 3.0        # modelled wall width beside a window / pocket and crown / roof thickness (only its inner faces matter)
SWEPT_MIN = {          # (moving, solid kind) -> (minimum clearance, its source); "*" = any moving part
    ("*", "wall"): (0.30, "window / pocket side per side >= 0.30 (plan gates 'tab to window per side', 'USB receptacle half < pocket narrow half - 0.3')"),
    ("*", "crown"): (0.30, "window crown over the actuator top >= 0.30 (support_geometry window rule)"),
    ("board_tab", "crown"): (0.50, "plan gate 'window crown above the light top >= 0.5' (anti-lift stop over the tab)"),
    ("*", "lid_block"): (0.40, "plan gate 'block top below the switch body >= 0.4' (applied to every moving part over the block)"),
    ("*", "post"): (0.10, "plan gate 'post behind the body = 0.10'"),
    ("board_tab", "post"): (0.30, "plan gate 'post top under the light underside >= 0.3'"),
    ("*", "cheek"): (0.0, "no lateral cheek clearance rule is published: contact is the limit"),
    ("board_tab", "cheek"): (0.30, "support tops under the light underside >= 0.3 (as the post)"),
    ("*", "roof"): (0.0, "receptacle top below the pocket roof"),
    ("*", "skin"): (None, "edge_parts.usb_c.pull_stop_gap: the mouth stays this far behind the skin"),
    ("*", "shelf"): (0.0, "receptacle above the USB Lid shelf"),
}


def box_sep(a, b):
    """Clearance between two boxes {"R","s","z"}: Euclidean gap when apart, minus the smallest penetration when they overlap."""
    g = [max(a[k][0] - b[k][1], b[k][0] - a[k][1]) for k in ("R", "s", "z")]
    if all(x < 0 for x in g):
        return max(g)
    return math.sqrt(sum(max(x, 0.0) ** 2 for x in g))


def swept_model(kind, e, light_z, rb, ro):
    """-> (moving boxes, solid boxes) for kind usb_c / mode / slide from edge_parts values e (v dicts)."""
    W = WALL_S_MM

    def box(name, R, s, z, src, k=None):
        d = {"name": name, "R": [r4(R[0]), r4(R[1])], "s": [r4(s[0]), r4(s[1])], "z": [r4(z[0]), r4(z[1])], "src": src}
        if k:
            d["kind"] = k
        return d
    if kind == "usb_c":
        u = e["usb_c"]
        pk, ap, sh = u["pocket"], u["aperture"], u["lid_shelf"]
        hw, hn, zt = pk["half_wide"], pk["half_narrow"], pk["z"][1] + W
        mv = [box("receptacle", u["receptacle_R"], [-u["receptacle_w"] / 2, u["receptacle_w"] / 2], u["receptacle_z"],
                  "edge_parts.usb_c receptacle_R / receptacle_w / receptacle_z")]
        so = []
        for sg, nm in ((-1, "neg"), (1, "pos")):
            so.append(box("pocket_wide_" + nm, [math.sqrt(rb ** 2 - (hw + W) ** 2), pk["wide_to_t"]], sorted([sg * hw, sg * (hw + W)]),
                          pk["z"], "edge_parts.usb_c.pocket half_wide to wide_to_t", "wall"))
            so.append(box("pocket_narrow_" + nm, [pk["wide_to_t"], pk["narrow_to_t"]], sorted([sg * hn, sg * (hn + W)]), pk["z"],
                          "edge_parts.usb_c.pocket half_narrow wide_to_t..narrow_to_t", "wall"))
            so.append(box("skin_side_" + nm, u["skin_R"], sorted([sg * ap["w"] / 2, sg * hw]), ap["z"],
                          "edge_parts.usb_c skin_R beside the aperture (w %s)" % ap["w"], "skin"))
        so.append(box("pocket_roof", [math.sqrt(rb ** 2 - hw ** 2), pk["narrow_to_t"]], [-hw, hw], [pk["z"][1], zt],
                      "edge_parts.usb_c.pocket.z[1]", "roof"))
        so.append(box("skin_below", u["skin_R"], [-hw, hw], [pk["z"][0], ap["z"][0]], "edge_parts.usb_c skin_R below aperture.z[0]", "skin"))
        so.append(box("skin_above", u["skin_R"], [-hw, hw], [ap["z"][1], zt], "edge_parts.usb_c skin_R above aperture.z[1]", "skin"))
        so.append(box("lid_shelf", sh["t"], [-sh["half"], sh["half"]], [pk["z"][0], sh["top_z"]], "edge_parts.usb_c.lid_shelf", "shelf"))
        return mv, so
    c, w, sp = e[kind], e["windows"][kind], e["supports"][kind]
    k = c["knob"]
    pos = k.get("pos", [0.0])
    push = "pos" not in k
    h, z0, zc = w["half"], w["z"][0], w["z"][1]
    mv = [box("body", c["body_R"], [-k["body_s_half"], k["body_s_half"]], c["body_z"], "edge_parts.%s body_R / knob.body_s_half / body_z" % kind),
          box("actuator", [k["R"][0] - (k["travel"] if push else 0.0), k["R"][1]], [min(pos) - k["w"] / 2, max(pos) + k["w"] / 2], k["z"],
              "edge_parts.%s.knob R%s / w / z, swept over %s" % (kind, " - travel (radial push)" if push else "", "the push travel" if push else "knob.pos %s" % pos)),
          box("board_tab", [0.0, c["tab_edge_R"]], [-c["tab_half"], c["tab_half"]], light_z, "edge_parts.%s tab_edge_R / tab_half, boards.light.z" % kind)]
    so = [box("lid_block", sp["block_R"], [-sp["block_s_half"], sp["block_s_half"]], [z0, sp["block_top_z"]],
              "edge_parts.supports.%s block_R / block_s_half / block_top_z" % kind, "lid_block")]
    for i, q in enumerate(sp["post"]):
        so.append(box("post_%d" % i, q["R"], [-sp["post_s_half"], sp["post_s_half"]], q["z"],
                      "edge_parts.supports.%s.post[%d] (a chamfer only removes material: box is conservative)" % (kind, i), "post"))
    for i, cs in enumerate(sp.get("cheeks", {}).get("s", [])):
        so.append(box("cheek_%d" % i, sp["cheeks"]["R"], cs, sp["cheeks"]["z"], "edge_parts.supports.%s.cheeks[%d]" % (kind, i), "cheek"))
    for sg, nm in ((-1, "neg"), (1, "pos")):
        so.append(box("wall_" + nm, [math.sqrt(rb ** 2 - (h + W) ** 2), ro], sorted([sg * h, sg * (h + W)]), [z0, zc + W],
                      "shell wall beside edge_parts.windows.%s.half (bore %s .. OD %s)" % (kind, rb, ro), "wall"))
    so.append(box("crown", [math.sqrt(rb ** 2 - h ** 2), ro], [-h, h], [zc, zc + W], "edge_parts.windows.%s.z[1] (crown)" % kind, "crown"))
    return mv, so


def swept_min(moving, kind, e):
    m, src = SWEPT_MIN.get((moving, kind)) or SWEPT_MIN[("*", kind)]
    if m is None:
        m = e["usb_c"]["pull_stop_gap"]
    return m, src


def swept_section(kind, e, light_z, rb, ro):
    mv, so = swept_model(kind, e, light_z, rb, ro)
    cl = []
    for a in mv:
        for b in so:
            m, src = swept_min(a["name"], b["kind"], e)
            cl.append({"moving": a["name"], "solid": b["name"], "min_mm": m, "value_mm": r4(box_sep(a, b)), "min_src": src})
    return {"frame": "boxes in the frame rotated to the part ray: R along it, s across, z up (mm); travel swept",
            "moving": mv, "solids": so, "clearances": cl}


def outside_bore(poly, rb, step=0.02, arc_step_deg=0.25):
    """poly minus the disc of radius rb (poly convex, the circle crossing its boundary twice): the boundary outside the
    disc, closed along the circle between the two crossings (the short way)."""
    n = len(poly)
    pts = []
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        k = max(1, int(math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / step)))
        pts += [(a[0] + (b[0] - a[0]) * j / k, a[1] + (b[1] - a[1]) * j / k) for j in range(k)]
    inside = [math.hypot(*q) < rb for q in pts]
    if all(inside) or not any(inside):
        raise SystemExit("outside_bore: the circle R %s does not cross the polygon boundary" % rb)
    s0 = next(i for i in range(len(pts)) if not inside[i] and inside[i - 1])     # start just after an exit from the disc
    out, enter = [], None

    def cross(a, b):
        lo_, hi_ = 0.0, 1.0
        for _ in range(60):
            m = (lo_ + hi_) / 2
            q = (a[0] + m * (b[0] - a[0]), a[1] + m * (b[1] - a[1]))
            if (math.hypot(*q) < rb) == (math.hypot(*a) < rb):
                lo_ = m
            else:
                hi_ = m
        q = (a[0] + hi_ * (b[0] - a[0]), a[1] + hi_ * (b[1] - a[1]))
        r = math.hypot(*q)
        return (q[0] * rb / r, q[1] * rb / r)
    out.append(cross(pts[s0 - 1], pts[s0]))
    crossings = 0
    for j in range(len(pts)):
        i, nx = (s0 + j) % len(pts), (s0 + j + 1) % len(pts)
        if not inside[i]:
            out.append(pts[i])
            if inside[nx]:
                enter = cross(pts[i], pts[nx])
                out.append(enter)
                crossings += 1
        elif not inside[nx]:
            ex = cross(pts[i], pts[nx])
            a0, a1 = math.atan2(enter[1], enter[0]), math.atan2(ex[1], ex[0])
            d = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
            k = max(1, int(abs(math.degrees(d)) / arc_step_deg))
            out += [(rb * math.cos(a0 + d * t / k), rb * math.sin(a0 + d * t / k)) for t in range(1, k)]
            if j != len(pts) - 1:
                out.append(ex)
    if crossings != 1:
        raise SystemExit("outside_bore: %d entries into the disc, expected 1" % crossings)
    return ring(out)


def _clip_start(pts, poly):
    """Drop the part of the polyline that lies inside poly at its start (the cable inside its own connector)."""
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        if G.point_in_poly((b[0], b[1]), poly):
            continue
        lo_, hi_ = 0.0, 1.0
        for _ in range(60):
            m = (lo_ + hi_) / 2
            q = [a[k] + m * (b[k] - a[k]) for k in range(3)]
            if G.point_in_poly((q[0], q[1]), poly):
                lo_ = m
            else:
                hi_ = m
        q = [a[k] + hi_ * (b[k] - a[k]) for k in range(3)]
        return [q] + pts[i + 1:]
    raise SystemExit("cable path never leaves its terminating courtyard")


def cable_height_zones(cid, pts, d, term, boards, hm, lo, poly_zone, solder, clr):
    """Height zones on the board faces the cable runs along: per straight segment a strip (cable radius + clearance either
    side, no end extension at the connector) where the face may carry parts only up to the cable surface - solder -
    clearance, against the worst-case face Z (tuned chain).  Only zones stricter than the bare face are written."""
    r = d / 2.0
    tun = hm["chains"]["tuned"]
    faces = [("brain", "top", boards["brain"]["z"]["v"][1], tun["brain_top"][2], +1),
             ("light", "bottom", boards["light"]["z"]["v"][0], tun["light_underside"][0], -1)]
    S = tun["standoff_gap_S"][0]
    bare = S - solder - clr
    path = _clip_start(pts, [tuple(q) for q in term["courtyard_xy"]])
    for board, side, z_nom, z_worst, sgn in faces:
        strips, worst = [], None
        for i in range(len(path) - 1):
            a, b = path[i], path[i + 1]
            zlo, zhi = min(a[2], b[2]) - r, max(a[2], b[2]) + r
            if sgn > 0 and zlo > z_nom and zlo - z_worst < bare + clr:
                h = zlo - z_worst - solder - clr
            elif sgn < 0 and zhi < z_nom and z_worst - zhi < bare + clr:
                h = z_worst - zhi - solder - clr
            else:
                continue
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            if L < 1e-6:
                continue
            ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
            w = r + clr
            e0 = 0.0 if i == 0 else w
            p0 = (a[0] - ux * e0, a[1] - uy * e0)
            p1 = (b[0] + ux * w, b[1] + uy * w)
            strips.append(([(p0[0] - uy * w, p0[1] + ux * w), (p0[0] + uy * w, p0[1] - ux * w),
                            (p1[0] + uy * w, p1[1] - ux * w), (p1[0] - uy * w, p1[1] + ux * w)], h))
            worst = h if worst is None else min(worst, h)
        if strips:
            if worst < 0:
                raise SystemExit("%s: cable leaves no height on the %s %s face (%s)" % (cid, board, side, worst))
            poly_zone("%s_%s_%s" % (cid, board.upper(), side.upper()), side, [q for q, _ in strips], round(worst, 4), "worst_case",
                      {"polygon": "typed_zones %s path_xyz segments in front of the %s %s face, half width r %s + clearance %s, clipped at %s"
                                  % (cid, board, side, r, clr, term["ref"]),
                       "max_height_mm": "cable surface vs the worst-case %s %s face Z %s - solder %s - clearance %s (smallest over the strips)"
                                        % (board, side, z_worst, solder, clr)},
                      {"applies_beside": term["ref"]}, board=board)


def typed_zones(inp, R, lz, lp, bp, hm, src_doc, res, edge, pack, inter, boards, Z_LU, Z_LT):
    """Typed zones (contract 0.4): every number derived from a bound input, its source recorded.  Kinds:
    height_limit (polygon + max component height on one board side), placement_candidate (bank rule), cable_sweep
    (3D centreline + diameter + the part it terminates at), solid_exclusion (round keep-out), body_exception (parts the
    CAD mocks build from the real body, with the receiving feature and the clearance numbers that prove it)."""
    import re
    out = []
    solder, clr = 0.05, 0.10
    if "solder 0.05" not in hm["allowed_height_rule"] or "0.10 clearance" not in hm["allowed_height_rule"]:
        raise SystemExit("height_map allowed_height_rule no longer states solder 0.05 / 0.10 clearance")
    lt = hm["chains"]["tuned"]["light_top"]
    dz_hi = lt[2] - lt[1]
    lo = [tuple(q) for q in boards["light"]["outline_xy"]["v"]]
    regs = {r["what"]: r for r in hm["region_clearances"] if "what" in r}

    def poly_zone(zid, side, polys, h, basis, derives, extra=None, board="light", prec="specific"):
        z = {"id": zid, "kind": "height_limit", "board": board, "side": side, "precedence": prec,
             "geometry": {"type": "multipolygon_xy", "polygons": [poly4(p) for p in polys]},
             "max_height_mm": round(h, 4), "basis": basis, "includes_solder_mm": solder, "includes_clearance_mm": clr,
             "derives_from": derives}
        z.update(extra or {})
        out.append(z)

    # light underside over the pack (+ platform allowance)
    pk, body = pack["pose"]["v"], pack["body"]["v"]
    allow = pack["platform"]["v"]["allowance_per_side"]
    row = regs["light underside over the pack (+0.5)"]
    pp = G.rect(pk["center_xy"][0], pk["center_xy"][1], body[0] + 2 * allow, body[1] + 2 * allow, pk["rot_deg"])
    _check_area("LIGHT_UNDER_PACK", _grid_area(pp, lo), row["area_mm2"])
    poly_zone("LIGHT_UNDER_PACK", "bottom", [pp], row["allowed_height_worst"], "worst_case",
              {"polygon": "pack.pose + pack.body + pack.platform.allowance_per_side %s" % allow,
               "max_height_mm": "%s region_clearances %r" % (inp["height_map"]["path"], row["what"]),
               "area_check_mm2": [round(_grid_area(pp, lo), 1), row["area_mm2"]]})
    # light underside over the drawer sweep
    cav = R["drawer"]["cavity"]["value"]
    dp = G.dt_box(cav["d"][0], cav["d"][1], cav["t"][0], cav["t"][1])
    row = regs["light underside over the drawer sweep"]
    _check_area("LIGHT_UNDER_DRAWER", _grid_area(dp, lo), row["area_mm2"])
    poly_zone("LIGHT_UNDER_DRAWER", "bottom", [dp], row["allowed_height_worst"], "worst_case",
              {"polygon": "base_reference.json drawer.cavity d %s t %s (%s)" % (cav["d"], cav["t"], R["drawer"]["cavity"]["src"]),
               "max_height_mm": "%s region_clearances %r" % (inp["height_map"]["path"], row["what"]),
               "area_check_mm2": [round(_grid_area(dp, lo), 1), row["area_mm2"]]})
    # the USB row is the opposing J1 body: no zone, cross-checked here so the region row stays explained
    j1 = [p for p in bp["parts"] if p["ref"] == "J1"][0]
    row = regs["light underside over the USB receptacle"]
    s_min = hm["chains"]["tuned"]["standoff_gap_S"][0]
    if abs(s_min - j1["height_mm"] - 2 * solder - clr - row["allowed_height_worst"]) > 1e-6:
        raise SystemExit("USB region row %s != S_min - J1 height - 0.20" % row["allowed_height_worst"])
    _check_area("USB(J1)", _grid_area(j1["courtyard_xy"], lo), row["area_mm2"], rel=0.02)
    # light top: the two control windows (shell crown) and the mic pocket that relieves it
    for part, wk in (("mode", "mode"), ("slide", "slide")):
        w = edge["supports"]["v"]["windows"][wk]
        crown = w["Z"][1]
        raw = crown - clr - solder - dz_hi - Z_LT
        poly_zone("LIGHT_TOP_WINDOW_%s" % part.upper(), "top",
                  [G.rs_box(w["theta"], w["R"][0], w["R"][1], w["s"][0], w["s"][1])], max(0.0, raw), "worst_case",
                  {"polygon": "edge_parts.supports.windows.%s theta %s R %s s %s (shell material above the light top)" % (wk, w["theta"], w["R"], w["s"]),
                   "max_height_mm": "crown Z %s - clearance %s - solder %s - light top worst-high rise %s - light top %s = %.4f%s"
                                    % (crown, clr, solder, round(dz_hi, 4), Z_LT, raw, " (clamped to 0)" if raw < 0 else "")},
                  {"obstacle_z": crown})
    mp = edge["mic_pocket"]["v"]
    raw = mp["pocket_z"][1] - clr - solder - dz_hi - Z_LT
    rb = R["shell"]["r_bore"]["value"]
    poly_zone("LIGHT_TOP_MIC_POCKET", "top", [outside_bore(mp["pocket_poly_xy"], rb)], max(0.0, raw), "worst_case",
              {"polygon": "edge_parts.mic_pocket.pocket_poly_xy outside the shell bore R %s (inside the bore there is no shell "
                          "above the light top, the diffuser zone applies)" % rb, "max_height_mm": "pocket ceiling Z %s - %s - %s - %s - %s = %.4f"
               % (mp["pocket_z"][1], clr, solder, round(dz_hi, 4), Z_LT, raw)},
              {"obstacle_z": mp["pocket_z"][1], "overrides": ["LIGHT_TOP_WINDOW_SLIDE", "LIGHT_TOP_WINDOW_MODE"],
               "override_why": "the pocket is cut into the window crown / bore (edge_parts.mic_pocket note)"}, prec="override")
    # light top elsewhere: under the diffuser (worst-low film vs worst-high light top)
    film = OPX.optics_numbers()["boss_z"][0]       # = optics.diffuser z_worst[0] (worst-low)
    raw = film - clr - solder - lt[2]
    poly_zone("LIGHT_TOP_UNDER_DIFFUSER", "top", [lo], raw, "worst_case",
              {"polygon": "boards.light.outline_xy", "max_height_mm": "diffuser underside Z %s - %s - %s - light top worst-high %s = %.4f"
               % (film, clr, solder, lt[2], raw)}, {"obstacle_z": film}, prec="bare")
    # the stack: each board side faces the other board's placed parts (canonical read-backs), the bare board elsewhere
    S = hm["chains"]["tuned"]["standoff_gap_S"][0]
    budget = S - 2 * solder - clr
    bare = S - solder - clr
    pair = inter["pair"]["v"]
    span = {"H1", "H2", "H3"}
    bo_xy = [tuple(q) for q in boards["brain"]["outline_xy"]["v"]]
    for (fb, fside, ob, oside, oparts, mate_ref, mate_h, outline_b, tag) in (
            ("light", "bottom", "brain", "top", bp["parts"], pair["brain"]["ref"], pair["light"]["housing_h"], bo_xy, "LIGHT_OVER_BRAIN"),
            ("brain", "top", "light", "bottom", lp["parts"], pair["light"]["ref"], pair["brain"]["housing_h"], lo, "BRAIN_UNDER_LIGHT")):
        groups = {}
        for q in oparts:
            if q["side"] != oside or q.get("dnp") or q["ref"] in span:
                continue
            if q["ref"] == mate_ref:
                poly_zone("%s_%s_MATE" % (tag, q["ref"]), fside, [q["courtyard_xy"]], mate_h, "worst_case",
                          {"polygon": "%s courtyard (%s)" % (q["ref"], inp["brain_placed" if ob == "brain" else "light_placement"]["path"]),
                           "max_height_mm": "interconnect.pair mating half housing_h %s (the two halves nest by design, mated height 4.0)" % mate_h},
                          {"applies_to_ref": pair["light" if fb == "light" else "brain"]["ref"]}, board=fb, prec="scoped")
            groups.setdefault(round(budget - q["height_mm"], 4), []).append(q)
        for h_, qs in sorted(groups.items()):
            if h_ < 0:
                raise SystemExit("opposing %s part(s) %s leave no height (%s)" % (ob, [q["ref"] for q in qs], h_))
            poly_zone("%s_PARTS_%03d" % (tag, int(round(h_ * 100))), fside, [q["courtyard_xy"] for q in qs], h_, "worst_case",
                      {"polygon": "courtyards of the populated %s %s parts %s (%s)" % (ob, oside, [q["ref"] for q in qs],
                                                                                        inp["brain_placed" if ob == "brain" else "light_placement"]["path"]),
                       "max_height_mm": "S_min %s - 2 x solder %s - clearance %s - opposing part height %s" % (S, solder, clr, qs[0]["height_mm"])},
                      board=fb)
        poly_zone("%s_BARE" % tag, fside, [outline_b], bare, "worst_case",
                  {"polygon": "boards.%s.outline_xy (bare %s %s face)" % (ob, ob, oside),
                   "max_height_mm": "S_min %s - solder %s - clearance %s" % (S, solder, clr)}, board=fb, prec="bare")
    # the study's allowed-height raster (allowed_height.npy) is not in the repository, and its only polygon with a number
    # (bulk_capacitor_zone_h1.9) is superseded in the source: not used as height evidence. Outside the brain the light
    # underside takes the fallback below, and parts above it are reported with the missing datum.
    # where no receiving geometry is published the face is UNRESOLVED: no allowance is invented (an earlier contract
    # used the smallest published allowance there, which bounds nothing). max_height_mm is the independently established
    # bound when the data has one, else 0; the round trip lists every populated part there (grouped by zone).
    def unresolved(zid, board, side, polys, bound, bound_src, missing):
        poly_zone(zid, side, polys, bound if bound is not None else 0.0, "worst_case",
                  {"polygon": "boards.%s.outline_xy" % board, "max_height_mm": bound_src},
                  {"established_bound_mm": bound, "bound_src": bound_src, "missing_datum": missing}, board=board, prec="unresolved")
    unresolved("LIGHT_BOTTOM_UNPUBLISHED", "light", "bottom", [lo], None,
               "no bound: no obstacle and no clearance below this part of the light underside is published",
               "the obstacle below the light underside outside the published regions (the study's allowed-height raster "
               "allowed_height.npy is not in the repository)")
    unresolved("BRAIN_TOP_UNPUBLISHED", "brain", "top", [bo_xy], None,
               "no bound: no obstacle above this part of the brain top is published",
               "the obstacle above the brain top outside the light outline")
    # brain underside: the Lid is carved under each bottom part (supports.lid_deletions rule)
    kd = edge["supports"]["v"]["lid_deletions"]["keep_out"]
    terms = dict((w, float(n)) for n, w in re.findall(r"([\d.]+)\s+(solder|clearance|print)", kd["rule"]))
    if set(terms) != {"solder", "clearance", "print"}:
        raise SystemExit("lid_deletions.keep_out.rule %r: solder / clearance / print terms not found" % kd["rule"])
    zb_b = boards["brain"]["z"]["v"][0]
    tsum = round(sum(terms.values()), 4)
    bpp = {p["ref"]: p for p in bp["parts"]}
    local = []
    for ref_, lid_top in sorted(kd["per_part_max_lid_top_Z"].items()):
        q = bpp.get(ref_)
        if q is None or q["side"] != "bottom":
            raise SystemExit("lid_deletions per_part_max_lid_top_Z %s: not a bottom part of brain_placed.json" % ref_)
        h_ = round(zb_b - lid_top - tsum, 4)
        local.append(h_)
        poly_zone("BRAIN_BOTTOM_LID_%s" % ref_, "bottom", [q["courtyard_xy"]], h_, "nominal",
                  {"polygon": "%s courtyard (%s): the Lid top published for this part only" % (ref_, inp["brain_placed"]["path"]),
                   "max_height_mm": "brain bottom %s - Lid top %s (supports.lid_deletions.keep_out.per_part_max_lid_top_Z.%s) - %s (rule terms %s)"
                   % (zb_b, lid_top, ref_, tsum, terms)}, board="brain")
    mb = re.search(r"bare board:\s*<=\s*([\d.]+)", kd["rule"])
    if not mb:
        raise SystemExit("lid_deletions.keep_out.rule %r: no 'bare board: <= Z'" % kd["rule"])
    gap = round(zb_b - float(mb.group(1)), 4)
    unresolved("BRAIN_BOTTOM_UNPUBLISHED", "brain", "bottom", [bo_xy], round(max(0.0, gap - tsum), 4),
               "bare-board Lid limit Z %s (supports.lid_deletions.keep_out.rule) is %s below the brain bottom %s, less the rule "
               "terms %s for a part (%s): %s guaranteed" % (mb.group(1), gap, zb_b, tsum, terms, round(max(0.0, gap - tsum), 4)),
               "the Lid top under these parts (per_part_max_lid_top_Z publishes %s only; the rule '<= 2.33 - h - %s' is a "
               "requirement on the Lid, not its geometry)" % (sorted(kd["per_part_max_lid_top_Z"]), tsum))
    # bank rule: candidate area + the placed caps it reserves
    bz = res["light_zones"][BANK_ZONE]
    lpp = {p["ref"]: p for p in lp["parts"]}
    caps = []
    for ref in bz["study_caps"]:
        p = lpp.get(ref)
        if p is None:
            raise SystemExit("bank cap %s not in light_placement.json" % ref)
        caps.append({"ref": ref, "populated": not p.get("dnp"), "courtyard_xy": poly4(p["courtyard_xy"]),
                     "courtyard_dt": [[round(a, 4), round(b, 4)] for a, b in p["courtyard_dt"]],
                     "height_mm": p["height_mm"], "z": p["z_range"], "side": p["side"]})
    out.append({"id": "BANK", "kind": "placement_candidate", "board": "light", "side": "bottom",
                "geometry": {"type": "multipolygon_xy", "polygons": bz["search_area_polygons_xy"]},
                "required_available_height_mm": bz["required_available_height_mm"],
                "rule_reach_mm": bz["rule_reach_mm"], "study_reach_mm": bz["study_reach_mm"], "reach_from": bz["reach_from"],
                "over_board": bz["over_board"],
                "reserves": caps, "reserve_rule": "required_available_height_mm applies over every reserved courtyard (DNP included)",
                "owner_decisions_open": ["is required_available_height_mm mandatory under every bank capacitor, or a placement-study criterion",
                                         "is study_reach_mm approved in place of rule_reach_mm, and must the DNP cap stay reservable"],
                "derives_from": {"rule": bz["src"], "reserves": inp["light_placement"]["path"] + " (placed courtyards)"}})
    S_ = hm["chains"]["tuned"]["standoff_gap_S"][0]
    hres = round(S_ - 2 * solder - clr - bz["required_available_height_mm"], 4)
    poly_zone("BRAIN_UNDER_BANK_RESERVE", "top", [c_["courtyard_xy"] for c_ in caps], hres, "worst_case",
              {"polygon": "typed_zones BANK reserves %s (placed courtyards, DNP included)" % [c_["ref"] for c_ in caps],
               "max_height_mm": "S_min %s - 2 x solder - clearance - BANK required_available_height_mm %s (owner decision open: "
                                "mandatory or study criterion)" % (S_, bz["required_available_height_mm"])}, board="brain")
    # cable sweeps from the CAD routes, each ending at the part whose courtyard holds its first point
    rf = res["rf"]
    item = load(inp, "rf_reservations")["items"]
    def walk(o):
        if isinstance(o, dict):
            yield o
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)
    rows = list(walk(src_doc))
    mated = next((it for it in rows if "U.FL" in str(it.get("mpn", "")) and "mated_height_mm" in it), None)
    mh = re.search(r"([\d.]+)\s*max", str(mated["mated_height_mm"])) if mated else None
    if not mh:
        raise SystemExit("sourcing: no U.FL row with 'mated_height_mm ... N max'")
    ends = {"CABLE_WIFI": ("U1", "rf_reservations items.WIFI_coax: integral coax on the WROOM module U.FL ('U.FL Z ~ -2 under the brain')"),
            "CABLE_GNSS": ("J101", "rf_reservations items.GNSS_cluster.parts: 'J101 U.FL (Hirose U.FL-R-SMT-1)'")}
    # the receptacle's mounting face, by connector type (explicit, never from footprint spelling); an unknown type stops
    datum = {"CABLE_WIFI": "module_face", "CABLE_GNSS": "board_face"}
    for cid, key, rkey, board in (("CABLE_WIFI", "wifi", "WIFI_coax", "brain"), ("CABLE_GNSS", "gnss", "GNSS_coax", "light")):
        pts = rf["cad_routes"][key]["pts_xyz"]
        d = rf["%s_coax" % key]["d"]
        p0 = pts[0]
        pl = bp["parts"] if board == "brain" else lp["parts"]
        zb_, zt_ = boards[board]["z"]["v"]
        face = "bottom" if p0[2] < zb_ else "top" if p0[2] > zt_ else None
        if face is None:
            raise SystemExit("%s: route start Z %s is inside the %s board" % (cid, p0[2], board))
        hit = [p for p in pl if p["side"] == face and not p.get("dnp")
               and G.point_in_poly((p0[0], p0[1]), [tuple(q) for q in p["courtyard_xy"]])]
        want, why = ends[cid]
        if [p["ref"] for p in hit] != [want]:
            raise SystemExit("%s: plugs into %s (%s) but its route start %s lies in the %s courtyards %s"
                             % (cid, want, why, p0[:2], board, [p["ref"] for p in hit]))
        t = hit[0]
        # the mated height is measured from the receptacle's mounting face: the board face for a board-mounted U.FL,
        # the module's outer face for a receptacle integrated on a module (U1: "U.FL Z ~ -2 under the brain")
        if hashlib.sha256(str(t.get("footprint")).encode("utf-8")).hexdigest()[:16] not in RECEPTACLE_FOOTPRINTS[datum[cid]]:
            raise SystemExit("%s: %s footprint %r is not a recognised %s receptacle %s" % (cid, want, t.get("footprint"), datum[cid],
                                                                                        RECEPTACLE_FOOTPRINTS[datum[cid]]))
        on_board = datum[cid] == "board_face"
        if on_board:
            mf, mf_src = (zb_ if face == "bottom" else zt_), "boards.%s.z %s face (board-mounted U.FL %s)" % (board, face, t.get("footprint"))
        else:
            mf, mf_src = (min(t["z_range"]) if face == "bottom" else max(t["z_range"])), "%s outer face (receptacle on the module)" % want
        zlo, zhi = (mf - float(mh.group(1)), mf) if face == "bottom" else (mf, mf + float(mh.group(1)))
        zlo, zhi = round(zlo, 4), round(zhi, 4)
        if not zlo <= p0[2] <= zhi:
            raise SystemExit("%s: route start Z %s outside the mated plug envelope [%s, %s] (%s)" % (cid, p0[2], zlo, zhi, mf_src))
        se_ = re.search(r"straight\s+([\d.]+)\s*mm\s+exit", str(item[rkey].get("bend_radius_min_mm", "")))
        out.append({"id": cid, "kind": "cable_sweep", "path_xyz": pts, "diameter_mm": d,
                    "terminates_at": {"ref": t["ref"], "board": board, "side": t["side"], "point_xyz": p0,
                                      "part_z": t["z_range"], "courtyard_xy": poly4(t["courtyard_xy"]),
                                      "mated_height_max_mm": float(mh.group(1)), "plug_size": mated.get("size_mm"),
                                      "mating_face_z": round(mf, 4), "mating_face_src": mf_src, "start_z_window": [zlo, zhi],
                                      "mating_datum": datum[cid],
                                      "plug_w_mm": float(re.search(r"([\d.]+)\s*W", mated["size_mm"]).group(1)),
                                      "plug_l_mm": float(re.search(r"([\d.]+)\s*L", mated["size_mm"]).group(1)),
                                      "mated_height_src": "%s %s mated_height_mm %r" % (inp["sourcing"]["path"], mated.get("mpn"), mated["mated_height_mm"])},
                    "bend_radius_min_mm": item[rkey].get("bend_radius_min_mm"),
                    "straight_exit_mm": (float(se_.group(1)) if se_ else None),
                    "rules_status": "open: bend radius%s not checked" % (" / straight exit" if se_ else ""),
                    "derives_from": {"path_xyz": "reservations.rf.cad_routes.%s.pts_xyz (CAD route)" % key,
                                     "diameter_mm": "reservations.rf.%s_coax.d" % key,
                                     "terminates_at": "%s (%s); checked: route start inside its courtyard (%s) and inside the mated plug envelope Z [%s, %s] from its mounting face"
                                                      % (want, why, inp["brain_placed" if board == "brain" else "light_placement"]["path"], round(zlo, 4), round(zhi, 4)),
                                     "straight_exit_mm": "rf_reservations items.%s.bend_radius_min_mm %r" % (rkey, item[rkey].get("bend_radius_min_mm"))}})
        cable_height_zones(cid, pts, d, t, boards, hm, lo, poly_zone, solder, clr)
    # standoff contact keep-outs on the light underside
    od = next((it.get("OD") for it in rows if it.get("mpn") == "Sinhoo SMTSO2540CTJ"), None)
    m = re.fullmatch(r"\s*([\d.]+)\s*\+-\s*([\d.]+)\s*", str(od or ""))
    if not m:
        raise SystemExit("sourcing: SMTSO2540CTJ OD %r is not 'N+-T'" % od)
    od_max = round(float(m.group(1)) + float(m.group(2)), 4)
    for k in ("H1", "H2", "H3"):
        zz = lz["zones"]["fixing_station_" + k]
        mm = re.search(r"tol \+([\d.]+) keep", zz["note"])
        if not mm:
            raise SystemExit("light_zones fixing_station_%s note has no 'tol +N keep'" % k)
        c = G.dt2xy(*zz["centre_dt"])
        poly = [G.dt2xy(*q) for q in zz["polygons_dt"][0]]
        rr = [math.hypot(q[0] - c[0], q[1] - c[1]) for q in poly]
        dia = round(2 * max(rr), 2)
        rad = float(mm.group(1))
        if od_max + 2 * rad > dia + 1e-9:
            raise SystemExit("standoff %s: body OD max %s + 2 x %s > published keep-out d %s" % (k, od_max, rad, dia))
        out.append({"id": "STANDOFF_" + k, "kind": "solid_exclusion", "board": "light", "side": "bottom",
                    "shape": "circle", "centre_xy": poly4([c])[0], "body_od_max_mm": od_max, "radial_clearance_mm": rad,
                    "keepout_diameter_mm": dia, "z": [boards["brain"]["z"]["v"][1], Z_LU],
                    "derives_from": {"body_od_max_mm": "%s SMTSO2540CTJ OD %r (nominal + tolerance)" % (inp["sourcing"]["path"], od),
                                     "radial_clearance_mm": "%s fixing_station_%s note 'tol +%s keep'" % (inp["light_zones"]["path"], k, rad),
                                     "keepout_diameter_mm": "2 x circumradius of fixing_station_%s polygon (%d points, R %.4f..%.4f)"
                                                            % (k, len(poly), min(rr), max(rr))}})
        mh_ = re.search(r"head keep-out on the top d([\d.]+)", zz["note"])
        head = inter["fixings"]["v"]["head"]
        if not mh_ or float(mh_.group(1)) < head["d"]:
            raise SystemExit("light_zones fixing_station_%s note has no 'head keep-out on the top dN' >= head d %s" % (k, head["d"]))
        hd = float(mh_.group(1))
        out.append({"id": "HEAD_" + k, "kind": "solid_exclusion", "board": "light", "side": "top", "shape": "circle",
                    "centre_xy": poly4([c])[0], "body_od_max_mm": head["d"], "radial_clearance_mm": round((hd - head["d"]) / 2, 4),
                    "keepout_diameter_mm": hd, "z": [Z_LT, round(Z_LT + head["h"], 4)],
                    "derives_from": {"body_od_max_mm": "interconnect.fixings.head.d (%s)" % head["src"],
                                     "keepout_diameter_mm": "%s fixing_station_%s note 'head keep-out on the top d%s'" % (inp["light_zones"]["path"], k, hd),
                                     "radial_clearance_mm": "(keepout_diameter - body_od_max) / 2"}})
    # body exceptions: parts the mocks build from the real body; the roundtrip checks the receiving feature instead.
    # Every check is a formula over contract geometry ("terms": [coef, path(, aggregate)]; "@" = this zone); "value" is
    # the generator's evaluation, the roundtrip re-evaluates it from the contract it reads.
    u = edge["usb_c"]["v"]
    j1r = [p for p in bp["parts"] if p["side"] == "top" and "USB" in str(p.get("footprint", "")).upper()
           and abs(math.degrees(math.atan2(p["y"], p["x"])) % 360.0 - u["theta_deg"]) < 1.0]
    if len(j1r) != 1:
        raise SystemExit("body exception USB: %d top USB footprints within 1 deg of %s" % (len(j1r), u["theta_deg"]))
    E = "edge_parts.%s.v."

    def chk(name, terms, mn, zone_geo):
        ctx = {"edge_parts": {k: {"v": v["v"]} for k, v in edge.items()}, "boards": boards, "@": zone_geo}
        return {"name": name, "terms": terms, "min": mn, "value": round(eval_terms(ctx, terms), 4)}
    U = E % "usb_c"
    geo = {}
    ev_ = {k: v["v"] for k, v in edge.items() if isinstance(v, dict) and "v" in v}
    rb_, ro_ = R["shell"]["r_bore"]["value"], R["shell"]["r_outer"]["value"]
    out.append({"id": "BODY_USB", "kind": "body_exception", "ref": j1r[0]["ref"], "board": "brain", "side": "top",
                "pose_rule": "top USB footprint within 1 deg of edge_parts.usb_c.theta_deg", "allows": ["inside_outline", "heights"],
                "body": {"theta_deg": u["theta_deg"], "R": u["receptacle_R"], "half_w": round(u["receptacle_w"] / 2, 4), "z": u["receptacle_z"]},
                "body_src": {"theta_deg": U + "theta_deg", "R": U + "receptacle_R", "half_w": [0.5, U + "receptacle_w"], "z": U + "receptacle_z"},
                "receiving_feature": "edge_parts.usb_c pocket + skin aperture",
                "receiving_geometry": {"shell_r_bore": rb_, "shell_r_bore_src": "base_reference.json shell.r_bore"},
                "checks": [chk("receptacle bottom above the aperture bottom", [[1, U + "receptacle_z.0"], [-1, U + "aperture.z.0"]], 0.0, geo),
                           chk("receptacle top below the aperture top", [[1, U + "aperture.z.1"], [-1, U + "receptacle_z.1"]], 0.0, geo)],
                "swept": swept_section("usb_c", ev_, boards["light"]["z"]["v"], rb_, ro_),
                "derives_from": "edge_parts.usb_c (%s)" % edge["usb_c"]["src"]})
    lpl = lp["parts"]
    for part, role in (("mode", "MODE_SW"), ("slide", "SLIDE_SW")):
        cc = edge[part]["v"]
        hit = [p for p in lpl if p["side"] == "bottom" and abs(math.degrees(math.atan2(p["y"], p["x"])) % 360.0 - cc["theta_deg"]) < 0.5
               and abs(math.hypot(p["x"], p["y"]) - cc["origin_R"]) < 0.3 and cc["part"].split()[0] in str(p.get("value", "")) + str(p.get("footprint", "")) + str(p.get("mpn", ""))]
        if len(hit) != 1:
            raise SystemExit("body exception %s: %d light underside parts of %s within 0.5 deg / 0.3 mm of the contract pose"
                             % (part, len(hit), cc["part"].split()[0]))
        h = round(cc["body_z"][1] - cc["body_z"][0], 4)
        if abs(h - hit[0]["height_mm"]) > 1e-6:
            raise SystemExit("body exception %s: contract body height %s != placed height %s" % (part, h, hit[0]["height_mm"]))
        C, W, S = E % part, "edge_parts.windows.v.%s." % part, "edge_parts.supports.v.%s." % part
        geo = {"shell_r_outer": R["shell"]["r_outer"]["value"], "shell_r_outer_src": "base_reference.json shell.r_outer (%s)" % R["shell"]["r_outer"].get("src", "")}
        pos = cc["knob"].get("pos", [0.0])
        geo["shell_r_bore"] = rb_
        geo["shell_r_bore_src"] = "base_reference.json shell.r_bore (%s)" % R["shell"]["r_bore"].get("src", "")
        checks = [chk("actuator proud of the shell OD", [[1, C + "knob.R.1"], [-1, "@.shell_r_outer"]], 0.50, geo)]
        if "pos" not in cc["knob"]:
            checks.append(chk("push actuator proud of the shell OD at full travel",
                              [[1, C + "knob.R.1"], [-1, C + "knob.travel"], [-1, "@.shell_r_outer"]], 0.0, geo))
        out.append({"id": "BODY_%s" % role, "kind": "body_exception", "ref": hit[0]["ref"], "board": "light", "side": "bottom",
                    "role": role, "pose_rule": "light underside %s within 0.5 deg and 0.3 mm of edge_parts.%s theta / origin_R" % (cc["part"].split()[0], part),
                    "allows": ["inside_outline", "heights"],
                    "body": {"theta_deg": cc["theta_deg"], "R": cc["body_R"], "half_w": cc["knob"]["body_s_half"], "z": cc["body_z"]},
                    "body_src": {"theta_deg": C + "theta_deg", "R": C + "body_R", "half_w": C + "knob.body_s_half", "z": C + "body_z"},
                    "actuator": {"R": cc["knob"]["R"], "half_w": round(cc["knob"]["w"] / 2, 4), "z": cc["knob"]["z"], "travel": cc["knob"]["travel"],
                                 "positions_s": pos, "positions_src": (C + "knob.pos") if "pos" in cc["knob"] else "no slide travel (push switch: radial travel inward)"},
                    "receiving_feature": "edge_parts.windows.%s + supports.%s (Lid block, post%s)" % (part, part, ", cheeks" if "cheeks" in edge["supports"]["v"][part] else ""),
                    "receiving_geometry": geo, "checks": checks, "swept": swept_section(part, ev_, boards["light"]["z"]["v"], rb_, ro_),
                    "derives_from": "edge_parts.%s + edge_parts.windows + edge_parts.supports (%s)" % (part, edge[part]["src"])})
    return out


def build(inp):
    R = json.load(open(REF_PATH, encoding="utf-8"))

    def ref(g, k):
        return R[g][k]["value"]

    R_OD, R_BORE = ref("shell", "r_outer"), ref("shell", "r_bore")
    Z_FACE, Z_REAR = ref("z_stack", "z_lid_face"), ref("z_stack", "z_lid_rear")
    el = load(inp, "electrical")
    bo = load(inp, "brain_outline")
    bp = load(inp, "brain_placed")
    hm = load(inp, "height_map")
    lz = load(inp, "light_zones")
    cp = load(inp, "control_poses")
    bb = load(inp, "bulk_bank")
    rf = load(inp, "rf_reservations")
    s13 = load(inp, "controls_usb")
    s15 = load(inp, "sourcing")
    variant = "parts"           # the read-back lists every part (DNP flagged) at top level
    parts = {p["ref"]: p for p in bp[variant]}
    cnt = bp.get("count") or {}
    if len(parts) != len(bp[variant]) or sum(cnt.values()) != len(parts) or any(
            sum(1 for p in bp[variant] if p["side"] == k) != n for k, n in cnt.items()):
        raise SystemExit("brain_placed.json: duplicate refs or count %s != the %d parts" % (cnt, len(parts)))

    # ---------------- controls (final file = control_poses_z7.93.json; provisional = zstack_out.json "controls")
    if inp["control_poses"]["status"] == "final":
        MODE, PWR = cp["MODE"], cp["POWER"]
        WN = cp["windows_and_stops_tuned_lid"]
    else:
        MODE, PWR = cp["controls"]["MODE_recommended"], cp["controls"]["POWER_recommended"]
        WN = cp["controls"]["windows_and_stops_tuned"]
    sp13 = s13["parts"]
    usb = s13["designs"]["USB"]["candidates"]["Ub"]

    Z_BT, Z_BB = bp["z"]["brain_top"], bp["z"]["brain_bottom"]
    Z_LU = lz["z"]["light_underside_nominal"] if lz else 7.93
    LIGHT_T = 0.8
    Z_LT = Z_LU + LIGHT_T

    # ---------------- boards
    lo = light_outline(lz) if lz else None
    holes_dt = {k: v for k, v in bo["holes"].items() if k.startswith("H")}
    boards = {
        "brain": {
            "thickness": V(round(Z_BT - Z_BB, 4), "chosen", tol=0.16, note="4 layers standard 4-layer (board stack) []"),
            "z": V([Z_BB, Z_BT], "chosen", src=inp["brain_placed"]["path"] + " z"),
            "layers": V(4, "inherited", src="r8.1"),
            "outline_xy": V(poly4(simplify(ring(bo["vertices_xy"]), 0.005)), "chosen", src=inp["brain_outline"]["path"],
                            note="study 4 outline (Douglas-Peucker 0.005 of %d points), area %.1f mm2 per face"
                                 % (len(bo["vertices_xy"]), bo["area_mm2_per_face"])),
            "area_mm2": V(bo["area_mm2_per_face"], "chosen"),
            "holes": V([{"name": k, "dt": h["dt"], "xy": poly4([G.dt2xy(*h["dt"])])[0], "d": h["d"], "what": h["what"]}
                        for k, h in sorted(holes_dt.items())]
                       + [{"name": "J1_peg_%d" % i, "dt": q, "xy": poly4([G.dt2xy(*q)])[0], "d": bo["holes"]["J1_pegs"]["d"],
                           "what": bo["holes"]["J1_pegs"]["what"]} for i, q in enumerate(bo["holes"]["J1_pegs"]["dt"])], "chosen"),
            "outline_simplification": V(outline_simplification(ring(bo["vertices_xy"]), 0.005, inp["brain_outline"]["path"] + " vertices_xy"),
                                        "chosen", note="the CAD-side canonical outline is the source ring; outline_xy is its simplification"),
            "placement": V({"file": inp["brain_placed"]["path"], "variant": variant, "sha256": inp["brain_placed"]["sha256"],
                            "count": len(parts), "dnp": sorted(r for r, p in parts.items() if p.get("dnp")),
                            "status": inp["brain_placed"]["status"],
                            "history": "00_contract/history/brain_placement_study_repack_v03.json (paper repack study, not bound, read by nothing)"},
                           "chosen"),
        },
        "light": ({"pending": inp["light_zones"]["pending"]} if lo is None else {
            "thickness": V(LIGHT_T, "chosen", tol=0.1, note="0.8 FR4 []; layers 2|4 per the RF study"),
            "z": V([Z_LU, round(Z_LT, 4)], "chosen", src="4.0 mm SlimStack stack over the brain top 3.93 [study 15]",
                   tol="tuned chain %s (height_map / zstack)" % ((hm or cp).get("chains", {}).get("tuned", {}).get("light_underside"))),
            "layers": V("2|4 (RF study)", "unresolved"),
            "outline_xy": V(poly4(lo), "chosen", src=inp["light_zones"]["path"],
                            note="d63 core + MODE tab 194.5 (edge R %.2f, half %.2f) + slide tab 265.6 (edge R %.2f, half %.2f); area %.1f mm2"
                                 % (MODE["tab_edge_ray_R"], MODE["tab_half"], PWR["tab_edge_ray_R"], PWR["tab_half"], G.area(lo))),
            "area_mm2": V(round(G.area(lo), 2), "chosen"),
            "outline_simplification": V(outline_simplification(light_ring(lz), 0.01, inp["light_zones"]["path"] + " light_outline_dt"),
                                        "chosen", note="the CAD-side canonical outline is the source ring; outline_xy is its simplification"),
            "holes": V([{"name": k, "xy": poly4([G.dt2xy(*lz["zones"]["fixing_station_" + k]["centre_dt"])])[0], "d": 2.7,
                         "what": "M2.5 clearance (ISO 273 fine) over the brain standoff; head keep-out d4.9 on the top"}
                        for k in ("H1", "H2", "H3")], "chosen", src="light zones fixing_station_H*"),
            "status": inp["light_zones"]["status"],
        }),
    }

    # ---------------- interconnect
    j4 = parts["J4"]
    contacts = [{"logical": c["logical"], "net": c["net"], "domain": c.get("domain")} for c in el["contacts"]]
    interconnect = {
        "pair": V({"brain": {"ref": el["connector"]["brain"]["ref"], "mpn": "Molex 52991-0208",
                             "housing_h": 2.27},
                   "light": {"ref": el["connector"]["light"]["ref"], "mpn": "Molex 53916-0208",
                             "housing_h": 3.37}}, "supplier", src=inp["electrical"]["path"]),
        "mated_height": V(4.0, "supplier", tol="reference only, no tolerance printed (SD-53916-001 sheet 2)",
                          note="standoff gap S range %s" % ((hm or {}).get("stack", {}).get("standoff_gap_S_range"))),
        "position": V({"dt": [j4["d"], j4["t"]], "rot_dt": j4.get("rotation_deg_dt_frame"), "courtyard_xy": poly4(ring(j4["courtyard_xy"])),
                       "z_brain_half": j4["z_range"], "z_light_half": [round(Z_LU - 3.37, 4), Z_LU]}, "chosen",
                      src="%s %s J4" % (inp["brain_placed"]["path"], variant)),
        "contacts": V(contacts, "chosen", src=inp["electrical"]["path"],
                      note="logical numbering, NOT footprint numbering (map from the two Molex drawings before freeze)"),
        "hot_pluggable": V(el["connector"]["hot_pluggable"], "supplier"),
        "fixings": V({"standoff": "UNTHREADED brass SMT spacer, same height 4.00 and footprint as the Sinhoo SMTSO2540CTJ (OD 5.56, "
                                  "spigot 4.09 x 1.53), on the brain top; M2.5 clearance bore - the exact part is chosen with the circuit "
                                  "(decision: the threaded SMTSO would fight the Lid insert's thread phase)",
                      "screw": "M2.5 x 10 brass DIN 84 / ISO 1207 cheese head: passes FREELY through the light board, the unthreaded spacer and the "
                               "brain and threads ONLY into the Lid heat-set insert; the head clamps light board + spacer + brain onto the Lid boss. "
                               "Light top 8.73 -> tip Z -1.27 = 3.60 engaged in the insert (insert Z -1.67..2.33)",
                      "head": {"d": 4.5, "h": 1.6, "src": "DIN 84 / ISO 1207 cheese head dk max 4.50, k max 1.60 (support_geometry_v03 stations)"},
                      "lid_boss": {"d": STATION_INSERT["boss_d"], "top_z": Z_BB, "pilot_d": STATION_INSERT["hole_d"],
                                   "pilot_bottom_z": round(Z_BB - STATION_INSERT["hole_depth"], 4)},
                      "insert": dict(STATION_INSERT, z=[round(Z_BB - STATION_INSERT["L"], 4), Z_BB],
                                     hole_z=[round(Z_BB - STATION_INSERT["hole_depth"], 4), Z_BB],
                                     screw_engagement=round(Z_BB - (Z_BB + 6.4 - 10.0 + 0.0), 4)),
                      "stations": {k: {"dt": holes_dt[k]["dt"], "xy": poly4([G.dt2xy(*holes_dt[k]["dt"])])[0]} for k in sorted(holes_dt)}},
                     "chosen", src="study 15 + study 4 H1-H3; design decision : brass heat-set inserts in the Lid bosses "
                                   "instead of threads formed in PETG"),
        "keying": V("53916-0208 W/O BOSS: no polarising boss; reversed-mate check by geometry (light zones reversed_mate_key)", "supplier"),
        "hard_stop_datum": V("standoff tops (S = %s)" % ((hm or {}).get("stack", {}).get("standoff_gap_S_range")), "chosen"),
    }

    # ---------------- edge parts
    def ctrl(c, w, act):
        return {"part": c["part"], "theta_deg": c["theta_deg"], "origin_R": c["origin_R"], "body_R": c["body_R"],
                "body_z": c["body_Z_nominal"], "knob_tip_R": c["knob_tip_R"], "knob_proud_of_OD": c["knob_proud_of_OD"],
                "actuator_axis_z": c["actuator_axis_Z_nominal"], "tab_edge_R": c["tab_edge_ray_R"], "tab_half": c["tab_half"],
                "tab_corner_r": c["tab_corner_round_r"], "window_crown_z": w["window_crown_Z"], "lid_block_top_z": w["lid_block_top_Z"],
                "post_top_z": w["post_top_Z_under_tab_root"], "knob": act}
    ev = sp13["EVQPUB02K"]
    ss = sp13["SSSS810701"]
    # actuator boxes from the part data: local +y is the actuator direction (outward on the ray), so R = origin_R + act_y;
    # the push travel is the datasheet maximum (nominal + upper tolerance)
    def travel_max(t):
        m_ = re.fullmatch(r"\s*([\d.]+)\s*(?:\+([\d.]+)\s*/\s*-[\d.]+)?\s*", str(t))
        if not m_:
            raise SystemExit("controls_usb travel_mm %r is not 'N' or 'N +a/-b'" % t)
        return round(float(m_.group(1)) + float(m_.group(2) or 0.0), 4)
    mode_knob = {"w": ev["act_w"], "z": [round(Z_LU - ev["act_z"][1], 4), round(Z_LU - ev["act_z"][0], 4)],
                 "R": [round(MODE["origin_R"] + ev["act_y"][0], 4), round(MODE["origin_R"] + ev["act_y"][1], 4)],
                 "travel": travel_max(ev["travel_mm"]), "travel_note": "0.3 +0.1/-0.2 (Panasonic EVQPU)", "body_s_half": ev["body_x"],
                 "body_s_half_src": "controls_usb EVQPUB02K body_x (half of the 4.7 width; body_y +-1.75 is the radial depth)"}
    slide_knob = {"w": ss["act_w"], "z": [round(Z_LU - ss["act_z"][1], 4), round(Z_LU - ss["act_z"][0], 4)],
                  "R": [round(PWR["origin_R"] + ss["act_y"][0], 4), round(PWR["origin_R"] + ss["act_y"][1], 4)],
                  "travel": travel_max(ss["travel_mm"]), "pos": [-ss["knob_pos"], ss["knob_pos"]], "body_s_half": ss["body_x"]}
    edge = {
        "usb_c": V({"part": "GCT USB4110-GF-A on the brain USB tab (top side)", "theta_deg": 150.0, "mouth_R": usb["mouth_R"], "axis_z": usb["axis_z"],
                    "receptacle_R": usb["receptacle_t"], "receptacle_z": usb["receptacle_z"], "receptacle_w": s13["designs"]["USB"]["receptacle"]["body_w"], "skin_R": usb["skin_t"],
                    "pull_stop_gap": usb["pull_stop_gap"], "aperture": usb["aperture"], "pocket": usb["pocket"], "lid_shelf": usb["lid_shelf"],
                    "overmold_face_min_R": usb["overmold_face_min_t"]}, "chosen", src=inp["controls_usb"]["path"] + " USB Ub",
                   note="outward USB look chosen"),
        "mode": V(ctrl(MODE, WN["MODE"], mode_knob), "chosen", src=inp["control_poses"]["path"],
                  note="window %.1f wide, rear-open; body Z %s (controls move down 0.40 vs study 13)" % (2 * 3.9, MODE["body_Z_nominal"])),
        "slide": V(ctrl(PWR, WN["POWER"], slide_knob), "chosen", src=inp["control_poses"]["path"],
                   note="window %.1f wide, rear-open; body Z %s" % (2 * 3.95, PWR["body_Z_nominal"])),
        "windows": V({"mode": {"theta_deg": 194.5, "half": 3.9, "z": [Z_FACE, WN["MODE"]["window_crown_Z"]]},
                      "slide": {"theta_deg": 265.6, "half": 3.95, "z": [Z_FACE, WN["POWER"]["window_crown_Z"]]}}, "chosen",
                     src="study 13 window_half 3.9 / 3.95; crown from %s" % inp["control_poses"]["path"]),
        "supports": supports_section(inp, MODE, PWR, WN, R_BORE, R_OD, Z_FACE, Z_BB),
    }

    lp = load(inp, "light_placement")
    mic = [p for p in (lp or {}).get("parts", []) if p["ref"] == "U105"]
    if mic:
        cy = [tuple(q) for q in mic[0]["courtyard_xy"]]
        cx, cyy = sum(q[0] for q in cy) / 4.0, sum(q[1] for q in cy) / 4.0
        e1 = (cy[1][0] - cy[0][0], cy[1][1] - cy[0][1])
        e2 = (cy[3][0] - cy[0][0], cy[3][1] - cy[0][1])
        l1, l2 = math.hypot(*e1), math.hypot(*e2)
        long_, short_ = (e1, e2) if l1 >= l2 else (e2, e1)
        rot = math.degrees(math.atan2(long_[1], long_[0]))
        BL, BW, BH, CLR = 3.50, 2.65, 0.98, 0.30
        body = G.rect(cx, cyy, BL, BW, rot)
        pocket = G.rect(cx, cyy, BL + 2 * CLR, BW + 2 * CLR, rot)
        z0, z1 = mic[0]["z_range"]
        R_out = max(math.hypot(*q) for q in pocket)
        edge["mic_pocket"] = V({"ref": "U105", "part": mic[0].get("value"), "body": {"L": BL, "W": BW, "h": BH, "src": "TDK T3902 datasheet 3.50 x 2.65 x 0.98"},
                                "body_poly_xy": poly4(body), "body_outer_R": round(max(math.hypot(*q) for q in body), 4), "z_body": [z0, z1],
                                "clearance": CLR, "pocket_poly_xy": poly4(pocket), "pocket_z": [round(z0 - CLR, 4), round(z1 + CLR, 4)],
                                "pocket_rs": {"deg": round(rot, 6), "r": [round(cx * math.cos(math.radians(rot)) + cyy * math.sin(math.radians(rot)) - (BL / 2 + CLR), 6),
                                                                          round(cx * math.cos(math.radians(rot)) + cyy * math.sin(math.radians(rot)) + (BL / 2 + CLR), 6)],
                                              "s": [round(-cx * math.sin(math.radians(rot)) + cyy * math.cos(math.radians(rot)) - (BW / 2 + CLR), 6),
                                                    round(-cx * math.sin(math.radians(rot)) + cyy * math.cos(math.radians(rot)) + (BW / 2 + CLR), 6)],
                                              "note": "the pocket as an exact box in the frame rotated by deg (r along deg, s across)"},
                                "pocket_outer_R": round(R_out, 4), "wall_to_OD": round(38.5 - R_out, 4),
                                "deg_span": [round(min(G.ang_of(*q) for q in pocket), 2), round(max(G.ang_of(*q) for q in pocket), 2)],
                                "port": lp.get("mic_port")},
                               "chosen", src=inp["light_placement"]["path"] + " U105 + design decision (local shell pocket at the slide window; U105 cannot move inward)",
                               note="relieves the window crown / bore around the mic body + 0.30 all round; the d0.8 port stays over the window cavity")
    rs = load(inp, "base_screw_iceberg")
    if rs:
        ls = rs["lid_screw_base"]
        angs = [286.0 if abs(a - 314.6) < 1e-6 else a for a in ls["angles_deg"]]
        pr = 36.18 * math.sin(math.radians(286.0 - 265.6))
        edge["lid_screws"] = V({"R": ls["R"], "angles_deg": angs, "moved": {"from_deg": 314.6, "to_deg": 286.0},
                                "lid": ls["lid"], "shell": ls["shell"], "count": 5,
                                "screw": {"part": "M2 x 10 pan head, BRASS (compass) [design decision]", "shank_d": 2.0, "head_d": 3.8, "head_h": 1.3,
                                          "z_shank": [-5.3, 4.7], "z_head": [-6.6, -5.3], "tag": "[EST] head d3.8 x 1.3 ISO 7045; seats on the d4.2 x 0.40 counterbore floor Z -5.30"},
                                "wall_286_to_slide_window": {"axis_to_window_side_plane": round(pr - 3.95, 3),
                                                             "pilot_edge_to_window_side_plane": round(pr - 3.95 - 0.8, 3)}},
                               "chosen", src=inp["base_screw_iceberg"]["path"] + " + design decision (314.6 -> 286 for the GNSS flex)")
    else:
        edge["lid_screws"] = {"pending": inp["base_screw_iceberg"]["pending"]}

    # ---------------- height limits / reservations
    height_limits = pending_section(inp, "height_map") or {
        "rule": hm["allowed_height_rule"], "chains": hm["chains"], "light_underside_parts": hm["light_underside_parts"],
        "brain_top_tall_parts": hm["brain_top_tall_parts"], "above_light_board": hm["above_light_board"],
        "region_clearances": hm["region_clearances"], "status": inp["height_map"]["status"], "src": inp["height_map"]["path"]}
    res = {"status": status_of(inp, "light_zones", "rf_reservations"), "light_zones": {}, "rf": None}
    if lz:
        for k, z in lz["zones"].items():
            if k.startswith(("connector_half_53916_alternative",)):
                continue
            row = {"polygons_xy": [poly4(ring(p)) for p in z["polygons_xy"]]} if "polygons_xy" in z else {}
            for kk in ("z", "height", "note", "parts", "part", "face", "opening", "area_mm2"):
                if kk in z:
                    row[kk] = z[kk]
            if k == BANK_ZONE:
                row = bank_rule_row(z, inp["light_zones"]["path"])
            res["light_zones"][k] = row
        sup = lz.get("note_superseded")
        for k in res["light_zones"]:
            if k.startswith("bulk_capacitor_zone_h") and BANK_ZONE in res["light_zones"]:
                if not sup:
                    raise SystemExit("light_zones: %s and %s both present but no note_superseded" % (k, BANK_ZONE))
                res["light_zones"][k]["superseded_by"] = BANK_ZONE
                res["light_zones"][k]["superseded_note"] = sup
    if inp["rf_reservations"]["status"] == "final":
        it = rf["items"]
        res["rf"] = {"status": "final", "src": inp["rf_reservations"]["path"],
                     "gnss_flex": {"part": it["GNSS_antenna"]["part"], "R": [33.71, R_BORE], "deg": it["GNSS_antenna"]["angle_deg"],
                                   "z": it["GNSS_antenna"]["z"], "needs": it["GNSS_antenna"]["needs"]},
                     "wifi_flex": {"part": it["WIFI_antenna"]["part"], "R": [33.71, R_BORE], "deg": it["WIFI_antenna"]["angle_deg"],
                                   "z": it["WIFI_antenna"]["z"], "keepout": it["WIFI_antenna"]["keepout"]},
                     "gnss_coax": {"route_xy": it["GNSS_coax"]["route_xy"], "z_per_point": [6.85] * len(it["GNSS_coax"]["route_xy"]), "d": 1.13,
                                   "rule": "design decision: axis Z 6.85 over the drawer band (6.28..7.42: >= 0.26 under the worst-low light 7.68, >= 0.18 over the drawer roof 6.10)",
                                   "rf_note": it["GNSS_coax"]["z"]},
                     "wifi_coax": {"route_xy": it["WIFI_coax"]["route_xy"], "z_per_point": [-2.0, -2.0, -2.0, 6.85, 6.85, 6.85], "d": 1.13,
                                   "rule": "design decision: under-brain points at the RF Z -2.0, the drawer-band run at axis Z 6.85; the rise (point 2 -> 3) is indicative",
                                   "rf_note": it["WIFI_coax"]["z"]},
                     "imu_zone_t": {"t": [4.0, 7.5], "note": "contract value (design decision); the mechanical zone map (t 2.53..8.50) is stale there"},
                     "nfc_lead": {"route_xy": it["NFC_lead"]["route_xy"], "groove": it["NFC_lead"]["groove"], "to": it["NFC_lead"]["to"]},
                     "lid_lip_relief": {"deg": [291.0, 362.0], "z_top": -4.10, "why": it["GNSS_antenna"]["needs"]},
                     "items": sorted(it)}
        # design rounds 4-5 (CAD routes, Molex 146153-0200 flipped, shell groove 219..235): folded in from the CAD module
        sys.path.insert(0, COMP)
        import icefinder_v0_mocks as _MK
        _rt = _MK.coax_routes_v03({"reservations": {"rf": res["rf"]}})
        res["rf"]["cad_routes"] = {k: {kk: (poly4([q[:2] for q in v["pts"]]) if kk == "pts" else v[kk]) for kk in v if kk != "pts"}
                                   for k, v in _rt.items()}
        for k, v in _rt.items():
            res["rf"]["cad_routes"][k]["pts_xyz"] = [[round(c, 4) for c in q] for q in v["pts"]]
        res["rf"]["cad_routes"]["lead_rules"] = {k: {kk: (list(vv) if isinstance(vv, tuple) else vv) for kk, vv in v.items()} for k, v in _MK.LEAD_COAX.items()}
        res["rf"]["cad_routes"]["wifi_lid_reliefs"] = [[n, list(r), rad] for n, r, rad in _MK.WIFI_RELIEFS]
    elif rf is not None:
        best = rf["as_planned | 2.4G Molex 146153 34.9x9.0 | clear>=3.0 | lip_cut=True"]["best"]
        g = rf["as_planned | GNSS SRFG017 40.0x14.0(+0.2) | clear>=2.0 | lip_cut=True"]["best"]
        res["rf"] = {"status": inp["rf_reservations"]["status"], "pending": inp["rf_reservations"]["pending"],
                     "wifi_flex": {"part": "Molex 146153-0050 34.9 x 9.0 x 0.10", "R": [33.71, R_BORE], "deg": [best[0], round(best[0] + math.degrees(35.0 / 33.71), 3)],
                                   "z": [best[2], round(best[2] + 9.1, 3)], "min_clear_to_metal": best[3]},
                     "gnss_flex": {"part": "SRFG017 40.0 x 14.0", "R": [33.71, R_BORE], "deg": [g[0], round(g[0] + math.degrees(40.1 / 33.71), 3)],
                                   "z": [g[2], round(g[2] + 14.2, 3)], "min_clear_to_metal": g[3],
                                   "conflict": "same wall arc as the Wi-Fi flex in the draft: not modelled until the RF report"}}
    else:
        res["rf"] = {"pending": inp["rf_reservations"]["pending"]}

    # ---------------- pack + platform 
    pk = ref("battery", "pack")
    plat_rows = (hm or {}).get("pack_platform_budget") or []
    p1 = [r for r in plat_rows if r["option"].startswith("P1")]
    pack_dt_c = G.xy2dt(*pk["center"])
    pack = {
        "body": V(pk["size"], "measured", src=" / the design intent Battery decision [GT one sample]"),
        "pose": V({"center_xy": pk["center"], "center_dt": [r4(pack_dt_c[0]), r4(pack_dt_c[1])], "rot_deg": pk["rot_deg"], "z": pk["z"]},
                  "inherited", src="base pose; top Z 6.50 kept by mechanical P1"),
        "platform": platform_section(inp, p1, Z_FACE, Z_REAR, pack_dt_c),
        "allowance": V({"swelling_EST": 0.3, "gap_to_light_underside_nominal": p1[0]["gap_nominal_to_light_underside_7.93"] if p1 else None,
                        "gap_worst_after_swell": p1[0]["gap_worst_tuned_after_0.30_swell_EST"] if p1 else None}, "chosen"),
        "leads": V({"exit": "unresolved", "pads": "J2 battery pads on the brain top"}, "unresolved", note="GT needed: plug photo + lead-exit end"),
    }

    # ---------------- optics
    optics = {
        "leds": leds_section(inp),
        "ring_aperture_R": V([28.25, 30.55], "chosen", src="plan"),
        # design decision : the diffuser is a designed ONE-piece printed part, not films; the clear diffuser
        # is the carrier (twist-lock lugs), the black mask drops onto it (design)
        "diffuser": (V(diffuser_design(rs), "chosen", src="[GT] design decision",
                       note="optical evenness / hot spots / bridge shadows are coupon results, not CAD claims") if rs
                     else {"pending": inp["base_screw_iceberg"]["pending"]}),
        "mask": (V(mask_design(rs), "chosen", src="design + " + inp["base_screw_iceberg"]["path"],
                   note="DESIGN PROPOSAL, look approval pending") if rs else {"pending": inp["base_screw_iceberg"]["pending"]}),
        "face": V({"z": [13.4, 17.4], "material": "deep blue resin [GT 0.7.1]"}, "inherited"),
    }

    removed = V(["06 Centre LED Bridge", "04 LED Sleeve", "07 Face Seat 3", "08 Seat Diffuser 3 (replaced by the new diffuser + mask)", "0.2 mask film pockets + films (replaced by the printed IF0 16 Diffuser, design decision)",
                 "Lid: XIAO pad + walls", "Lid: wired MODE cradle (194.5)", "Lid: wired slide cradle (265.6)", "Lid: USB tongue (150)",
                 "Lid: base sleeve-lobe bosses 28/109/179/332 above Z %.2f" % (Z_BB - 0.3),
                 "Shell: base MODE button boss + U-slot (inside the new window)", "Shell: base slide opening (filled, recut as the window)",
                 "Shell: base USB recess (filled, recut as pocket + skin aperture)", "0.1 Lid / shell deltas (wire deck, insert bosses, MODE recess)"],
                "chosen", src=" / 0.4 / plan")

    srcs = {"inputs": {k: {kk: v[kk] for kk in ("path", "status", "sha256", "what") if kk in v} for k, v in sorted(inp.items())},
            "cad_reference": V({"file": "00_contract/base_reference.json", "sha256": sha_file(REF_PATH),
                                "import": "00_contract/base_import.json", "import_sha256": sha_file(os.path.join(HERE, "base_import.json"))},
                               "inherited"),
            "pcb_baseline": V({"project": "IceFinderPCB", "note": "board revision r9.1 circuit bound to contract 0.1; a 0.3 board revision binds this file"}, "inherited"),
            "generator": V({"make_contract.py": sha_file(os.path.join(HERE, "make_contract.py")),
                            "make_contract_v03.py": sha_file(os.path.abspath(__file__)),
                            **{m_: sha_file(os.path.join(COMP, m_)) for m_ in GENERATOR_MODULES}}, "chosen"),
            "intent": V("intent.md", "chosen")}
    pending = sorted({v["pending"] for v in inp.values() if "pending" in v})
    doc = {
        "schema": SCHEMA_ID, "schema_file": SCHEMA_V2, "contract_version": "0.4", "status": "draft", "date": "2026-12-13", "units": "mm",
        "review_status": "two-board contract; Fusion fit evidence only (nothing printed, nothing fit-approved); inputs marked provisional/pending below",
        "pending": pending, "sources": srcs,
        "frames": {"cad": V({"origin": "pendant axis", "x": "3 o'clock seen from the FRONT", "y": "12 o'clock = top loop (90 deg)", "z": "toward the Face",
                             "angles": "deg CCW seen from the FRONT", "drawer_frame": "d along 60 deg, t along 150 deg: x = 0.5 d - 0.86603 t, y = 0.86603 d + 0.5 t"},
                            "inherited"),
                   "pcb": V({"brain": "KiCad page origin (100, 100) = pendant axis, y_k = -y_cad, F.Cu faces +Z (as v0.1)",
                             "light": "same page convention; light underside parts are B.Cu (face -Z)"}, "chosen")},
        "boards": boards, "interconnect": interconnect, "edge_parts": edge, "height_limits": height_limits, "reservations": res,
        "pack": pack, "optics": optics, "removed": removed,
        "typed_zones": typed_zones(inp, R, lz, lp, bp, hm, s15, res, edge, pack, interconnect, boards, Z_LU, Z_LT),
        "colours": V({"rgb": COLOURS, "names": COLOUR_NAMES,
                      "rule": "body-name prefix -> appearance colour of the CAD mock; family colours (focus green, mockups orange, drawer-fill purple, "
                              "spring grey) are not reused"}, "chosen", src="design decision "),
        "tolerances": {"part_to_plastic": V(0.30, "chosen"), "fdm_key_fit_per_side": V(0.20, "chosen", src="X1C fit table [GT]"),
                       "backstop_gap": V(0.10, "chosen", src="study 13"), "usb_pull_stop_gap": V(usb["pull_stop_gap"], "chosen"),
                       "tab_to_window_per_side": V(0.30, "chosen"), "board_outline": V(0.2, "supplier")},
        "unresolved": [
            {"id": "U1", "what": "battery plug photo + lead-exit end", "blocks": "pack lead route, fence opening"},
            {"id": "U2", "what": "diffuser + mask retention: broad screw-clamped shoulders and continuous rim (CAD review), brass M2 inserts and physical strength qualification pending", "blocks": "optics stack fit claim"},
            {"id": "U3", "what": "GNSS antenna choice + home (RF report); Wi-Fi flex arc vs GNSS arc conflict", "blocks": "RF reservations, Lid lip reliefs"},
            {"id": "U4", "what": "NFC coil lead groove to J5 (crosses the drawer band?)", "blocks": "coil pocket final"},
            {"id": "U5", "what": "Molex 4.0 stack has no published tolerance", "blocks": "light Z tolerance"},
            {"id": "U6", "what": "screw length M2.5 x 10 [EST] and Lid pilot d 2.2 for thread-forming PETG", "blocks": "fixing qualification"},
            {"id": "U7", "what": "J2 vs the MODE post (0.0023 mm3): design decision - the post stays at R 32.60, the brain layout moves J2 inward (outer R <= 32.30); "
                                 "the CAD gate stays failing until the routed placement JSON arrives", "blocks": "build VERIFY"},
            {"id": "U8", "what": "Wi-Fi coax rise from Z -2.0 (under the brain) to 6.85 (drawer band) has no defined path; the CAD rod is a straight ramp (indicative)", "blocks": "coax clearance claim at the tail end"},
            {"id": "U9", "what": "mask plate = proposal, look approval pending; diffuser optical thickness / evenness / bridge shadows by coupon", "blocks": "optics release"},
        ],
        "ownership": {"contract": V("contract owner", "chosen"), "cad": V("IceFinder_v0 CAD", "chosen"),
                      "pcb": V("brain board + light board", "chosen"),
                      "rule": V("CAD and PCB both stop when the contract changes until the next version is published", "chosen")},
    }
    return doc


# optics stack numbers + pure gates: 01_components/icefinder_v0_optics.py (shared with the CAD builders)
OPT = OPX.OPT
optics_numbers = OPX.optics_numbers


def diffuser_design(rs):
    """IF0 16 Diffuser: one clear PETG/PCTG FDM part covering the full ring and the iceberg (design decision)."""
    o = OPT
    n = optics_numbers()
    ra = [28.25, 30.55]
    pg, lg = o["pegs"], o["lugs"]
    return {"part": "IF0 16 Diffuser (clear PETG/PCTG, FDM, one piece)", "export_name": "PRINT_FDM_PETG_CLEAR_DIFFUSER",
            "material": "clear PETG or PCTG by FDM (as the printed prototype DIFFUSER_3, ) - inside the PETG + resin rule [GT 0.7.1]",
            "thickness": o["optical_t"], "thickness_range": o["optical_t_range"],
            "z_worst": n["boss_z"],
            "z_bottom": n["z_bottom"], "web": {"z": n["web_z"], "t": o["web_t"], "R_od": o["R_od"],
                                               "bottom_chamfer_45": {"R0": o["chamfer_R0"], "z": [n["z_bottom"], round(n["z_bottom"] + o["R_od"] - o["chamfer_R0"], 4)],
                                                                     "why": "keeps the Wi-Fi coax high run (axis R 32.60 / Z 10.90, d 1.13) >= 0.3 away; 45 deg = printable"}},
            "ring_boss": {"R": [round(ra[0] + o["plug_fit"], 4), round(ra[1] - o["plug_fit"], 4)], "z": n["boss_z"], "continuous": True,
                          "why": "uniform optical thickness over the ring; continuous under the mask bridges (no extra shadow)"},
            "iceberg_boss": {"inset": o["plug_fit"], "z": n["boss_z"], "outline": "optics.mask iceberg_aperture_xy inset by plug_fit"},
            "support": dict(o["support"]),
            "pegs": {"n": pg["n"], "R": pg["R"], "deg": pg["deg"], "d": pg["d"], "z": n["peg_z"],
                     "why": "key the mask in plane at any optical thickness (the bosses engage only t - web); asymmetric = poka-yoke"},
            "locators": {"kind": "screw_shoulders", "deg": lg["deg"], "lug": {"w": lg["w"], "R": lg["R"], "R_root": lg["R_root"], "z": n["lug_z"], "t": round(n["lug_z"][1] - n["lug_z"][0], 4)},
                         "note": "[D] three broad rounded shoulders clamp against shell seats with rear-access brass M2 screws; no twist",
                         "shell_slot": {"R": [31.5, 35.9], "w": 12.4, "z": [-4.2, 13.2], "entry_offset_deg": 0.0},
                         "shell_pocket": {"R": [31.5, 35.9], "z": [-4.2, 13.2], "half_deg": 12.0},
                         "play": "0.20 around mounting shoulders; axial screw clamp to seats"},
            "gaps": {"led_top_to_underside": round(n["z_bottom"] - o["led_top_z"], 4), "station_head_top_10.33_to_underside": round(n["z_bottom"] - 10.33, 4),
                     "top_to_face": round(o["face_z"] - max(n["boss_z"][1], n["peg_z"][1], n["lug_z"][1]), 4)},
            "print": "flat bottom (Z 11.60) on the bed, CAD +Z up; supports OFF; the only non-vertical face is the 45-deg bottom chamfer; 0.20 layers",
            "assembly": "shell face-down: mask and diffuser from rear, straight +Z; three brass M2 x 4 screws into brass heat-set inserts from rear before boards; remove boards then screws for service",
            "retention": "three broad shoulders clamp against shell seats Z13.20; reinforced continuous rim outside optical aperture; screws prevent withdrawal and rotation",
            "status": "structural support REVIEW PROPOSAL; screws and print strength require design review and physical qualification"}



def mask_design(rs):
    """Design proposal (look approval pending): one removable black PETG mask plate; it lies on
    the clear diffuser (no film pockets, no lugs)."""
    o = OPT
    n = optics_numbers()
    ice = rs["seat3_iceberg_loops"]["nominal_z12.45"]
    pg = o["pegs"]
    return {"part": "IF0 15 Mask Plate (black PETG, removable)", "export_name": "PRINT_FDM_PETG_BLACK_MASK",
            "z": n["mask_z"], "t": o["mask_t"], "R_od": o["R_od"], "od_gap_to_shell_wall_R32.41": round(32.41 - o["R_od"], 4),
            "support_rebate": {"R": o["support"]["rim_R"], "z": [n["web_z"][1], o["support"]["rim_top"]],
                               "roof_t": round(n["mask_z"][1] - o["support"]["rim_top"], 4),
                               "why": "continuous carrier rim; all apertures, bridges and outer diameter retained"},
            "ring_aperture_R": [28.25, 30.55], "iceberg_aperture_xy": ice["pts"], "iceberg_aperture_area_mm2": ice["area_mm2"],
            "iceberg_src": "SEAT_3 nominal iceberg step (Z 12.45 loop) of the base STEP; optical_front_facts.md (led_layout_concept.json not found)",
            "bridges": {"n": 6, "deg": [87.0 - 60.0 * k for k in range(6)], "w": 1.6, "z": n["bridge_z"],
                        "why": "[D] the ring aperture would cut the plate in two: 6 bridges between ring LEDs (LED k at 90 - 6k; bridges at 87 - 60k), "
                               "lying on the continuous clear ring boss; printed on the bed (plate prints front face down)"},
            "peg_holes": {"deg": pg["deg"], "R": pg["R"], "d": pg["hole_d"], "z": n["hole_z"], "roof": round(n["mask_z"][1] - n["hole_z"][1], 4),
                          "fit": "d1.6 peg in d2.0 = 0.20 per side [FDM key fit]"},
            "retention": "in plane: the diffuser pegs + bosses; -Z: the diffuser web; +Z: the Face (0.20 air)",
            "face_gap": round(o["face_z"] - n["mask_z"][1], 4), "status": "DESIGN PROPOSAL - look approval pending"}


def leds_section(inp):
    """optics.leds from the light r1.0 LED positions file (read by path, sha recorded in sources.inputs): 60 ring + 18 centre LEDs
    with their placed xy.  Replaces the centre-ring estimates (6 at R 7, 12 at R 14), which are dropped."""
    lp = load(inp, "led_positions")
    if lp is None:
        return {"pending": inp["led_positions"]["pending"]}
    leds = sorted(lp["leds"], key=lambda r: r["id"])
    ring = [r for r in leds if r["group"] == "ring"]
    cen = [r for r in leds if r["group"] == "centre"]
    if [r["id"] for r in ring] != list(range(60)) or [r["id"] for r in cen] != list(range(60, 78)):
        raise SystemExit("led_positions: expected ring ids 0..59 + centre ids 60..77, got %s" % [r["id"] for r in leds])
    rs = [math.hypot(r["x"], r["y"]) for r in ring]
    ring_R = round(sum(rs) / len(rs), 4)
    if max(abs(x - ring_R) for x in rs) > 1e-3:
        raise SystemExit("led_positions: ring LEDs are not on one circle (R %.4f..%.4f)" % (min(rs), max(rs)))

    def row(r):
        return {"id": r["id"], "ref": r["ref"], "xy": [round(r["x"], 4), round(r["y"], 4)], "rot_deg": r["body_rotation_xy_deg"]}
    return V({"part": "Worldsemi WS2812B-2020", "body": [2.0, 2.0, 0.84],
              "ring": {"n": len(ring), "R": ring_R, "deg0": ring[0]["angle_deg"], "step": round(ring[1]["angle_deg"] - ring[0]["angle_deg"], 4),
                       "positions": [row(r) for r in ring]},
              "centre": {"n": len(cen), "positions": [row(r) for r in cen]},
              "identity": "icefinder_front60_center18_r1_topzero", "chain": lp.get("chain")},
             "chosen", src=inp["led_positions"]["path"],
             note="LED0 at 12 o'clock [GT design decision], clockwise; positions = the light r1.0 placement (design decision: the centre estimates are dropped)")


def _feats(inp):
    sg = load(inp, "support_geometry")
    if sg is None or "features" not in sg:
        return None
    return {f["name"]: f for f in sg["features"]}


def _station_text(g):
    """Station geometry from the support-geometry study (geometry unchanged); its standoff / screw / pilot texts are superseded by the
    unthreaded SMT spacer + screw threading only into the Lid heat-set insert (interconnect.fixings)."""
    g = json.loads(json.dumps(g))
    g["standoff"] = ("UNTHREADED brass SMT spacer, same L 4.00 and footprint as SMTSO2540CTJ (earlier text superseded; part chosen with the circuit), spigot d4.09 x 1.53 in a d4.2 [EST] hole, pad d6.2")
    g["screw"] = ("M2.5 x 10 brass DIN 84 / ISO 1207 cheese head, dk max 4.50, k max 1.60; passes freely through light 0.8 + spacer 4.0 + "
                  "brain 1.6, threads only into the Lid heat-set insert (3.6 engaged, tip Z -1.27) - see interconnect.fixings")
    if "lid_boss" in g and "pilot" in g["lid_boss"]:
        g["lid_boss"]["pilot"]["tag"] = "superseded by the heat-set insert hole (interconnect.fixings.insert)"
    return g


def supports_section(inp, MODE, PWR, WN, R_BORE, R_OD, Z_FACE, Z_BB):
    """Lid / shell support features at the two control windows: from support_geometry_v03.json when it exists (final),
    else from the control-window numbers (provisional, [D] block side gap 0.20)."""
    F = _feats(inp)
    if F is None:
        return V({"status": inp["support_geometry"]["status"], "pending": inp["support_geometry"].get("pending"),
                  "mode": {"block_s_half": 3.7, "block_R": [R_BORE, R_OD], "block_top_z": WN["MODE"]["lid_block_top_Z"],
                           "post": [{"R": [R_BORE, round(MODE["body_R"][0] - 0.1, 4)], "z": [Z_FACE, WN["MODE"]["post_top_Z_under_tab_root"]]}],
                           "post_s_half": 2.2, "post_top_z": WN["MODE"]["post_top_Z_under_tab_root"]},
                  "slide": {"block_s_half": 3.75, "block_R": [R_BORE, R_OD], "block_top_z": WN["POWER"]["lid_block_top_Z"],
                            "post": [{"R": [31.9, round(PWR["body_R"][0] - 0.1, 4)], "z": [Z_FACE, WN["POWER"]["post_top_Z_under_tab_root"]]}],
                            "post_s_half": 2.6, "post_top_z": WN["POWER"]["post_top_Z_under_tab_root"]}}, "chosen",
                 note="provisional: support geometry JSON missing")
    mb, mp = F["MODE Lid block"]["geometry"], F["MODE back-stop post"]["geometry"]
    pb, pp = F["POWER Lid block with end cheeks"]["geometry"], F["POWER back-stop post"]["geometry"]
    ch = mp["underside_chamfer_45deg"]
    return V({"status": inp["support_geometry"]["status"],
              "mode": {"block_s_half": mb["s"][1], "block_R": mb["R"], "block_top_z": mb["Z"][1],
                       "post": [{"R": mp["lower_section"]["R"], "z": [Z_FACE, mp["upper_section"]["Z"][1]]},
                                {"R": mp["upper_section"]["R"], "z": mp["upper_section"]["Z"],
                                 "chamfer45_from_RZ": ch["from_RZ"], "chamfer45_to_RZ": ch["to_RZ"]}],
                       "post_s_half": mp["s"][1], "post_top_z": mp["upper_section"]["Z"][1], "backstop_face_R": mp["backstop_face_R"]},
              "slide": {"block_s_half": pb["s"][1], "block_R": pb["R"], "block_top_z": pb["Z"][1],
                        "cheeks": {"s": pb["cheeks"]["s"], "R": pb["cheeks"]["R"], "z": pb["cheeks"]["Z"]},
                        "post": [{"R": pp["R"], "z": pp["Z"]}], "post_s_half": pp["s"][1], "post_top_z": pp["Z"][1],
                        "mic_groove": pp["mic_duct"]["groove_in_post_top"], "backstop_face_R": pp["backstop_face_R"]},
              "stations": {k: _station_text(F["station " + k]["geometry"]) for k in ("H1", "H2", "H3")},
              "lid_deletions": F["Lid keep-out under the brain + deletions"]["geometry"],
              "assembly": load(inp, "support_geometry").get("assembly_and_mating"),
              "windows": {"mode": F["MODE window"]["geometry"], "slide": F["POWER window"]["geometry"]}},
             "chosen", src=inp["support_geometry"]["path"])


def platform_section(inp, p1, Z_FACE, Z_REAR, pack_dt_c):
    F = _feats(inp)
    if F is None:
        return V({"pending": inp["support_geometry"].get("pending"), "option": p1[0]["option"] if p1 else "pending"}, "unresolved")
    g = F["pack platform (P1)"]["geometry"]
    fz = g["fence"]["Z"]

    def box(key, name):
        q = g["fence"][key]["dt"]
        return {"name": name, "d": [q[0][0], q[1][0]], "t": [q[0][1], q[1][1]], "z": fz}
    fences = [box("rim_side_-t", "rim -t"), box("end_-d", "end -d"), box("end_+d", "end +d")]
    cp = g["coil_pocket"]
    b = cp["pocket_dt_bounds"]
    return V({"option": p1[0]["option"] if p1 else "P1", "pad": g["pad"], "tape": 0.5, "pack_footprint_dt": g["pack_footprint_dt"],
              "allowance_per_side": g["allowance_per_side"],
              "fence": {"t": g["fence"]["thickness"], "h": round(fz[1] - fz[0], 4), "boxes_dt": fences, "clip_R": 33.71,
                        "gap_to_pack": g["allowance_per_side"]},
              "coil_pocket": {"part": cp["part"], "d": [b[0], b[2]], "t": [b[1], b[3]], "z": cp["Z"], "depth": cp["depth"],
                              "skin": cp["skin_below"], "cable_groove": cp["cable_groove"],
                              "order": "Lid skin -> coil -> ferrite -> Lid face (= pad) -> 0.5 foam tape -> pack"},
              "clearances": g["clearances"], "print": "with the Lid, inner face up: vertical fence walls, no overhang"},
             "chosen", src=inp["support_geometry"]["path"] + " 'pack platform (P1)'",
             note="intent 'pad >= 1.0 over the coil pocket' does not hold with pack top 6.50 (P4: -0.07 interference): "
                  "pad = Lid face, coil pocketed 0.35 [mechanical P1]")


# ------------------------------------------------------------------------------------------------ CAD plan (plain numbers)
def cad_plan(doc, contract_sha, inp):
    v = lambda node: node["v"]  # noqa: E731
    e = doc["edge_parts"]
    plan = {"contract_sha256": contract_sha, "contract_version": doc["contract_version"], "pending": doc["pending"],
            "brain": {"placement": inp["brain_placed"]["path"], "placement_sha256": inp["brain_placed"]["sha256"],
                      "variant": v(doc["boards"]["brain"]["placement"])["variant"], "outline": inp["brain_outline"]["path"],
                      "outline_sha256": inp["brain_outline"]["sha256"], "z": v(doc["boards"]["brain"]["z"])},
            "light": None if "pending" in doc["boards"]["light"] else {
                "outline_xy": v(doc["boards"]["light"]["outline_xy"]), "z": v(doc["boards"]["light"]["z"]),
                "holes": v(doc["boards"]["light"]["holes"]), "status": doc["boards"]["light"]["status"]},
            "interconnect": v(doc["interconnect"]["position"]), "fixings": v(doc["interconnect"]["fixings"]),
            "usb": v(e["usb_c"]), "mode": v(e["mode"]), "slide": v(e["slide"]), "windows": v(e["windows"]), "supports": v(e["supports"]),
            "pack": {"pose": v(doc["pack"]["pose"]), "body": v(doc["pack"]["body"]), "platform": v(doc["pack"]["platform"])},
            "optics": {k: (v(doc["optics"][k]) if "v" in doc["optics"][k] else doc["optics"][k]) for k in ("leds", "diffuser", "mask")},
            "lid_screws": v(e["lid_screws"]) if "v" in e["lid_screws"] else None,
            "mic_pocket": v(e["mic_pocket"]) if "mic_pocket" in e else None,
            "reservations": doc["reservations"],
            "colours": v(doc["colours"]) if "colours" in doc else None,
            "bulk_caps": None}
    bb = load(inp, "bulk_bank")
    if bb:
        plan["bulk_caps"] = [{"ref": c["ref"], "poly_xy": poly4(dt2xy_poly(ring(c["courtyard_dt"]))), "z": c["z"]} for c in bb["caps"]]
    hm = load(inp, "height_map")
    plan["light_part_z"] = {p["ref"]: p["z_nominal"] for p in (hm or {}).get("light_underside_parts", [])}
    plan["gates"] = plan_gates(plan)
    return plan


def plan_gates(P):
    """Pure gates on the plan numbers (offline)."""
    g = []

    def gate(name, val, lim, ok):
        g.append({"name": name, "value": round(val, 4), "limit": lim, "ok": bool(ok)})
    w = P["windows"]
    for k, c in (("mode", P["mode"]), ("slide", P["slide"])):
        gate("%s tab to window per side >= 0.30" % k, w[k]["half"] - c["tab_half"], 0.30, w[k]["half"] - c["tab_half"] >= 0.30 - 1e-9)
        gate("%s window crown above the light top >= 0.5" % k, w[k]["z"][1] - P["light"]["z"][1], 0.5, w[k]["z"][1] - P["light"]["z"][1] >= 0.5 - 1e-9)
        s = P["supports"][k]
        gate("%s Lid block side gap >= 0.15" % k, w[k]["half"] - s["block_s_half"], 0.15, w[k]["half"] - s["block_s_half"] >= 0.15 - 1e-9)
        gate("%s block top below the switch body >= 0.4" % k, c["body_z"][0] - s["block_top_z"], 0.4, c["body_z"][0] - s["block_top_z"] >= 0.4 - 1e-9)
        gate("%s post behind the body = 0.10" % k, c["body_R"][0] - s["post"][0]["R"][1], 0.10, abs(c["body_R"][0] - s["post"][0]["R"][1] - 0.10) < 1e-6)
        gate("%s post top under the light underside >= 0.3" % k, P["light"]["z"][0] - s["post_top_z"], 0.3, P["light"]["z"][0] - s["post_top_z"] >= 0.3 - 1e-9)
        tip = c["knob"]["R"][1]                                  # from controls_usb act_y (origin_R + act_y max)
        gate("%s knob proud of the OD >= 0.5" % k, tip - 38.5, 0.5, tip - 38.5 >= 0.5 - 1e-9)
        gate("%s knob tip: control_poses knob_tip_R = origin_R + controls_usb act_y max" % k, abs(c["knob_tip_R"] - tip), 0.0,
             abs(c["knob_tip_R"] - tip) < 1e-6)
        if "pos" not in c["knob"]:
            gate("%s push actuator still proud at full travel >= 0" % k, tip - c["knob"]["travel"] - 38.5, 0.0,
                 tip - c["knob"]["travel"] - 38.5 >= -1e-9)
    # swept volumes (body, actuator over its travel, board tab / receptacle) vs every receiving solid
    with open(REF_PATH, encoding="utf-8") as f:
        ref = json.load(f)
    e_ = {"usb_c": P["usb"], "mode": P["mode"], "slide": P["slide"], "windows": P["windows"], "supports": P["supports"]}
    for k in ("mode", "slide", "usb_c"):
        sw = swept_section(k, e_, P["light"]["z"], ref["shell"]["r_bore"]["value"], ref["shell"]["r_outer"]["value"])
        worst = min(sw["clearances"], key=lambda c_: c_["value_mm"] - c_["min_mm"])
        gate("%s swept volume clear of every receiving solid (worst %s vs %s, min %s)" % (k, worst["moving"], worst["solid"], worst["min_mm"]),
             worst["value_mm"] - worst["min_mm"], 0.0, worst["value_mm"] - worst["min_mm"] >= -1e-9)
    u = P["usb"]
    gate("USB pull-stop gap = skin inner - mouth", u["skin_R"][0] - u["mouth_R"], 0.2, abs(u["skin_R"][0] - u["mouth_R"] - u["pull_stop_gap"]) < 1e-6)
    gate("USB skin >= 1.0", u["skin_R"][1] - u["skin_R"][0], 1.0, u["skin_R"][1] - u["skin_R"][0] >= 1.0)
    gate("USB receptacle half < pocket narrow half - 0.3", u["pocket"]["half_narrow"] - u["receptacle_w"] / 2.0, 0.3,
         u["pocket"]["half_narrow"] - u["receptacle_w"] / 2.0 >= 0.3)
    pf = P["pack"]["platform"]
    gate("pack fence <= 2.5 tall", pf["fence"]["h"], 2.5, pf["fence"]["h"] <= 2.5)
    gate("pack fence >= 1.2 thick", pf["fence"]["t"], 1.2, pf["fence"]["t"] >= 1.2)
    gate("coil pocket skin >= 0.9", pf["coil_pocket"]["skin"], 0.9, pf["coil_pocket"]["skin"] >= 0.9)
    gate("coil pocket skin + depth = Lid plate 1.6", pf["coil_pocket"]["skin"] + pf["coil_pocket"]["depth"], 1.6,
         abs(pf["coil_pocket"]["skin"] + pf["coil_pocket"]["depth"] - 1.6) < 1e-6)
    mk = P["optics"]["mask"]
    df = P["optics"]["diffuser"]
    if "z" in mk and "web" in df:
        for g_ in OPX.optics_gates(df, mk, leds=P["optics"]["leds"] if "centre" in P["optics"]["leds"] else None):
            g.append(g_)
    if P.get("mic_pocket"):
        mp = P["mic_pocket"]
        gate("mic pocket wall to the OD >= 1.0", mp["wall_to_OD"], 1.0, mp["wall_to_OD"] >= 1.0)
    if P.get("lid_screws"):
        w_ = P["lid_screws"]["wall_286_to_slide_window"]["pilot_edge_to_window_side_plane"]
        gate("Lid screw 286 pilot wall to the slide window >= 3.0", w_, 3.0, w_ >= 3.0)
    ins = (P.get("fixings") or {}).get("insert")
    if ins:     # design decision : station heat-set inserts
        tip = P["light"]["z"][1] - 10.0
        gate("station boss wall around the insert >= %.1f" % ins["min_wall"], (ins["boss_d"] - ins["od"]) / 2.0, ins["min_wall"],
             (ins["boss_d"] - ins["od"]) / 2.0 >= ins["min_wall"] - 1e-9)
        gate("insert hole bottom above the Lid face -4.10 (no breakthrough) >= 1.0", ins["hole_z"][0] + 4.10, 1.0, ins["hole_z"][0] + 4.10 >= 1.0)
        gate("insert flush with the boss top (= brain bottom)", abs(ins["z"][1] - P["fixings"]["lid_boss"]["top_z"]), 0.0,
             abs(ins["z"][1] - P["fixings"]["lid_boss"]["top_z"]) < 1e-9)
        gate("M2.5 x 10 tip inside the insert (tip Z >= insert bottom)", tip - ins["z"][0], 0.0, tip >= ins["z"][0] - 1e-9)
        gate("screw engagement in the insert >= 3.0 (>= 6.6 pitches)", ins["z"][1] - tip, 3.0, ins["z"][1] - tip >= 3.0)
    gate("pack top to light underside >= 1.0", P["light"]["z"][0] - P["pack"]["pose"]["z"][1], 1.0, P["light"]["z"][0] - P["pack"]["pose"]["z"][1] >= 1.0)
    return g


def dump(o):
    return json.dumps(o, indent=1, sort_keys=False, ensure_ascii=True) + "\n"


def render():
    """(contract text, sha256, plan text) exactly as main() writes them, nothing written."""
    inp = resolve()
    doc = build(inp)
    txt = dump(doc)
    h = hashlib.sha256(txt.encode("utf-8")).hexdigest()
    return txt, h, dump(cad_plan(doc, h, inp))


def main():
    inp = resolve()
    doc = build(inp)
    generator_modules_bound()       # the writing run (a fresh process): every family module it loaded is in the identity
    txt = dump(doc)
    with open(OUT_JSON, "w", encoding="utf-8", newline="\n") as f:
        f.write(txt)
    h = hashlib.sha256(txt.encode("utf-8")).hexdigest()
    with open(OUT_SHA, "w", encoding="utf-8", newline="\n") as f:
        f.write("%s  mechanical_interface.json\n" % h)
    plan = cad_plan(doc, h, inp)
    with open(OUT_PLAN, "w", encoding="utf-8", newline="\n") as f:
        f.write(dump(plan))
    bad = [x for x in plan["gates"] if not x["ok"]]
    print("contract %s written" % doc["contract_version"], OUT_JSON, h)
    print("cad plan written", OUT_PLAN, "gates %d/%d" % (len(plan["gates"]) - len(bad), len(plan["gates"])))
    for k, v in sorted(inp.items()):
        print("  input %-22s %s" % (k, v["status"]))
    for p in doc["pending"]:
        print("  PENDING", p)
    if bad:
        raise SystemExit("contract 0.3 plan gates failed: %s" % bad)
    return h


if __name__ == "__main__":
    main()

