"""IceFinder_v0 optics stack: IF0 16 Diffuser (clear PETG/PCTG, one piece) + IF0 15 Mask Plate
(black PETG).  Pure part: the design numbers (OPT, read by 00_contract/make_contract_v03.py), optics_numbers(t), optics_gates();
Fusion part (TBM): build_diffuser(), build_mask().  The CAD builders read the CAD plan (cad_plan_v03.json optics), never OPT directly,
so the geometry follows the contract on disk; only the optical thickness may be overridden by the model parameter `diffuser_t`."""
import math

# ---------------- optics stack
# Z budget: LED tops 9.57 + 2.0 -> diffuser underside >= 11.57; Face underside 13.40 - 0.20 air -> stack top <= 13.20.
# 1.63 mm for a clear diffuser (optical 1.0) AND a black mask (>= 0.8) is not enough when they are stacked flat (1.8), so the
# two interleave: the diffuser is a 0.60 web (as the printed prototype DIFFUSER_3, : web 0.60, plug fit 0.15)
# with optical bosses that rise into the mask's ring + iceberg apertures; the mask lies on the web around them.
OPT = {
    "led_top_z": 9.57, "face_z": 13.40, "face_air": 0.20,
    "z_bottom": 11.60,            # flat print face; LED tops + 2.03
    "web_t": 0.60,                # under the mask's solid areas only (prototype DIFFUSER_3 web)
    "optical_t": 1.00, "optical_t_range": [0.60, 1.20],   # 0.6..1.4 was considered; > 1.20 leaves the mask bridges < 0.40 (see why)
    "plug_fit": 0.15,             # boss to the mask aperture wall per side (prototype DIFF_PLUG_FIT 0.15)
    "R_od": 32.26,                # = the 0.2 mask OD: 0.15 to the shell bore R 32.41
    "chamfer_R0": 31.80,          # 45-deg chamfer on the bottom outer edge: R 31.80 at Z 11.60 -> R 32.26 at Z 12.06 (Wi-Fi coax high run)
    "mask_t": 1.00, "bridge_min_t": 0.40,
    "pegs": {"n": 3, "R": 24.0, "deg": [30.0, 150.0, 255.0], "d": 1.6, "h": 0.60, "hole_d": 2.0, "hole_depth": 0.70},
    "lugs": {"deg": [85.0, 175.0, 240.0], "w": 12.0, "R_root": 30.75, "R": [32.46, 35.70]},
    # screw-clamped structural carrier, optical apertures unchanged.
    "support": {"revision": "shoulders", "rim_R": [30.75, 32.26], "rim_top": 12.60,
                "lug_top": 13.20, "corner_r": 0.80, "pocket_clearance": 0.20,
                "screw_R": 33.80, "screw_clearance_d": 2.20, "pilot_d": 2.80,
                "pilot_z": [13.20, 16.40], "insert_od": 3.20, "insert_length": 3.00, "insert_z": [13.20, 16.20], "screw": "brass M2 x 4 pan head, head <= diameter 3.8 x 1.4",
                "screw_tip_z": 15.60, "head_z": [10.20, 11.60], "thread_engagement": 2.40,
                "status": "review proposal; hardware choice and heat-set process unqualified"},
}


def optics_numbers(t=None):
    """Plain Z / R numbers of the diffuser + mask pair for an optical thickness t (pure; also used by the CAD plan gates)."""
    o = OPT
    t = o["optical_t"] if t is None else float(t)
    zb = o["z_bottom"]
    web_top = round(zb + o["web_t"], 4)
    mask_top = round(o["face_z"] - o["face_air"], 4)
    lug_z = [zb, o["support"]["lug_top"]]
    return {"t": t, "z_bottom": zb, "web_z": [zb, web_top], "boss_z": [zb, round(zb + t, 4)], "mask_z": [web_top, mask_top],
            "bridge_z": [round(zb + t, 4), mask_top], "peg_z": [web_top, round(web_top + o["pegs"]["h"], 4)],
            "hole_z": [web_top, round(web_top + o["pegs"]["hole_depth"], 4)], "lug_z": lug_z,
            "pocket_z": [round(lug_z[0] - 0.20, 4), round(lug_z[1] + 0.20, 4)]}


def _dist_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - a[0] - u * dx, p[1] - a[1] - u * dy)


def _poly_area_perimeter(pts):
    a = per = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        a += x1 * y2 - x2 * y1
        per += math.hypot(x2 - x1, y2 - y1)
    return abs(a) / 2.0, per


def _inside(pt, poly):
    x, y = pt
    c = False
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            c = not c
    return c


def led_aperture_report(leds, mk):
    """Placed LED centres vs the mask apertures (pure): centre LEDs inside the iceberg loop + their edge distances; ring LED radii."""
    ice = mk["iceberg_aperture_xy"]
    rows = []
    for r in leds["centre"]["positions"]:
        p = r["xy"]
        d = min(_dist_seg(p, ice[i], ice[(i + 1) % len(ice)]) for i in range(len(ice)))
        rows.append({"ref": r["ref"], "id": r["id"], "inside": _inside(p, ice), "edge_mm": round(d, 4)})
    rows.sort(key=lambda q: q["edge_mm"])
    ra = mk["ring_aperture_R"]
    rr = [math.hypot(*r["xy"]) for r in leds["ring"]["positions"]]
    return {"centre": rows, "ring_R": [round(min(rr), 4), round(max(rr), 4)], "ring_aperture_R": ra}


def optics_gates(df, mk, t=None, leds=None):
    """Pure gates of the diffuser + mask pair (plan numbers) -> [{name, value, limit, ok}].  `t` overrides the optical thickness
    (the model parameter); every number that depends on it is recomputed by optics_numbers().  `leds` = the plan's optics.leds
    (placed positions, design decision) adds the LED / aperture gates."""
    out = []

    def gate(name, val, lim, ok):
        out.append({"name": name, "value": round(val, 4), "limit": lim, "ok": bool(ok)})
    if leds is not None:
        rep = led_aperture_report(leds, mk)
        n_in = sum(1 for q in rep["centre"] if q["inside"])
        dmin = rep["centre"][0]
        gate("all %d centre LEDs inside the iceberg aperture (min edge distance %.2f at %s)" % (len(rep["centre"]), dmin["edge_mm"], dmin["ref"]),
             dmin["edge_mm"] if n_in == len(rep["centre"]) else -1.0, 0.0, n_in == len(rep["centre"]) == 18)
        ra = rep["ring_aperture_R"]
        gate("all 60 ring LED centres inside the ring aperture R %s (R %s)" % (ra, rep["ring_R"]),
             min(rep["ring_R"][0] - ra[0], ra[1] - rep["ring_R"][1]), 0.0,
             len(leds["ring"]["positions"]) == 60 and ra[0] < rep["ring_R"][0] and rep["ring_R"][1] < ra[1])
    n = optics_numbers(df["thickness"] if t is None else t)
    n0 = optics_numbers(df["thickness"])
    same = (df["z_bottom"] == n0["z_bottom"] and df["web"]["z"] == n0["web_z"] and df["z_worst"] == n0["boss_z"] and mk["z"] == n0["mask_z"]
            and df["pegs"]["z"] == n0["peg_z"] and df["locators"]["lug"]["z"] == n0["lug_z"] and df.get("support") == OPT["support"])
    gate("plan optics numbers = icefinder_v0_optics.OPT (regenerate the contract after an OPT change)", 0.0 if same else 1.0, 0.0, same)
    tr = df["thickness_range"]
    zb = n["z_bottom"]
    gate("diffuser optical thickness %.2f in %s" % (n["t"], tr), n["t"], tr, tr[0] - 1e-9 <= n["t"] <= tr[1] + 1e-9)
    gate("diffuser underside to the LED tops 9.57 >= 2.0", zb - OPT["led_top_z"], 2.0, zb - OPT["led_top_z"] >= 2.0 - 1e-9)
    gate("diffuser underside to the station screw heads 10.33 >= 0.3", zb - 10.33, 0.3, zb - 10.33 >= 0.3 - 1e-9)
    top = max(n["boss_z"][1], n["peg_z"][1], n["lug_z"][1])
    gate("diffuser top under the Face 13.40 >= 0.20", OPT["face_z"] - top, 0.2, OPT["face_z"] - top >= 0.2 - 1e-9)
    gate("mask top under the Face 13.40 >= 0.20", OPT["face_z"] - n["mask_z"][1], 0.2, OPT["face_z"] - n["mask_z"][1] >= 0.2 - 1e-9)
    gate("mask plate >= 0.8 thick", n["mask_z"][1] - n["mask_z"][0], 0.8, n["mask_z"][1] - n["mask_z"][0] >= 0.8 - 1e-9)
    gate("mask bridges >= %.2f thick over the ring boss" % OPT["bridge_min_t"], n["bridge_z"][1] - n["bridge_z"][0], OPT["bridge_min_t"],
         n["bridge_z"][1] - n["bridge_z"][0] >= OPT["bridge_min_t"] - 1e-9)
    gate("diffuser lugs >= 1.2 thick", n["lug_z"][1] - n["lug_z"][0], 1.2, n["lug_z"][1] - n["lug_z"][0] >= 1.2 - 1e-9)
    gate("diffuser web >= 0.6 (prototype DIFFUSER_3)", n["web_z"][1] - n["web_z"][0], 0.6, n["web_z"][1] - n["web_z"][0] >= 0.6 - 1e-9)
    gate("optical boss >= the web (t >= web)", n["t"] - (n["web_z"][1] - n["web_z"][0]), 0.0, n["t"] >= n["web_z"][1] - n["web_z"][0] - 1e-9)
    pg = OPT["pegs"]
    gate("peg engagement with the mask lifted by its float (0.20) >= 0.3", pg["h"] - OPT["face_air"], 0.3, pg["h"] - OPT["face_air"] >= 0.3 - 1e-9)
    gate("peg hole roof >= 0.3", n["mask_z"][1] - n["hole_z"][1], 0.3, n["mask_z"][1] - n["hole_z"][1] >= 0.3 - 1e-9)
    # plan coverage (pure): the diffuser web covers both apertures 100 %; the full-thickness zone covers all but the plug_fit band
    ra = mk["ring_aperture_R"]
    ice = mk["iceberg_aperture_xy"]
    r_min_web = df["web"]["bottom_chamfer_45"]["R0"]          # smallest diffuser radius at any Z (the chamfer foot)
    gate("diffuser covers 100 %% of the ring aperture in plan (R %.2f <= %.2f)" % (ra[1], r_min_web), r_min_web - ra[1], 0.0, ra[1] <= r_min_web)
    ice_rmax = max(math.hypot(x, y) for x, y in ice)
    gate("diffuser covers 100 %% of the iceberg aperture in plan (R %.2f <= %.2f)" % (ice_rmax, r_min_web), r_min_web - ice_rmax, 0.0, ice_rmax <= r_min_web)
    rb = df["ring_boss"]["R"]
    ring_frac = (rb[1] ** 2 - rb[0] ** 2) / (ra[1] ** 2 - ra[0] ** 2)
    a_ice, p_ice = _poly_area_perimeter(ice)
    ice_frac = max(0.0, (a_ice - p_ice * df["iceberg_boss"]["inset"])) / a_ice      # lower bound (no corner credit)
    gate("ring aperture at full optical thickness (fraction, rest = 0.15 plug-fit band at the web)", ring_frac, 0.8, ring_frac >= 0.8)
    gate("iceberg aperture at full optical thickness (fraction, lower bound)", ice_frac, 0.8, ice_frac >= 0.8)
    # the Wi-Fi coax high run (axis R 32.60 / Z 10.90, d 1.13) vs the diffuser section (bottom chamfer) >= 0.3
    ch = df["web"]["bottom_chamfer_45"]
    sec = [(0.0, zb), (ch["R0"], zb), (df["web"]["R_od"], ch["z"][1]), (df["web"]["R_od"], n["web_z"][1])]
    cx = (32.60, 10.90)
    dmin = min(_dist_seg(cx, sec[i], sec[i + 1]) for i in range(len(sec) - 1)) - 0.565
    gate("diffuser section to the Wi-Fi coax high run >= 0.3", dmin, 0.3, dmin >= 0.3 - 1e-9)
    gate("diffuser OD to the shell bore R 32.41 >= 0.15", 32.41 - df["web"]["R_od"], 0.15, 32.41 - df["web"]["R_od"] >= 0.15 - 1e-9)
    for d in pg["deg"]:
        p = (pg["R"] * math.cos(math.radians(d)), pg["R"] * math.sin(math.radians(d)))
        de = min(_dist_seg(p, ice[i], ice[(i + 1) % len(ice)]) for i in range(len(ice))) - pg["hole_d"] / 2.0
        gate("mask peg hole %g deg: wall to the iceberg aperture >= 1.0" % d, de, 1.0, de >= 1.0)
        gate("mask peg hole %g deg: wall to the ring aperture >= 1.0" % d, ra[0] - pg["R"] - pg["hole_d"] / 2.0, 1.0,
             ra[0] - pg["R"] - pg["hole_d"] / 2.0 >= 1.0)
    su = df["support"]
    gate("reinforced rim outside light aperture >= 0.20", su["rim_R"][0] - ra[1], 0.20, su["rim_R"][0] - ra[1] >= 0.20 - 1e-9)
    gate("continuous structural rim >= 1.0 thick", su["rim_top"] - zb, 1.0, su["rim_top"] - zb >= 1.0 - 1e-9)
    gate("mask roof over rim rebate >= 0.60", n["mask_z"][1] - su["rim_top"], 0.6, n["mask_z"][1] - su["rim_top"] >= 0.6 - 1e-9)
    gate("mount shoulders >= 12 mm wide", df["locators"]["lug"]["w"], 12.0, df["locators"]["lug"]["w"] >= 12.0)
    gate("M2 screw engagement >= 2.4", su["thread_engagement"], 2.4, su["thread_engagement"] >= 2.4)
    return out


def plan_numbers(P3, t=None):
    """Numbers the CAD builders use, read from the CAD plan (the contract), with the optical thickness `t` overriding the plan's.
    Loud when t is outside the plan's range."""
    df, mk = P3["optics"]["diffuser"], P3["optics"]["mask"]
    t = float(df["thickness"] if t is None else t)
    tr = df["thickness_range"]
    if not (tr[0] - 1e-9 <= t <= tr[1] + 1e-9):
        raise ValueError("diffuser optical thickness %.3f outside the contract range %s" % (t, tr))
    zb = df["z_bottom"]
    return {"t": t, "zb": zb, "web_top": df["web"]["z"][1], "boss_top": round(zb + t, 4), "R_od": df["web"]["R_od"],
            "chamfer": df["web"]["bottom_chamfer_45"], "ring_boss_R": df["ring_boss"]["R"], "inset": df["iceberg_boss"]["inset"],
            "pegs": df["pegs"], "lugs": df["locators"], "mask_z": mk["z"], "bridge_z": [round(zb + t, 4), mk["z"][1]],
            "mask_R_od": mk["R_od"], "ring_aperture_R": mk["ring_aperture_R"], "ice": mk["iceberg_aperture_xy"],
            "bridges": mk["bridges"], "holes": mk["peg_holes"], "support": df["support"]}


# ======================================================================================================================
# Fusion builders (TBM temporary bodies; the caller adds them through one base feature).  Every number from plan_numbers().
# ======================================================================================================================
def _ice_prism(comp, ice, z0, z1, name):
    import icefinder_v0_mocks as MK
    return MK._poly_temp(comp, ice, z0, z1, name)


def rounded_shoulder(deg, r0, r1, width, radius, z0, z1):
    """Rounded plan corners spread load into the continuous rim; all side walls print vertically."""
    import icefinder_v0_fx as FX
    h = width / 2
    body = FX.box_rs(deg, r0 + radius, r1 - radius, -h, h, z0, z1)
    FX.boolean(body, FX.box_rs(deg, r0, r1, -h + radius, h - radius, z0, z1), "union")
    for r in (r0 + radius, r1 - radius):
        for side in (-h + radius, h - radius):
            x, y, _ = FX.rs_xyz(deg, r, side, 0)
            FX.boolean(body, FX.cyl_z(x, y, z0, z1, radius), "union")
    return body


def build_diffuser(comp, P3, t=None):
    """-> (IF0 16 Diffuser temp body, metrics).  Web disc + continuous ring boss + iceberg boss (aperture inset by the plug fit)
    + 3 mask pegs + continuous structural rim + 3 screw-clamped shoulders; 45-deg chamfer on the bottom outer edge (except under the lugs)."""
    import icefinder_v0_fx as FX
    import icefinder_v0_mocks as MK
    n = plan_numbers(P3, t)
    zb, wt, bt = n["zb"], n["web_top"], n["boss_top"]
    body = FX.cyl_z(0.0, 0.0, zb, wt, n["R_od"])
    ch = n["chamfer"]
    # chamfer tool = (big cylinder Z zb-0.1 .. top of the chamfer) minus the 45-deg cone through (R0, zb) and (R_od, z1)
    z1 = ch["z"][1]
    tool = FX.cyl_z(0.0, 0.0, zb - 0.1, z1, n["R_od"] + 5.0)
    FX.boolean(tool, FX.cyl_z(0.0, 0.0, zb - 0.1, z1, ch["R0"] - 0.1, n["R_od"]), "difference")
    FX.boolean(body, tool, "difference")
    rb = n["ring_boss_R"]
    if bt > wt + 1e-6:
        FX.boolean(body, FX.annulus(rb[0], rb[1], zb, bt), "union")
    ice = _ice_prism(comp, n["ice"], zb, bt, "IF0 diffuser iceberg tool")
    cpl = FX.cyl_z(0.0, 0.0, zb, bt, 30.0)
    FX.boolean(cpl, FX.copy(ice), "difference")                         # complement of the aperture inside R 30
    grown = MK._offset_temp(cpl, n["inset"], zb, bt)                     # its dilation = the eroded aperture's complement
    boss = FX.copy(ice)
    FX.boolean(boss, grown, "difference")
    boss_mm2 = FX.volume_mm3(boss) / max(1e-9, bt - zb)
    FX.boolean(body, boss, "union")
    pg = n["pegs"]
    for d in pg["deg"]:
        x, y = pg["R"] * math.cos(math.radians(d)), pg["R"] * math.sin(math.radians(d))
        FX.boolean(body, FX.cyl_z(x, y, wt - 0.05, pg["z"][1], pg["d"] / 2.0), "union")
    su = n["support"]
    FX.boolean(body, FX.annulus(su["rim_R"][0], su["rim_R"][1], wt - 0.05, su["rim_top"]), "union")
    lc, lg = n["lugs"], n["lugs"]["lug"]
    for d in lc["deg"]:
        FX.boolean(body, rounded_shoulder(d, lg["R_root"], lg["R"][1], lg["w"], su["corner_r"], zb, su["rim_top"]), "union")
        FX.boolean(body, rounded_shoulder(d, lg["R"][0], lg["R"][1], lg["w"], su["corner_r"], su["rim_top"] - 0.05, lg["z"][1]), "union")
        x, y, _ = FX.rs_xyz(d, su["screw_R"], 0, 0)
        FX.boolean(body, FX.cyl_z(x, y, zb - 0.1, lg["z"][1] + 0.1, su["screw_clearance_d"] / 2), "difference")
    bb = FX.bbox_mm(body)
    m = {"t": n["t"], "volume_mm3": round(FX.volume_mm3(body), 3), "lumps": body.lumps.count, "solid": body.isSolid,
         "bbox_mm": [round(c, 4) for c in bb], "iceberg_boss_mm2": round(boss_mm2, 3),
         "iceberg_aperture_mm2": round(FX.volume_mm3(ice) / max(1e-9, bt - zb), 3)}
    if body.lumps.count != 1 or not body.isSolid:
        raise RuntimeError("diffuser: %d lumps, solid %s (must be ONE piece)" % (body.lumps.count, body.isSolid))
    if abs(bb[2] - zb) > 1e-3:
        raise RuntimeError("diffuser: bottom Z %.4f != flat print face %.2f" % (bb[2], zb))
    return body, m


def build_mask(comp, P3, t=None):
    """-> (IF0 15 Mask Plate temp body, metrics).  Plate on the diffuser web; ring aperture with 6 bridges lying on the ring boss;
    iceberg aperture (contract loop); 3 blind peg holes from below."""
    import icefinder_v0_fx as FX
    n = plan_numbers(P3, t)
    z0, z1 = n["mask_z"]
    plate = FX.cyl_z(0.0, 0.0, z0, z1, n["mask_R_od"])
    ra = n["ring_aperture_R"]
    ring = FX.annulus(ra[0], ra[1], z0 - 0.1, z1 + 0.1)
    br = n["bridges"]
    for d in br["deg"]:
        FX.boolean(ring, FX.box_rs(d, ra[0] - 0.5, ra[1] + 0.5, -br["w"] / 2.0, br["w"] / 2.0, n["bridge_z"][0], z1 + 0.2), "difference")
    FX.boolean(plate, ring, "difference")
    ice = _ice_prism(comp, n["ice"], z0 - 0.1, z1 + 0.1, "IF0 mask iceberg tool")
    FX.boolean(plate, ice, "difference")
    h = n["holes"]
    for d in h["deg"]:
        x, y = h["R"] * math.cos(math.radians(d)), h["R"] * math.sin(math.radians(d))
        FX.boolean(plate, FX.cyl_z(x, y, z0 - 0.1, h["z"][1], h["d"] / 2.0), "difference")
    su = n["support"]
    FX.boolean(plate, FX.annulus(su["rim_R"][0], n["mask_R_od"] + 0.1, z0 - 0.1, su["rim_top"]), "difference")
    bb = FX.bbox_mm(plate)
    m = {"volume_mm3": round(FX.volume_mm3(plate), 3), "lumps": plate.lumps.count, "solid": plate.isSolid, "bbox_mm": [round(c, 4) for c in bb],
         "bridge_z": n["bridge_z"]}
    if plate.lumps.count != 1 or not plate.isSolid:
        raise RuntimeError("mask plate: %d lumps, solid %s" % (plate.lumps.count, plate.isSolid))
    return plate, m


CLEAR_RGB = (214, 232, 242)


def paint_clear(body, name="IF0_PETG_CLEAR"):
    """Translucent appearance for the clear diffuser: a library 'translucent' / 'clear' plastic copied and tinted, else the opaque
    copy + body opacity 0.55.  Cosmetic only; returns (ok, how_or_error)."""
    try:
        import adsk.core
        import icefinder_v0_fx as FX
        design = body.parentComponent.parentDesign
        app_ = None
        for i in range(design.appearances.count):
            if design.appearances.item(i).name == name:
                app_ = design.appearances.item(i)
                break
        how = "existing"
        if app_ is None:
            libs = adsk.core.Application.get().materialLibraries
            base = None
            for want in ("plastic - translucent matte", "plastic - translucent", "translucent", "clear"):
                for li in range(libs.count):
                    lib = libs.item(li)
                    for ai in range(lib.appearances.count):
                        cand = lib.appearances.item(ai)
                        if want in cand.name.lower():
                            base = cand
                            break
                    if base:
                        break
                if base:
                    break
            if base is None:
                ok, err = FX.paint(body, CLEAR_RGB, name + "_OPAQUE")
                body.opacity = 0.55
                return ok, "no translucent library appearance: opaque copy + opacity 0.55 (%s)" % err
            app_ = design.appearances.addByCopy(base, name)
            how = "copy of %r" % base.name
        body.appearance = app_
        return True, how
    except Exception as e:   # cosmetic only; the caller records it
        return False, repr(e)



def build_mount_hardware(P3):
    """Review envelopes only: brass M2 pan-head screws and heat-set inserts, vendor part not selected."""
    import icefinder_v0_fx as FX
    df=P3["optics"]["diffuser"];su=df["support"];out=[]
    for d in df["locators"]["deg"]:
        x,y,_=FX.rs_xyz(d,su["screw_R"],0,0)
        screw=FX.cyl_z(x,y,su["head_z"][0],su["head_z"][1],1.9)
        FX.boolean(screw,FX.cyl_z(x,y,su["head_z"][1]-0.01,su["screw_tip_z"],1.0),"union")
        ins=FX.cyl_z(x,y,su["insert_z"][0],su["insert_z"][1],su["insert_od"]/2)
        FX.boolean(ins,FX.cyl_z(x,y,su["insert_z"][0]-0.1,su["insert_z"][1]+0.1,0.8),"difference")
        out.extend([("MOCK_FRONT_SCREW_M2x4_%g"%d,screw),("MOCK_FRONT_INSERT_M2_%g"%d,ins)])
    return out
