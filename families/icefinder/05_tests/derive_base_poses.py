"""IceFinder_v0 PHASE 2a - derive + verify the print-pose -> assembly transforms of the base STEP set (offline).

Writes 00_contract/base_import.json (deterministic, no timestamps):
  * per file: sha256 (== the base manifest), length unit, entity counts, the pose (flip about X + translation, mm),
    the evidence (axis circles, assembly vertex box, expected Z range + its source, angular / frame landmarks);
  * "base_extra": base numbers the builders need that are not in base_reference.json (button style, drawer fill placeholder
    boxes, spring), each with its source.

Why a SEPARATE file and not base_reference.json: the contract binds the sha256 of base_reference.json; editing it would change the
contract identity on the next make_contract run.

Run:  python -B -X utf8 derive_base_poses.py [--check]   (--check: verify only, write nothing)
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FAM = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(FAM, "01_components"))
import icefinder_v0_import as I  # noqa: E402
import icefinder_v0_geom as G  # noqa: E402

OUT = os.path.join(FAM, "00_contract", "base_import.json")
REF = I.load_json(I.REF_PATH)


def rv(group, key):
    return REF[group][key]["value"]


# (file, axis circle radii [mm], flipped about X, Z datum, datum kind, expected assembly Z range, source of the Z range)
SPEC = {
    "lid.step": ([rv("shell", "r_outer")], False, rv("z_stack", "z_lid_rear"), "z_min",
                                [rv("z_stack", "z_lid_rear"), 5.9],
                                "orientation.json rear-down; Lid rear -5.70 (ref z_stack.z_lid_rear); top = hook columns X_f/M-/M+ z_top 5.90"),
    "shell.step": ([rv("shell", "r_outer"), rv("shell", "r_bore")], True, rv("shell", "z_bezel_front"), "z_max",
                                    [rv("shell", "z_rear_face"), rv("shell", "z_bezel_front")],
                                    "orientation.json front-down (flipped); front 17.08453 (ref shell.z_bezel_front) on the bed; rear -4.10"),
    "drawer_body.step": ([rv("shell", "r_outer")], False, rv("drawer", "body")["z"][0], "z_min",
                                     [rv("drawer", "body")["z"][0], rv("drawer", "flange")["z"][1]],
                                     "orientation.json floor-down; floor -3.90 (ref drawer.body.z); flange top 5.90; door arc R 38.50 = axis"),
    "bolt_a.step": ([36.26, 35.96, 34.26], True, -1.3, "z_max", [-6.1, -1.3],
                                     "orientation.json 'the CAD Z -1.30 face on Z 0', flipped; height 4.80"),
    "bolt_b.step": ([36.16, 35.96, 34.26], True, -1.3, "z_max", [-6.1, -1.3],
                                     "orientation.json 'the CAD Z -1.30 face on Z 0', flipped; height 4.80"),
    # LOCKED byte copies: already in the assembly frame (identity); Z ranges as exported
    "face.step": (None, False, None, None, [13.4, 17.4], "base export Z range (cad_z_mm)"),
    "led_sleeve.step": (None, False, None, None, [4.0, 13.35], "base export Z range (cad_z_mm)"),
    "centre_led_bridge.step": (None, False, None, None, [7.0, 9.0], "base export Z range (cad_z_mm)"),
    "seat_3.step": (None, False, None, None, [6.5, 13.35], "base export Z range (cad_z_mm)"),
    "seat_diffuser_3.step": (None, False, None, None, [11.15, 12.4], "base export Z range (cad_z_mm)"),
}
ROLE = {
    "lid.step": "modified (deltas)", "shell.step": "modified (deltas)",
    "drawer_body.step": "unchanged reference", "bolt_a.step": "unchanged reference (printed x2: 1 in the assembly + 1 spare)",
    "bolt_b.step": "unchanged, optional alternative (not placed by default)",
    "face.step": "LOCKED unchanged", "led_sleeve.step": "LOCKED unchanged",
    "centre_led_bridge.step": "LOCKED unchanged", "seat_3.step": "LOCKED unchanged",
    "seat_diffuser_3.step": "LOCKED unchanged",
}
BODY = {
    "lid.step": "IF0 03 Back Lid", "shell.step": "IF0 01 Holder Shell",
    "drawer_body.step": "IF0 09 Drawer Body", "bolt_a.step": "IF0 13 Drawer Bolt A",
    "bolt_b.step": "IF0 13 Drawer Bolt B", "face.step": "IF0 02 Face",
    "led_sleeve.step": "IF0 04 LED Sleeve", "centre_led_bridge.step": "IF0 06 Centre LED Bridge",
    "seat_3.step": "IF0 07 Face Seat 3", "seat_diffuser_3.step": "IF0 08 Seat Diffuser 3",
}


def landmarks(fn, pts):
    """Frame landmarks that a wrong flip / mirror / rotation would break. Returns [(name, value, ok)]."""
    pol = [I.polar(p) + (p[2],) for p in pts]
    out = []
    if fn == "lid.step":
        st = I.read_step(os.path.join(I.BASE_DIR, fn))
        bos = REF["lid"]["bosses_base"]["value"]
        cs = [(c[0], c[1]) for r, c, ax in I.circles(st) if abs(r - bos["d"] / 2) < 1e-3]
        for deg in bos["deg"]:
            q = G.pol(bos["R"], deg)
            # the circle centre is in print xy; the Lid pose is a pure translation (0, 0, -5.70) in XY = identity
            ok = any(math.hypot(c[0] - q[0], c[1] - q[1]) < 1e-3 for c in cs)
            out.append(("base Lid boss d6.5 at %d deg R 30.95 (asymmetric set 28/109/179/332)" % deg, [round(v, 4) for v in q], ok))
        tg = REF["lid"]["usb_tongue"]["value"]
        hits = [p for p in pts if abs(G.xy2rs(150.0, p[0], p[1])[1]) <= tg["upper_s"] + 1e-3
                and abs(p[2] - tg["upper_z_top"]) < 1e-3]
        out.append(("USB tongue upper block top Z %.2f at 150 deg" % tg["upper_z_top"], len(hits), len(hits) >= 2))
    if fn == "shell.step":
        boss = [q for q in pol if q[0] > rv("shell", "r_outer") + 0.1 and 180.0 < q[1] < 210.0]
        angs = [q[1] for q in boss]
        mid = (min(angs) + max(angs)) / 2.0 if angs else None
        out.append(("wired-button button boss beyond the OD centred on 194.5 deg", round(mid, 3) if mid else None,
                    mid is not None and abs(mid - rv("button_base_look", "look")["angle_deg"]) < 0.5))
        loop_pts = [q for q in pol if q[0] > rv("shell", "r_outer") + 0.1 and 60.0 < q[1] < 120.0]
        out.append(("top loop beyond the OD around 90 deg (12 o'clock)", len(loop_pts), len(loop_pts) > 0))
        win = [p for p in pts if 33.0 < I.polar(p)[0] < 38.6 and abs(G.xy2rs(150.0, p[0], p[1])[1] - 6.4) < 1e-3]
        out.append(("USB opening flank s +6.40 at 150 deg (recess_w 12.8)", len(win), len(win) >= 2))
    if fn == "drawer_body.step":
        dt = [G.xy2dt(p[0], p[1]) for p in pts]
        body = REF["drawer"]["body"]["value"]
        tmin, tmax = min(q[1] for q in dt), max(q[1] for q in dt)
        out.append(("drawer t range == ref drawer.body.t", [round(tmin, 4), round(tmax, 4)],
                    abs(tmin - body["t"][0]) < 1e-3 and abs(tmax - body["t"][1]) < 1e-3))
        dmin = min(q[0] for q in dt)
        out.append(("drawer tail tabs d_min == ref tail_tabs.d0", round(dmin, 4),
                    abs(dmin - REF["drawer"]["tail_tabs"]["value"]["d"][0]) < 1e-3))
    if fn in ("bolt_a.step", "bolt_b.step"):
        b = REF["latch"]["bolt_A"]["value"]
        a0, a1 = min(q[1] for q in pol), max(q[1] for q in pol)
        out.append(("bolt angular span == ref latch.bolt_A.deg (locked CAD pose, not the rest pose)", [round(a0, 3), round(a1, 3)],
                    abs(a0 - b["deg"][0]) < 1e-2 and abs(a1 - b["deg"][1]) < 1e-2))
    if fn == "led_sleeve.step":
        st = I.read_step(os.path.join(I.BASE_DIR, fn))
        lob = REF["sleeve"]["lobes"]["value"]
        cs = [(c[0], c[1]) for r, c, ax in I.circles(st) if abs(r - lob["r"]) < 1e-3]
        for deg in lob["deg"]:
            q = G.pol(lob["R"], deg)
            out.append(("sleeve lobe r2.3 at %d deg" % deg, [round(v, 4) for v in q],
                        any(math.hypot(c[0] - q[0], c[1] - q[1]) < 1e-3 for c in cs)))
    if fn in ("seat_3.step", "centre_led_bridge.step", "seat_diffuser_3.step"):
        st = I.read_step(os.path.join(I.BASE_DIR, fn))
        cs = [(c[0], c[1]) for r, c, ax in I.circles(st)]
        for xy in REF["bridge"]["seat3_pins"]["value"]["xy"]:
            out.append(("SEAT_3 pin station at %s (asymmetric triple)" % [round(v, 3) for v in xy], xy,
                        any(math.hypot(c[0] - xy[0], c[1] - xy[1]) < 1e-3 for c in cs)))
    return out


BASE_EXTRA = {
    "_about": "base numbers used by the IceFinder_v0 builders that are not in base_reference.json; read-only sources quoted.",
    "button_style": {"value": {"boss_chamfer_deg": 45.0, "boss_round": 0.8, "slot_leadin": 0.4, "boss_into_wall": 0.6},
                     "src": "base-part wired-button style: boss chamfer / round / lead-in, boss start R0 = R_od - 0.6",
                     "tag": "D"},
    "button_base_shell": {"value": {"z_c": -0.35, "u_slot_w": 6.5, "u_slot_crown_z": 2.9, "step_w": 5.0, "step_R1": 35.435,
                                  "boss_R": [38.5, 40.835], "boss_D_r": 4.75, "boss_z_od_top": 6.735, "slot_z_bottom": -5.1},
                        "src": "base-part wired-button geometry (crown raised 0.55 over the axis at Z -0.90); verified against the base shell STEP vertices (r 33.768/35.435/40.435/40.835, z -0.35)",
                        "tag": "D"},
    "button_base_lid": {"value": {"cradle_R": [27.235, 33.71], "cradle_s_half": 4.31, "z_top": 3.41, "buttress_R_foot": 23.135,
                                "lip_cut_s_half": 3.75, "platform_z": -3.8},
                      "src": "base-part wired-button geometry; verified against the base Lid STEP vertices", "tag": "D"},
    "xiao_lid": {"value": {"deg": 150.0, "r": [10.93, 30.53], "s_half": 10.25, "z_top": 4.83, "pad": {"r": [13.0, 28.0], "s_half": 6.0, "z_top": 2.83}},
                 "src": "base_reference lid.removed_xiao_* ; verified against the base Lid STEP vertices (walls |s| 9.05..10.25 to 4.83, pad to 2.83)",
                 "note": "the -s wall face (s = -10.25) is coplanar with the X_f hook column face d = 10.25 (kept): the removal tool stops exactly there",
                 "tag": "D"},
    "usb_tongue_measured": {"value": {"wing": {"R_in": 32.71, "s_half": 6.25, "z_top": 1.48}, "upper": {"R_in_cyl": 32.71, "r_out": 33.91, "s_half": 4.65, "z_top": 3.73}},
                            "src": "base Lid STEP vertices (r 32.107 / 32.378 = cylinder R 32.71 at s 6.25 / 4.65; upper flat r 33.91)", "tag": "D"},
    "shell_usb_opening": {"value": {"s_half": 6.4, "z": [-4.1, 9.61], "r_in": 33.25},
                          "src": "base shell STEP vertices at 150 deg", "tag": "D"},
    "drawer_fill_blocks": {"value": [{"name": "block A", "d": [-16.45, -1.45], "t": [5.31, 6.79], "z": [-1.85, 4.15]},
                                 {"name": "block B (cylinder)", "kind": "cylinder", "r": 2.97, "d": [-1.45, 25.85], "t_c": 6.05, "z_ax": 1.15},
                                 {"name": "block C", "d": [25.85, 33.55], "t": [2.2, 9.9], "z": [0.35, 1.95]}],
                       "src": "frozen placeholder boxes [GT]", "tag": "D"},
    "usb_plug_EST": {"value": {"metal_w": 8.35, "metal_h": 2.5, "overmold_w": 12.35, "overmold_h": 6.5, "overmold_len": 30.0},
                     "src": "USB-IF Type-C plug envelope (metal 8.25+-0.1 x 2.4+-0.1 max; overmold max 12.35 x 6.5 per the design brief)",
                     "tag": "EST"},
    "screwdriver_EST": {"value": {"shaft_d": 4.0, "clear": 0.5, "len": 40.0},
                        "src": "PH1 / T6 driver shaft d <= 4.0 [EST] + 0.5 clearance", "tag": "EST"},
    "base_volumes_mm3": {"value": {"shell.step": 22559.1583, "drawer_body.step": 2165.3963,
                                  "lid.step": 14237.2895},
                        "src": "base manifest rows (shell, drawer) + the Lid row of the base export",
                        "tag": "D"},
    "led_ring_strip": {"value": {"R": [28.91, 30.11], "z": [8.85, 13.15]}, "src": "base_reference z_stack.z_ring_strip + plan.strip R", "tag": "D"},
}


# base REST pose of bolt A (the part as it stands in the base assembly: the spring presses it onto its guide's outer
# wall through the hook).  Source: the base export manifest bolt "rest" + "poses"
# (locked a = 0.0, rest a = 0.0010489284912892816 rad; v_dt = (0.19295550299369268, 0.052613438059597) in the drawer frame
# d = 60 deg); the locked geometry turned by a, then translated by v_dt (base interference drawer x bolt A: 8.8e-6 mm3).
BOLT_A_REST = {"rz_rad": 0.0010489284912892816, "v_dt": (0.19295550299369268, 0.052613438059597), "drawer_deg": 60.0,
               "src": "base export manifest bolt.rest / bolt.poses (= base bolt A)"}


def bolt_rest():
    d, t = BOLT_A_REST["v_dt"]
    a = math.radians(BOLT_A_REST["drawer_deg"])
    er, et = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    return {"rz_rad": BOLT_A_REST["rz_rad"], "translate_mm": [er[0] * d + et[0] * t, er[1] * d + et[1] * t, 0.0],
            "v_dt": list(BOLT_A_REST["v_dt"]), "src": BOLT_A_REST["src"]}


def main(check_only=False):
    man = I.base_manifest_hashes()
    files = {}
    ok_all = True
    for fn, (radii, flipped, zd, kind, zexp, zsrc) in sorted(SPEC.items()):
        path = os.path.join(I.BASE_DIR, fn)
        sha = I.sha256_file(path)
        st = I.read_step(path)
        pose = I.derive_pose(st, radii, flipped, zd, kind) if radii else dict(I.IDENTITY_POSE, axis_circles=None, note="LOCKED copy, assembly frame")
        lms = landmarks(fn, I.assembly_vertices(st, pose))       # bolt: checked at the LOCKED pose (ref latch.bolt_A)
        if fn == "bolt_a.step":
            pose["rest_from_locked"] = bolt_rest()
        pts = I.assembly_vertices(st, pose)
        lo, hi = I.vbox(pts)
        z_ok = abs(lo[2] - zexp[0]) < 1e-3 and abs(hi[2] - zexp[1]) < 1e-3
        if fn == "bolt_a.step":
            lo_l = I.vbox(I.assembly_vertices(st, dict(pose, rest_from_locked=None)))[0]
            lms.append(("rest pose = locked + base rest (moved %.4f mm in XY at the min corner)"
                        % math.hypot(lo[0] - lo_l[0], lo[1] - lo_l[1]), pose["rest_from_locked"]["translate_mm"],
                        0.15 < math.hypot(lo[0] - lo_l[0], lo[1] - lo_l[1]) < 0.30))
        row_ok = sha == man[fn] and z_ok and all(x[2] for x in lms) and st["unit"] in ("inch", "mm")
        ok_all = ok_all and row_ok
        files[fn] = {
            "sha256": sha, "sha256_matches_manifest": sha == man[fn], "role": ROLE[fn], "body_name": BODY[fn],
            "step_unit": st["unit"], "counts": I.counts(st),
            "pose": dict({"flipped_about_x": pose["flipped_about_x"], "translation_mm": pose["translation_mm"],
                          "matrix_print_to_assembly_mm": I.pose_matrix(pose)},
                         **({"rest_from_locked": pose["rest_from_locked"]} if pose.get("rest_from_locked") else {})),
            "evidence": {"axis_in_print_mm": pose.get("axis_in_print_mm"), "axis_circles": pose.get("axis_circles"),
                         "z_datum": pose.get("z_datum"), "datum_is": pose.get("datum_is"),
                         "assembly_vertex_box_mm": [[round(v, 4) for v in lo], [round(v, 4) for v in hi]],
                         "expected_z_mm": zexp, "z_source": zsrc, "z_ok": z_ok,
                         "landmarks": [{"name": n, "value": v, "ok": o} for n, v, o in lms]},
            "ok": row_ok,
        }
    doc = {
        "_about": ("IceFinder_v0 phase 2a: the base STEP set (print poses) -> the IceFinder_v0 assembly frame (+Z to the Face, origin on "
                   "the pendant axis, mm). Generated by 05_tests/derive_base_poses.py from the STEP files themselves (axis circles + "
                   "documented Z datums); see icefinder_v0_import.py for the maths. Pure-python evidence, NOT a Fusion import."),
        "base_set": "00_base_parts",
        "base_manifest_sha256": I.sha256_file(I.BASE_MANIFEST),
        "export_method": "base export job 4191231e: TBM copy -> (flip 180 deg about X) -> translate (-bbox cx, -bbox cy, -bbox zmin)",
        "inverse": {"not_flipped": "assembly = print + t, t = (cx, cy, z_min)", "flipped": "assembly = (xp + cx, cy - yp, z_max - zp) = Rx(180) p + t, t = (cx, cy, z_max)"},
        "all_ok": ok_all,
        "files": files,
        "base_extra": BASE_EXTRA,
    }
    txt = json.dumps(doc, indent=1, sort_keys=True) + "\n"
    if not check_only:
        with open(OUT, "w", encoding="utf-8", newline="\n") as f:
            f.write(txt)
    else:
        with open(OUT, "r", encoding="utf-8") as f:
            if f.read() != txt:
                raise AssertionError("base_import.json is stale: re-run derive_base_poses.py")
    return doc


if __name__ == "__main__":
    d = main(check_only="--check" in sys.argv)
    for fn, r in d["files"].items():
        print("%-34s ok=%s flip=%s t=%s z=%s" % (fn, r["ok"], r["pose"]["flipped_about_x"], r["pose"]["translation_mm"],
                                               r["evidence"]["assembly_vertex_box_mm"][0][2:] + r["evidence"]["assembly_vertex_box_mm"][1][2:]))
    print("ALL_OK", d["all_ok"])
    if not d["all_ok"]:
        sys.exit(1)
