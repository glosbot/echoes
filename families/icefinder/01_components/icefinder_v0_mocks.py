"""IceFinder_v0 - non-printed MOCK bodies (orange, named MOCK_*), labelled bounding substitutes, + the KiCad STEP importer.

mock_specs(P, X, R, L) is PURE: every mock = name + analytic shape + group + tag + gating policy, from plan() (P), the
base extras (X), the reference (R) and the layout module's part table (L.PARTS).  Never exported as print parts.

Policy per mock:
  "gate"   static interference with printed parts / other gated mocks counts toward VERIFY (beyond designed contacts)
  "report" wires (routes are indicative: plan.wires text + EST exits), the LED ring strip: interference is REPORTED only

The D-board mock is a PLACEHOLDER plate (plan outline, Z 2.33..3.93, the 3 NPTH d 2.2) carrying the big part envelopes;
it is REPLACED by the real populated KiCad STEP of the r9 board through import_pcb_step() (see its docstring for the
frame and the four landmark checks).
"""
import math

import icefinder_v0_geom as G
import icefinder_v0_shapes as S

ORANGE = (255, 128, 0)
PURPLE = (140, 60, 200)
GREEN = (40, 140, 60)
COPPER = (200, 120, 50)


def _ref(R, g, k):
    return R[g][k]["value"]


def _part(P, ref):
    for q in P["parts"]:
        if q["ref"] == ref:
            return q
    raise KeyError("plan part %r missing" % ref)


def _packed(P, prefix):
    hits = [q for q in P["packed"] if q["name"].startswith(prefix)]
    if not hits:
        raise KeyError("plan packed part %r missing (plan() needs numpy for the packer: run it OFFLINE and pass the JSON)" % prefix)
    return hits[0]


def _dt(d, t, z):
    x, y = G.dt2xy(d, t)
    return [x, y, z]


def _rsz(deg, r, s, z):
    x, y = G.rs2xy(deg, r, s)
    return [x, y, z]


def wire_routes(P, R, L):
    """Indicative wire polylines (assembly mm) along the plan's routes (plan()["wires"]["routes"]).  Pure."""
    zt = P["z"]["board_top"]
    dk = P["wires"]["deck"]
    cd = P["params"]["channel_d"]
    hm, hp = R["drawer"]["hook_T-"]["value"], R["drawer"]["hook_T+"]["value"]
    pk = _ref(R, "battery", "pack")
    pc_d, pc_t = G.xy2dt(*pk["center"])
    L_, W_, H_ = pk["size"]
    d_face = pc_d - L_ / 2.0                       # the pack's tail-end face (d -20.75)
    t_top = pc_t + W_ / 2.0                        # the pack's +t side (toward the drawer band)
    z_deck = dk["z"][1]
    sec = P["wires"]["section"]
    r1 = max(b[1] for b in sec["layer1"]) / 2.0
    r2 = max(b[1] for b in sec["layer2"]) / 2.0 if sec["layer2"] else r1
    z_l1 = z_deck + r1 + 0.01
    z_l2 = z_deck + 2 * r1 + r2 + 0.01
    t_land = hp["t"][1] - 0.4                      # leave the deck just before the T+ column's outer end
    routes = []
    # layer 1: pack leads (d 1.0), two lanes across the deck
    lanes1 = [cd[1] - 0.1 - r1 - i * (2 * r1 + 0.2) for i in range(2)]
    pads = [_packed(P, "PAD_VBAT+"), _packed(P, "PAD_VBAT-")]
    for i, (lane, pad) in enumerate(zip(lanes1, pads)):
        te = t_top - 3.0 - i * 1.4
        ze = pk["z"][1] - 1.0
        pts = [_dt(d_face - r1 - 0.05, te, ze), _dt(lane, te, ze), _dt(lane, te, z_l1), _dt(lane, t_land, z_l1),
               _dt(pad["dt"][0], pad["dt"][1], zt + r1 + 0.01)]
        routes.append(("MOCK_WIRE_PACK_%s" % ("POS" if i == 0 else "NEG"), pts, r1,
                       "pack lead d %.1f: tail-end face (exit [GT needed]) -> deck lane d %.2f -> %s" % (2 * r1, lane, pad["name"])))
    # layer 2: switch wires (d 0.7) + NFC leads (d 0.3), lanes from the mouth side of the deck
    lay2 = sec["layer2"]
    lanes2 = []
    d_cur = cd[1] - 0.1
    for nm, dia in lay2:
        lanes2.append(d_cur - dia / 2.0)
        d_cur -= dia + 0.2
    sw = _ref(R, "power_switch", "base_part")
    a = sw["angle_deg"]
    r_out = sw["cradle"]["d"][0] - 0.5            # leave the leg plane inward, 0.5 clear of the cradle's inner face
    z_leg = 0.5 * (sw["legs"]["z"][0] + sw["legs"]["z"][1])
    sw_pads = [_packed(P, "PAD_SW1"), _packed(P, "PAD_SW2")]
    j5 = _packed(P, "J5 NFC")
    coil = P["nfc"]
    k = 0
    for (nm, dia), lane in zip(lay2, lanes2):
        r_ = dia / 2.0
        z2 = z_deck + 2 * r1 + r_ + 0.01
        if nm.startswith("switch wire"):
            s_leg = -1.5 + 1.5 * k                 # [EST] the two used pins of the SS-12D00 (pitch 1.5 assumed)
            pad = sw_pads[k]
            k += 1
            p0 = _rsz(a, sw["legs"]["d"][0], s_leg, z_leg)
            p1 = _rsz(a, r_out, s_leg, z_leg)
            p2 = [p1[0], p1[1], z2]
            t2 = G.xy2dt(p1[0], p1[1])[1]
            pts = [p0, p1, p2, _dt(lane, t2, z2), _dt(lane, t_land, z2), _dt(pad["dt"][0], pad["dt"][1], zt + r_ + 0.01)]
            routes.append(("MOCK_WIRE_%s" % nm.upper().replace(" ", "_"), pts, r_,
                           "power-switch wire d %.1f: SS-12D00 pin at %.1f deg -> deck lane d %.2f -> %s [pin pitch EST]" % (dia, a, lane, pad["name"])))
        elif nm.startswith("NFC lead"):
            side = 1.0 if nm.endswith("A (AWG34)") else -1.0
            z_foam = coil["z"][1] + r_ + 0.01
            cd_, ct_ = G.xy2dt(*G.centroid(coil["poly"]))
            Lc = L.PARTS["NFC_COIL"]["size"][0]
            t_l = ct_ + side * 1.0
            pts = [_dt(cd_ - Lc / 2.0 + 0.5, t_l, z_foam), _dt(d_face - 0.3, t_l, z_foam), _dt(d_face - 0.3, t_l, z2),
                   _dt(lane, t_l, z2), _dt(lane, t_land, z2), _dt(j5["dt"][0], j5["dt"][1] + side * 0.6, zt + r_ + 0.01)]
            routes.append(("MOCK_WIRE_%s" % nm.split(" (")[0].upper().replace(" ", "_"), pts, r_,
                           "NFC coil lead d %.1f: coil tail end in the foam layer -> up the pack tail face -> deck lane d %.2f -> J5" % (dia, lane)))
    # LED feed bundle (3 x d 0.6) from J4 over the bridge plate to the 315-deg seam (concept route, plan.light_board)
    j4 = _packed(P, "J4 LED feed")
    br = _ref(R, "bridge", "plate")
    arm = _ref(R, "bridge", "wire_arm")
    seam = _ref(R, "bridge", "led_seam_deg")
    rl = 0.65
    z_over = br["z"][1] + rl + 0.01
    p_seam = G.pol(sum(X_ for X_ in _ref(R, "sleeve", "ring")["R"]) / 2.0 - 1.5, seam)
    pts = [[j4["xy"][0], j4["xy"][1], zt + rl + 0.01], [j4["xy"][0], j4["xy"][1], z_over],
           [arm[0][0], arm[0][1], z_over], [arm[1][0], arm[1][1], z_over], [p_seam[0], p_seam[1], z_over]]
    routes.append(("MOCK_WIRE_LED_FEED", pts, rl, "LED feed bundle 3 x d 0.6 J4 -> over the bridge plate -> wire arm -> %d-deg seam (concept)" % seam))
    return routes


def mock_specs(P, X, R, L):
    zt, zb = P["z"]["board_top"], P["z"]["board_bottom"]
    ms = P["mode_switch"]
    out = []

    def add(name, shape, group, tag, policy="gate", rgb=ORANGE, note=""):
        out.append({"name": name, "shape": shape, "group": group, "tag": tag, "policy": policy, "rgb": rgb, "note": note})

    # D-board placeholder (replaced by the KiCad STEP)
    holes = [S.CylZ(s["xy"], P["params"]["npth_d"] / 2.0, [zb - 1.0, zt + 1.0]) for s in P["supports"]["bosses"]]
    add("MOCK_DBOARD_PLACEHOLDER", S.PolyPrism(P["board"]["outline"], [zb, zt]), "board", "[D] plan outline, 1.6 FR4; NPTH d %.1f x 3"
        % P["params"]["npth_d"], note="PLACEHOLDER: replaced by the populated KiCad STEP (import_pcb_step)")
    out[-1]["holes"] = holes
    # U1 / J1 from their exact pose numbers (the plan's part polygons are rounded to 0.001 in the output)
    u1 = _part(P, "U1")
    W1 = L.PARTS[P["params"]["controller"]]["body"][0]
    dc = u1["pose"]["center_dt"][0]
    add("MOCK_U1_ESP32_S3_MINI1", S.BoxDT([dc - W1 / 2.0, dc + W1 / 2.0], u1["pose"]["t_range"], u1["z"]), "board", u1["tag"][:60])
    j1 = _part(P, "J1")
    jp = L.PARTS["J1"]
    fr = P["usb"]["front_R"]
    add("MOCK_J1_USBC_GCT_USB4110", S.BoxRS(150.0, [fr - jp["l"], fr], [-jp["w"] / 2.0, jp["w"] / 2.0], j1["z"]), "board", j1["tag"][:60])
    hs = ms["housing"]
    stem = ms["stem"]
    add("MOCK_SW_MODE_SKHHL", S.Union([S.BoxRect(ms["polys"]["housing"], hs["z"]),
                                       S.RadialCyl(ms["deg"], stem["R"], ms["axis_z"], stem["d"] / 2.0)]),
        "board", "[SUP] HCTL TC-6615 / ALPS SKHHL envelope: bracket %.1f wide, stem d %.1f to tip R %.2f"
        % (2 * hs["s_half"], stem["d"], stem["R"][1]))
    ant = _part(P, "ANT1")
    add("MOCK_ANT1_GNSS_W3011", S.BoxRect(ant["body"], [zt, zt + L.PARTS["W3011"]["body"][2]]), "board", ant["tag"][:60])
    scr = L.PARTS["M2_PAN"]
    ins = L.PARTS["INSERT_M2x3"]
    for s in P["supports"]["bosses"]:
        sc = s["screw"]
        add("MOCK_SCREW_M2x4_%s" % s["name"].split()[0], S.Union([S.CylZ(s["xy"], scr["head_d"] / 2.0, sc["head_z"]),
                                                                   S.CylZ(s["xy"], 1.0, [sc["tip_z"], zt])]),
            "hardware", scr["tag"][:60])
        add("MOCK_INSERT_M2x3_%s" % s["name"].split()[0],
            S.Diff(S.CylZ(s["xy"], ins["od"] / 2.0, s["insert"]["insert_z"]), [S.CylZ(s["xy"], 1.0, [s["insert"]["insert_z"][0] - 1.0, zt])]),
            "hardware", ins["tag"][:60], note="OD %.1f in a d %.1f hole: the heat-set overlap is a DESIGNED contact" % (ins["od"], ins["hole_d"]))
    pk = _ref(R, "battery", "pack")
    rect = G.rect(pk["center"][0], pk["center"][1], pk["size"][0], pk["size"][1], pk["rot_deg"])
    nf = P["nfc"]
    add("MOCK_PACK_LIPO_1000", S.BoxRect(rect, pk["z"]), "battery", "[GT] 41.5 x 24.8 x 10.1 (one sample)")
    add("MOCK_PACK_FOAM", S.BoxRect(rect, [nf["z"][1], pk["z"][0]]), "battery", "[D] foam left over the NFC coil (%.2f)" % (pk["z"][0] - nf["z"][1]))
    add("MOCK_NFC_COIL_ANFCA2515", S.BoxRect(nf["poly"], nf["z"]), "battery", nf["tag"], rgb=COPPER)
    sw = _ref(R, "power_switch", "base_part")
    b, lg = sw["body"], sw["legs"]
    add("MOCK_POWER_SWITCH_SS12D00", S.Union([S.BoxRS(sw["angle_deg"], b["d"], [-b["t_half"], b["t_half"]], b["z"]),
                                              S.BoxRS(sw["angle_deg"], lg["d"], [-lg["t_half"], lg["t_half"]], lg["z"])]),
        "hardware", "[GT] base part 8.5 x 4.0 x 7.4 in its Lid cradle (knob not modelled)")
    sp = R["drawer"]["spring"]["value"]
    # hollow coil envelope (OD 5, wire 0.45 -> bore 4.1): the base Lid wall pin and the drawer pin sit INSIDE the coil;
    # a solid envelope reported them as 13.4 mm3 clashes each (seen in the first Fusion build)
    wire = 0.45  # [GT] kit 0.45 x 5 x 10
    d0, d1 = sp["d"]
    add("MOCK_SPRING_STEEL", S.Diff(S.RadialCyl(60.0, sp["d"], sp["z"], sp["od"] / 2.0, s0=sp["t"]),
                                    [S.RadialCyl(60.0, [d0 - 1.0, d1 + 1.0], sp["z"], sp["od"] / 2.0 - wire, s0=sp["t"])]),
        "hardware", "[GT] 0.45 x 5 x 10 steel (hollow coil envelope, bore 4.1)")
    fill = X["drawer_fill_blocks"]
    parts = []
    for bx in fill:
        if bx.get("kind") == "cylinder":
            parts.append(S.RadialCyl(60.0, bx["d"], bx["z_ax"], bx["r"], s0=bx["t_c"]))
        else:
            parts.append(S.BoxDT(bx["d"], bx["t"], bx["z"]))
    add("MOCK_DRAWER_FILL_PLACEHOLDER", S.Union(parts), "drawer", "[GT] base placeholder boxes", rgb=PURPLE)
    ring = X["led_ring_strip"]
    add("MOCK_LED_RING_STRIP", S.Annulus(ring["R"], ring["z"]), "optics", "[BASE] ring strip envelope", policy="report", rgb=GREEN,
        note="indicative: the sleeve's strip groove is not modelled here")
    for name, pts, r, why in wire_routes(P, R, L):
        add(name, S.Rod(pts, r), "wires", "[D/EST] " + why, policy="report", rgb=COPPER)
    return out


# ----------------------------------------------------------------------------------------------
# KiCad populated-board STEP importer (Fusion side)
# ----------------------------------------------------------------------------------------------
def plan_landmarks(P):
    """The four board landmarks (USB-C front centre, MODE stem tip, mounting hole B3, antenna-notch corner) as a contract-shaped
    table, derived from the plan (pure)."""
    ux, uy = G.rs2xy(150.0, P["usb"]["front_R"], 0.0)
    ms = P["mode_switch"]
    mx_, my_ = G.rs2xy(ms["deg"], ms["tip_R"], 0.0)
    b3 = [b for b in P["supports"]["bosses"] if b["name"].startswith("B3")][0]
    cx, cy = G.dt2xy(-8.2, 16.36)
    return {"frames": {"landmarks": [
        {"name": "USB-C front centre", "cad_xy": [ux, uy]},
        {"name": "MODE stem tip", "cad_xy": [mx_, my_]},
        {"name": "mounting hole B3", "cad_xy": list(b3["xy"])},
        {"name": "antenna-notch corner", "cad_xy": [cx, cy]}]}}


def pcb_landmark_probes(contract, P):
    """The four contract landmarks as point probes (pure).  Each landmark is checked so that a mirror (x or y), a
    180-deg turn, a top/bottom flip or a Z offset of the import FAILS:

      L1 USB-C front centre (150 deg, R 33.13): a body whose bbox spans R 33.13 +- 0.35 along the 150-deg ray at Z = the
         USB axis (board top + CH); and NO such body at the x-mirror (30 deg) or y-mirror (210 deg) position.
      L2 MODE stem tip (194.5 deg, R 41.00): the point 0.20 inside the tip on the stem axis (Z = board bottom - 4.0) is
         INSIDE some body (the stem is solid); the same point at the mirrored angles (-14.5 / 165.5 deg) and at the
         top-side Z (board top + 4.0) is inside NO body.
      L3 mounting hole B3: on the BOARD body (the body whose Z span is the board's), the hole centre at mid-thickness is
         OUTSIDE (a d 2.2 hole) while a point 1.6 off the centre (toward the pendant axis) is INSIDE (substrate).
      L4 antenna-notch corner (d -8.2 / t 16.36): on the board body, the point 0.5 inside the notch (d +0.5 / t -0.5 from
         the corner, mid-thickness) is OUTSIDE and the point 0.5 outside the notch (d -0.5 / t +0.5) is INSIDE.
      Plus Z: the board body's bbox Z == [board bottom, board top] +- 0.05."""
    zt, zb = P["z"]["board_top"], P["z"]["board_bottom"]
    zm = 0.5 * (zt + zb)
    if "frames" not in contract:        # the 0.3 contract has no landmark table: the same four landmarks come from the plan
        contract = plan_landmarks(P)
    lms = {lm["name"]: lm for lm in contract["frames"]["landmarks"]}

    def find(prefix):
        for k, v in lms.items():
            if k.startswith(prefix):
                return v
        raise KeyError("contract landmark %r missing" % prefix)
    usb, mode, b3, notch = find("USB-C"), find("MODE"), find("mounting hole B3"), find("antenna-notch")
    ms = P["mode_switch"]
    tip = ms["tip_R"]
    deg = ms["deg"]
    probes = {
        "L1_usb": {"cad_xy": usb["cad_xy"], "deg": 150.0, "R": P["usb"]["front_R"], "z": P["usb"]["axis_z"], "tol_R": 0.35,
                   "mirrors": [[-usb["cad_xy"][0], usb["cad_xy"][1]], [usb["cad_xy"][0], -usb["cad_xy"][1]]]},
        "L2_mode": {"inside_any": _rsz(deg, tip - 0.2, 0.0, ms["axis_z"]),
                    "outside_all": [_rsz(-deg % 360.0, tip - 0.2, 0.0, ms["axis_z"]), _rsz((180.0 - deg) % 360.0, tip - 0.2, 0.0, ms["axis_z"]),
                                    _rsz(deg, tip - 0.2, 0.0, zt + 4.0)]},
        "L3_b3": {"outside_board": [b3["cad_xy"][0], b3["cad_xy"][1], zm],
                  "inside_board": [b3["cad_xy"][0] * (1 - 1.6 / math.hypot(*b3["cad_xy"])),
                                   b3["cad_xy"][1] * (1 - 1.6 / math.hypot(*b3["cad_xy"])), zm]},
        "L4_notch": {"outside_board": _dt(-8.2 + 0.5, 16.36 - 0.5, zm), "inside_board": _dt(-8.2 - 0.5, 16.36 + 0.5, zm),
                     "corner_xy": notch["cad_xy"]},
        "board_z": [zb, zt],
    }
    cx, cy = G.dt2xy(-8.2, 16.36)
    if math.hypot(cx - notch["cad_xy"][0], cy - notch["cad_xy"][1]) > 1e-3:
        raise ValueError("contract notch landmark %r != dt(-8.2, 16.36) = %r" % (notch["cad_xy"], (cx, cy)))
    return probes


def import_pcb_step(app, root, path, contract, P, expected_sha=None, name="PCB r9 populated (KiCad STEP)"):
    """Import a populated KiCad STEP into its own occurrence and place it with the contract's board_to_cad transform.

    Frame of the STEP (the PCB export uses it): KiCad page (100, 100) = the aux / grid origin = the pendant axis,
    X right, Y up (KiCad's STEP export flips the page Y), units mm, the board BOTTOM face on Z 0 and the top at Z = t.
    contract.frames.board_to_cad is x_cad = x_k - 100, y_cad = 100 - y_k: for a STEP exported at that origin the XY
    part is the identity, so the occurrence transform is a pure +Z translation to the board bottom Z (2.33).

    Then the four landmark checks of pcb_landmark_probes() run on the placed bodies; any failure raises (a mirrored,
    rotated, flipped or offset import never passes silently).  Returns {occurrence, metrics}."""
    import adsk.core
    import icefinder_v0_import as I
    import icefinder_v0_fx as FX
    m = contract["frames"]["board_to_cad"]["matrix_2x3"]["v"]
    if not (m[0][0] == 1.0 and m[0][1] == 0.0 and m[1][0] == 0.0 and m[1][1] == -1.0):
        raise RuntimeError("import_pcb_step: unsupported board_to_cad %r (expects x right, page-y down)" % (m,))
    if expected_sha:
        I.verify_hash(path, expected_sha)
    zb = P["z"]["board_bottom"]
    im = app.importManager
    before = set(root.occurrences.item(i).entityToken for i in range(root.occurrences.count))
    if hasattr(im, "importToTarget2"):
        res = im.importToTarget2(im.createSTEPImportOptions(path), root)
        ok = res is not None and res.count > 0
    else:
        ok = bool(im.importToTarget(im.createSTEPImportOptions(path), root))
    if not ok:
        raise RuntimeError("import_pcb_step: STEP import returned nothing for %s" % path)
    new = [root.occurrences.item(i) for i in range(root.occurrences.count) if root.occurrences.item(i).entityToken not in before]
    if len(new) != 1:
        raise RuntimeError("import_pcb_step: %d new occurrences" % len(new))
    occ = new[0]
    occ.component.name = name
    mx = adsk.core.Matrix3D.create()
    mx.translation = adsk.core.Vector3D.create(0.0, 0.0, zb / 10.0)
    occ.transform2 = mx
    design = root.parentDesign
    if design.snapshots.hasPendingSnapshot:      # parametric design: capture the position or it reverts on compute
        design.snapshots.add()
    bodies = []

    def walk(o):
        for i in range(o.bRepBodies.count):
            bodies.append(o.bRepBodies.item(i))       # proxies: assembly context
        for i in range(o.childOccurrences.count):
            walk(o.childOccurrences.item(i))
    walk(occ)
    if not bodies:
        raise RuntimeError("import_pcb_step: no bodies in %s" % path)
    pr = pcb_landmark_probes(contract, P)
    errs = []
    # the board body = the largest-footprint body whose Z span is the board's
    bz = pr["board_z"]
    boards = [b for b in bodies if abs(FX.bbox_mm(b)[2] - bz[0]) < 0.05 and abs(FX.bbox_mm(b)[5] - bz[1]) < 0.05]
    if not boards:
        errs.append("board_z: no body spans Z %.2f..%.2f (+-0.05): Z offset / top-bottom flip?" % tuple(bz))
        board = None
    else:
        board = max(boards, key=lambda b: (FX.bbox_mm(b)[3] - FX.bbox_mm(b)[0]) * (FX.bbox_mm(b)[4] - FX.bbox_mm(b)[1]))
    l1 = pr["L1_usb"]

    def usb_hit(xy):
        for b in bodies:
            bb = FX.bbox_mm(b)
            if bb[0] - 0.35 <= xy[0] <= bb[3] + 0.35 and bb[1] - 0.35 <= xy[1] <= bb[4] + 0.35 and bb[2] <= l1["z"] <= bb[5]:
                if b is not board:
                    return True
        return False
    if not usb_hit(l1["cad_xy"]):
        errs.append("L1: no part body at the USB-C front centre %r Z %.2f" % (l1["cad_xy"], l1["z"]))
    for mxy in l1["mirrors"]:
        if usb_hit(mxy):
            errs.append("L1: a part body sits at the MIRRORED USB position %r" % (mxy,))
    l2 = pr["L2_mode"]
    if not any(FX.contains(b, l2["inside_any"]) == "inside" for b in bodies):
        errs.append("L2: the MODE stem tip point %r is inside no body" % (l2["inside_any"],))
    for q in l2["outside_all"]:
        if any(FX.contains(b, q) == "inside" for b in bodies):
            errs.append("L2: a body contains the mirrored / flipped stem point %r" % (q,))
    if board is not None:
        if FX.contains(board, pr["L3_b3"]["outside_board"]) != "outside":
            errs.append("L3: B3 hole centre is not a hole in the board body")
        if FX.contains(board, pr["L3_b3"]["inside_board"]) != "inside":
            errs.append("L3: substrate missing 1.6 from the B3 hole")
        if FX.contains(board, pr["L4_notch"]["outside_board"]) != "outside":
            errs.append("L4: board material inside the antenna notch")
        if FX.contains(board, pr["L4_notch"]["inside_board"]) != "inside":
            errs.append("L4: no board material beside the antenna notch corner")
    metrics = {"bodies": len(bodies), "board_body": board.name if board is not None else None, "probes": pr, "errors": errs,
               "transform_mm": [0.0, 0.0, zb], "path": path}
    if errs:
        raise RuntimeError("import_pcb_step: landmark checks FAILED: %s" % errs)
    return {"occurrence": occ, "metrics": metrics}


# ======================================================================================================================
# Contract 0.3 mocks (non-PCB): pack on P1 (foam tape, coil in the Lid pocket), spring, drawer fill, the three station screws, the
# diffuser + mask placeholders, the provisional 2.4 GHz flex envelope.  PCBs: icefinder_v0_pcb_mocks.pcb_doc_v03.
# ======================================================================================================================
BLACK = (24, 24, 26)
WHITE = (235, 235, 235)


def mock_specs_v03(P3, X, R):
    out = []

    def add(name, shape, group, tag, policy="gate", rgb=ORANGE, note=""):
        out.append({"name": name, "shape": shape, "group": group, "tag": tag, "policy": policy, "rgb": rgb, "note": note})

    pk = P3["pack"]
    pose = pk["pose"]
    rect = G.rect(pose["center_xy"][0], pose["center_xy"][1], pk["body"][0], pk["body"][1], pose["rot_deg"])
    add("MOCK_PACK_LIPO_1000", S.BoxRect(rect, pose["z"]), "battery", "[GT] 41.5 x 24.8 x 10.1 (one sample); top Z %.2f (P1)" % pose["z"][1])
    pf = pk["platform"]
    z_face = _ref(R, "z_stack", "z_lid_face")
    add("MOCK_FOAM_TAPE_0p5", S.BoxRect(rect, [z_face, pose["z"][0]]), "battery", "[EST] 0.5 PE foam tape (assembly part)", rgb=WHITE)
    cp = pf["coil_pocket"]
    dc, tc = 0.5 * (cp["d"][0] + cp["d"][1]), 0.5 * (cp["t"][0] + cp["t"][1])
    add("MOCK_NFC_COIL_146236", S.BoxRS(60.0, [dc - 12.5, dc + 12.5], [tc - 7.5, tc + 7.5], [cp["z"][0], cp["z"][0] + 0.27]), "battery",
        "[DS] Molex 146236-2102 15 x 25 x 0.27 incl. ferrite, in the 0.35 Lid pocket (RF report owns the choice)", rgb=COPPER)
    sp = R["drawer"]["spring"]["value"]
    wire = 0.45
    d0, d1 = sp["d"]
    add("MOCK_SPRING_STEEL", S.Diff(S.RadialCyl(60.0, sp["d"], sp["z"], sp["od"] / 2.0, s0=sp["t"]),
                                    [S.RadialCyl(60.0, [d0 - 1.0, d1 + 1.0], sp["z"], sp["od"] / 2.0 - wire, s0=sp["t"])]),
        "hardware", "[GT] 0.45 x 5 x 10 steel (hollow coil envelope)")
    parts = []
    for bx in X["drawer_fill_blocks"]:
        if bx.get("kind") == "cylinder":
            parts.append(S.RadialCyl(60.0, bx["d"], bx["z_ax"], bx["r"], s0=bx["t_c"]))
        else:
            parts.append(S.BoxDT(bx["d"], bx["t"], bx["z"]))
    add("MOCK_DRAWER_FILL_PLACEHOLDER", S.Union(parts), "drawer", "[GT] base placeholder boxes", rgb=PURPLE)
    zl = P3["light"]["z"]
    fx = P3["fixings"]
    hd = fx["head"]
    for k, st in sorted(P3["supports"]["stations"].items()):
        xy = st["centre_xy"]
        add("MOCK_SCREW_M25x10_%s" % k, S.Union([S.CylZ(xy, hd["d"] / 2.0, [zl[1], zl[1] + hd["h"]]), S.CylZ(xy, 1.25, [zl[1] - 10.0, zl[1]])]),
            "hardware", "[EST] M2.5 x 10 brass DIN 84 cheese head dk 4.5 k 1.6, tip Z %.2f; passes freely through light board + unthreaded "
                        "spacer + brain, threads only into the Lid heat-set insert (design decision)" % (zl[1] - 10.0))
    ins = fx.get("insert")
    if ins:     # design decision : brass heat-set insert per station, thread minor d2.0 so the screw row shows "screw in insert"
        for k, st in sorted(P3["supports"]["stations"].items()):
            add("MOCK_INSERT_M25_%s" % k, S.Diff(S.CylZ(st["centre_xy"], ins["od"] / 2.0, ins["z"]),
                                                 [S.CylZ(st["centre_xy"], 1.0, [ins["z"][0] - 1.0, ins["z"][1] + 1.0])]),
                "hardware", "[maker] %s, D1 %.1f x L %.1f, Z %.2f..%.2f, in the d%.1f Lid hole" % (ins["part"], ins["od"], ins["L"], ins["z"][0],
                                                                                                 ins["z"][1], ins["hole_d"]))
    op = P3["optics"]
    df, mk = op["diffuser"], op["mask"]
    if "film_pockets" in mk:
        fp = mk["film_pockets"]
        add("MOCK_FILM_RING", S.Annulus([fp["ring_R"][0] + 0.05, fp["ring_R"][1] - 0.05], df["z_worst"]), "optics",
            "[D] ring diffuser film, worst 1.0 thick (Z %s), in the mask pocket" % df["z_worst"], rgb=WHITE)
    rf = (P3.get("reservations") or {}).get("rf") or {}
    fin = rf.get("status") == "final"
    for key, nm in (("wifi_flex", "MOCK_ANT_WIFI_FLEX"), ("gnss_flex", "MOCK_ANT_GNSS_FLEX")):
        wf = rf.get(key)
        if wf and not wf.get("conflict"):
            add(nm, S.AnnSector(wf["R"], wf["deg"], wf["z"]), "rf", "[%s RF] %s at %s deg Z %s" % ("final" if fin else "provisional", wf["part"][:40], wf["deg"], wf["z"]),
                policy="gate" if fin else "report", rgb=COPPER)
    for key, nm in (("wifi", "MOCK_COAX_WIFI"), ("gnss", "MOCK_COAX_GNSS")):
        r_ = coax_routes_v03(P3).get(key)
        if r_:
            add(nm, S.Rod(r_["pts"], 0.565), "rf", "[design route] 1.13 coax, %.1f mm of a %.0f mm cable" % (r_["length_mm"], r_["cable_mm"]),
                policy="report", rgb=COPPER)
    ls = P3.get("lid_screws")
    if ls:
        sc = ls["screw"]
        for a in ls["angles_deg"]:
            xy = G.pol(ls["R"], a)
            add("MOCK_LID_SCREW_M2x10_%s" % ("%.1f" % a).replace(".", "p"),
                S.Union([S.CylZ(xy, sc["head_d"] / 2.0, sc["z_head"]), S.CylZ(xy, sc["shank_d"] / 2.0, sc["z_shank"])]),
                "hardware", sc["tag"], rgb=(200, 160, 60))
    # design decision : mock colours from the contract (body-name prefix -> rgb), so a rebuild reproduces them
    cols = ((P3.get("colours") or {}).get("rgb")) or {}
    for sp in out:
        for pre, rgb in cols.items():
            if sp["name"].startswith(pre):
                sp["rgb"] = tuple(int(c) for c in rgb)
    return out


# ======================================================================================================================
# Contract 0.3 mask plate (proposal) + iceberg film: Fusion-side builders (TBM; the iceberg outline goes
# through one temporary sketch extrude that is deleted again)
# ======================================================================================================================
def _poly_temp(comp, poly, z0, z1, name):
    import icefinder_v0_fx as FX
    b = FX.prism_poly(comp, poly, z0, z1, name)
    t = FX.copy(b)
    ex = comp.features.extrudeFeatures.itemByName(name + " extrude")
    sk = comp.sketches.itemByName(name + " sketch")
    pl = comp.constructionPlanes.itemByName(name + " plane")
    for o in (ex, sk, pl):
        if o is not None:
            o.deleteMe()
    return t


def _offset_temp(t, off, z0, z1, n=16):
    """Dilation of a vertical prism by `off` (union of n translated copies; chord error off * (1 - cos(pi/n))), cut to z0..z1."""
    import icefinder_v0_fx as FX
    u = FX.copy(t)
    for k in range(n):
        a = 2.0 * math.pi * k / n
        FX.boolean(u, FX.translate(FX.copy(t), off * math.cos(a), off * math.sin(a), 0.0), "union")
    FX.boolean(u, FX.cyl_z(0.0, 0.0, z0, z1, 60.0), "intersection")
    return u


def build_mask_plate(comp, P3):
    """-> (mask temp body, iceberg film temp body, metrics).  Plate R_od, Z 12.0..13.2; ring aperture with 6 bridges over the ring
    film; iceberg aperture; 0.8 film pockets on the underside; 3 locator lugs."""
    import icefinder_v0_fx as FX
    mk = P3["optics"]["mask"]
    z0, z1 = mk["z"]
    fp = mk["film_pockets"]
    pz = fp["z"]
    plate = FX.cyl_z(0.0, 0.0, z0, z1, mk["R_od"])
    ring = FX.annulus(mk["ring_aperture_R"][0], mk["ring_aperture_R"][1], z0 - 0.1, z1 + 0.1)
    br = mk["bridges"]
    for d in br["deg"]:
        FX.boolean(ring, FX.box_rs(d, mk["ring_aperture_R"][0] - 0.5, mk["ring_aperture_R"][1] + 0.5, -br["w"] / 2.0, br["w"] / 2.0,
                                   br["z"][0], z1 + 0.2), "difference")
    FX.boolean(plate, ring, "difference")
    FX.boolean(plate, FX.annulus(fp["ring_R"][0], fp["ring_R"][1], z0 - 0.1, pz[1]), "difference")
    ice = _poly_temp(comp, mk["iceberg_aperture_xy"], z0 - 0.1, z1 + 0.1, "IF0 mask iceberg tool")
    pocket = _offset_temp(ice, fp["iceberg_offset"], z0 - 0.1, pz[1])
    FX.boolean(plate, FX.copy(ice), "difference")
    FX.boolean(plate, pocket, "difference")
    lc = mk["locators"]
    for d in lc["deg"]:
        FX.boolean(plate, FX.box_rs(d, lc["lug"]["R"][0] - 0.3, lc["lug"]["R"][1], -lc["lug"]["w"] / 2.0, lc["lug"]["w"] / 2.0,
                                    lc["lug"]["z"][0], lc["lug"]["z"][1]), "union")
    df = P3["optics"]["diffuser"]
    film = _offset_temp(ice, fp["iceberg_offset"] - 0.05, df["z_worst"][0], df["z_worst"][1])
    # a union of translates is not a true disc dilation: keep the film strictly inside the pocket's own dilation
    FX.boolean(film, _offset_temp(ice, fp["iceberg_offset"], df["z_worst"][0], df["z_worst"][1]), "intersection")
    return plate, film, {"plate_mm3": round(FX.volume_mm3(plate), 3), "film_mm3": round(FX.volume_mm3(film), 3),
                         "plate_lumps": plate.lumps.count, "plate_bbox": [round(c, 4) for c in FX.bbox_mm(plate)]}


# ======================================================================================================================
# Coax routes (design decisions, round 3): CAD-side envelopes built from the contract's RF data + the design rules.
# Not yet folded into the contract.
# ======================================================================================================================
LEAD_COAX = {
    # [D] round 4 (baseline; RF isolation coupon C1b required before any claim): Molex 146153-0200 (200 mm cable)
    "wifi": {"part": "Molex 146153-0200 34.9 x 9 flex, 200 mm cable, FLIPPED: cable end at the 2.5-deg end (design round 5)",
             "R": 33.10, "z_under": -2.0, "under_to_deg": 290.0,
             "groove_deg": (219.0, 235.0), "groove_R": 34.0, "groove_ramp_deg": 2.0,
             "R_high": 32.60, "z_high": 10.9, "drop_deg": 361.5, "feed_deg": 2.5, "feed_z_EST": 0.7, "cable_mm": 200.0,
             "why": "under the brain at R 33.10 / Z -2.0 (0.335 over the lip top, 0.415 under the WROOM); climb on the wall at 290 deg; high run "
                    "Z 10.9 above both flex tops (10.15 / 5.45) and under the mask (12.0); high-run axis R 32.60 instead of the earlier 33.10 [D]: "
                    "at Z 10.9 the base shell bore is the 45-deg chamfer (R 33.86 at Z 10.45 -> 32.41 at 11.90), R 33.10 would cut it; feed Z = flex mid-height [EST]"},
    "gnss": {"R": 32.7, "turn_deg": 287.0, "feed_deg": 292.5, "feed_z_EST": 3.05, "cable_mm": 100.0,
             "why": "axis R 32.70 in the annulus between the light edge R 31.50 and the bore R 33.86; feed Z = SRFG017 mid-height [EST]"},
}
WIFI_RELIEFS = [   # (name, deg range on the route, rod radius): Lid reliefs along the Wi-Fi route (design round 4)
    ("USB shelf edge", (155.0, 166.0), 0.765),
    ("tail block notch", (215.0, 231.0), 0.70),
    ("slide post channel", (258.0, 273.0), 0.70),
    ("fence corner", (284.0, 290.5), 0.75),
]


def _arc(R, a0, a1, z, step=3.0):
    n = max(1, int(math.ceil(abs(a1 - a0) / step)))
    return [[R * math.cos(math.radians(a0 + (a1 - a0) * k / n)), R * math.sin(math.radians(a0 + (a1 - a0) * k / n)), z] for k in range(n + 1)]


def _length(pts):
    return sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def _deg(q):
    return math.degrees(math.atan2(q[1], q[0])) % 360.0


def coax_routes_v03(P3):
    """-> {"wifi": {...}, "gnss": {...}} point lists (mm, assembly frame) + lengths (pure)."""
    rf = (P3.get("reservations") or {}).get("rf") or {}
    out = {}
    w, L = rf.get("wifi_coax"), LEAD_COAX["wifi"]
    if w:
        x0, y0 = w["route_xy"][0]
        a0 = _deg((x0, y0))
        a1 = L["under_to_deg"]
        g0, g1 = L["groove_deg"]
        rp = L["groove_ramp_deg"]
        # design round 5: in the shell bore groove over 219..235 deg the axis is at R 34.0 (ramps of 2 deg on both sides)
        pts = [[x0, y0, L["z_under"]]] + _arc(L["R"], a0, g0 - rp, L["z_under"], 1.0)
        pts += _arc(L["groove_R"], g0, g1, L["z_under"], 1.0)
        pts += _arc(L["R"], g1 + rp, a1, L["z_under"], 1.0)
        c, s_ = math.cos(math.radians(a1)), math.sin(math.radians(a1))
        pts += [[L["R_high"] * c, L["R_high"] * s_, L["z_under"]], [L["R_high"] * c, L["R_high"] * s_, L["z_high"]]]
        pts += _arc(L["R_high"], a1, L["drop_deg"], L["z_high"], 3.0)[1:]
        q = pts[-1]
        pts.append([q[0], q[1], L["feed_z_EST"]])
        out["wifi"] = {"pts": pts, "length_mm": round(_length(pts), 1), "cable_mm": L["cable_mm"], "start_deg": round(a0, 2),
                       "way": "long (CCW, front view), design round 4", "part": L["part"], "rule": L["why"],
                       "status": "BASELINE - RF isolation coupon C1b required before any claim",
                       "feed": "flex flipped: feed at its 2.5-deg end; drop at 1.5 deg to Z %.2f [EST]" % L["feed_z_EST"]}
    g, Lg = rf.get("gnss_coax"), LEAD_COAX["gnss"]
    if g:
        pts = [[x, y, 6.85] for x, y in g["route_xy"][:3]]
        tx, ty = Lg["R"] * math.cos(math.radians(Lg["turn_deg"])), Lg["R"] * math.sin(math.radians(Lg["turn_deg"]))
        pts += [[tx, ty, 6.85], [tx, ty, Lg["feed_z_EST"]]] + _arc(Lg["R"], Lg["turn_deg"], Lg["feed_deg"], Lg["feed_z_EST"], 1.0)[1:]
        out["gnss"] = {"pts": pts, "length_mm": round(_length(pts), 1), "cable_mm": Lg["cable_mm"], "rule": Lg["why"]}
    return out


def wifi_shell_groove_shape(P3):
    """The shell bore groove (design round 5): the Wi-Fi route's Z -2.0 points over the groove span + ramps, swept with r 0.7 (d1.4)."""
    r = coax_routes_v03(P3).get("wifi")
    if not r:
        return None
    L = LEAD_COAX["wifi"]
    a, b = L["groove_deg"][0] - L["groove_ramp_deg"] - 1.0, L["groove_deg"][1] + L["groove_ramp_deg"] + 1.0
    seg = [q for q in r["pts"] if abs(q[2] - L["z_under"]) < 1e-9 and a <= _deg(q) <= b]
    return S.Rod(seg, 0.70) if len(seg) >= 2 else None


def wifi_relief_shapes(P3):
    """[(op name, Rod shape)]: the Wi-Fi route's points inside each relief's angle range (Z -2.0 run only), swept with the relief radius."""
    r = coax_routes_v03(P3).get("wifi")
    if not r:
        return []
    under = [q for q in r["pts"] if abs(q[2] - LEAD_COAX["wifi"]["z_under"]) < 1e-9]
    out = []
    for name, (a, b), rad in WIFI_RELIEFS:
        seg = [q for q in under if a <= _deg(q) <= b]
        if name == "fence corner" and seg:      # the climb starts at the last point: carry the relief 0.8 up the wall (rod ends are flat)
            seg = seg + [[seg[-1][0], seg[-1][1], seg[-1][2] + 0.8]]
        if len(seg) >= 2:
            out.append(("Wi-Fi coax relief: %s" % name, S.Rod(seg, rad)))
    return out
