"""IceFinder_v0 - simulated PCB components (all pcbs are in the CAD as
simulated components).  Two review-only, never-exported components inside the assembly:

  MOCK_PCB_BRAIN  board slab (outline polygon, 1.6, Z 2.33..3.93, spigot / peg holes) + one body per placed part = its KiCad
                  courtyard extruded over the part's body height on its face (top: +Z from the board top, bottom: -Z from the
                  board bottom), named <ref>, attribute ICEFINDER_V0/part = {ref, value, footprint, side, height, src}
  MOCK_PCB_LIGHT  provisional light board: disc d 63, Z 7.93..8.73 (0.8, light underside at the 4.0 SlimStack stack),
                  the 53916-0208 half on its underside over the brain's J4 courtyard, 60 ring LEDs 2.0 x 2.0 x 0.84 at
                  R 29.4, theta(i) = 90 - 6 i deg (LED0 at 12 o'clock, clockwise [GT]) + 18 centre
                  placeholders [EST]

Two layers, as the rest of the family:
  pcb_specs(placement, outline, ...)  PURE: JSON-able body specs (kind box / cyl / poly / board) from the placement-study /
                                      repack JSON schema (variant parts with courtyard_xy, height_mm, z_range, side)
  build_pcb_mocks(parent_comp, doc)   Fusion: one component per board; boxes / cylinders as TemporaryBRep bodies through
                                      ONE base feature, non-rectangular courtyards + the board slab as sketch extrudes
Colours: board green; parts >= 1.0 tall orange; lower parts light orange; LEDs yellow (none of them a print colour).
"""
import json
import math

BOARD_GREEN = (40, 140, 60)
TALL_ORANGE = (255, 120, 0)
LOW_ORANGE = (255, 196, 140)
LED_YELLOW = (250, 225, 90)
TALL_MM = 1.0
MIN_H = 0.05
ATTR_GROUP = "ICEFINDER_V0"

# provisional light board (contract 0.3 replaces it)
LIGHT = {"d": 63.0, "z": [7.93, 8.73], "ring_n": 60, "ring_R": 29.4, "ring_deg0": 90.0, "ring_step": -6.0,
         "led": [2.0, 2.0, 0.84], "centre": [{"R": 7.0, "n": 6, "deg0": 90.0}, {"R": 14.0, "n": 12, "deg0": 90.0}],
         "conn_ref": "J4", "conn_part": "Molex 53916-0208 (SlimStack plug, light side)"}


class PcbMockError(RuntimeError):
    pass


# ----------------------------------------------------------------------------------------------------- pure helpers
def _ring(poly):
    """Closed polygon -> distinct points (drop the closing duplicate + consecutive duplicates)."""
    out = []
    for q in poly:
        q = [float(q[0]), float(q[1])]
        if not out or math.hypot(q[0] - out[-1][0], q[1] - out[-1][1]) > 1e-4:
            out.append(q)
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1e-4:
        out.pop()
    if len(out) < 3:
        raise PcbMockError("polygon with < 3 distinct points")
    return out


def _is_rect(p):
    if len(p) != 4:
        return False
    ux, uy = p[1][0] - p[0][0], p[1][1] - p[0][1]
    vx, vy = p[3][0] - p[0][0], p[3][1] - p[0][1]
    L, W = math.hypot(ux, uy), math.hypot(vx, vy)
    if L < 1e-6 or W < 1e-6 or abs(ux * vx + uy * vy) > 5e-4 * L * W:
        return False
    return math.hypot(p[2][0] - (p[1][0] + vx), p[2][1] - (p[1][1] + vy)) <= 3e-3


def _circle(p):
    """(cx, cy, r) when p is a sampled circle (>= 24 points within 1 % of one radius), else None."""
    if len(p) < 24:
        return None
    cx = sum(q[0] for q in p) / len(p)
    cy = sum(q[1] for q in p) / len(p)
    rs = [math.hypot(q[0] - cx, q[1] - cy) for q in p]
    r = sum(rs) / len(rs)
    return (cx, cy, r) if max(abs(v - r) for v in rs) <= 0.01 * r else None


def simplify(ring, tol):
    """Douglas-Peucker on a closed ring (pure)."""
    def dp(pts):
        if len(pts) < 3:
            return pts
        a, b = pts[0], pts[-1]
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dy)
        best, bi = -1.0, 0
        for i in range(1, len(pts) - 1):
            q = pts[i]
            d = abs(dy * (q[0] - a[0]) - dx * (q[1] - a[1])) / n if n > 1e-12 else math.hypot(q[0] - a[0], q[1] - a[1])
            if d > best:
                best, bi = d, i
        if best <= tol:
            return [a, b]
        return dp(pts[:bi + 1])[:-1] + dp(pts[bi:])
    r = _ring(ring)
    k = max(range(len(r)), key=lambda i: math.hypot(r[i][0] - r[0][0], r[i][1] - r[0][1]))
    out = dp(r[:k + 1])[:-1] + dp(r[k:] + [r[0]])[:-1]
    return out


def _part_spec(p, src):
    poly = _ring(p["courtyard_xy"])
    h = p.get("height_mm")
    z = p.get("z_range")
    tag = "[placement study height_mm]"
    if h is None or z is None:
        raise PcbMockError("%s: no height_mm / z_range in the placement (mark [EST] upstream)" % p["ref"])
    z = list(z)
    if z[1] - z[0] < MIN_H:
        # zero-height parts (test pads): shown MIN_H thick out of their face so they exist as solids [EST]
        if p.get("side") == "bottom":
            z = [z[1] - MIN_H, z[1]]
        else:
            z = [z[0], z[0] + MIN_H]
        tag = "[EST] zero-height pad, shown %.2f thick" % MIN_H
    attr = {"ref": p["ref"], "value": p.get("part"), "footprint": p.get("footprint"), "side": p.get("side"),
            "height_mm": h, "z_range": z, "src": src, "height_tag": tag}
    rgb = TALL_ORANGE if h >= TALL_MM else LOW_ORANGE
    c = _circle(poly)
    if c:
        return {"name": p["ref"], "kind": "cyl", "xy": [c[0], c[1]], "r": c[2], "z": list(z), "rgb": rgb, "attr": attr}
    if _is_rect(poly):
        return {"name": p["ref"], "kind": "box", "poly": poly, "z": list(z), "rgb": rgb, "attr": attr}
    return {"name": p["ref"], "kind": "poly", "poly": poly, "z": list(z), "rgb": rgb, "attr": attr}


def brain_specs(placement, outline, src, variant="variant_flex", simplify_tol=0.005):
    zb, zt = placement["z"]["brain_bottom"], placement["z"]["brain_top"]
    parts = placement[variant]["parts"]
    refs = [p["ref"] for p in parts]
    if len(set(refs)) != len(refs):
        raise PcbMockError("duplicate refs in the placement")
    holes = []
    for k, h in sorted(outline.get("holes", {}).items()):
        dts = h["dt"] if isinstance(h["dt"][0], list) else [h["dt"]]
        for dt in dts:
            holes.append({"name": k, "xy": [0.5 * dt[0] - 0.8660254 * dt[1], 0.8660254 * dt[0] + 0.5 * dt[1]], "d": h["d"]})
    board = {"name": "BRAIN_BOARD", "kind": "board", "poly": simplify(outline["vertices_xy"], simplify_tol), "z": [zb, zt],
             "holes": holes, "rgb": BOARD_GREEN,
             "attr": {"ref": "BRAIN_BOARD", "value": "FR4 1.6", "area_mm2_per_face": outline.get("area_mm2_per_face"), "src": src,
                      "simplify_tol_mm": simplify_tol, "n_vertices_src": len(outline["vertices_xy"])}}
    return [board] + [_part_spec(p, src) for p in parts]


def _rot_rect(cx, cy, deg, L, W):
    a = math.radians(deg)
    u, v = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    hl, hw = L / 2.0, W / 2.0
    return [[cx - u[0] * hl - v[0] * hw, cy - u[1] * hl - v[1] * hw], [cx + u[0] * hl - v[0] * hw, cy + u[1] * hl - v[1] * hw],
            [cx + u[0] * hl + v[0] * hw, cy + u[1] * hl + v[1] * hw], [cx - u[0] * hl + v[0] * hw, cy - u[1] * hl + v[1] * hw]]


def light_specs(placement, src, variant="variant_flex", L=None):
    L = dict(LIGHT, **(L or {}))
    z0, z1 = L["z"]
    out = [{"name": "LIGHT_BOARD", "kind": "cyl_board", "xy": [0.0, 0.0], "r": L["d"] / 2.0, "z": [z0, z1], "rgb": BOARD_GREEN,
            "attr": {"ref": "LIGHT_BOARD", "value": "FR4 0.8, disc d %.1f (provisional, no tabs yet)" % L["d"], "src": src, "tag": "[D]/[EST]"}}]
    j4 = [p for p in placement[variant]["parts"] if p["ref"] == L["conn_ref"]]
    if len(j4) != 1:
        raise PcbMockError("brain connector %s not in the placement" % L["conn_ref"])
    j4 = j4[0]
    h = z0 - j4["z_range"][1]
    if h <= 0:
        raise PcbMockError("light underside %.2f below the brain connector top %.2f" % (z0, j4["z_range"][1]))
    sp = _part_spec(dict(j4, ref="J4L", part=L["conn_part"], side="light underside", height_mm=round(h, 4),
                         z_range=[round(j4["z_range"][1], 4), z0]), src)
    sp["attr"]["height_tag"] = "[EST] mated stack 4.0 (maker reference) minus the brain half %.2f" % j4["height_mm"]
    sp["attr"]["courtyard"] = "the brain J4 courtyard (mated pair, same XY)"
    out.append(sp)
    lx, ly, lh = L["led"]
    leds = []
    for i in range(L["ring_n"]):
        th = L["ring_deg0"] + L["ring_step"] * i
        leds.append(("LED%d" % i, L["ring_R"], th, "ring, theta = 90 - 6 i [GT LED0 at 12 o'clock]"))
    k = L["ring_n"]
    for ring in L["centre"]:
        for j in range(ring["n"]):
            th = ring["deg0"] - 360.0 / ring["n"] * j
            leds.append(("LED%d" % k, ring["R"], th, "centre placeholder [EST] R %.1f" % ring["R"]))
            k += 1
    for name, R, th, why in leds:
        cx, cy = R * math.cos(math.radians(th)), R * math.sin(math.radians(th))
        out.append({"name": name, "kind": "box", "poly": _rot_rect(cx, cy, th, lx, ly), "z": [z1, z1 + lh], "rgb": LED_YELLOW,
                    "attr": {"ref": name, "value": "WS2812B-2020 envelope 2.0 x 2.0 x 0.84", "side": "top (+Z, toward the Face)",
                             "height_mm": lh, "theta_deg": round(th % 360.0, 4), "R": R, "why": why, "src": "provisional brief"}})
    return out


def pcb_doc(placement, outline, placement_path, outline_path):
    src = "%s (+ %s)" % (placement_path, outline_path)
    return {"boards": [{"name": "MOCK_PCB_BRAIN", "specs": brain_specs(placement, outline, src)},
                       {"name": "MOCK_PCB_LIGHT", "specs": light_specs(placement, src)}],
            "inputs": {"placement": placement_path, "outline": outline_path, "evidence_class": placement.get("evidence_class")}}


def rect_frame(poly):
    """4-point rectangle -> (centre, u, w, L, W) with w EXACTLY perpendicular to u (Fusion's OrientedBoundingBox3D
    refused the 0.001-rounded courtyard corners: "invalid argument widthDirection").  PURE."""
    p = poly
    ux, uy = p[1][0] - p[0][0], p[1][1] - p[0][1]
    L = math.hypot(ux, uy)
    u = (ux / L, uy / L)
    w = (-u[1], u[0])
    vx, vy = p[3][0] - p[0][0], p[3][1] - p[0][1]
    W = abs(vx * w[0] + vy * w[1])
    c = (0.25 * sum(q[0] for q in p), 0.25 * sum(q[1] for q in p))
    return c, u, w, L, W


# ----------------------------------------------------------------------------------------------------- Fusion side
def _box(poly, z0, z1):
    import icefinder_v0_fx as FX
    c, u, w, L, W = rect_frame(poly)
    return FX.obb((c[0], c[1], 0.5 * (z0 + z1)), (u[0], u[1], 0.0), (w[0], w[1], 0.0), L, W, z1 - z0)


def build_pcb_mocks(parent_comp, doc):
    """-> {board name: {"occurrence", "bodies": {name: body}, "metrics"}}.  Raises on any non-solid / missing body."""
    import adsk.core
    import adsk.fusion
    import icefinder_v0_fx as FX
    out = {}
    for bd in doc["boards"]:
        occ = FX.new_component(parent_comp, bd["name"])
        comp = occ.component
        temps, tnames, made = [], [], {}
        for s in bd["specs"]:
            z0, z1 = s["z"]
            if s["kind"] == "box":
                temps.append(_box(s["poly"], z0, z1)); tnames.append(s)
            elif s["kind"] in ("cyl", "cyl_board"):
                temps.append(FX.cyl_z(s["xy"][0], s["xy"][1], z0, z1, s["r"])); tnames.append(s)
        if temps:
            for b, s in zip(FX.add_bodies(comp, temps, bd["name"] + " boxes"), tnames):
                b.name = s["name"]
                made[s["name"]] = (b, s)
        for s in bd["specs"]:
            if s["kind"] in ("poly", "board"):
                b = FX.prism_poly(comp, s["poly"], s["z"][0], s["z"][1], s["name"])
                if s["kind"] == "board" and s.get("holes"):
                    tools = FX.add_bodies(comp, [FX.cyl_z(h["xy"][0], h["xy"][1], s["z"][0] - 1.0, s["z"][1] + 1.0, h["d"] / 2.0)
                                                 for h in s["holes"]], s["name"] + " holes")
                    coll = adsk.core.ObjectCollection.create()
                    for t in tools:
                        coll.add(t)
                    ci = comp.features.combineFeatures.createInput(b, coll)
                    ci.operation = adsk.fusion.FeatureOperations.CutFeatureOperation
                    ci.isKeepToolBodies = False
                    comp.features.combineFeatures.add(ci)
                b.name = s["name"]
                made[s["name"]] = (b, s)
        metrics = {"bodies": len(made), "paint_errors": [], "not_solid": []}
        bodies = {}
        for name, (b, s) in made.items():
            if not b.isSolid:
                metrics["not_solid"].append(name)
            ok, err = FX.paint(b, s["rgb"], "IF0_PCB_%02X%02X%02X" % tuple(s["rgb"]))
            if not ok:
                metrics["paint_errors"].append([name, err])
            b.attributes.add(ATTR_GROUP, "part", json.dumps(s["attr"], sort_keys=True))
            bodies[name] = b
        if len(bodies) != len(bd["specs"]):
            raise PcbMockError("%s: built %d bodies of %d specs" % (bd["name"], len(bodies), len(bd["specs"])))
        if metrics["not_solid"]:
            raise PcbMockError("%s: not solid %s" % (bd["name"], metrics["not_solid"]))
        metrics["kinds"] = {k: sum(1 for s in bd["specs"] if s["kind"] == k) for k in ("board", "cyl_board", "box", "cyl", "poly")}
        out[bd["name"]] = {"occurrence": occ, "bodies": bodies, "metrics": metrics}
    return out


def pcb_interference(pcb, targets, tol_mm3):
    """Every PCB body vs every target body (and brain vs light) -> rows with mm3 > tol.  Temporary copies only."""
    import icefinder_v0_fx as FX
    rows = []
    for bname, rec in pcb.items():
        for n, b in rec["bodies"].items():
            for tn, tb in targets.items():
                v = FX.intersect_volume(b, tb)
                if v > tol_mm3:
                    rows.append({"pcb": bname, "part": n, "target": tn, "vol_mm3": round(v, 4)})
    names = sorted(pcb)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            for n, b in pcb[names[i]]["bodies"].items():
                for m, c in pcb[names[j]]["bodies"].items():
                    v = FX.intersect_volume(b, c)
                    if v > tol_mm3:
                        rows.append({"pcb": names[i], "part": n, "target": "%s:%s" % (names[j], m), "vol_mm3": round(v, 4)})
    return rows


# ======================================================================================================================
# Contract 0.3: light board from the CAD plan (00_contract/cad_plan_v03.json): real outline (d63 core + MODE / slide tabs),
# H1..H3 clearance holes, J102 plug half on the brain J4, SW101 / SW102 bodies + knobs, GNSS / IMU / compass / bulk-bank
# envelopes from the mechanical zone map, 78 LEDs.  Every spec carries "policy": gate (a real part) or report (a zone).
# ======================================================================================================================
def _rs_rect(deg, r0, r1, s0, s1):
    a = math.radians(deg)
    u, v = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    return [[u[0] * r + v[0] * s, u[1] * r + v[1] * s] for r, s in ((r0, s0), (r1, s0), (r1, s1), (r0, s1))]


def light_specs_v03(P3, placement, variant, src):
    L = P3["light"]
    z0, z1 = L["z"]
    out = [{"name": "LIGHT_BOARD", "kind": "board", "poly": _ring(L["outline_xy"]), "z": [z0, z1], "rgb": BOARD_GREEN, "policy": "gate",
            "holes": [{"name": h["name"], "xy": h["xy"], "d": h["d"]} for h in L["holes"]],
            "attr": {"ref": "LIGHT_BOARD", "value": "FR4 0.8, d63 core + MODE / slide tabs (contract 0.3)", "src": "cad_plan_v03.light",
                     "status": L["status"]}}]
    j4 = [p for p in placement[variant]["parts"] if p["ref"] == "J4"][0]
    zc = P3["interconnect"]["z_light_half"]
    sp = _part_spec(dict(j4, ref="J102", part="Molex 53916-0208 plug (light underside)", side="light underside", height_mm=round(zc[1] - zc[0], 4),
                         z_range=zc), src)
    sp["attr"]["courtyard"] = "the brain J4 courtyard (mated pair, same XY)"
    sp["policy"] = "gate"
    out.append(sp)
    for key, ref in (("mode", "SW101"), ("slide", "SW102")):
        c = P3[key]
        deg = c["theta_deg"]
        hs = c["knob"]["body_s_half"]
        body = _rs_rect(deg, c["body_R"][0], c["body_R"][1], -hs, hs)
        out.append({"name": ref, "kind": "box", "poly": body, "z": list(c["body_z"]), "rgb": TALL_ORANGE, "policy": "gate",
                    "attr": {"ref": ref, "value": c["part"], "side": "light underside", "height_mm": round(c["body_z"][1] - c["body_z"][0], 3),
                             "src": "cad_plan_v03.%s (control_poses_z7.93)" % key}})
        kw = 0.5 * c["knob"]["w"]
        s_c = 0.0 if key == "mode" else c["knob"]["pos"][1]
        out.append({"name": ref + "_KNOB", "kind": "box", "poly": _rs_rect(deg, c["knob"]["R"][0] - 0.05, c["knob"]["R"][1], s_c - kw, s_c + kw),
                    "z": list(c["knob"]["z"]), "rgb": TALL_ORANGE, "policy": "gate",
                    "attr": {"ref": ref + "_KNOB", "value": "actuator of %s (knob position %+.2f)" % (c["part"], s_c), "side": "light underside",
                             "height_mm": round(c["knob"]["z"][1] - c["knob"]["z"][0], 3), "src": "study 13 parts table"}})
    zones = (P3.get("reservations") or {}).get("light_zones") or {}
    zz = P3.get("light_part_z") or {}
    if "GNSS_cluster" in zones:
        for i, poly in enumerate(zones["GNSS_cluster"]["polygons_xy"]):
            p = _ring(poly)
            tall = abs(_area(p)) > 8.0
            z = zz.get("U4", [5.43, 7.93]) if tall else zz.get("C9", [7.38, 7.93])
            out.append({"name": "GNSS_%d" % i, "kind": "poly", "poly": p, "z": list(z), "rgb": TALL_ORANGE if tall else LOW_ORANGE, "policy": "gate",
                        "attr": {"ref": "GNSS cluster %d" % i, "value": zones["GNSS_cluster"].get("parts"), "side": "light underside",
                                 "height_tag": "[EST] polygon > 8 mm2 = U4 / J3 2.5 tall, else 0.55", "src": "light zones GNSS_cluster"}})
    for zk, ref, zkey in (("IMU_zone", "U5_ZONE", "U5"), ("compass_candidate", "U6_ZONE", "U6")):
        if zk in zones and zkey in zz:
            for i, poly in enumerate(zones[zk]["polygons_xy"]):
                if zk == "IMU_zone":   # design decision [D] (RF report): IMU zone compacted to t 4.0..7.5 (coax corridors beside it)
                    poly = _clip_t(_ring(poly), 4.0, 7.5)
                out.append({"name": "%s_%d" % (ref, i), "kind": "poly", "poly": _ring(poly), "z": list(zz[zkey]), "rgb": LOW_ORANGE, "policy": "gate",
                            "attr": {"ref": ref, "value": zones[zk].get("parts"), "side": "light underside", "src": "light zones %s (zone envelope)" % zk}})
    for c in P3.get("bulk_caps") or []:
        out.append({"name": c["ref"].split()[0], "kind": "box" if _is_rect(_ring(c["poly_xy"])) else "poly", "poly": _ring(c["poly_xy"]), "z": list(c["z"]),
                    "rgb": TALL_ORANGE, "policy": "gate",
                    "attr": {"ref": c["ref"], "value": "KEMET T520B 330u courtyard envelope", "side": "light underside", "src": "bulk_bank_v03"}})
    led = P3["optics"]["leds"]
    lx, ly, lh = led["body"]
    # contract optics.leds = the light r1.0 placed positions (design decision; the centre-ring estimates are gone): ring ids 0..59, centre 60..77
    for r in led["ring"]["positions"] + led["centre"]["positions"]:
        cx, cy = r["xy"]
        th = math.degrees(math.atan2(cy, cx))
        rot = r["rot_deg"] if r["rot_deg"] is not None else th
        out.append({"name": "LED%d" % r["id"], "kind": "box", "poly": _rot_rect(cx, cy, rot, lx, ly), "z": [z1, z1 + lh], "rgb": LED_YELLOW, "policy": "gate",
                    "attr": {"ref": r["ref"], "value": led["part"], "side": "top", "height_mm": lh, "theta_deg": round(th % 360.0, 4),
                             "R": round(math.hypot(cx, cy), 4)}})
    return out


def _clip_t(poly, t0, t1):
    """Sutherland-Hodgman clip of an xy polygon to the drawer-frame band t0 <= t <= t1 (t = -0.866 x + 0.5 y)."""
    def t_of(q):
        return -0.8660254 * q[0] + 0.5 * q[1]

    def clip(pts, keep, lim):
        out = []
        for i in range(len(pts)):
            a, b = pts[i - 1], pts[i]
            ia, ib = keep(t_of(a)), keep(t_of(b))
            if ib:
                if not ia:
                    u = (lim - t_of(a)) / (t_of(b) - t_of(a))
                    out.append([a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1])])
                out.append(b)
            elif ia:
                u = (lim - t_of(a)) / (t_of(b) - t_of(a))
                out.append([a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1])])
        return out
    p = clip(poly, lambda t: t >= t0, t0)
    return clip(p, lambda t: t <= t1, t1)


def _area(p):
    return 0.5 * sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p)))


# brain parts the partition moved to the light underside (repack v03 removes them; study 4 still carries them)
PARTITION_MOVED = ("U4", "C9", "C20", "R21", "C21", "J3", "U5", "C10", "C11", "U6", "C12", "C13")


def pcb_doc_v03(placement, outline, P3, placement_path, outline_path):
    variant = P3["brain"]["variant"]
    src = "%s (+ %s)" % (placement_path, outline_path)
    pl = dict(placement)
    if variant == "parts":       # contract 0.4: the canonical KiCad read-back (brain_placed.json), DNP parts carry no body
        pl = dict(placement, variant_flex={"parts": [p for p in placement["parts"] if not p.get("dnp")]})
    elif variant != "variant_flex":
        pl = dict(placement, variant_flex=placement[variant])
    brain = brain_specs(pl, outline, src)
    u = P3["usb"]   # J1: the receptacle BODY (study 13 Ub), not the courtyard (courtyard reaches R 37.56, past the 37.25 skin)
    for s in brain:
        if s["name"] == "J1":
            s.update({"kind": "box", "poly": _rs_rect(150.0, u["receptacle_R"][0], u["receptacle_R"][1], -u["receptacle_w"] / 2.0, u["receptacle_w"] / 2.0),
                      "z": list(u["receptacle_z"])})
            s["attr"]["height_tag"] = "GCT USB4110 body R %s w %.2f Z %s (study 13 Ub), not the courtyard" % (u["receptacle_R"], u["receptacle_w"], u["receptacle_z"])
    for s in brain:
        s["policy"] = "report" if s["name"] in PARTITION_MOVED else "gate"
    return {"boards": [{"name": "MOCK_PCB_BRAIN", "specs": brain},
                       {"name": "MOCK_PCB_LIGHT", "specs": light_specs_v03(P3, pl, "variant_flex", "cad_plan_v03")}],
            "inputs": {"placement": placement_path, "outline": outline_path, "variant": variant, "contract_sha256": P3["contract_sha256"],
                       "evidence_class": placement.get("evidence_class")}}


def pcb_policy(doc):
    return {(bd["name"], s["name"]): s.get("policy", "report") for bd in doc["boards"] for s in bd["specs"]}


# ======================================================================================================================
# Placed boards (KiCad placement read-backs): brain r10.0 + light r1.0.  One body per populated part (courtyard over its
# z_range); DNP parts skipped (listed).  Exceptions [D], each listed in the spec attribute:
#   J1 (brain), SW101 / SW102 (light): the courtyard includes pads / keep-out margins that reach through the skin or into
#   the Lid back-stop posts by design, so the real BODY (+ knob) from the contract pose is built instead, if the placed
#   pose matches the contract pose within 0.3 mm (else the courtyard, loud).
# ======================================================================================================================
def _placed_part_specs(parts, src, skip):
    out, dnp = [], []
    for p in parts:
        if p.get("dnp"):
            dnp.append(p["ref"])
            continue
        if p["ref"] in skip:
            continue
        sp = _part_spec(dict(p, part=p.get("value") or p.get("part")), src)
        sp["policy"] = "gate"
        out.append(sp)
    return out, dnp


def pcb_doc_placed(brain, brain_outline, light, P3, brain_path, light_path, outline_path):
    import icefinder_v0_geom as G
    u = P3["usb"]
    by_b = {p["ref"]: p for p in brain["parts"]}
    by_l = {p["ref"]: p for p in light["parts"]}
    notes = []
    # ---- brain
    bz = brain["z"]
    holes = []
    for k, h in sorted(brain_outline.get("holes", {}).items()):
        dts = h["dt"] if isinstance(h["dt"][0], list) else [h["dt"]]
        for dt in dts:
            holes.append({"name": k, "xy": list(G.dt2xy(dt[0], dt[1])), "d": h["d"]})
    bspecs = [{"name": "BRAIN_BOARD", "kind": "board", "poly": simplify(brain_outline["vertices_xy"], 0.005), "z": [bz["brain_bottom"], bz["brain_top"]],
               "holes": holes, "rgb": BOARD_GREEN, "policy": "gate",
               "attr": {"ref": "BRAIN_BOARD", "value": "FR4 1.6 r10.0", "src": outline_path}}]
    skip_b = set()
    j1 = by_b.get("J1")
    if j1:
        a = math.degrees(math.atan2(j1["y"], j1["x"])) % 360.0
        if abs(a - 150.0) < 1.0:
            skip_b.add("J1")
            bspecs.append({"name": "J1", "kind": "box", "poly": _rs_rect(150.0, u["receptacle_R"][0], u["receptacle_R"][1], -u["receptacle_w"] / 2.0,
                                                                         u["receptacle_w"] / 2.0),
                           "z": list(u["receptacle_z"]), "rgb": TALL_ORANGE, "policy": "gate",
                           "attr": {"ref": "J1", "value": j1.get("value"), "side": "top", "src": brain_path,
                                    "height_tag": "GCT USB4110 BODY at the contract pose (placed J1 at %.2f deg); the courtyard reaches R 37.88 past the 37.25 skin" % a}})
        else:
            notes.append("J1 placed at %.2f deg != 150: courtyard used" % a)
    # standoffs H1..H3: the SMTSO2540CTJ BODY (OD 5.56 +0.13 max, L 4.00) at the placed centre, not the d6.5 courtyard [supplier, study 15]
    for k in ("H1", "H2", "H3"):
        h = by_b.get(k)
        if h:
            skip_b.add(k)
            bspecs.append({"name": k, "kind": "cyl", "xy": [h["x"], h["y"]], "r": 0.5 * (5.56 + 0.13), "z": list(h["z_range"]), "rgb": TALL_ORANGE,
                           "policy": "gate", "attr": {"ref": k, "value": "UNTHREADED brass SMT spacer L 4.00 (SMTSO2540CTJ size/footprint; "
                                                                         "design decision)", "side": "top", "src": brain_path,
                                                      "height_tag": "BODY d5.69 (OD 5.56 + 0.13 tol) x %.2f; courtyard d6.5 not used" % (h["z_range"][1] - h["z_range"][0])}})
    ps, dnp_b = _placed_part_specs(brain["parts"], brain_path, skip_b)
    bspecs += ps
    # ---- light
    lz = light["board_z"]
    lspecs = [{"name": "LIGHT_BOARD", "kind": "board", "poly": simplify([list(G.dt2xy(q[0], q[1])) for q in light["outline_dt"]], 0.005),
               "z": [lz["underside"], lz["top"]], "holes": [{"name": h["name"], "xy": h["xy"], "d": h["dia_mm"]} for h in light["holes"]]
               + [{"name": "MIC_PORT", "xy": light["mic_port"]["xy"], "d": light["mic_port"]["dia_mm"]}],
               "rgb": BOARD_GREEN, "policy": "gate", "attr": {"ref": "LIGHT_BOARD", "value": "FR4 0.8 r1.0", "src": light_path}}]
    skip_l = set()
    for key, ref in (("mode", "SW101"), ("slide", "SW102")):
        c = P3[key]
        p = by_l.get(ref)
        if p is None:
            notes.append("%s not in the light placement" % ref)
            continue
        a = math.degrees(math.atan2(p["y"], p["x"])) % 360.0
        R = math.hypot(p["x"], p["y"])
        if abs(a - c["theta_deg"]) < 0.5 and abs(R - c["origin_R"]) < 0.3:
            skip_l.add(ref)
            deg = c["theta_deg"]
            hs = c["knob"]["body_s_half"]
            lspecs.append({"name": ref, "kind": "box", "poly": _rs_rect(deg, c["body_R"][0], c["body_R"][1], -hs, hs), "z": list(c["body_z"]),
                           "rgb": TALL_ORANGE, "policy": "gate",
                           "attr": {"ref": ref, "value": p.get("value"), "side": "light underside", "src": light_path,
                                    "height_tag": "BODY at the contract pose (placed %.2f deg R %.2f); courtyard not used (pads / knob margin)" % (a, R)}})
            kw = 0.5 * c["knob"]["w"]
            s_c = 0.0 if key == "mode" else c["knob"]["pos"][1]
            lspecs.append({"name": ref + "_KNOB", "kind": "box", "poly": _rs_rect(deg, c["knob"]["R"][0] - 0.05, c["knob"]["R"][1], s_c - kw, s_c + kw),
                           "z": list(c["knob"]["z"]), "rgb": TALL_ORANGE, "policy": "gate",
                           "attr": {"ref": ref + "_KNOB", "value": "actuator of %s" % p.get("value"), "side": "light underside", "src": "study 13 parts table"}})
        else:
            notes.append("%s placed at %.2f deg R %.2f != contract %.1f / %.2f: courtyard used" % (ref, a, R, c["theta_deg"], c["origin_R"]))
    mp = P3.get("mic_pocket")
    if mp and "U105" in by_l:
        skip_l.add("U105")
        lspecs.append({"name": "U105", "kind": "box", "poly": [list(q) for q in mp["body_poly_xy"]], "z": list(mp["z_body"]), "rgb": LOW_ORANGE,
                       "policy": "gate", "attr": {"ref": "U105", "value": by_l["U105"].get("value"), "side": "top", "src": light_path,
                                                  "height_tag": "T3902 BODY 3.50 x 2.65 x 0.98 [datasheet] at the courtyard centre / orientation; courtyard not used"}})
    ps, dnp_l = _placed_part_specs(light["parts"], light_path, skip_l)
    lspecs += ps
    for s in lspecs:
        if s["name"].startswith("D") and s["name"][1:].isdigit():
            s["rgb"] = LED_YELLOW
    return {"boards": [{"name": "MOCK_PCB_BRAIN", "specs": bspecs}, {"name": "MOCK_PCB_LIGHT", "specs": lspecs}],
            "inputs": {"brain": brain_path, "light": light_path, "outline": outline_path, "dnp_skipped": {"brain": dnp_b, "light": dnp_l},
                       "notes": notes, "brain_checks": brain.get("checks"), "evidence_class": [brain.get("evidence_class"), light.get("evidence_class")]}}
