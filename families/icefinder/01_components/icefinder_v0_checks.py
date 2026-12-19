"""IceFinder_v0 - verification: probe specs (pure) + Fusion checks (adsk inside the functions).

probe_specs(P, X, B, R)  PURE: point-containment probes proving each delta feature (material where it must exist, void
                         where an opening must stay open) and its untouched neighbours.  Every Lid / shell op name of
                         icefinder_v0_lid.lid_ops / icefinder_v0_shell.shell_ops has >= 1 probe (offline test).
Fusion checks            run_probes, static_interference (TBM pairwise intersections with a designed-contact allow
                         list), drawer_sweep, stem_press, usb_plug, screwdriver, chassis_insertion, min_clearances.
                         All motion bodies are TEMPORARY (never added to the design, never exported).
"""
import math

import icefinder_v0_geom as G


def _rsz(deg, r, s, z):
    x, y = G.rs2xy(deg, r, s)
    return [round(x, 6), round(y, 6), z]


def _dtz(d, t, z):
    x, y = G.dt2xy(d, t)
    return [round(x, 6), round(y, 6), z]


def _ref(R, g, k):
    return R[g][k]["value"]


def probe_specs(P, X, B, R):
    ms = P["mode_switch"]
    deg = ms["deg"]
    zf = P["z"]["lid_face"]
    zr = P["z"]["lid_rear"]
    zb = P["z"]["board_bottom"]
    xl = X["xiao_lid"]
    bl = X["button_base_lid"]
    v2s = X["button_base_shell"]
    lip = _ref(R, "lid", "lip")
    tg = _ref(R, "lid", "usb_tongue")
    R_od = _ref(R, "shell", "r_outer")
    out = []

    def pr(body, op, xyz, expect, why):
        out.append({"body": body, "op": op, "xyz": [round(v, 6) for v in xyz], "expect": expect, "why": why})

    # ---- Lid ----------------------------------------------------------------------------------------------
    rmid = 0.5 * (xl["pad"]["r"][0] + xl["pad"]["r"][1])
    pr("lid", "remove XIAO pad + side walls", _rsz(xl["deg"], rmid, 0.0, 0.5 * (zf + xl["pad"]["z_top"])), "outside", "base glue pad volume is void")
    sw_mid = xl["s_half"] - 0.6
    pr("lid", "remove XIAO pad + side walls", _rsz(xl["deg"], rmid, sw_mid, 3.0), "outside", "base +s side wall is void")
    pr("lid", "remove XIAO pad + side walls", _rsz(xl["deg"], rmid, -sw_mid, 3.0), "outside", "base -s side wall is void")
    xf = R["drawer"]["hook_X_f"]["value"]
    pr("lid", "remove XIAO pad + side walls", _dtz(0.5 * (xf["d"][0] + xf["d"][1]), 0.5 * (xf["t"][0] + xf["t"][1]), 2.0), "inside",
       "neighbour: X_f hook column untouched (its face is coplanar with the removal)")
    pr("lid", "remove XIAO pad + side walls", _rsz(xl["deg"], rmid, 0.0, 0.5 * (zr + zf)), "inside", "neighbour: Lid disc under the pad")
    # cradle removal (above the lip top / inside the lip ring)
    pr("lid", "remove MODE cradle above the lip top", _rsz(deg, 30.5, bl["cradle_s_half"] - 0.6, 1.0), "outside", "base cradle side wall is void")
    pr("lid", "remove MODE cradle above the lip top", _rsz(deg, ms["backstop"]["R"][1] + 0.5, 0.0, 3.0), "outside",
       "base pillar/fillet zone beyond the new rib is void")
    pr("lid", "remove MODE cradle inside the lip ring", _rsz(deg, 31.0, bl["cradle_s_half"] - 0.6, 0.5 * (zf + lip["z_top"])), "outside",
       "base cradle wall below the lip top (inside the lip ring) is void")
    a_keep = math.degrees(math.asin((ms["lid_lip_cut"]["s_half"] + 0.25) / 33.11))
    pr("lid", "remove MODE cradle inside the lip ring", [33.11 * math.cos(math.radians(deg + a_keep)), 33.11 * math.sin(math.radians(deg + a_keep)),
                                                         0.5 * (zf + lip["z_top"])], "inside", "neighbour: lip kept beside the widened cut (+s)")
    pr("lid", "remove MODE cradle inside the lip ring", [33.11 * math.cos(math.radians(deg - a_keep)), 33.11 * math.sin(math.radians(deg - a_keep)),
                                                         0.5 * (zf + lip["z_top"])], "inside", "neighbour: lip kept beside the widened cut (-s)")
    lc = ms["lid_lip_cut"]
    pr("lid", "widen the Lid lip cut", _rsz(deg, 33.1, lc["s_half"] - 0.2, 0.5 * (zf + lip["z_top"])), "outside", "lip cut |s| <= %.2f open" % lc["s_half"])
    # tongue
    pr("lid", "trim the USB tongue upper block", _rsz(150.0, 0.5 * (tg["r_in"] + P["params"]["tongue_upper_r_in"]), 0.0,
                                                      0.5 * (tg["wing_z_top"] + tg["upper_z_top"])), "outside", "upper block trimmed to R %.2f" % P["params"]["tongue_upper_r_in"])
    pr("lid", "trim the USB tongue upper block", _rsz(150.0, 0.5 * (P["params"]["tongue_upper_r_in"] + tg["upper_r_out"]), 0.0,
                                                      0.5 * (tg["wing_z_top"] + tg["upper_z_top"])), "inside", "neighbour: upper block (plug stop) kept outboard")
    pr("lid", "trim the USB tongue upper block", _rsz(150.0, 33.0, 0.0, 0.5 * (zf + tg["wing_z_top"])), "inside", "neighbour: tongue wing kept")
    # recess
    rc = ms["lid_recess"]
    pr("lid", "MODE Lid recess (hold-down)", _rsz(deg, 31.5, 0.0, 0.5 * (rc["floor_z"] + zf)), "outside", "recess open (depth %.2f)" % rc["depth"])
    pr("lid", "MODE Lid recess (hold-down)", _rsz(deg, 31.5, 0.0, 0.5 * (zr + rc["floor_z"])), "inside", "skin %.2f under the recess" % rc["skin"])
    pr("lid", "MODE Lid recess (hold-down)", _rsz(deg, 31.5, rc["s_half"] + 0.5, 0.5 * (rc["floor_z"] + zf)), "inside", "neighbour: disc beside the recess")
    # bosses + holes
    for s in P["supports"]["bosses"]:
        x, y = s["xy"]
        hr = s["insert"]["hole_d"] / 2.0
        br = s["boss"]["d"] / 2.0
        u = (x / math.hypot(x, y), y / math.hypot(x, y))
        q = [x - u[0] * 0.5 * (hr + br), y - u[1] * 0.5 * (hr + br)]
        pr("lid", "insert boss %s" % s["name"], [q[0], q[1], 0.5 * (zf + zb)], "inside", "boss wall between the hole and the OD")
        pr("lid", "insert boss %s" % s["name"], [x - u[0] * (br + 0.3), y - u[1] * (br + 0.3), zb - 0.5], "outside", "air beside the boss")
        pr("lid", "insert hole %s" % s["name"], [x, y, 0.5 * (s["insert"]["hole_z"][0] + zb)], "outside", "insert hole open")
        pr("lid", "insert hole %s" % s["name"], [x, y, 0.5 * (zf + s["insert"]["hole_z"][0])], "inside", "solid %.2f under the hole" % s["boss"]["solid_below_hole"])
    bs = ms["backstop"]
    pr("lid", "MODE backstop rib (merged with B2)", _rsz(deg, 0.5 * (bs["R"][0] + bs["R"][1]), 0.0, 0.5 * (zf + bs["z"][1])), "inside", "rib material")
    pr("lid", "MODE backstop rib (merged with B2)", _rsz(deg, 0.5 * (bs["R"][0] + bs["R"][1]), 0.0, bs["z"][1] + 0.3), "outside", "air over the rib top")
    # deck
    tm, tp = R["drawer"]["hook_T-"]["value"], R["drawer"]["hook_T+"]["value"]
    cd = P["params"]["channel_d"]
    dkz = P["wires"]["deck"]["z"]
    dmid = 0.5 * (cd[0] + cd[1])
    tmid = 0.5 * (tm["t"][1] + tp["t"][0])
    pr("lid", "wire deck on hook columns T- / T+", _dtz(dmid, tmid, 0.5 * (dkz[0] + dkz[1])), "inside", "deck bridges the band")
    pr("lid", "wire deck on hook columns T- / T+", _dtz(dmid, tmid, dkz[0] - 0.3), "outside", "band open under the deck (tail tabs / spring pass)")
    pr("lid", "wire deck on hook columns T- / T+", _dtz(dmid, tmid, dkz[1] + 0.3), "outside", "bundle room over the deck")
    pr("lid", "wire deck on hook columns T- / T+", _dtz(dmid, 0.5 * (tm["t"][0] + tm["t"][1]), tm["z_top"] - 1.0), "inside", "neighbour: T- column")

    # ---- shell --------------------------------------------------------------------------------------------
    bo = ms["boss"]
    us = ms["u_slot"]
    pk = ms["shell_pocket"]
    hw = us["w"] / 2.0
    za = ms["axis_z"]
    pr("shell", "remove the base button boss (outside the OD)", _rsz(deg, v2s["boss_R"][1] - 0.4, v2s["boss_D_r"] - 0.4, za), "outside",
       "old boss flank beyond the new boss width is void")
    pr("shell", "remove the base button boss (outside the OD)", _rsz(deg, bo["R"][1] + 0.3, 0.0, za + 0.5 * bo["w"] + 0.5), "outside",
       "old boss beyond the new face R %.2f is void" % bo["R"][1])
    pr("shell", "fill the base U-slot + overtravel step", _rsz(deg, 37.0, 0.5 * v2s["u_slot_w"] - 0.65, v2s["z_c"] - 2.0),
       "inside", "old slot flank zone (inside the base slot, outside the new one) is wall again")
    pr("shell", "fill the base U-slot + overtravel step", _rsz(deg, 37.0, 0.0, 0.5 * (us["crown_z"] + v2s["u_slot_crown_z"])), "inside",
       "old slot centre above the new crown %.2f is wall again" % us["crown_z"])
    pr("shell", "fill the base U-slot + overtravel step", _rsz(deg, 37.0, hw + 0.4, 0.5 * (us["z"][0] + za)), "inside",
       "old slot zone beside the new slot is wall")
    pr("shell", "new MODE boss (D, 45-deg +Z chamfer, rounds)", _rsz(deg, bo["R"][1] - 0.2, 0.5 * bo["w"] - 1.0, 0.5 * (bo["z"][0] + za)), "inside",
       "boss flank material")
    pr("shell", "new MODE boss (D, 45-deg +Z chamfer, rounds)", _rsz(deg, bo["R"][1] - 0.2, 0.0, za + 0.5 * bo["w"] - 0.2), "inside", "boss D top")
    pr("shell", "new MODE boss (D, 45-deg +Z chamfer, rounds)", _rsz(deg, bo["R"][1] - 0.2, 0.0, za + 0.5 * bo["w"] + 0.6), "outside", "air over the D top")
    pr("shell", "new MODE boss (D, 45-deg +Z chamfer, rounds)", _rsz(deg, bo["R"][1] + 0.2, 0.0, za + 0.5 * bo["w"] - 0.5), "outside", "air beyond the face")
    pr("shell", "MODE switch-body pocket (rear-open)", _rsz(deg, 0.5 * (pk["R"][0] + pk["R"][1]), 0.0, 2.0), "outside", "pocket open")
    pr("shell", "MODE switch-body pocket (rear-open)", _rsz(deg, 0.5 * (pk["R"][0] + pk["R"][1]), pk["s_half"] - 0.2, pk["z"][1] - 0.2), "outside", "pocket corner")
    pr("shell", "MODE switch-body pocket (rear-open)", _rsz(deg, 0.5 * (pk["R"][0] + pk["R"][1]), 0.0, pk["z"][1] + 0.4), "inside", "wall over the pocket")
    pr("shell", "MODE switch-body pocket (rear-open)", _rsz(deg, 0.5 * (pk["R"][0] + pk["R"][1]), pk["s_half"] + 0.4, 2.0), "inside", "wall beside the pocket")
    pr("shell", "MODE stem U-slot (rear-open) + lead-in", _rsz(deg, 37.0, 0.0, za), "outside", "slot open on the stem axis")
    pr("shell", "MODE stem U-slot (rear-open) + lead-in", _rsz(deg, 37.0, 0.0, us["crown_z"] - 0.1), "outside", "slot open under the crown")
    pr("shell", "MODE stem U-slot (rear-open) + lead-in", _rsz(deg, 37.0, 0.0, us["crown_z"] + 0.15), "inside", "crown material")
    pr("shell", "MODE stem U-slot (rear-open) + lead-in", _rsz(deg, 37.0, hw - 0.1, -4.0), "outside", "slot open to the rear face (rear-open)")
    pr("shell", "MODE stem U-slot (rear-open) + lead-in", _rsz(deg, 37.0, hw + 0.15, za), "inside", "slot flank material")
    lead = B["mode_slot_leadin"]
    pr("shell", "MODE stem U-slot (rear-open) + lead-in", _rsz(deg, bo["R"][1] - 0.05, hw + lead - 0.15, za - 1.0), "outside", "45-deg lead-in at the face")
    # shell neighbours far from the MODE edit: OD wall at 194.5 + 20 deg, USB opening at 150
    pr("shell", "remove the base button boss (outside the OD)", _rsz(deg + 20.0, 36.0, 0.0, 0.0), "inside", "neighbour: plain wall 20 deg away")
    pr("shell", "fill the base U-slot + overtravel step", _rsz(150.0, 36.0, 0.0, 2.0), "outside", "neighbour: USB opening still open")
    return out


# ----------------------------------------------------------------------------------------------
# designed contacts / policies (pure)
# ----------------------------------------------------------------------------------------------
DESIGNED_CONTACTS = [
    # (a prefix, b prefix, why)
    ("MOCK_INSERT_M2x3", "IF0 03 Back Lid", "heat-set insert OD 3.6 in the d 3.2 hole (melts in by design)"),
    ("MOCK_SCREW_M2x4", "MOCK_INSERT_M2x3", "screw thread engages the insert (modelled d 2.0 = insert bore)"),
]


def designed(a, b):
    for x, y, why in DESIGNED_CONTACTS:
        if (a.startswith(x) and b.startswith(y)) or (a.startswith(y) and b.startswith(x)):
            return why
    return None


# ----------------------------------------------------------------------------------------------
# Fusion checks
# ----------------------------------------------------------------------------------------------
def run_probes(bodies, specs):
    """bodies: {'lid': body, 'shell': body, ...}; specs from probe_specs. -> (rows, failures)"""
    import icefinder_v0_fx as FX
    rows, bad = [], []
    for sp in specs:
        got = FX.contains(bodies[sp["body"]], sp["xyz"])
        ok = got == sp["expect"]
        row = dict(sp, got=got, ok=ok)
        rows.append(row)
        if not ok:
            bad.append(row)
    return rows, bad


def static_interference(named, policy, tol_mm3):
    """named: {name: body (design or temp)}; policy: {name: 'gate'|'report'}.  Pairwise TBM intersections with a bbox
    prefilter.  -> (rows, gate_failures).  Designed contacts are listed, never gated."""
    import icefinder_v0_fx as FX
    names = sorted(named)
    boxes = {n: FX.bbox_mm(named[n]) for n in names}
    rows, bad = [], []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if not FX.bbox_overlap(boxes[a], boxes[b]):
                continue
            v = FX.intersect_volume(named[a], named[b])
            if v <= tol_mm3:
                continue
            why = designed(a, b)
            pol = "designed" if why else ("report" if "report" in (policy.get(a, "gate"), policy.get(b, "gate")) else "gate")
            row = {"a": a, "b": b, "vol_mm3": round(v, 5), "policy": pol, "why": why}
            rows.append(row)
            if pol == "gate":
                bad.append(row)
    return rows, bad


def _translated(body, v):
    import icefinder_v0_fx as FX
    return FX.translate(FX.copy(body), v[0], v[1], v[2])


def motion_check(moving, fixed, offsets, tol_mm3, label):
    """moving: {name: body}; fixed: {name: body}; offsets: [(dx, dy, dz)] mm.  Every moving copy at every offset vs every
    fixed body (bbox prefilter).  -> {"poses": n, "hits": [...], "max_vol": v}"""
    import icefinder_v0_fx as FX
    hits = []
    vmax = 0.0
    fboxes = {n: FX.bbox_mm(b) for n, b in fixed.items()}
    for off in offsets:
        for mn, mb in moving.items():
            t = _translated(mb, off)
            tb = FX.bbox_mm(t)
            for fn, fb in fixed.items():
                if not FX.bbox_overlap(tb, fboxes[fn]):
                    continue
                v = FX.intersect_volume(t, fb)
                vmax = max(vmax, v)
                if v > tol_mm3:
                    hits.append({"moving": mn, "fixed": fn, "offset": [round(c, 4) for c in off], "vol_mm3": round(v, 5)})
    return {"label": label, "poses": len(offsets), "hits": hits[:40], "n_hits": len(hits), "max_vol_mm3": round(vmax, 6)}


def drawer_offsets(R, step):
    """Drawer travel along +d: the push-in overtravel (-1.0), home, every `step`, the full pull-out 48.92."""
    ov = R["drawer"]["overtravel_in"]["value"]
    tr = R["drawer"]["travel_out"]["value"]
    xs = [-ov, 0.0]
    x = step
    while x < tr:
        xs.append(x)
        x += step
    xs.append(tr)
    c, s = math.cos(math.radians(60.0)), math.sin(math.radians(60.0))
    return [(x * c, x * s, 0.0) for x in xs]


def insertion_offsets(depth, step):
    """Chassis insertion along +Z: start `depth` below home, every `step`, home last."""
    zs = []
    z = -depth
    while z < 0.0:
        zs.append(z)
        z += step
    zs.append(0.0)
    return [(0.0, 0.0, z) for z in zs]


def motion_bodies_usb(P, X):
    """Temporary USB plug bodies (mm): the metal shell from the receptacle front out through the wall, and the overmold
    from the plug stop (the tongue upper block's outer face) outward."""
    import icefinder_v0_fx as FX
    u = X["usb_plug_EST"]
    tg_out = X["usb_tongue_measured"]["upper"]["r_out"]
    R_front = P["usb"]["front_R"]
    z = P["usb"]["axis_z"]
    metal = FX.box_rs(150.0, R_front, R_front + u["overmold_len"], -u["metal_w"] / 2.0, u["metal_w"] / 2.0, z - u["metal_h"] / 2.0, z + u["metal_h"] / 2.0)
    over = FX.box_rs(150.0, tg_out + 0.01, tg_out + 0.01 + u["overmold_len"], -u["overmold_w"] / 2.0, u["overmold_w"] / 2.0,
                     z - u["overmold_h"] / 2.0, z + u["overmold_h"] / 2.0)
    return {"MOTION_USB_PLUG_METAL": metal, "MOTION_USB_OVERMOLD": over}


def motion_bodies_screwdriver(P, X):
    import icefinder_v0_fx as FX
    sd = X["screwdriver_EST"]
    out = {}
    for s in P["supports"]["bosses"]:
        z0 = s["screw"]["head_z"][1] + 0.01
        out["MOTION_DRIVER_%s" % s["name"].split()[0]] = FX.cyl_z(s["xy"][0], s["xy"][1], z0, z0 + sd["len"], sd["shaft_d"] / 2.0 + sd["clear"])
    return out


def stem_pressed(P):
    """The MODE stem pressed by its travel (temporary), + the pressed proud (pure number)."""
    import icefinder_v0_fx as FX
    ms = P["mode_switch"]
    st = ms["stem"]
    tr = ms["travel"]
    b = FX.cyl_axis(G.rs2xy(ms["deg"], st["R"][0], 0.0) + (ms["axis_z"],), G.rs2xy(ms["deg"], st["R"][1] - tr, 0.0) + (ms["axis_z"],), st["d"] / 2.0)
    return b, st["R"][1] - tr - ms["boss"]["R"][1]


def clearance_pairs(limits, bodies):
    """PURE. limits [(name_a, name_b, min_mm)], bodies {name: body} -> (pairs, missing).

    pairs   [(name_a, body_a, name_b, body_b)] for every limit whose two bodies exist (input order).
    missing [{a, b, min_required, missing: [absent names]}] for every limit with an absent body.
    Every expected pair lands in exactly one of the two lists: a missing body is never dropped silently."""
    pairs, missing = [], []
    for a, b, lim in limits:
        absent = [n for n in (a, b) if n not in bodies]
        if absent:
            missing.append({"a": a, "b": b, "min_required": lim, "missing": absent})
        else:
            pairs.append((a, bodies[a], b, bodies[b]))
    return pairs, missing


def clearance_gates(limits, rows, missing):
    """PURE. -> [(gate name, ok, detail)], exactly one per limit, in the limits' order.

    rows    min_clearances() output [{a, b, mm}] for the measured pairs.
    missing clearance_pairs()'s missing list: each is a FAILED gate naming the absent body.
    A limit with neither a measured row nor a missing entry is a failed gate too (never skipped)."""
    by_pair = dict(((r["a"], r["b"]), r) for r in rows)
    gone = dict(((m["a"], m["b"]), m) for m in missing)
    out = []
    for a, b, lim in limits:
        name = "clearance %s / %s >= %.2f" % (a, b, lim)
        if (a, b) in gone:
            out.append((name, False, "body missing from the build: %s; the clearance was not measured"
                        % ", ".join(gone[(a, b)]["missing"])))
        elif (a, b) in by_pair:
            mm = by_pair[(a, b)]["mm"]
            out.append((name, mm >= lim - 1e-4, mm))
        else:
            out.append((name, False, "no measurement returned for this pair"))
    return out


def min_clearances(pairs):
    """[(name_a, body_a, name_b, body_b)] design bodies -> [{a, b, mm}] via MeasureManager.measureMinimumDistance."""
    import adsk.core
    mm = adsk.core.Application.get().measureManager
    out = []
    for na, a, nb, b in pairs:
        r = mm.measureMinimumDistance(a, b)
        out.append({"a": na, "b": nb, "mm": round(r.value * 10.0, 4)})
    return out


# ==============================================================================================================
# Contract 0.3 probes (pure): one or more per 0.3 op (material where a join must be, void where a cut must be)
# ==============================================================================================================
DESIGNED_CONTACTS_V03 = [
    ("MOCK_FRONT_INSERT_M2", "IF0 01 Holder Shell", "review insert OD3.20 heat-set into diameter2.80 pilot; intentional process interference, not tolerance qualification"),
    ("MOCK_FRONT_SCREW_M2x4", "MOCK_FRONT_INSERT_M2", "M2 screw engages insert thread minor diameter1.60; intentional thread overlap"),
    ("MOCK_SCREW_M25x10", "IF0 03 Back Lid", "M2.5 forms its thread in the d2.15 PETG pilot (shank modelled d2.5)"),
    ("MOCK_SCREW_M25x10", "MOCK_PCB_BRAIN:H", "screw passes freely through the unthreaded SMT spacer (spacer modelled as a solid body cylinder)"),
    ("MOCK_LID_SCREW_M2x10", "IF0 01 Holder Shell", "brass M2 forms its thread in the d1.60 shell pilot (shank modelled d2.0)"),
    ("MOCK_COAX_GNSS", "MOCK_PCB_LIGHT:GNSS_", "coax plug mated on J101 U.FL"),
    ("MOCK_COAX_GNSS", "MOCK_PCB_LIGHT:J101", "coax plug mated on J101 U.FL (placed light r1.0)"),
    ("MOCK_PCB_LIGHT:J101", "MOCK_COAX_GNSS", "coax plug mated on J101 U.FL (placed light r1.0)"),
    ("MOCK_COAX_WIFI", "MOCK_PCB_BRAIN:U1", "coax plug mated on the WROOM-1U U.FL"),
    ("MOCK_PCB_BRAIN:U1", "MOCK_COAX_WIFI", "coax plug mated on the WROOM-1U U.FL"),
    ("MOCK_PCB_LIGHT:GNSS_", "MOCK_COAX_GNSS", "coax plug mated on J101 U.FL"),
    ("MOCK_PCB_BRAIN:J4", "MOCK_PCB_LIGHT:J102", "mated SlimStack pair: the housings nest 1.64 by design (2.27 + 3.37 vs the 4.0 stack)"),
    # design decision : brass heat-set inserts at the stations
    ("MOCK_INSERT_M25", "IF0 03 Back Lid", "insert in pilot: heat-set knurl OD 3.55 melted into the d3.10 Lid hole (by design)"),
    ("MOCK_SCREW_M25x10", "MOCK_INSERT_M25", "screw in insert: M2.5 thread engaged 3.6 (insert modelled with the d2.0 thread minor)"),
]
# the IF0 15 Mask Plate lies on the IF0 16 Diffuser with FACE contacts only (web top Z 12.20, bridges on the ring boss, lug faces at
# R 32.26): zero volume, so the pair stays GATED (no exemption that could hide a real overlap); the contacts are reported by distance


def designed_v03(a, b):
    for x, y, why in DESIGNED_CONTACTS_V03 + DESIGNED_CONTACTS:
        if (a.startswith(x) and b.startswith(y)) or (a.startswith(y) and b.startswith(x)):
            return why
    return None


def probe_specs_v03(P, P3, X, B, R):
    out = [s for s in probe_specs(P, X, B, R) if s["op"] in ("remove XIAO pad + side walls",)]

    def pr(body, op, xyz, expect, why):
        out.append({"body": body, "op": op, "xyz": [round(v, 6) for v in xyz], "expect": expect, "why": why})
    sup = P3["supports"]
    pr("lid", "mode Lid block + back-stop post", _rsz(194.5, 36.5, 0.0, 0.0), "inside", "MODE block fills the window below the body")
    pr("lid", "mode Lid block + back-stop post", _rsz(194.5, 33.2, 0.0, 7.0), "inside", "MODE post upper part over the brain rim")
    pr("lid", "mode Lid block + back-stop post", _rsz(194.5, 32.8, 0.0, 4.6), "outside", "under the 45-deg post chamfer (brain rim clearance)")
    pr("lid", "mode Lid block + back-stop post", _rsz(194.5, 36.5, 0.0, 6.6), "outside", "switch body space above the block")
    pr("lid", "slide Lid block + back-stop post", _rsz(265.6, 37.0, 0.0, 3.0), "inside", "slide block")
    pr("lid", "slide Lid block + back-stop post", _rsz(265.6, 36.8, 3.65, 7.0), "inside", "slide end cheek")
    pr("lid", "slide Lid block + back-stop post", _rsz(265.6, 33.0, 2.0, 7.0), "inside", "slide post")
    pr("lid", "slide post mic groove", _rsz(265.6, 33.0, 0.0, 7.4), "outside", "mic groove in the post top")
    pr("lid", "remove the wired slide cradle 265.6", _rsz(265.6, 28.0, 0.0, 3.0), "outside", "base slide cradle gone")
    pr("lid", "remove MODE cradle above the lip top", _rsz(194.5, 28.5, 0.0, 1.0), "outside", "base MODE cradle gone")
    pr("lid", "remove MODE cradle inside the lip ring", _rsz(194.5, 26.0, 0.0, -3.5), "outside", "base MODE buttress gone")
    pr("lid", "remove the USB tongue 150", _rsz(150.0, 33.3, 0.0, 3.0), "outside", "tongue upper block gone (brain tab space)")
    pr("lid", "USB shelf under the brain tab", _rsz(150.0, 34.5, 0.0, 1.0), "inside", "shelf under the brain tab")
    bos = _ref(R, "lid", "bosses_base")
    for d in bos["deg"]:
        x, y = G.pol(bos["R"], d)
        pr("lid", "remove base boss %d" % d, [x, y, 0.0], "outside", "base boss %d gone" % d)
    ins = (P3.get("fixings") or {}).get("insert")
    for k, st in sorted(sup["stations"].items()):
        x, y = st["centre_xy"]
        if ins:     # design decision: heat-set insert hole d4.0 in a d7.8 boss
            rw = 0.5 * (ins["hole_d"] / 2.0 + ins["boss_d"] / 2.0)
            pr("lid", "station %s Lid boss" % k, [x + rw, y, 0.0], "inside", "boss wall around the insert")
            pr("lid", "station %s insert hole" % k, [x, y, 0.0], "outside", "insert hole")
            pr("lid", "station %s insert hole" % k, [x, y, ins["hole_z"][0] - 0.3], "inside", "boss floor under the insert hole (no breakthrough)")
            continue
        pr("lid", "station %s Lid boss" % k, [x + 2.0, y, 0.0], "inside", "boss wall")
        pr("lid", "station %s pilot" % k, [x, y, 0.0], "outside", "pilot hole")
    pf = P3["pack"]["platform"]
    for fb in pf["fence"]["boxes_dt"]:
        dm, tm = 0.5 * (fb["d"][0] + fb["d"][1]), 0.5 * (fb["t"][0] + fb["t"][1])
        pr("lid", "pack fence %s" % fb["name"], _dtz(dm, tm, -3.0), "inside", "fence wall")
    cp = pf["coil_pocket"]
    dc, tc = 0.5 * (cp["d"][0] + cp["d"][1]), 0.5 * (cp["t"][0] + cp["t"][1])
    pr("lid", "NFC coil pocket", _dtz(dc, tc, -4.3), "outside", "coil pocket")
    pr("lid", "NFC coil pocket", _dtz(dc, tc, -5.0), "inside", "skin under the pocket")
    rf = (P3.get("reservations") or {}).get("rf") or {}
    route = (rf.get("nfc_lead") or {}).get("route_xy")
    if route:
        (x0, y0), (x1, y1) = route[1], route[2]
        pr("lid", "NFC coil cable groove", [0.5 * (x0 + x1), 0.5 * (y0 + y1), -4.3], "outside", "NFC lead groove (RF route)")
    if rf.get("lid_lip_relief"):
        pr("lid", "Lid lip relief for the GNSS flex", _rsz(330.0, 33.1, 0.0, -3.5), "outside", "lip relieved behind the GNSS flex")
        pr("lid", "Lid lip relief for the GNSS flex", _rsz(330.0, 33.1, 0.0, -5.0), "inside", "Lid plate under the relief")
    # shell
    w = P3["windows"]
    for key, deg in (("mode", 194.5), ("slide", 265.6)):
        pr("shell", "%s window (rear-open)" % key, _rsz(deg, 36.0, 0.0, 7.0), "outside", "window open at the switch")
        pr("shell", "%s window (rear-open)" % key, _rsz(deg, 36.0, 0.0, w[key]["z"][1] + 0.5), "inside", "crown wall above the window")
    pr("shell", "fill the base slide opening 265.6", _rsz(265.6, 36.0, 5.0, 0.0), "inside", "restored wall beside the window")
    pr("shell", "fill the base USB recess 150", _rsz(150.0, 36.5, 6.0, 0.0), "inside", "restored wall beside the narrow pocket")
    pr("shell", "USB pocket (rear-open)", _rsz(150.0, 35.0, 6.0, 0.0), "outside", "wide pocket for the brain tab")
    pr("shell", "USB plug aperture in the skin", _rsz(150.0, 37.9, 0.0, 5.61), "outside", "plug aperture")
    pr("shell", "USB plug aperture in the skin", _rsz(150.0, 37.9, 0.0, 2.0), "inside", "skin below the aperture")
    pr("shell", "remove the base button boss (outside the OD)", _rsz(194.5, 39.5, 4.3, 3.0), "outside", "base boss beside the window gone")
    ls = P3.get("lid_screws")
    if ls:
        o, n = ls["moved"]["from_deg"], ls["moved"]["to_deg"]
        pr("lid", "fill Lid screw hole %.1f" % o, _rsz(o, ls["R"], 0.0, -4.9), "inside", "old Lid through-hole filled")
        pr("lid", "Lid screw hole %.1f" % n, _rsz(n, ls["R"], 0.0, -4.9), "outside", "new Lid through-hole")
        pr("lid", "Lid screw hole %.1f" % n, _rsz(n, ls["R"] + 1.6, 0.0, -5.6), "outside", "new Lid counterbore")
        pr("shell", "fill shell pilot %.1f" % o, _rsz(o, ls["R"], 0.0, 2.0), "inside", "old pilot filled")
        pr("shell", "shell pilot %.1f" % n, _rsz(n, ls["R"], 0.0, 2.0), "outside", "new pilot")
        pr("shell", "shell pilot %.1f" % n, _rsz(n, ls["R"] + 1.2, 0.0, 2.0), "inside", "wall beside the new pilot")
    import icefinder_v0_mocks as MK
    mp = P3.get("mic_pocket")
    if mp:
        bx = sum(q[0] for q in mp["body_poly_xy"]) / 4.0
        by = sum(q[1] for q in mp["body_poly_xy"]) / 4.0
        a = math.degrees(math.atan2(by, bx))
        pr("shell", "mic pocket at the slide window", _rsz(a, mp["body_outer_R"], 0.0, 9.6), "outside", "pocket at the mic body's outer edge above the crown")
        pr("shell", "mic pocket at the slide window", _rsz(a, mp["pocket_outer_R"] + 0.6, 0.0, 9.6), "inside", "wall behind the pocket")
    gv = MK.wifi_shell_groove_shape(P3)
    if gv is not None:
        q = gv.points[len(gv.points) // 2]
        pr("shell", "Wi-Fi coax groove in the bore wall", [q[0], q[1], q[2]], "outside", "groove at the coax axis R 34.0")
        pr("shell", "Wi-Fi coax groove in the bore wall", [q[0] * 35.2 / 34.0, q[1] * 35.2 / 34.0, q[2]], "inside", "wall behind the groove")
    for nm, shp in MK.wifi_relief_shapes(P3):
        q = shp.points[len(shp.points) // 2]
        pr("lid", nm, [q[0], q[1], q[2]], "outside", "coax channel at the route")
    import icefinder_v0_shell as SH
    lc, who = SH.locators_v03(P3)
    if lc and who == "mask":       # 0.2 film design (superseded)
        for d in lc["deg"]:
            pr("shell", "mask locator %.0f (twist slot)" % d, _rsz(d, 32.8, 0.0, 12.6), "outside", "twist pocket at the seated lug")
            pr("shell", "mask locator %.0f (twist slot)" % d, _rsz(d + lc["shell_slot"]["entry_offset_deg"], 32.8, 0.0, 11.0), "outside", "entry slot")
            pr("shell", "mask locator %.0f (twist slot)" % d, _rsz(d, 32.8, 0.0, 11.7), "inside", "floor under the seated lug (-Z retention; chamfer R 32.61 at Z 11.70)")
        pr("mask", "mask plate", _rsz(90.0, 29.4, 0.0, 12.6), "outside", "ring aperture at LED0")
        pr("mask", "mask plate", _rsz(87.0, 29.4, 0.0, 13.0), "inside", "ring bridge at 87 deg")
        pr("mask", "mask plate", [0.0, 0.0, 12.6], "outside", "iceberg aperture at the axis")
        pr("mask", "mask plate", _rsz(45.0, 31.6, 0.0, 12.6), "inside", "plate rim")
    elif lc and who == "diffuser":  # design decision: one-piece clear diffuser carries the lugs; the mask lies on it
        out.extend(optics_probe_specs(P3, (B or {}).get("diffuser_t")))
    return out


def optics_probe_specs(P3, t=None):
    """Probes of the shell twist pockets (op 'diffuser locator ...'), the IF0 16 Diffuser and the IF0 15 Mask Plate (pure; numbers from
    the CAD plan via icefinder_v0_optics.plan_numbers)."""
    import icefinder_v0_optics as OPX
    import icefinder_v0_shell as SH
    n = OPX.plan_numbers(P3, t)
    lc, _ = SH.locators_v03(P3)
    lg, pk = lc["lug"], lc["shell_pocket"]
    zl = 0.5 * (lg["z"][0] + lg["z"][1])
    out = []

    def pr(body, op, xyz, expect, why):
        out.append({"body": body, "op": op, "xyz": [round(v, 6) for v in xyz], "expect": expect, "why": why})
    if lc.get("kind") == "screw_shoulders":
        for d in lc["deg"]:
            op = "diffuser shoulder pocket %.0f" % d
            pr("shell", op, _rsz(d, 34.0, 2.0, 12.5), "outside", "broad mounting shoulder pocket")
            pr("shell", op, _rsz(d, 34.0, 2.0, 13.4), "inside", "substantial seat above shoulder")
            pr("shell", op, _rsz(d, 34.0, 2.0, -3.0), "outside", "rear insertion channel")
            pr("shell", "diffuser M2 pilot %.0f" % d, _rsz(d, n["support"]["screw_R"], 0, 14.0), "outside", "blind screw pilot")
    else:
        for d in lc["deg"]:
            op = "diffuser locator %.0f (twist slot)" % d
            pr("shell", op, _rsz(d, 33.3, 0.0, zl), "outside", "twist pocket")
    zw = 0.5 * (n["zb"] + n["web_top"])
    zbs = 0.5 * (n["web_top"] + n["boss_top"]) if n["boss_top"] > n["web_top"] + 0.05 else zw
    rb = n["ring_boss_R"]
    for d in (90.0, 87.0, 0.0, 200.0):
        pr("diffuser", "diffuser", _rsz(d, 0.5 * (rb[0] + rb[1]), 0.0, zbs), "inside", "continuous ring boss at %g deg (bridges at 87 - 60k)" % d)
    pr("diffuser", "diffuser", _rsz(45.0, 31.0, 0.0, zw), "inside", "web under the mask rim")
    pr("diffuser", "diffuser", _rsz(45.0, 31.0, 0.0, n["web_top"] + 0.1), "inside", "reinforced continuous rim under matching mask rebate")
    pr("diffuser", "diffuser", _rsz(320.0, 32.2, 0.0, n["zb"] + 0.05), "outside", "45-deg bottom chamfer (coax side)")
    pr("diffuser", "diffuser", [0.0, 0.0, zbs], "inside", "iceberg boss at the axis")
    pr("diffuser", "diffuser", [0.0, 0.0, n["boss_top"] + 0.05], "outside", "above the iceberg boss")
    pg = n["pegs"]
    for d in pg["deg"]:
        pr("diffuser", "diffuser", _rsz(d, pg["R"], 0.0, n["web_top"] + 0.3), "inside", "mask peg at %g deg" % d)
        pr("mask", "mask plate", _rsz(d, pg["R"], 0.0, n["web_top"] + 0.3), "outside", "mask peg hole at %g deg" % d)
        pr("mask", "mask plate", _rsz(d, pg["R"], 0.0, n["mask_z"][1] - 0.15), "inside", "peg hole roof at %g deg" % d)
    for d in lc["deg"]:
        pr("diffuser", "diffuser", _rsz(d, 33.0, 3.0, zl), "inside", "structural shoulder at %g deg" % d)
    pr("mask", "mask plate", _rsz(90.0, 29.4, 0.0, 12.9), "outside", "ring aperture at LED0")
    pr("mask", "mask plate", _rsz(87.0, 29.4, 0.0, 0.5 * (n["bridge_z"][0] + n["bridge_z"][1])), "inside", "ring bridge at 87 deg")
    pr("mask", "mask plate", [0.0, 0.0, 12.9], "outside", "iceberg aperture at the axis")
    pr("mask", "mask plate", _rsz(45.0, 31.6, 0.0, 12.7), "inside", "plate rim")
    return out

