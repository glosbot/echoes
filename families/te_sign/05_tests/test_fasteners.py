"""T3 acceptance — te_sign_v3_fasteners.py placement + 10-row matrix (pure)."""
import pytest

import te_sign_v3_seams as seams
import te_sign_v3_stack as stack
import te_sign_v3_dowels as dowels
import te_sign_v3_fasteners as fast


W95, H95 = 1972.6275, 2509.52
WFULL, HFULL = 2076.45, 2641.60
N = 5


def _seam(w, h):
    return seams.get_seam_polyline("custom", sign_wh_mm=(w, h))


def _over(**kw):
    c = fast.get_defaults()
    c.update(kw)
    return c


# --------------------------------------------------------------------------- #
#  Defaults (EXACTLY these numbers)
# --------------------------------------------------------------------------- #
def test_defaults_exact():
    d = fast.FASTENER_DEFAULTS
    assert d["fastener_count_per_half"] == 6
    assert d["screw_diameter_mm"] == 6.35
    # 2026-07-17: F1 is the 1" (25.4) BUTTON-HEAD sandwich screw, n-INDEPENDENT.
    assert d["screw_length_mm"] == 25.4
    assert d["screw_counterbore_mm"] == 4.0            # F1 BHCS head cb (was 6.35)
    assert d["base_screw_counterbore_mm"] == 6.35      # F2 SHCS rear cb (new key)
    assert d["base_screw_length_mm"] == 101.6          # 4" F2 at n=5 (was 127.0)
    assert d["base_axis_inset_mm"] == 24.9             # moved off the 3/16" rebate (was 26.0)
    assert d["pb_rebate_width_mm"] == 4.7625           # 3/16" ledge (was 9.525)
    assert d["top_design_web_min_mm"] == 5.0           # 3/4" top web guard (was 8.0)
    assert d["screw_clearance_mm"] == 7.5
    assert d["screw_head_cb_dia_mm"] == 14.0   # single-source head counterbore dia
    assert d["insert_od_mm"] == 12.7
    assert d["insert_length_mm"] == 12.7
    assert d["wall_boss_width_mm"] == 0.0


def test_unknown_cfg_key_raises():
    with pytest.raises(ValueError):
        fast.validate_fastener_configs({"nope": 1}, N)


# --------------------------------------------------------------------------- #
#  Placement — 6 axes/half satisfying all keep-outs (95% AND full size)
# --------------------------------------------------------------------------- #
def test_placement_six_per_half_95():
    seam = _seam(W95, H95)
    pl = fast.place_fasteners(W95, H95, seam, N)
    assert len(pl["A"]) == 6
    assert len(pl["B"]) == 6
    for h in ("A", "B"):
        for f in pl[h]:
            assert f["boss"] is False           # default land is wide enough


def test_placement_respects_keepouts_95():
    from shapely.geometry import LineString, Polygon
    import te_sign_v3_outline as outline
    seam = _seam(W95, H95)
    c = fast.get_defaults()
    pl = fast.place_fasteners(W95, H95, seam, N)
    seam_line = LineString([tuple(p) for p in seam["polyline_mm"]])
    dowel_axes = dowels.dowel_axes(W95, H95, seam)
    leds, _ = fast._scaled_leds_and_panels(W95, H95)
    cavity = Polygon(outline.outline_polygon_mm(W95, H95)).buffer(
        -stack.OUTER_WALL_THICKNESS_MM, join_style=2)
    dk = dowels.dowel_keepout_radius_mm(c["insert_od_mm"])
    import math
    for h in ("A", "B"):
        for f in pl[h]:
            pt = f["xy_mm"]
            assert seam_line.distance(__import__("shapely").geometry.Point(pt)) >= c["seam_keepout_mm"] - 1e-6
            assert all(math.hypot(pt[0] - d[0], pt[1] - d[1]) >= dk - 1e-6
                       for d in dowel_axes[h])
            assert all(math.hypot(pt[0] - l[0], pt[1] - l[1]) >= c["led_keepout_mm"] - 1e-6
                       for l in leds)
            # outside the lit cavity (with insert-radius margin)
            assert not cavity.buffer(c["insert_od_mm"] / 2.0).contains(
                __import__("shapely").geometry.Point(pt))


def test_placement_full_size():
    seam = _seam(WFULL, HFULL)
    pl = fast.place_fasteners(WFULL, HFULL, seam, N)
    assert len(pl["A"]) == 6 and len(pl["B"]) == 6
    # full-size coords must differ from 95% (nothing baked)
    pl95 = fast.place_fasteners(W95, H95, _seam(W95, H95), N)
    assert pl["A"][0]["xy_mm"] != pl95["A"][0]["xy_mm"]


def test_default_config_validates_clean():
    res = fast.validate_fastener_configs(fast.get_defaults(), N)
    assert abs(res["engagement_mm"] - 10.35) < 1e-6
    lo, hi = res["engagement_bounds_mm"]
    assert lo - 1e-6 <= res["engagement_mm"] <= hi + 1e-6
    assert res["boss_required"] is False


# --------------------------------------------------------------------------- #
#  The 10-row matrix — each rule RAISES on a crafted breach
# --------------------------------------------------------------------------- #
def test_row1_n_independent_default_ok_at_every_n():
    # CHUNK 1: the F1 sandwich stack is n-INDEPENDENT, so the default 1" BHCS
    # engages 10.35 mm at EVERY n (no per-n row1 breach, unlike the retired full-stack).
    for n in (2, 3, 4, 5, 6):
        res = fast.validate_fastener_configs(fast.get_defaults(), n)
        assert abs(res["engagement_mm"] - 10.35) < 1e-6


def test_row1_too_short_screw_raises():
    # a screw shorter than the sandwich stack under-engages -> row1. At cb 4.0 a
    # 19.05 mm screw only reaches e = 19.05+4.0-19.05 = 4.0 mm < 0.6*12.7 = 7.62.
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(_over(screw_length_mm=19.05), 5)
    assert "[row1]" in str(ei.value)


def test_row1_reports_sandwich_stack():
    res = fast.validate_fastener_configs(fast.get_defaults(), N)
    assert abs(res["sandwich_stack_mm"] - 19.05) < 1e-6


def test_row2_insert_too_long_raises():
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(_over(insert_length_mm=20.0), N)
    assert "[row2]" in str(ei.value)


def test_row3_clearance_too_big_raises():
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(_over(screw_clearance_mm=12.0), N)
    assert "[row3]" in str(ei.value)


def test_row3_insert_od_too_small_raises():
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(_over(insert_od_mm=9.0), N)
    assert "[row3]" in str(ei.value)


def test_row4_retired_reported():
    # CHUNK 1: F1 no longer crosses the walls -> row 4 (wall-boss/groove-band) is
    # RETIRED. No band-too-small config raises on row4 anymore; the validator reports
    # it retired and never flags boss_required.
    res = fast.validate_fastener_configs(fast.get_defaults(), N)
    assert res["row4"] == "retired — F1 no longer crosses the walls"
    assert res["boss_required"] is False


def test_no_boss_ever_required():
    # even a tiny groove band no longer demands a wall boss (F1 is a sandwich screw).
    res = fast.validate_fastener_configs(
        _over(pb_border_width_mm=18.0, pb_fit_clearance_mm=0.5), N)
    assert res["boss_required"] is False


def test_placement_meta_path_is_sandwich():
    pl = fast.place_fasteners(W95, H95, _seam(W95, H95), N)
    assert pl["meta"]["path"] == "sandwich"
    assert pl["meta"]["boss"] is False


def test_row5_lip_too_thin_raises():
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(
            _over(pb_border_width_mm=30.0, pb_fit_clearance_mm=0.5), N)
    assert "[row5]" in str(ei.value)


def test_row6_poly_ge_base_raises():
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(_over(pb_poly_thickness_mm=30.0), N)
    assert "[row6]" in str(ei.value)


def test_row9_n1_raises():
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(fast.get_defaults(), 1)
    assert "[row9]" in str(ei.value)


def test_row9_n_out_of_range_raises():
    with pytest.raises(ValueError):
        fast.validate_fastener_configs(fast.get_defaults(), 7)


def test_row10_over_budget_raises():
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(fast.get_defaults(), N,
                                       wood_cost_usd=250.0, wood_budget_usd=200.0)
    assert "[row10]" in str(ei.value)


def test_row10_deferred_when_no_cost():
    res = fast.validate_fastener_configs(fast.get_defaults(), N)
    assert "deferred" in res["row10"]


def test_placement_infeasible_count_raises():
    # an absurd count can't seat without violating keep-outs -> loud
    with pytest.raises(ValueError):
        fast.place_fasteners(W95, H95, _seam(W95, H95), N,
                             cfg=_over(fastener_count_per_half=100))


# --------------------------------------------------------------------------- #
#  V7 — explicit GT insert points (designer Inserts tab) drive placement
# --------------------------------------------------------------------------- #
def test_insert_band_bounds_default():
    # narrower groove (20.0 border + 0.5 fit = 20.5) -> wider lip (17.6) ->
    # band d_min = lip + insert_od/2 = 17.6 + 6.35 = 23.95.
    d_min, d_max = fast.insert_band_bounds_mm()
    assert d_min == pytest.approx(23.95)
    assert d_max == pytest.approx(31.75)


def test_insert_band_matches_designer_html():
    # V6's Inserts tab derives INS_D_MIN/MAX from base constants; those base inputs
    # MUST equal the fastener config so the band is one source, two consumers.
    import os
    import re
    html_path = os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "03_tools",
        "te_sign_v3_panel_designer.html"))
    html = open(html_path, encoding="utf-8").read()
    m = re.search(
        r"INS_WALL_THK\s*=\s*([\d.]+)\s*,\s*INS_PB_BORDER\s*=\s*([\d.]+)\s*,\s*"
        r"INS_PB_FIT\s*=\s*([\d.]+)\s*,\s*INS_INSERT_OD\s*=\s*([\d.]+)", html)
    assert m, "could not find the INS_ base constants in the designer HTML"
    wt, border, fit, od = map(float, m.groups())
    c = fast.get_defaults()
    assert wt == pytest.approx(stack.OUTER_WALL_THICKNESS_MM)
    assert border == pytest.approx(c["pb_border_width_mm"])
    assert fit == pytest.approx(c["pb_fit_clearance_mm"])
    assert od == pytest.approx(c["insert_od_mm"])
    # the band derived HTML-side equals the pure source insert_band_bounds_mm.
    b = fast.insert_band_bounds_mm()
    assert (wt - (border + fit)) + od / 2.0 == pytest.approx(b[0])
    assert wt - od / 2.0 == pytest.approx(b[1])


def test_explicit_inserts_drive_placement(monkeypatch):
    # feed the AUTO-placed points back as EXPLICIT GT inserts -> they are valid
    # (keep-outs satisfied) and the source flips to "gt_inserts". This exercises the
    # explicit-inserts PIPELINE, not the band numerics (those have their own test).
    # R2: the auto axis now rides the INSERT BAND (inset 27.85, mid of [23.95,
    # 31.75]), so the auto points already fall IN the explicit band — no band-blanking
    # monkeypatch is needed (the pre-R2 groove-band centerline at 19.05 needed it).
    seam = _seam(W95, H95)
    auto = fast.place_fasteners(W95, H95, seam, N)
    assert auto["meta"]["source"] == "auto"
    pts = [{"id": f"I{i}", "x_mm": 0, "y_mm": 0, "xy_mm": p["xy_mm"]}
           for i, p in enumerate(auto["A"] + auto["B"])]
    monkeypatch.setattr(fast, "_load_inserts_scaled",
                        lambda W, H: [{"id": p["id"], "xy_mm": p["xy_mm"]} for p in pts])
    expl = fast.place_fasteners(W95, H95, seam, N)
    assert expl["meta"]["source"] == "gt_inserts"
    assert len(expl["A"]) + len(expl["B"]) == len(pts)


def test_explicit_insert_off_band_raises(monkeypatch):
    # a point deep in the interior (inset >> band / inside the lit cavity) is loud.
    seam = _seam(W95, H95)
    monkeypatch.setattr(fast, "_load_inserts_scaled",
                        lambda W, H: [{"id": "BAD", "xy_mm": (W95 / 2.0, H95 / 2.0)}])
    with pytest.raises(ValueError) as ei:
        fast.place_fasteners(W95, H95, seam, N)
    assert "BAD" in str(ei.value)


# --------------------------------------------------------------------------- #
#  Row 11 — explicit-inserts full-stack solidity gate (panels_base required)
# --------------------------------------------------------------------------- #
def test_row11_explicit_inserts_require_panels_base():
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(
            fast.get_defaults(), N,
            has_explicit_inserts=True, panels_base_enabled=False)
    assert "[row11]" in str(ei.value)


def test_row11_explicit_inserts_ok_with_panels_base():
    # panels_base enabled -> row 11 does NOT raise (other rows clean at defaults).
    res = fast.validate_fastener_configs(
        fast.get_defaults(), N,
        has_explicit_inserts=True, panels_base_enabled=True)
    assert "required" in res["row11"]


def test_row11_deferred_when_flag_none():
    res = fast.validate_fastener_configs(fast.get_defaults(), N)
    assert "deferred" in res["row11"]


def test_row11_no_explicit_inserts_ignores_panels_base():
    # auto placement (has_explicit_inserts=False) never gates on panels_base.
    res = fast.validate_fastener_configs(
        fast.get_defaults(), N,
        has_explicit_inserts=False, panels_base_enabled=False)
    assert "auto" in res["row11"]


# --------------------------------------------------------------------------- #
#  Row 7 — REAL per-point keep-out re-assert (with geometry context)
# --------------------------------------------------------------------------- #
def test_row7_valid_placement_no_error():
    seam = _seam(W95, H95)
    pl = fast.place_fasteners(W95, H95, seam, N)
    res = fast.validate_fastener_configs(
        fast.get_defaults(), N,
        placement=pl, width_mm=W95, height_mm=H95, seam=seam)
    assert res["row7"].startswith("re-asserted")


def test_row7_deferred_without_geometry_context():
    seam = _seam(W95, H95)
    pl = fast.place_fasteners(W95, H95, seam, N)
    # placement supplied but NO width/height/seam -> row 7 stays deferred (keeps
    # existing placement-only callers working, no false failure).
    res = fast.validate_fastener_configs(fast.get_defaults(), N, placement=pl)
    assert "deferred" in res["row7"]


def test_row7_point_on_seam_raises():
    seam = _seam(W95, H95)
    pl = fast.place_fasteners(W95, H95, seam, N)
    # hand-edit ONE point onto the seam midpoint (violates the >=40 mm seam
    # keep-out) — bypasses place_fasteners, so ONLY the row 7 re-assert catches it.
    seam_pts = [tuple(pt) for pt in seam["polyline_mm"]]
    mid = seam_pts[len(seam_pts) // 2]
    pl["A"][0] = {"xy_mm": (mid[0], mid[1]), "boss": False}
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(
            fast.get_defaults(), N,
            placement=pl, width_mm=W95, height_mm=H95, seam=seam)
    assert "[row7]" in str(ei.value)


def test_load_inserts_scaled_empty_for_real_gt():
    # the REAL committed GT has no inserts block yet -> auto placement everywhere.
    # (The full exporter-parity-with-REAL-points test is a pending data task.)
    assert fast._load_inserts_scaled(WFULL, HFULL) == []


# --------------------------------------------------------------------------- #
#  TWO-TIER — Tier-2 base insert band, base placement, rows 12/13/14
# --------------------------------------------------------------------------- #
# The default sign (ground truth): 6' 5.6625" x 8' 2.8".
WBASE, HBASE = stack.sign_size_mm(6, 5.6625, 8, 2.8)
BASE_SEAM = seams.get_seam_polyline("custom", sign_wh_mm=(WBASE, HBASE))


def test_base_insert_band_bounds_default():
    # lip_w = 38.1-(20.0+0.5)=17.6; d_min = 17.6+0.5+6.35 = 24.45; d_max = 31.75.
    d_min, d_max = fast.base_insert_band_bounds_mm()
    assert d_min == pytest.approx(24.45)
    assert d_max == pytest.approx(31.75)


def test_base_axis_inset_in_band():
    d_min, d_max = fast.base_insert_band_bounds_mm()
    assert d_min - 1e-6 <= fast.FASTENER_DEFAULTS["base_axis_inset_mm"] <= d_max + 1e-6


def test_place_base_fasteners_four_per_half():
    pl = fast.place_base_fasteners(WBASE, HBASE, BASE_SEAM, N)
    assert len(pl["A"]) == 4
    assert len(pl["B"]) == 4
    assert pl["meta"]["tier"] == 2
    # R1: base fasteners now SNAP to strip<->wall nodes; the default sign seats 4
    # clean nodes in half A and 2 nodes + 2 arc-fallback in half B -> "nodes+arc".
    assert pl["meta"]["source"] == "nodes+arc"


def test_place_base_fasteners_pass_keepouts():
    import math
    import te_sign_v3_outline as outline
    c = fast.get_defaults()
    pl = fast.place_base_fasteners(WBASE, HBASE, BASE_SEAM, N)
    seam_line = [tuple(p) for p in BASE_SEAM["polyline_mm"]]
    dowel_axes = dowels.dowel_axes(WBASE, HBASE, BASE_SEAM)
    leds, _ = fast._scaled_leds_and_panels(WBASE, HBASE)
    cavity = walls_offset(outline.outline_polygon_mm(WBASE, HBASE))
    dk = dowels.dowel_keepout_radius_mm(c["insert_od_mm"])
    r = c["insert_od_mm"] / 2.0
    for h in ("A", "B"):
        for f in pl[h]:
            pt = f["xy_mm"]
            assert fast._seam_distance_mm(pt, seam_line) >= c["seam_keepout_mm"] - 1e-6
            assert all(math.hypot(pt[0] - d[0], pt[1] - d[1]) >= dk - 1e-6
                       for d in dowel_axes[h])
            assert all(math.hypot(pt[0] - l[0], pt[1] - l[1]) >= c["led_keepout_mm"] - 1e-6
                       for l in leds)
            assert not outline.point_in_polygon(pt, cavity)
            assert outline.min_distance_to_boundary(pt, cavity) >= r - 1e-6


def walls_offset(poly):
    import te_sign_v3_walls as walls
    return walls.offset_polygon_inward(poly, stack.OUTER_WALL_THICKNESS_MM)


def test_place_base_fasteners_clears_fed_tier1():
    # feed an arc-staggered tier-1 placement; every base point must be >= 2*insert_od
    # from every tier-1 point.
    import math
    c = fast.get_defaults()
    tier1 = fast.place_fasteners(WBASE, HBASE, BASE_SEAM, N)
    pl = fast.place_base_fasteners(WBASE, HBASE, BASE_SEAM, N, tier1_placement=tier1)
    sep = 2.0 * c["insert_od_mm"]
    for h in ("A", "B"):
        t1 = [f["xy_mm"] for f in tier1[h]]
        for f in pl[h]:
            pt = f["xy_mm"]
            assert all(math.hypot(pt[0] - q[0], pt[1] - q[1]) >= sep - 1e-6
                       for q in t1)


def test_place_base_fasteners_too_many_raises():
    with pytest.raises(ValueError):
        fast.place_base_fasteners(WBASE, HBASE, BASE_SEAM, N,
                                  cfg=_over(base_fastener_count_per_half=100))


def test_place_base_fasteners_needs_two_layers():
    with pytest.raises(ValueError):
        fast.place_base_fasteners(WBASE, HBASE, BASE_SEAM, 1)


# --- Row 12 (Tier-2 engagement, opt-in) ------------------------------------- #
def test_row12_deferred_by_default():
    res = fast.validate_fastener_configs(fast.get_defaults(), N)
    assert "deferred" in res["row12"]


def test_row12_ok_at_stock_base_screw():
    res = fast.validate_fastener_configs(fast.get_defaults(), N, validate_tier2=True)
    assert abs(res["base_engagement_mm"] - 12.7) < 1e-6


def test_row12_short_base_screw_raises():
    # n=6 with the default 4" (101.6) base screw -> engagement negative -> row12 (opt-in).
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(fast.get_defaults(), 6, validate_tier2=True)
    assert "[row12]" in str(ei.value)
    assert "base_screw_stack_mm" in str(ei.value)


def test_row12_n6_stock_base_screw_ok():
    # 4.75" (120.65 mm) base screw restores Tier-2 engagement at n=6: base_screw_stack
    # (6)=114.3, e2 = 120.65+6.35-114.3 = 12.7. The F1 screw is n-INDEPENDENT (default
    # 1" BHCS), so no Tier-1 bump is needed for row 1 to stay clean at n=6 — only the
    # F2 base screw is length-matched to n.
    res = fast.validate_fastener_configs(
        _over(base_screw_length_mm=120.65), 6, validate_tier2=True)
    assert abs(res["base_engagement_mm"] - 12.7) < 1e-6


# 2026-07-17: the F1 (Tier-1) sandwich screw is n-INDEPENDENT, so the default 1" BHCS
# stays clean on row 1 at n=6 (the retired full-stack path raised here).
def test_row1_n6_stock_tier1_screw_clean():
    res = fast.validate_fastener_configs(fast.get_defaults(), 6)
    assert abs(res["engagement_mm"] - 10.35) < 1e-6


# --- Row 13 (insert-in-base solidity, opt-in) ------------------------------- #
def test_row13_clean_at_defaults():
    res = fast.validate_fastener_configs(fast.get_defaults(), N, validate_tier2=True)
    assert "base band" in res["row13"]


def test_row13_insert_too_deep_raises():
    # insert_len 18 -> insert_len+1 = 19 > base_thk - web_under_min = 19.05-4.0 = 15.05
    # -> row13(a).
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(
            _over(insert_length_mm=18.0), N, validate_tier2=True)
    assert "[row13]" in str(ei.value)


def test_row13_thick_poly_under_rebate_raises():
    # push the base axis UNDER the rebate (inset 31.0 + od/2 6.35 = 37.35 > wall_thk -
    # rebate = 38.1-4.7625 = 33.3375) and a thick-ish poly (7.0): web_under =
    # 19.05-13.7-7.0 = -1.65 < 4.0 -> row13(b). poly<base_thk (row6 clean) and the
    # row-16 web 19.05-7-4=8.05 >= 8.0 stays clean, so ONLY row13 fires.
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(
            _over(base_axis_inset_mm=31.0, pb_poly_thickness_mm=7.0),
            N, validate_tier2=True)
    assert "[row13]" in str(ei.value)


def test_row13_axis_outside_band_raises():
    # push the base axis past d_max (31.75) -> outside the base insert band.
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(
            _over(base_axis_inset_mm=35.0), N, validate_tier2=True)
    assert "[row13]" in str(ei.value)


# --- Row 14 (Tier-1 <-> Tier-2 separation) ---------------------------------- #
def test_row14_deferred_without_both_placements():
    res = fast.validate_fastener_configs(fast.get_defaults(), N)
    assert "deferred" in res["row14"]


def test_row14_real_placements_ok():
    tier1 = fast.place_fasteners(WBASE, HBASE, BASE_SEAM, N)
    base = fast.place_base_fasteners(WBASE, HBASE, BASE_SEAM, N,
                                     tier1_placement=tier1)
    res = fast.validate_fastener_configs(
        fast.get_defaults(), N, placement=tier1, base_placement=base)
    assert res["row14"].startswith("re-asserted")


def test_row14_colliding_points_raise():
    # hand-fed colliding tier1/tier2 points (identical xy) violate the separation.
    tier1 = {"A": [{"xy_mm": (100.0, 100.0), "boss": False}], "B": []}
    base = {"A": [{"xy_mm": (100.0, 100.0), "boss": False}], "B": [],
            "meta": {"tier": 2}}
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(
            fast.get_defaults(), N, placement=tier1, base_placement=base)
    assert "[row14]" in str(ei.value)


# --------------------------------------------------------------------------- #
#  R2 — Tier-1 auto axis on the insert band + row 15 (cfg-only, always enforced)
# --------------------------------------------------------------------------- #
def test_default_fastener_axis_inset_is_band_midpoint():
    d_min, d_max = fast.insert_band_bounds_mm()
    mid = (d_min + d_max) / 2.0
    assert fast.FASTENER_DEFAULTS["fastener_axis_inset_mm"] == pytest.approx(27.85)
    assert fast.FASTENER_DEFAULTS["fastener_axis_inset_mm"] == pytest.approx(mid)


def test_row15_clean_at_defaults():
    res = fast.validate_fastener_configs(fast.get_defaults(), N)
    assert "F1 sandwich band" in res["row15"]
    assert res["fastener_axis_inset_mm"] == pytest.approx(27.85)
    # the reported F1 band is [25.1, 31.1] at defaults.
    assert res["tier1_band"] == pytest.approx((25.1, 31.1))


def test_row15_out_of_band_raises():
    # push the F1 auto axis past d_max (31.1) -> outside the F1 sandwich band.
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(_over(fastener_axis_inset_mm=35.0), N)
    assert "[row15]" in str(ei.value)


def test_row15_below_band_raises():
    # the pre-R2 groove-band centerline (19.05) is BELOW the F1 sandwich band [25.1,..].
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(_over(fastener_axis_inset_mm=19.05), N)
    assert "[row15]" in str(ei.value)


# --------------------------------------------------------------------------- #
#  CHUNK 1 — tier1_band_bounds_mm (F1 sandwich counterbore-on-border-ring band)
# --------------------------------------------------------------------------- #
def test_tier1_band_bounds_default():
    # lip = 38.1-(20.0+0.5)=17.6; d_min = 17.6+0.5+14/2 = 25.1; d_max = 38.1-7 = 31.1.
    d_min, d_max = fast.tier1_band_bounds_mm()
    assert d_min == pytest.approx(25.1)
    assert d_max == pytest.approx(31.1)


def test_tier1_band_contains_default_axis_inset():
    d_min, d_max = fast.tier1_band_bounds_mm()
    assert d_min - 1e-6 <= fast.FASTENER_DEFAULTS["fastener_axis_inset_mm"] <= d_max + 1e-6


def test_tier1_band_widens_with_smaller_cb_dia():
    # a smaller head counterbore dia -> the band grows on both ends (cb_dia/2 margin).
    base = fast.tier1_band_bounds_mm()
    small = fast.tier1_band_bounds_mm(_over(screw_head_cb_dia_mm=10.0))
    assert small[0] < base[0]        # d_min drops (smaller lip-edge margin)
    assert small[1] > base[1]        # d_max rises (smaller outline margin)


# --------------------------------------------------------------------------- #
#  CHUNK 1 — row 16 (F1 head counterbore stays blind under the rebate)
# --------------------------------------------------------------------------- #
def test_row16_clean_at_defaults():
    res = fast.validate_fastener_configs(fast.get_defaults(), N)
    # 19.05 - 6.35 - 4.0 = 8.7 mm web >= 8.0.
    assert "8.70" in res["row16"] or "8.7" in res["row16"]


def test_row16_thick_poly_or_deep_cb_raises():
    # a thick poly (8.0) + the 4.0 cb leaves 19.05 - 8.0 - 4.0 = 7.05 mm < 8.0 -> row16.
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(_over(pb_poly_thickness_mm=8.0), N)
    assert "[row16]" in str(ei.value)


def _tier1_insets(w, h):
    import te_sign_v3_outline as outline
    seam = _seam(w, h)
    pl = fast.place_fasteners(w, h, seam, N)
    op = outline.outline_polygon_mm(w, h)
    return [outline.min_distance_to_boundary(f["xy_mm"], op)
            for hh in ("A", "B") for f in pl[hh]]


def test_tier1_auto_points_on_insert_band_95():
    for d in _tier1_insets(W95, H95):
        assert d == pytest.approx(27.85, abs=0.1)


def test_tier1_auto_points_on_insert_band_full():
    for d in _tier1_insets(WFULL, HFULL):
        assert d == pytest.approx(27.85, abs=0.1)


def test_tier1_auto_meta_carries_axis_inset():
    pl = fast.place_fasteners(W95, H95, _seam(W95, H95), N)
    assert pl["meta"]["axis_inset_mm"] == pytest.approx(27.85)


# --------------------------------------------------------------------------- #
#  R1 — base_node_axes (strip<->wall nodes) + node-snap placement
# --------------------------------------------------------------------------- #
def test_base_node_axes_deterministic_and_raw():
    import te_sign_v3_outline as outline
    a = fast.base_node_axes(WBASE, HBASE, BASE_SEAM)
    b = fast.base_node_axes(WBASE, HBASE, BASE_SEAM)
    assert a == b                                   # pure / deterministic
    raw = a["A"] + a["B"]
    assert len(raw) >= 6                            # >= 6 raw candidates
    # the node inset from the outline sits at ~base_axis_inset (24.9) — the ring loop.
    op = outline.outline_polygon_mm(WBASE, HBASE)
    on_ring = [p for p in raw
               if abs(outline.min_distance_to_boundary(p, op) - 24.9) < 0.5]
    assert len(on_ring) >= 6


def test_base_node_axes_default_inventory():
    # the default sign: half A has 4 clean nodes, half B has 2 (the rest fall to
    # keep-outs). base_node_axes returns RAW (pre-keep-out) so A/B raw are >= those.
    nodes = fast.base_node_axes(WBASE, HBASE, BASE_SEAM)
    assert len(nodes["A"]) >= 4
    assert len(nodes["B"]) >= 2


def test_place_base_fasteners_node_inventory():
    tier1 = fast.place_fasteners(WBASE, HBASE, BASE_SEAM, N)
    pl = fast.place_base_fasteners(WBASE, HBASE, BASE_SEAM, N,
                                   tier1_placement=tier1)
    m = pl["meta"]
    assert m["source"] == "nodes+arc"
    assert m["node_count_A"] == 4
    assert m["node_count_B"] == 2
    assert m["fallback_count_A"] == 0
    assert m["fallback_count_B"] == 2
    assert len(pl["A"]) == 4 and len(pl["B"]) == 4


def test_place_base_fasteners_separations():
    import math
    c = fast.get_defaults()
    sep = 2.0 * float(c["insert_od_mm"])            # 25.4
    tier1 = fast.place_fasteners(WBASE, HBASE, BASE_SEAM, N)
    pl = fast.place_base_fasteners(WBASE, HBASE, BASE_SEAM, N,
                                   tier1_placement=tier1)
    for h in ("A", "B"):
        pts = [f["xy_mm"] for f in pl[h]]
        # mutual separation
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                assert math.hypot(pts[i][0] - pts[j][0],
                                  pts[i][1] - pts[j][1]) >= sep - 1e-6
        # tier1 <-> tier2 separation
        t1 = [f["xy_mm"] for f in tier1[h]]
        for p in pts:
            assert all(math.hypot(p[0] - q[0], p[1] - q[1]) >= sep - 1e-6
                       for q in t1)


def test_tier1_points_clear_every_node():
    import math
    c = fast.get_defaults()
    sep = 2.0 * float(c["insert_od_mm"])
    tier1 = fast.place_fasteners(WBASE, HBASE, BASE_SEAM, N)
    nodes = fast.base_node_axes(WBASE, HBASE, BASE_SEAM)
    all_nodes = nodes["A"] + nodes["B"]
    for h in ("A", "B"):
        for f in tier1[h]:
            p = f["xy_mm"]
            assert all(math.hypot(p[0] - q[0], p[1] - q[1]) >= sep - 1e-6
                       for q in all_nodes), f"tier1 {p} too close to a strip node"


def test_base_snap_to_nodes_false_is_arc():
    tier1 = fast.place_fasteners(WBASE, HBASE, BASE_SEAM, N)
    pl = fast.place_base_fasteners(
        WBASE, HBASE, BASE_SEAM, N, cfg=_over(base_snap_to_nodes=False),
        tier1_placement=tier1)
    assert pl["meta"]["source"] == "arc"
    assert len(pl["A"]) == 4 and len(pl["B"]) == 4


# --------------------------------------------------------------------------- #
#  Row 13 (per-point) — loud guard on a hand-edited off-band base point
# --------------------------------------------------------------------------- #
def test_row13_points_clean_at_defaults():
    tier1 = fast.place_fasteners(WBASE, HBASE, BASE_SEAM, N)
    base = fast.place_base_fasteners(WBASE, HBASE, BASE_SEAM, N,
                                     tier1_placement=tier1)
    res = fast.validate_fastener_configs(
        fast.get_defaults(), N, base_placement=base,
        width_mm=WBASE, height_mm=HBASE)
    assert res["row13_points"].startswith("re-asserted")


def test_row13_points_deferred_without_geometry():
    base = {"A": [{"xy_mm": (100.0, 100.0), "boss": False}], "B": [],
            "meta": {"tier": 2}}
    res = fast.validate_fastener_configs(
        fast.get_defaults(), N, base_placement=base)
    assert "deferred" in res["row13_points"]


def test_row13_points_off_band_raises():
    # hand-edit ONE base point deep into the interior (inset >> base band / inside
    # the lit cavity) -> the per-point guard fires.
    tier1 = fast.place_fasteners(WBASE, HBASE, BASE_SEAM, N)
    base = fast.place_base_fasteners(WBASE, HBASE, BASE_SEAM, N,
                                     tier1_placement=tier1)
    base["A"][0] = {"xy_mm": (WBASE / 2.0, HBASE / 2.0), "boss": False}
    with pytest.raises(ValueError) as ei:
        fast.validate_fastener_configs(
            fast.get_defaults(), N, base_placement=base,
            width_mm=WBASE, height_mm=HBASE)
    assert "[row13_points]" in str(ei.value)


# --------------------------------------------------------------------------- #
#  F2 (Tier-2) placement is FROZEN: place_base_fasteners output must be
#  BYTE-IDENTICAL to the golden values (a regression guard against accidental
#  placement drift). Golden RE-CAPTURED 2026-07-17 at base_axis_inset 24.9 (the
#  3/4"-redesign ring move): same inventory as the 26.0 golden (A=4 nodes, B=2
#  nodes + 2 arc-fallback), xy shifted a few mm as the nodes ride the moved ring.
#  RE-CAPTURED again 2026-07-17 (evening) for the new GT LED layout (191 LEDs,
#  hex/pitch 100): half A same 4 points with indices 2/3 swapped (selection-order
#  only); half B's 2 ARC-FALLBACK screws moved a few cm to dodge the new LED
#  keep-outs. Node points untouched; inventory identical (A=4, B=2+2).
# --------------------------------------------------------------------------- #
_F2_FROZEN_A = [
    (320.873, 1446.117), (1130.279, 2163.02),
    (410.597, 2008.794), (700.859, 2318.885),
]
_F2_FROZEN_B = [
    (1306.145, 783.908), (1529.838, 1003.142),
    (689.798, 628.837), (875.673, 240.683),
]


def test_f2_output_is_byte_frozen():
    tier1 = fast.place_fasteners(WBASE, HBASE, BASE_SEAM, N)
    t2 = fast.place_base_fasteners(WBASE, HBASE, BASE_SEAM, N,
                                   tier1_placement=tier1)
    assert [f["xy_mm"] for f in t2["A"]] == _F2_FROZEN_A
    assert [f["xy_mm"] for f in t2["B"]] == _F2_FROZEN_B
    m = t2["meta"]
    assert m["tier"] == 2
    assert m["source"] == "nodes+arc"
    assert m["node_count_A"] == 4 and m["node_count_B"] == 2
    assert m["fallback_count_A"] == 0 and m["fallback_count_B"] == 2
    assert m["base_axis_inset_mm"] == pytest.approx(24.9)
    assert m["sep_mm"] == pytest.approx(25.4)
