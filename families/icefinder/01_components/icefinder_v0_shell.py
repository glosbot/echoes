"""IceFinder_v0 - Holder Shell = the base shell.step solid (hash-verified import) + parametric DELTAS at the
MODE angle (194.5 deg): the base wired-button features are replaced by the PCB-mounted side-actuated switch's.

shell_ops(P, X, B, R) is PURE (ordered ops + analytic tool shapes); apply via icefinder_v0_lid.apply_ops (same rules:
every op must change the volume in its direction, the result stays one solid lump).

  1 cut   the base button boss outside the OD (R 38.50 .. 40.835, |s| <= D_r 4.75 + margin, up to its OD top 6.735)
  2 join  fill the base U-slot (w 6.5, crown Z 2.90) + the overtravel step (w 5.0) back to a plain wall: bore R 33.86 ..
          OD R 38.50 (exact cylinders), |s| <= 3.25 + margin, from the rear face Z -4.10 to the old crown + margin
  3 join  the new D boss: face R 39.50 (1.00 proud of the OD), width 7.0 (D_r 3.5 about the stem axis Z -1.67, top
          Z 1.83 at the face), the base style 45-deg +Z chamfer toward the OD and R 0.8 rounds on the face's tangential
          edges; it starts 0.6 inside the OD (base R0)
  4 cut   the switch-body pocket R 33.86 .. 35.65, |s| <= 4.25, Z -5.10 .. 4.23 (rear-open)
  5 cut   the stem U-slot w 4.10 (|s| <= 2.05, crown Z 0.38), rear-open from Z -5.10, from inside the pocket through the
          wall and the boss, with the base 0.4 x 45 lead-in at the boss face
"""
import math

import icefinder_v0_shapes as S

SHELL_BODY_NAME = "IF0 01 Holder Shell"


def _ref(R, g, k):
    return R[g][k]["value"]


def style(X, B):
    """The base-style boss / slot numbers: the model's build params (defaults = base_extra.button_style, tested) + the
    boss's start inside the wall from base_extra."""
    return {"boss_chamfer_deg": B["mode_boss_chamfer_deg"], "boss_round": B["mode_boss_round"], "slot_leadin": B["mode_slot_leadin"],
            "boss_into_wall": X["button_style"]["boss_into_wall"]}


def shell_ops(P, X, B, R):
    ms = P["mode_switch"]
    deg = ms["deg"]
    m = B["removal_margin"]
    R_od = _ref(R, "shell", "r_outer")
    R_bore = _ref(R, "shell", "r_bore")
    z_rear = _ref(R, "shell", "z_rear_face")
    bobs = X["button_base_shell"]
    st = style(X, B)
    ops = []
    ops.append({"name": "remove the base button boss (outside the OD)", "op": "cut", "group": "removed",
                "shape": S.BoxRS(deg, [R_od - 1.0, bobs["boss_R"][1] + 1.0], [-(bobs["boss_D_r"] + m), bobs["boss_D_r"] + m],
                                 [z_rear - m, bobs["boss_z_od_top"] + m], clip_R=[R_od, bobs["boss_R"][1] + 1.0]),
                "why": "base boss R %.3f..%.3f, D_r %.2f, OD top Z %.3f; the cut is bounded by the OD cylinder R %.2f (exact)"
                       % (bobs["boss_R"][0], bobs["boss_R"][1], bobs["boss_D_r"], bobs["boss_z_od_top"], R_od)})
    hw_old = 0.5 * bobs["u_slot_w"] + m
    ops.append({"name": "fill the base U-slot + overtravel step", "op": "join", "group": "removed",
                "shape": S.BoxRS(deg, [R_bore - 1.0, R_od + 1.0], [-hw_old, hw_old], [z_rear, bobs["u_slot_crown_z"] + m],
                                 clip_R=[R_bore, R_od]),
                "why": "base slot w %.2f crown Z %.2f + step w %.2f: the wall between the bore R %.2f and the OD R %.2f is restored"
                       % (bobs["u_slot_w"], bobs["u_slot_crown_z"], bobs["step_w"], R_bore, R_od)})
    bo = ms["boss"]
    ops.append({"name": "new MODE boss (D, 45-deg +Z chamfer, rounds)", "op": "join", "group": "added",
                "shape": S.DBoss(deg, R_od - st["boss_into_wall"], bo["R"][1], 0.5 * bo["w"], ms["axis_z"], z_rear,
                                 st["boss_chamfer_deg"], st["boss_round"]),
                "why": "plan mode_switch.boss R %.2f..%.2f (h %.2f) w %.1f, Z %.2f..%.2f at the face; base style (chamfer %.0f deg, "
                       "round %.1f)" % (bo["R"][0], bo["R"][1], bo["h"], bo["w"], bo["z"][0], bo["z"][1], st["boss_chamfer_deg"],
                                        st["boss_round"])})
    pk = ms["shell_pocket"]
    ops.append({"name": "MODE switch-body pocket (rear-open)", "op": "cut", "group": "added",
                "shape": S.BoxRS(deg, [R_bore - 1.0, pk["R"][1]], [-pk["s_half"], pk["s_half"]], pk["z"]),
                "why": "plan mode_switch.shell_pocket R %.2f..%.2f |s| <= %.2f Z %.2f..%.2f (wall left %.2f)"
                       % (pk["R"][0], pk["R"][1], pk["s_half"], pk["z"][0], pk["z"][1], pk["wall_left"])})
    us = ms["u_slot"]
    ops.append({"name": "MODE stem U-slot (rear-open) + lead-in", "op": "cut", "group": "added",
                "shape": S.USlot(deg, pk["R"][1] - m, bo["R"][1] + 1.0, 0.5 * us["w"], ms["axis_z"], us["z"][0], bo["R"][1],
                                 st["slot_leadin"]),
                "why": "plan mode_switch.u_slot w %.2f crown Z %.2f (stem gap %.2f), Z from %.2f; lead-in %.1f x 45 at R %.2f"
                       % (us["w"], us["crown_z"], us["stem_crown_gap"], us["z"][0], st["slot_leadin"], bo["R"][1])})
    return ops


def kept_shell_features(P, X, R):
    """Shell features every shell tool must leave alone (pure, for the offline test): (name, shape, exempt_ops)."""
    from icefinder_v0_shapes import BoxRS, AnnSector, CylZ
    import icefinder_v0_geom as G
    out = []
    g = _ref(R, "latch", "shell_guide")
    out.append(("shell bolt guide", AnnSector(g["R"], g["deg"], g["z"]), ()))
    op = X["shell_usb_opening"]
    R_od = _ref(R, "shell", "r_outer")
    # the USB opening is a VOID that must stay void: joins must not enter it (checked as 'kept' for joins only)
    out.append(("USB opening 150 (void)", BoxRS(150.0, [op["r_in"], R_od], [-op["s_half"], op["s_half"]], op["z"]), ("cuts",)))
    ls = _ref(R, "shell", "lid_screws")
    for a in ls["angles_deg"]:
        out.append(("Lid screw M2x10 %.1f" % a, CylZ(G.pol(ls["R"], a), 1.0, ls["z"]), ()))
    return out


def mode_geometry_numbers(P, X, B):
    """The resolved MODE numbers (pure) for metrics / the report."""
    ms = P["mode_switch"]
    st = style(X, B)
    k = math.tan(math.radians(st["boss_chamfer_deg"]))
    return {"deg": ms["deg"], "axis_z": ms["axis_z"], "tip_R": ms["tip_R"], "boss_face_R": ms["boss"]["R"][1],
            "boss_h": ms["boss"]["h"], "boss_w": ms["boss"]["w"], "boss_top_at_face": ms["axis_z"] + 0.5 * ms["boss"]["w"],
            "boss_top_at_od": ms["axis_z"] + 0.5 * ms["boss"]["w"] + k * ms["boss"]["h"],
            "proud": ms["proud"], "proud_pressed": ms["proud_pressed"], "slot_w": ms["u_slot"]["w"], "crown_z": ms["u_slot"]["crown_z"],
            "pocket": ms["shell_pocket"], "lid_recess": ms["lid_recess"]}


# ==============================================================================================================
# Contract 0.3 (two boards) shell deltas: MODE / slide rear-open windows, USB outward pose (pocket + 1.25 skin + plug
# aperture), the base button boss removed.  Numbers: 00_contract/cad_plan_v03.json (support_geometry_v03 / study 13 Ub).
# ==============================================================================================================
def locators_v03(P3):
    """-> (twist-lock locator dict, carrier name).  Since the one-piece diffuser the lugs are on the clear diffuser (the
    carrier); a contract that still has them on the mask (0.2 film design) keeps the old name."""
    op = P3.get("optics") or {}
    for who in ("diffuser", "mask"):
        lc = (op.get(who) or {}).get("locators")
        if lc:
            return lc, who
    return None, None


def shell_ops_v03(P, P3, X, B, R):
    m = B["removal_margin"]
    R_od = _ref(R, "shell", "r_outer")
    R_bore = _ref(R, "shell", "r_bore")
    z_rear = _ref(R, "shell", "z_rear_face")
    ops = [dict(o, group="removed (0.3)") for o in shell_ops(P, X, B, R) if o["name"] == "remove the base button boss (outside the OD)"]
    # base slide opening at 265.6 (wall R bore..OD missing below Z 5.60, sections 265.6) and base USB recess at 150: fill first
    ops.append({"name": "fill the base slide opening 265.6", "op": "join", "group": "removed (0.3)",
                "shape": S.BoxRS(265.6, [R_bore - 1.0, R_od + 1.0], [-6.0, 6.0], [z_rear, 5.6 + m], clip_R=[R_bore, R_od]),
                "why": "the base shell wall at 265.6 starts at Z 5.60 (wired switch body pocket); restored to a plain wall |s| <= 6.0 before the 7.9 window"})
    op = X["shell_usb_opening"]
    ops.append({"name": "fill the base USB recess 150", "op": "join", "group": "removed (0.3)",
                "shape": S.BoxRS(150.0, [R_bore - 1.0, R_od + 1.0], [-(op["s_half"] + m), op["s_half"] + m], [z_rear, op["z"][1] + m], clip_R=[R_bore, R_od]),
                "why": "base rear-open recess |s| <= %.2f to Z %.2f restored before the outward-USB pocket + skin" % (op["s_half"], op["z"][1])})
    w = P3["windows"]
    for key, deg in (("mode", 194.5), ("slide", 265.6)):
        h = w[key]["half"]
        crown = w[key]["z"][1]
        ops.append({"name": "%s window (rear-open)" % key, "op": "cut", "group": "added (0.3)",
                    "shape": S.BoxRS(deg, [R_bore - 1.5, R_od + 2.5], [-h, h], [z_rear - m, crown]),
                    "why": "support_geometry %s window %.2f wide, rear-open, crown Z %.2f (anti-lift stop over the tab)" % (key, 2 * h, crown)})
    ls = P3.get("lid_screws")
    if ls:
        import icefinder_v0_geom as G
        old, new = ls["moved"]["from_deg"], ls["moved"]["to_deg"]
        cone = [q for q in ls["shell"] if q["kind"] == "cone"][0]
        pil = [q for q in ls["shell"] if q["kind"] == "cyl"][0]
        r_top = cone["r"] - (cone["z"][1] - cone["z"][0])          # 45-deg lead-in
        ops.append({"name": "fill shell pilot %.1f" % old, "op": "join", "group": "removed (0.3)",
                    "shape": S.CylZ(G.pol(ls["R"], old), cone["r"] + 0.02, [z_rear, pil["z"][1] + 0.2]),
                    "why": "the base pilot d%.2f to Z %.2f + lead-in at %.1f filled (screw moved to %.1f)" % (2 * pil["r"], pil["z"][1], old, new)})
        xy = G.pol(ls["R"], new)
        ops.append({"name": "shell pilot %.1f" % new, "op": "cut", "group": "added (0.3)",
                    "shape": S.Union([S.ConeZ(xy, cone["r"] + m, r_top, [z_rear - m, cone["z"][1]]), S.CylZ(xy, pil["r"], [cone["z"][1] - 0.01, pil["z"][1]])]),
                    "why": "base profile at %.1f: 45-deg lead-in r%.2f -> %.2f, pilot d%.2f to Z %.2f (brass M2 x 10)" % (new, cone["r"], r_top, 2 * pil["r"], pil["z"][1])})
    lc, who = locators_v03(P3)
    if lc and lc.get("kind") == "screw_shoulders":
        su = P3["optics"]["diffuser"]["support"]
        sl = lc["shell_slot"]
        for deg in lc["deg"]:
            ops.append({"name": "diffuser shoulder pocket %.0f" % deg, "op": "cut", "group": "added (0.3)",
                        "shape": S.BoxRS(deg, sl["R"], [-sl["w"] / 2, sl["w"] / 2], sl["z"]),
                        "why": "rear-open structural shoulder pocket; continuous shell seat at Z13.20; 0.20 lateral clearance"})
            ops.append({"name": "diffuser M2 pilot %.0f" % deg, "op": "cut", "group": "added (0.3)",
                        "shape": S.CylZ([su["screw_R"] * math.cos(math.radians(deg)), su["screw_R"] * math.sin(math.radians(deg))], su["pilot_d"] / 2, su["pilot_z"]),
                        "why": "brass M2 x 4 rear fastener; M2 brass heat-set insert OD3.20 x L3.00; 2.80 pilot requires vendor drawing and PETG coupon"})
    elif lc:
        sl, pk_ = lc["shell_slot"], lc["shell_pocket"]
        for deg in lc["deg"]:
            e = deg + sl["entry_offset_deg"]
            ops.append({"name": "%s locator %.0f (twist slot)" % (who, deg), "op": "cut", "group": "added (0.3)",
                        "shape": S.Union([S.BoxRS(e, sl["R"], [-sl["w"] / 2.0, sl["w"] / 2.0], sl["z"]),
                                          S.AnnSector(pk_["R"], [deg - pk_["half_deg"], e + pk_["half_deg"]], pk_["z"])]),
                        "why": "%s lug %.0f deg: rear-open entry slot at %.0f deg (w %.1f, Z %.2f..%.2f) + twist pocket %.0f..%.0f deg Z %.2f..%.2f "
                               "(2.2 bridge in the front-down print, declared)" % (who, deg, e, sl["w"], sl["z"][0], sl["z"][1], deg - pk_["half_deg"],
                                                                                  e + pk_["half_deg"], pk_["z"][0], pk_["z"][1])})
    import icefinder_v0_mocks as MK
    gv = MK.wifi_shell_groove_shape(P3)
    if gv is not None:
        ops.append({"name": "Wi-Fi coax groove in the bore wall", "op": "cut", "group": "added (0.3)", "shape": gv,
                    "why": "design round 5: d1.4 groove over 219..235 deg (+2-deg ramps), coax axis R 34.0, Z -2.0; outside wall 3.8 left (R 34.7..38.5)"})
    mp = P3.get("mic_pocket")
    if mp:
        ops.append({"name": "mic pocket at the slide window", "op": "cut", "group": "added (0.3)",
                    "shape": S.BoxRS(mp["pocket_rs"]["deg"], mp["pocket_rs"]["r"], mp["pocket_rs"]["s"], mp["pocket_z"]),
                    "why": "design decision: U105 T3902 body (outer R %.2f, Z %s) + %.2f all round; pocket outer R %.2f, %.2f wall to the OD, %s deg"
                           % (mp["body_outer_R"], mp["z_body"], mp["clearance"], mp["pocket_outer_R"], mp["wall_to_OD"], mp["deg_span"])})
    u = P3["usb"]
    pk = u["pocket"]
    ops.append({"name": "USB pocket (rear-open)", "op": "cut", "group": "added (0.3)",
                "shape": S.Union([S.BoxRS(150.0, [R_bore - 1.5, pk["wide_to_t"]], [-pk["half_wide"], pk["half_wide"]], [z_rear - m, pk["z"][1]]),
                                  S.BoxRS(150.0, [R_bore - 1.5, pk["narrow_to_t"]], [-pk["half_narrow"], pk["half_narrow"]], [z_rear - m, pk["z"][1]])]),
                "why": "study 13 Ub pocket: half %.2f to R %.2f, half %.2f to R %.2f, Z to %.2f; skin R %.2f..%.2f stays"
                       % (pk["half_wide"], pk["wide_to_t"], pk["half_narrow"], pk["narrow_to_t"], pk["z"][1], u["skin_R"][0], u["skin_R"][1])})
    ap = u["aperture"]
    rr = 0.5 * ap["h"]
    zc = 0.5 * (ap["z"][0] + ap["z"][1])
    hs = 0.5 * ap["w"] - rr
    ops.append({"name": "USB plug aperture in the skin", "op": "cut", "group": "added (0.3)",
                "shape": S.Union([S.BoxRS(150.0, [u["skin_R"][0] - 0.3, R_od + 1.0], [-hs, hs], ap["z"]),
                                  S.RadialCyl(150.0, [u["skin_R"][0] - 0.3, R_od + 1.0], zc, rr, s0=-hs),
                                  S.RadialCyl(150.0, [u["skin_R"][0] - 0.3, R_od + 1.0], zc, rr, s0=hs)]),
                "why": "%.2f x %.2f stadium (plug shell 8.35 x 2.5 max + 0.3/side + 0.2 print/side), Z %.2f..%.2f" % (ap["w"], ap["h"], ap["z"][0], ap["z"][1])})
    return ops
