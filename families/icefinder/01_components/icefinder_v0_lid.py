"""IceFinder_v0 - Back Lid = the base lid.step solid (hash-verified import) + parametric DELTAS.

lid_ops(P, X, B) is PURE: the ordered list of delta operations (cut / join) with their analytic tool shapes, every
number from plan() (P), the frozen base extras (X = base_import.json["base_extra"], values only) or the model's
build params (B).  apply_ops() runs them on a TemporaryBRep copy in Fusion.  No magic numbers here: margins come
from B, geometry from P / X / the reference.

Deltas ["deltas_vs_base"]):
  removed  XIAO glue pad + side walls (150 deg); the wired MODE cradle + pillar + passages + buttress + fillets
           (194.5 deg) above the Lid face (above the lip top everywhere, inside the lip ring below it)
  changed  Lid lip cut at 194.5 widened to |s| <= pocket s_half; USB tongue upper block inner face R 32.71 -> 33.43
  added    MODE recess (hold-down) under the switch, 3 insert bosses B2/B1/B3 + d 3.2 x 4.0 holes, the MODE backstop rib
           (merged with B2), the wire deck on hook columns T- / T+
  NFC      option B (coil under the pack, replaces foam): no Lid geometry
"""
import math

import icefinder_v0_geom as G
import icefinder_v0_shapes as S

LID_BODY_NAME = "IF0 03 Back Lid"


def _ref(R, g, k):
    return R[g][k]["value"]


def lid_ops(P, X, B, R):
    """P = icefinder_v0_layout.plan(); X = base_extra values; B = build params; R = base_reference.json (raw)."""
    ms = P["mode_switch"]
    deg = ms["deg"]
    z_face = P["z"]["lid_face"]
    zb = P["z"]["board_bottom"]
    m = B["removal_margin"]
    fuse = B["fuse_depth"]
    lip = _ref(R, "lid", "lip")
    tg = _ref(R, "lid", "usb_tongue")
    xl = X["xiao_lid"]
    bl = X["button_base_lid"]
    hooks = R["drawer"]
    ops = []

    # ---- removals (cuts) -------------------------------------------------------------------------------------
    ops.append({"name": "remove XIAO pad + side walls", "op": "cut", "group": "removed",
                "shape": S.BoxRS(xl["deg"], xl["r"], [-xl["s_half"], xl["s_half"]], [z_face, xl["z_top"] + m]),
                "why": "plan deltas.removed[0..1]; r / s exact (the -s face is coplanar with the kept X_f column face)"})
    r_in = bl["buttress_R_foot"] - m
    s_c = bl["cradle_s_half"] + m
    ops.append({"name": "remove MODE cradle above the lip top", "op": "cut", "group": "removed",
                "shape": S.BoxRS(deg, [r_in, lip["R"][1] + m], [-s_c, s_c], [lip["z_top"], bl["z_top"] + m]),
                "why": "plan deltas.removed[2]: cradle walls, pillar, passages, fillets above Z %.2f" % lip["z_top"]})
    ops.append({"name": "remove MODE cradle inside the lip ring", "op": "cut", "group": "removed",
                "shape": S.BoxRS(deg, [r_in, lip["R"][0] + 1.0], [-s_c, s_c], [z_face, lip["z_top"]], clip_R=[0.0, lip["R"][0]]),
                "why": "platform, pillar root and the 45-deg buttress (foot R %.3f) below the lip top, clipped at the lip inner "
                       "cylinder R %.2f so the kept lip is untouched" % (bl["buttress_R_foot"], lip["R"][0])})
    lc = ms["lid_lip_cut"]
    ops.append({"name": "widen the Lid lip cut", "op": "cut", "group": "changed",
                "shape": S.BoxRS(deg, [lc["R"][0] - 1.0, lc["R"][1] + 1.0], [-lc["s_half"], lc["s_half"]],
                                 [z_face, lip["z_top"] + m], clip_R=lc["R"]),
                "why": "plan mode_switch.lid_lip_cut |s| <= %.2f (base %.2f)" % (lc["s_half"], bl["lip_cut_s_half"])})
    ops.append({"name": "trim the USB tongue upper block", "op": "cut", "group": "changed",
                "shape": S.BoxRS(150.0, [tg["r_in"] - m, P["params"]["tongue_upper_r_in"]], [-(tg["upper_s"] + m), tg["upper_s"] + m],
                                 [tg["wing_z_top"], tg["upper_z_top"] + m]),
                "why": "plan deltas.changed[0]: inner face R %.2f -> %.2f above the wing top Z %.2f (the wing stays)"
                       % (tg["r_in"], P["params"]["tongue_upper_r_in"], tg["wing_z_top"])})
    rc = ms["lid_recess"]
    ops.append({"name": "MODE Lid recess (hold-down)", "op": "cut", "group": "added",
                "shape": S.BoxRS(deg, rc["R"], [-rc["s_half"], rc["s_half"]], [rc["floor_z"], z_face + m]),
                "why": "plan mode_switch.lid_recess: floor Z %.2f, depth %.2f, skin %.2f; before the joins (open upward)"
                       % (rc["floor_z"], rc["depth"], rc["skin"])})

    # ---- additions (joins) -----------------------------------------------------------------------------------
    for s in P["supports"]["bosses"]:
        ops.append({"name": "insert boss %s" % s["name"], "op": "join", "group": "added",
                    "shape": S.CylZ(s["xy"], s["boss"]["d"] / 2.0, [z_face - fuse, s["boss"]["z"][1]]),
                    "why": "plan supports: d %.1f to Z %.2f (board bottom); fused %.2f into the disc" % (s["boss"]["d"], zb, fuse)})
    bs = ms["backstop"]
    rib = S.BoxRS(deg, bs["R"], [-bs["s_half"], bs["s_half"]], [bs["z"][0], bs["z"][1]])
    parts = [rib]
    if rc["R"][0] > bs["R"][0]:   # fuse root only where the recess is not (the rib overhangs the recess)
        parts.append(S.BoxRS(deg, [bs["R"][0], rc["R"][0]], [-bs["s_half"], bs["s_half"]], [z_face - fuse, z_face]))
    ops.append({"name": "MODE backstop rib (merged with B2)", "op": "join", "group": "added",
                "shape": S.Union(parts),
                "why": "plan mode_switch.backstop R %.2f..%.2f |s| <= %.1f Z %.2f..%.2f (starts ON the Lid face; fused %.2f into "
                       "the disc outside the recess; overhangs the recess by %.2f)"
                       % (bs["R"][0], bs["R"][1], bs["s_half"], bs["z"][0], bs["z"][1], fuse, bs["R"][1] - rc["R"][0])})
    for s in P["supports"]["bosses"]:
        ins = s["insert"]
        ops.append({"name": "insert hole %s" % s["name"], "op": "cut", "group": "added",
                    "shape": S.CylZ(s["xy"], ins["hole_d"] / 2.0, [ins["hole_z"][0], ins["hole_z"][1] + m]),
                    "why": "plan supports.insert hole d %.1f x %.1f (M2 x 3 heat-set insert)" % (ins["hole_d"], ins["hole_z"][1] - ins["hole_z"][0])})
    dk = P["wires"]["deck"]
    tm, tp = hooks["hook_T-"]["value"], hooks["hook_T+"]["value"]
    cd = list(P["params"]["channel_d"])
    deck = S.Union([S.BoxDT(cd, [tm["t"][0], tp["t"][1]], dk["z"]),
                    # fuse roots INSIDE the two column tops (material already): a volumetric overlap, not a face touch
                    S.BoxDT(cd, tm["t"], [tm["z_top"] - fuse, tm["z_top"]]),
                    S.BoxDT(cd, tp["t"], [tp["z_top"] - fuse, tp["z_top"]])])
    ops.append({"name": "wire deck on hook columns T- / T+", "op": "join", "group": "added", "shape": deck,
                "why": "plan wires.deck d %s, Z %.2f..%.2f, ON the column tops Z %.2f (bridges the drawer band behind the "
                       "back plate)" % (cd, dk["z"][0], dk["z"][1], tm["z_top"])})
    return ops


def kept_features(P, X, R):
    """The base Lid features that every Lid REMOVAL tool must leave untouched (pure shapes, for the offline test).
    (name, shape, exempt_ops): exempt_ops = op names that are allowed to touch this feature by design."""
    from icefinder_v0_shapes import BoxRS, BoxDT, CylZ, Annulus, AnnSector, Diff
    import icefinder_v0_geom as G
    z_face = P["z"]["lid_face"]
    out = []
    lip = _ref(R, "lid", "lip")
    ms = P["mode_switch"]
    lc = ms["lid_lip_cut"]
    # the lip that STAYS = the lip ring minus the plan's (widened) lip cut at the MODE angle
    lip_cut_region = BoxRS(ms["deg"], [lc["R"][0] - 1.0, lc["R"][1] + 1.0], [-lc["s_half"], lc["s_half"]],
                           [z_face - 1.0, lip["z_top"] + 1.0], clip_R=lc["R"])
    out.append(("Lid lip (annulus) outside the MODE lip cut", Diff(Annulus(lip["R"], [z_face, lip["z_top"]]), [lip_cut_region]), ()))
    out.append(("Lid disc", Annulus([0.0, _ref(R, "shell", "r_outer")], [_ref(R, "z_stack", "z_lid_rear"), z_face]),
                ("MODE Lid recess (hold-down)",)))
    bos = _ref(R, "lid", "bosses_base")
    for d in bos["deg"]:
        out.append(("base Lid boss %d" % d, CylZ(G.pol(bos["R"], d), bos["d"] / 2.0, bos["z"]), ()))
    for k in ("hook_T-", "hook_T+", "hook_X_f", "hook_M-", "hook_M+"):
        h = R["drawer"][k]["value"]
        out.append(("hook column %s" % k[5:], BoxDT(h["d"], h["t"], [z_face, h["z_top"]]), ()))
    tb = R["drawer"]["tail_block"]["value"]
    out.append(("Lid tail block", BoxDT(tb["d"], tb["t"], [z_face, tb["z_top"]]), ()))
    rib = _ref(R, "lid", "rib")
    out.append(("Lid rib (bolt guide)", AnnSector(rib["R"], rib["deg"], rib["z"]), ()))
    sw = _ref(R, "power_switch", "base_part")
    cr = sw["cradle"]
    out.append(("power switch Lid cradle 265.6", BoxRS(sw["angle_deg"], cr["d"], [-cr["t_half"], cr["t_half"]], cr["z"]), ()))
    tg = _ref(R, "lid", "usb_tongue")
    out.append(("USB tongue wing (lower block)", BoxRS(150.0, [tg["r_in"], _ref(R, "shell", "r_outer")], [-tg["wing_s"], tg["wing_s"]],
                                                       [z_face, tg["wing_z_top"]]), ()))
    out.append(("USB tongue upper block (kept part)", BoxRS(150.0, [P["params"]["tongue_upper_r_in"], tg["upper_r_out"]],
                                                            [-tg["upper_s"], tg["upper_s"]], [z_face, tg["upper_z_top"]]), ()))
    return out


def apply_ops(lid_temp, ops, tol_mm3):
    """Run the ops on a TemporaryBRep Lid.  Loud: each op must change the volume in its direction by > tol_mm3,
    the result must stay ONE solid lump.  Returns the per-op records."""
    import icefinder_v0_fx as FX
    rows = []
    for op in ops:
        v0 = FX.volume_mm3(lid_temp)
        tool = op["shape"].build()
        FX.boolean(lid_temp, tool, "difference" if op["op"] == "cut" else "union")
        v1 = FX.volume_mm3(lid_temp)
        dv = v1 - v0
        ok = (dv < -tol_mm3) if op["op"] == "cut" else (dv > tol_mm3)
        rows.append({"name": op["name"], "op": op["op"], "dv_mm3": round(dv, 4), "ok": ok})
        if not ok:
            raise RuntimeError("IceFinder_v0 Lid op %r changed the volume by %.5f mm3 (%s expected): the tool missed"
                               % (op["name"], dv, "removal" if op["op"] == "cut" else "addition"))
    if not lid_temp.isSolid or lid_temp.lumps.count != 1:
        raise RuntimeError("IceFinder_v0 Lid: result isSolid=%s lumps=%d" % (lid_temp.isSolid, lid_temp.lumps.count))
    return rows


# ==============================================================================================================
# Contract 0.3 (two boards) Lid deltas - P3 = icefinder_v0_layout.load_plan_v03(); numbers from 00_contract/cad_plan_v03.json
# (mechanical the study support_geometry_v03.json, section 9 deletions).  Order: removals, joins, then pocket / pilot cuts.
# ==============================================================================================================
V03_REUSED_REMOVALS = ("remove XIAO pad + side walls", "remove MODE cradle above the lip top", "remove MODE cradle inside the lip ring")


def _rs_z_cut(deg, r, s, z_lo, z_hi, lip):
    """Cut tool at deg over r x s from z_lo to z_hi that leaves the Lid lip ring (R lip.R, up to lip.z_top) untouched."""
    out = [S.BoxRS(deg, r, s, [max(z_lo, lip["z_top"]), z_hi])] if z_hi > lip["z_top"] else []
    if z_lo < lip["z_top"]:
        zz = [z_lo, min(z_hi, lip["z_top"])]
        if r[0] < lip["R"][0]:
            out.append(S.BoxRS(deg, r, s, zz, clip_R=[0.0, lip["R"][0]]))
        if r[1] > lip["R"][1]:
            out.append(S.BoxRS(deg, r, s, zz, clip_R=[lip["R"][1], 60.0]))
    return S.Union(out)


def _chamfered_box(deg, R, s, z_top, a, b):
    """Box R x s from min(a.Z, b.Z) to z_top keeping only the material ABOVE the (R, Z) line a -> b (45-deg underside)."""
    import math
    box = S.BoxRS(deg, R, s, [min(a[1], b[1]), z_top])
    ur = (math.cos(math.radians(deg)), math.sin(math.radians(deg)))
    nr, nz = -(b[1] - a[1]), (b[0] - a[0])
    if nr * (b[0] - a[0]) + nz * (b[1] + 1.0 - a[1]) < 0:
        nr, nz = -nr, -nz
    L_ = math.hypot(nr, nz)
    return S.HalfCut(box, (a[0] * ur[0], a[0] * ur[1], a[1]), (nr / L_ * ur[0], nr / L_ * ur[1], nz / L_))


def lid_ops_v03(P, P3, X, B, R):
    """P = the 0.1 plan (only for the reused 0.1 removal ops), P3 = the 0.3 CAD plan."""
    import icefinder_v0_geom as G
    z_face = _ref(R, "z_stack", "z_lid_face")
    R_od = _ref(R, "shell", "r_outer")
    m = B["removal_margin"]
    fuse = B["fuse_depth"]
    lip = _ref(R, "lid", "lip")
    rib = _ref(R, "lid", "rib")
    zb = P3["brain"]["z"][0]
    ops = [dict(o, group="removed (0.3)") for o in lid_ops(P, X, B, R) if o["name"] in V03_REUSED_REMOVALS]
    sw = _ref(R, "power_switch", "base_part")
    cr = sw["cradle"]
    ops.append({"name": "remove the wired slide cradle 265.6", "op": "cut", "group": "removed (0.3)",
                "shape": _rs_z_cut(sw["angle_deg"], [cr["d"][0] - m, R_od + m], [-(cr["t_half"] + m), cr["t_half"] + m], z_face, cr["z"][1] + m, lip),
                "why": "base cradle R %.2f..%.2f |s| <= %.2f to Z %.2f + the base block R 31..38.5 to Z 1.30 (sections 265.6); lip ring kept"
                       % (cr["d"][0], cr["d"][1], cr["t_half"], cr["z"][1])})
    tg = _ref(R, "lid", "usb_tongue")
    ops.append({"name": "remove the USB tongue 150", "op": "cut", "group": "removed (0.3)",
                "shape": _rs_z_cut(150.0, [tg["r_in"] - 1.2, R_od + m], [-(tg["wing_s"] + m), tg["wing_s"] + m], z_face, tg["upper_z_top"] + m, lip),
                "why": "wing |s| <= %.2f to Z %.2f + upper block to Z %.2f: replaced by the USB shelf (mechanical section 9)"
                       % (tg["wing_s"], tg["wing_z_top"], tg["upper_z_top"])})
    bos = _ref(R, "lid", "bosses_base")
    for d in bos["deg"]:
        xy = G.pol(bos["R"], d)
        keep = [S.Annulus(lip["R"], [z_face - 1.0, lip["z_top"]]), S.AnnSector(rib["R"], rib["deg"], [z_face - 1.0, rib["z"][1]])]
        ops.append({"name": "remove base boss %d" % d, "op": "cut", "group": "removed (0.3)",
                    "shape": S.Diff(S.CylZ(xy, bos["d"] / 2.0 + m, [z_face, bos["z"][1] + m]), keep),
                    "why": "sleeve-lobe boss R %.2f d %.1f to Z %.1f (sleeve dropped); replaced by H1..H3 (mechanical section 9); lip + rib kept"
                           % (bos["R"], bos["d"], bos["z"][1])})
    # ---- joins
    sup = P3["supports"]
    for key, deg in (("mode", 194.5), ("slide", 265.6)):
        s = sup[key]
        hb = s["block_s_half"]
        parts = [S.BoxRS(deg, s["block_R"], [-hb, hb], [z_face - fuse, s["block_top_z"]], clip_R=[0.0, R_od])]   # flush with the OD cylinder
        ph = s["post_s_half"]
        for q in s["post"]:
            if "chamfer45_from_RZ" in q:
                parts.append(_chamfered_box(deg, q["R"], [-ph, ph], q["z"][1], q["chamfer45_from_RZ"], q["chamfer45_to_RZ"]))
            else:
                parts.append(S.BoxRS(deg, q["R"], [-ph, ph], [z_face - fuse if q["z"][0] <= z_face + 1e-6 else q["z"][0], q["z"][1]]))
        if s.get("cheeks"):
            c = s["cheeks"]
            for sc in c["s"]:
                parts.append(S.BoxRS(deg, c["R"], sc, [s["block_top_z"] - fuse, c["z"][1]]))
        ops.append({"name": "%s Lid block + back-stop post" % key, "op": "join", "group": "added (0.3)", "shape": S.Union(parts),
                    "why": "support_geometry: block R %s |s| <= %.2f to Z %.2f; post |s| <= %.2f to Z %.2f%s"
                           % (s["block_R"], hb, s["block_top_z"], ph, s["post_top_z"],
                              " + end cheeks" if s.get("cheeks") else " (upper part over the brain rim, 45-deg underside)")})
    u = P3["usb"]
    pk = u["pocket"]
    sh_top = zb - 0.10
    cl = 0.15
    ops.append({"name": "USB shelf under the brain tab", "op": "join", "group": "added (0.3)",
                "shape": S.Union([S.BoxRS(150.0, [tg["r_in"], pk["wide_to_t"] - cl], [-(pk["half_wide"] - cl), pk["half_wide"] - cl], [z_face - fuse, sh_top]),
                                  S.BoxRS(150.0, [pk["wide_to_t"] - cl - 0.5, pk["narrow_to_t"] - cl], [-(pk["half_narrow"] - cl), pk["half_narrow"] - cl],
                                          [z_face - fuse, sh_top])]),
                "why": "mechanical usb_lid_shelf top Z %.2f; outline = the shell pocket (half %.2f to R %.2f, half %.2f to R %.2f) minus %.2f "
                       "[D: the study box s +-6.8 to R 38.0 would sit in the pocket walls / skin]"
                       % (sh_top, pk["half_wide"], pk["wide_to_t"], pk["half_narrow"], pk["narrow_to_t"], cl)})
    ins = (P3.get("fixings") or {}).get("insert")      # design decision : brass heat-set inserts at the stations
    for k, st in sorted(sup["stations"].items()):
        lb = st["lid_boss"]
        bd = ins["boss_d"] if ins else lb["d"]
        ops.append({"name": "station %s Lid boss" % k, "op": "join", "group": "added (0.3)",
                    "shape": S.CylZ(st["centre_xy"], bd / 2.0, [z_face - fuse, lb["Z"][1]]),
                    "why": "station %s: d %.1f, Z %.2f..%.2f (top = brain bottom = datum)%s" % (
                        k, bd, lb["Z"][0], lb["Z"][1], " - d = insert D1 %.1f + 2 x wall %.1f" % (ins["od"], ins["min_wall"]) if ins else "")})
    pf = P3["pack"]["platform"]
    for fb in pf["fence"]["boxes_dt"]:
        ops.append({"name": "pack fence %s" % fb["name"], "op": "join", "group": "added (0.3)",
                    "shape": S.BoxRS(60.0, sorted(fb["d"]), sorted(fb["t"]), [fb["z"][0] - fuse, fb["z"][1]], clip_R=[0.0, pf["fence"]["clip_R"]]),
                    "why": "pack platform P1 fence %s d %s t %s Z %s, printed with the Lid" % (fb["name"], fb["d"], fb["t"], fb["z"])})
    # ---- cuts after the joins
    for k, st in sorted(sup["stations"].items()):
        if ins:
            ops.append({"name": "station %s insert hole" % k, "op": "cut", "group": "added (0.3)",
                        "shape": S.CylZ(st["centre_xy"], ins["hole_d"] / 2.0, [ins["hole_z"][0], ins["hole_z"][1] + m]),
                        "why": "%s: maker hole D3 %.1f, Z %.2f..%.2f (insert Z %.2f..%.2f flush with the boss top + 0.5 melt room)"
                               % (ins["part"], ins["hole_d"], ins["hole_z"][0], ins["hole_z"][1], ins["z"][0], ins["z"][1])})
            continue
        pl = st["lid_boss"]["pilot"]
        ops.append({"name": "station %s pilot" % k, "op": "cut", "group": "added (0.3)",
                    "shape": S.CylZ(st["centre_xy"], pl["d"] / 2.0, [pl["depth_to_Z"], st["lid_boss"]["Z"][1] + m]),
                    "why": "M2.5 thread-forming pilot d %.2f to Z %.2f [EST, coupon]" % (pl["d"], pl["depth_to_Z"])})
    mg = sup["slide"].get("mic_groove")
    if mg:
        ops.append({"name": "slide post mic groove", "op": "cut", "group": "added (0.3)",
                    "shape": S.BoxRS(265.6, mg["R"], [mg["s"][0], mg["s"][1]], [sup["slide"]["post_top_z"] - mg["depth"], sup["slide"]["post_top_z"] + m]),
                    "why": "T3902 bottom port at R 32.5 kept open to the window (groove %.1f wide, %.2f deep)" % (mg["s"][1] - mg["s"][0], mg["depth"])})
    ls = P3.get("lid_screws")
    if ls:
        old, new = ls["moved"]["from_deg"], ls["moved"]["to_deg"]
        cb = [q for q in ls["lid"] if abs(q["r"] - 2.1) < 1e-6][0]
        th = [q for q in ls["lid"] if abs(q["r"] - 1.15) < 1e-6][0]
        zr = _ref(R, "z_stack", "z_lid_rear")
        ops.append({"name": "fill Lid screw hole %.1f" % old, "op": "join", "group": "removed (0.3)",
                    "shape": S.CylZ(G.pol(ls["R"], old), cb["r"], [zr, z_face]),
                    "why": "design decision: the 314.6 Lid screw moves to %.1f (GNSS flex); base counterbore d%.2f x %.2f + d%.2f through-hole filled"
                           % (new, 2 * cb["r"], cb["z"][1] - cb["z"][0], 2 * th["r"])})
        xy = G.pol(ls["R"], new)
        ops.append({"name": "Lid screw hole %.1f" % new, "op": "cut", "group": "added (0.3)",
                    "shape": S.Union([S.CylZ(xy, cb["r"], [zr - m, cb["z"][1]]), S.CylZ(xy, th["r"], [cb["z"][1] - 0.01, z_face + m])]),
                    "why": "the base profile (read from the STEP, diag 0591c314) at %.1f deg: counterbore d%.2f to Z %.2f + through d%.2f"
                           % (new, 2 * cb["r"], cb["z"][1], 2 * th["r"])})
    import icefinder_v0_mocks as MK
    for nm, shp in MK.wifi_relief_shapes(P3):
        ops.append({"name": nm, "op": "cut", "group": "added (0.3)", "shape": shp,
                    "why": "design round 4: Wi-Fi coax (axis R 33.10, Z -2.0) relief, rod radius %.3f along the route" % shp.rad})
    cp = pf["coil_pocket"]
    ops.append({"name": "NFC coil pocket", "op": "cut", "group": "added (0.3)",
                "shape": S.BoxRS(60.0, cp["d"], cp["t"], [cp["z"][0], cp["z"][1] + m]),
                "why": "coil pocket d %s t %s depth %.2f, skin %.2f (pad = Lid face, P1)" % (cp["d"], cp["t"], cp["depth"], cp["skin"])})
    rf = (P3.get("reservations") or {}).get("rf") or {}
    gw, gdp = 1.0, 0.5   # design decision [D]: twisted pair 2 x AWG32 groove 1.0 x 0.5, flush
    gz = [z_face - gdp, z_face + m]
    route = (rf.get("nfc_lead") or {}).get("route_xy")
    if route:
        segs = []
        for (x0, y0), (x1, y1) in zip(route[:-1], route[1:]):
            ang = math.degrees(math.atan2(y1 - y0, x1 - x0))
            r0, s0 = G.xy2rs(ang, x0, y0)
            r1, _ = G.xy2rs(ang, x1, y1)
            segs.append(S.BoxRS(ang, [min(r0, r1), max(r0, r1)], [s0 - gw / 2.0, s0 + gw / 2.0], gz))
        for (x, y) in route[1:-1]:
            segs.append(S.CylZ([x, y], gw / 2.0, gz))
        ops.append({"name": "NFC coil cable groove", "op": "cut", "group": "added (0.3)", "shape": S.Union(segs),
                    "why": "1.0 x 0.5 groove (lead: twisted pair) along the RF report NFC lead route (%d points, %s)" % (len(route), rf["nfc_lead"]["to"][:40])})
    lr = rf.get("lid_lip_relief")
    if lr:
        ops.insert(0, {"name": "Lid lip relief for the GNSS flex", "op": "cut", "group": "removed (0.3)",
                       "shape": S.AnnSector([lip["R"][0] - 0.1, lip["R"][1] + 0.1], lr["deg"], [z_face, lip["z_top"] + m]),
                       "why": "RF report: lip ring relieved to Z <= %.2f over %s deg (GNSS flex on the bore wall)" % (lr["z_top"], lr["deg"])})
    return ops


def kept_features_v03(P3, R):
    """Lid features the 0.3 removal tools must leave alone (pure): (name, shape, exempt op-name fragments)."""
    from icefinder_v0_shapes import BoxDT, AnnSector, Annulus
    z_face = _ref(R, "z_stack", "z_lid_face")
    out = []
    lip = _ref(R, "lid", "lip")
    out.append(("Lid lip ring", Annulus(lip["R"], [z_face, lip["z_top"]]), ("lip relief",)))
    rib = _ref(R, "lid", "rib")
    out.append(("Lid rib (bolt guide)", AnnSector(rib["R"], rib["deg"], rib["z"]), ()))
    for k in ("hook_T-", "hook_T+", "hook_X_f", "hook_M-", "hook_M+"):
        h = R["drawer"][k]["value"]
        out.append(("hook column %s" % k[5:], BoxDT(h["d"], h["t"], [z_face, h["z_top"]]), ()))
    tb = R["drawer"]["tail_block"]["value"]
    out.append(("Lid tail block", BoxDT(tb["d"], tb["t"], [z_face, tb["z_top"]]), ()))
    return out
