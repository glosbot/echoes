"""IceFinder_v0 phase-1 plan tests (plain asserts, no pytest needed).
Run:  python -B -X utf8 test_icefinder_v0_layout.py
"""
import itertools
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "01_components"))
import icefinder_v0_layout as L  # noqa: E402
import icefinder_v0_geom as G  # noqa: E402

TOL = 0.005  # arc polygonization tolerance (mm)


def test_import_without_fusion():
    assert "adsk" not in sys.modules and "adsk.core" not in sys.modules


def test_plan_gates(P):
    bad = [g["name"] for g in P["gates"] if not g["pass"]]
    assert P["ok"] and not bad, bad
    assert P["n_gates"] >= 40, P["n_gates"]


def test_outline(P):
    ol = [tuple(q) for q in P["board"]["outline"]]
    assert len(ol) >= 20
    assert G.area(ol) > 600.0, G.area(ol)          # CCW, positive
    assert G.is_simple(ol), "outline self-intersects"
    assert math.dist(ol[0], ol[-1]) > 1e-6          # stored open, closes implicitly
    rmax = max(math.hypot(*q) for q in ol if math.hypot(*q) < 33.9)
    assert rmax <= L.R_BORE - 0.30 + 2e-3, rmax   # outline stored rounded to 0.001
    tmin = min(G.xy2dt(*q)[1] for q in ol)
    assert tmin >= L.CAV["t"][1] + 0.30 - 2e-3, tmin    # never in the drawer band


def test_deterministic(P):
    Q = L.plan(raise_on_fail=True, verdicts=False)
    assert Q["board"]["outline"] == P["board"]["outline"]
    assert [q["xy"] for q in Q["packed"]] == [q["xy"] for q in P["packed"]]


def test_reference_contract():
    ref = L.REF_RAW
    import json as _json
    man = _json.load(open(os.path.join(os.path.dirname(HERE), "00_base_parts", "manifest.json"), encoding="utf-8"))["files_sha256"]
    for fn, sha in ref["_source"]["locked_step_sha256"].items():
        assert man[fn] == sha, fn
    assert ref["z_stack"]["depth_total"]["value"] == 23.1
    for grp in ref:
        if grp.startswith("_"):
            continue
        for k, rec in ref[grp].items():
            assert "value" in rec and rec.get("tag") in ("GT", "D", "EST"), (grp, k)
            assert rec.get("src"), (grp, k)


def test_parts_inside_and_clear(P):
    ol = [tuple(q) for q in P["board"]["outline"]]
    p = L._P(None)
    for q in P["parts"]:
        if q["ref"] in ("J1", "SW_MODE", "ANT1", "U1") or q["ref"].startswith("SW_MODE.pad"):
            continue
        assert G.inset_clearance(q.get("crt") or q["poly"], ol) >= p["crt_edge_clear"] - 1e-6, q["ref"]
    for q in P["packed"]:
        assert G.inset_clearance(q["poly"], ol) >= p["crt_edge_clear"] - 0.06, q["name"]   # 0.1 raster
    worst = min(r["clearance"] for r in P["clearances_below_1mm"]) if P["clearances_below_1mm"] else 9.0
    assert worst >= 0.30 - TOL, worst


def test_no_double_booking(P):
    sup = P["supports"]["bosses"]
    for side in ("top", "bottom"):
        items = [(q["ref"], q.get("crt") or q["poly"]) for q in P["parts"] if q["side"] == side]
        items += [(q["name"], q["poly"]) for q in P["packed"] if q["side"] == side]
        for (na, a), (nb, b) in itertools.combinations(items, 2):
            if na.split(".")[0] == nb.split(".")[0]:
                continue
            assert G.poly_dist(a, b) >= -0.06, (side, na, nb, G.poly_dist(a, b))
        for nm, poly in items:
            for s in sup:
                kz = s["polys"]["head"] if side == "top" else s["polys"]["boss_keepout"]
                if nm == "SW_MODE" and s["name"].startswith("B2"):
                    continue
                assert G.poly_dist(poly, kz) >= -0.06, (side, nm, s["name"])
    # bottom parts vs the antenna Cu keep-out
    nd = P["board"]["features"]["antenna_notch_dt"]
    k = L._P(None)["ant_cu_keepout"]
    kz = G.dt_box(nd[0] - k, nd[1] + k, nd[2] - 5.0, nd[3] + k)
    for q in P["packed"]:
        assert G.poly_dist(q["poly"], kz) >= -0.06, q["name"]


def test_volumes_vs_drawer_pack_columns_bosses_lobes_bridge_wires(P):
    p = L._P(None)
    zb, zt = P["z"]["board_bottom"], P["z"]["board_top"]
    ol = [tuple(q) for q in P["board"]["outline"]]
    obs = {o["name"]: o for o in L.base_obstacles(p)}
    must = ["drawer band (Lid pocket cavity, reserved)", "LiPo pack 41.5x24.8x10.1", "hook column X_f", "hook column M+", "hook column T+",
            "Lid tail block", "Lid boss base 109", "Lid boss base 179", "sleeve lobe 109", "sleeve lobe 179", "sleeve lobe 212",
            "bridge plate (+ wire envelope)", "bridge leg 4", "USB tongue upper / plug stop (trimmed)"]
    for nm in must:
        o = obs[nm]
        c = L.clearance3d(ol, [zb, zt], o["poly"], o["z"])
        assert c >= 0.30 - TOL, (nm, c)
    wr = P["wires"]
    for nm in ("drawer band (Lid pocket cavity, reserved)", "LiPo pack 41.5x24.8x10.1", "sleeve lobe 212", "SEAT_3 pin 1"):
        o = obs[nm]
        if nm.startswith("drawer band"):
            # the deck bridges the band behind the drawer's back plate: check against the real drawer volume instead
            back = L.DBODY["d"][0] - L._v("drawer", "overtravel_in")
            assert p["channel_d"][1] <= back - 0.30
            continue
        c = L.clearance3d(wr["bundle_on_deck"]["poly"], wr["bundle_on_deck"]["z"], o["poly"], o["z"])
        assert c >= 0.30 - TOL, (nm, c)
    assert L.clearance3d(wr["deck"]["poly"], wr["deck"]["z"], ol, [zb, zt]) >= 0.30 - TOL


def test_mode_switch(P):
    ms = P["mode_switch"]
    assert abs(ms["proud"] - 1.5) <= 0.4
    assert ms["lid_recess"]["skin"] >= 0.5
    assert ms["u_slot"]["w"] >= 3.5 + 0.6 - 1e-9          # HCTL d3.5 stem (ALPS d3.0 fits too)
    assert ms["housing"]["R"][1] + 0.3 <= ms["shell_pocket"]["R"][1] + 1e-9
    assert ms["backstop"]["z"][0] < ms["axis_z"] < ms["backstop"]["z"][1]


def test_supports(P):
    tri = P["supports"]["triangle"]
    assert tri["triangle_area"] >= 150 and tri["min_height"] >= 8.0
    for s in P["supports"]["bosses"]:
        assert s["screw"]["engagement"] >= 2.0 and s["screw"]["tip_above_insert_bottom"] >= 0.3


def test_verdicts(P):
    mv = P["module_verdicts"]
    assert mv["WROOM-1"]["radial_fit_at_150"] < 0                       # refuted
    assert mv["MINI-1"]["radial_fit_at_150"] > 0
    assert mv["WROOM-1"]["top"]["n"] == 0 and mv["MINI-1"]["top"]["n"] == 0
    assert P["peg_to_pads"]["gct_peg_to_pad"] >= 0.30 > P["peg_to_pads"]["hro_leg_or_peg_to_pad"]


if __name__ == "__main__":
    t = time.time()
    P = L.plan(raise_on_fail=True)
    print("plan: %d/%d gates, ok=%s, %.1f s" % (P["n_pass"], P["n_gates"], P["ok"], time.time() - t))
    tests = [test_import_without_fusion, test_reference_contract]
    ptests = [test_plan_gates, test_outline, test_deterministic, test_parts_inside_and_clear, test_no_double_booking,
              test_volumes_vs_drawer_pack_columns_bosses_lobes_bridge_wires, test_mode_switch, test_supports, test_verdicts]
    n = 0
    for f in tests:
        f()
        n += 1
    for f in ptests:
        f(P)
        n += 1
    print("ALL %d TESTS PASSED (%.1f s)" % (n, time.time() - t))
