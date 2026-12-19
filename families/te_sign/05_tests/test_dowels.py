"""T3 acceptance — te_sign_v3_dowels.py (pure)."""
import pytest

import te_sign_v3_seams as seams
import te_sign_v3_stack as stack
import te_sign_v3_dowels as dowels


W95, H95 = 1972.6275, 2509.52
WFULL, HFULL = 2076.45, 2641.60
N = 5


def _seam(w, h):
    return seams.get_seam_polyline("custom", sign_wh_mm=(w, h))


def test_dowel_diameter_constant():
    assert dowels.DOWEL_DIAMETER_MM == 6.35
    assert dowels.DOWEL_RADIUS_MM == 6.35 / 2.0


def test_dowel_axes_per_half():
    seam = _seam(W95, H95)
    axes = dowels.dowel_axes(W95, H95, seam)
    assert axes["A"] and axes["B"]
    # axes ride the wall-ring centerline; several per half
    assert len(axes["A"]) >= 3
    assert len(axes["B"]) >= 3


def test_layer_through_holes_every_layer():
    seam = _seam(W95, H95)
    rows = dowels.layer_through_holes(W95, H95, seam, N)
    # n layers x 2 halves
    assert len(rows) == N * 2
    for r in rows:
        assert r["through"] is True
        assert r["radius_mm"] == dowels.DOWEL_RADIUS_MM
        assert len(r["holes_mm"]) >= 3


def test_back_panel_pockets_blind_guarded():
    seam = _seam(W95, H95)
    pk = dowels.back_panel_pockets(W95, H95, seam)
    for h in ("A", "B"):
        assert pk[h]["blind"] is True
        # depth guarded to <= back_thk - 6 (19.05 - 6 = 13.05)
        assert pk[h]["depth_mm"] <= stack.BACK_PANEL_THICKNESS_MM - 6.0 + 1e-9
        assert pk[h]["depth_mm"] > 0.0


def test_pocket_depth_default_is_max_legal():
    d = dowels.dowel_pocket_depth_mm()
    assert abs(d - (stack.BACK_PANEL_THICKNESS_MM - 6.0)) < 1e-9


def test_pocket_depth_over_max_raises():
    # matrix row 8 breach: depth > back_thk - 6
    with pytest.raises(ValueError):
        dowels.dowel_pocket_depth_mm(requested_depth_mm=15.0)


def test_pocket_depth_nonpositive_raises():
    with pytest.raises(ValueError):
        dowels.dowel_pocket_depth_mm(requested_depth_mm=0.0)


def test_pocket_depth_too_thin_back_raises():
    with pytest.raises(ValueError):
        dowels.dowel_pocket_depth_mm(back_thickness_mm=5.0)  # 5 - 6 <= 0


def test_dowel_keepout_radius():
    assert dowels.dowel_keepout_radius_mm(12.7) == 25.4


def test_full_size_axes_scale():
    a95 = dowels.dowel_axes(W95, H95, _seam(W95, H95))
    aF = dowels.dowel_axes(WFULL, HFULL, _seam(WFULL, HFULL))
    # full size is larger -> at least as many axes (nothing baked to 95%)
    assert len(aF["A"]) >= len(a95["A"]) - 1
    # a full-size axis must differ from the 95% axis (real scaling)
    assert aF["A"][0] != a95["A"][0]


# --------------------------------------------------------------------------- #
#  V5 — AT MOST 3 dowels per cut piece (start / middle / end)
# --------------------------------------------------------------------------- #
def test_dowels_along_count_rule():
    m = dowels.DOWEL_END_MARGIN_MM
    assert len(dowels._dowels_along([(0, 0), (2 * m + 150.0, 0)])) == 3
    assert len(dowels._dowels_along([(0, 0), (2 * m + 10.0, 0)])) == 2
    assert len(dowels._dowels_along([(0, 0), (m, 0)])) == 1


def test_dowels_along_start_mid_end_positions():
    m = dowels.DOWEL_END_MARGIN_MM
    L = 2 * m + 150.0
    pts = dowels._dowels_along([(0.0, 0.0), (L, 0.0)])
    assert pts[0][0] == pytest.approx(m)
    assert pts[1][0] == pytest.approx(L / 2.0)
    assert pts[2][0] == pytest.approx(L - m)


def test_board_dowel_axes_capped_1_to_3_per_piece():
    seam = _seam(W95, H95)
    per = dowels.board_dowel_axes(W95, H95, seam)
    assert per, "no wall pieces enumerated"
    for b in per:
        assert 1 <= len(b["axes_mm"]) <= 3, (b["piece_id"], len(b["axes_mm"]))
    ids = [b["piece_id"] for b in per]
    assert len(ids) == len(set(ids))          # one entry per physical cut piece
    agg = dowels.dowel_axes(W95, H95, seam)    # aggregate == union of per-piece
    assert len(agg["A"]) + len(agg["B"]) == sum(len(b["axes_mm"]) for b in per)


def test_back_panel_pockets_equal_piece_axis_total():
    seam = _seam(W95, H95)
    per = dowels.board_dowel_axes(W95, H95, seam)
    total = sum(len(b["axes_mm"]) for b in per)
    pk = dowels.back_panel_pockets(W95, H95, seam)
    assert len(pk["A"]["holes_mm"]) + len(pk["B"]["holes_mm"]) == total


def test_each_dowel_axis_inside_its_own_piece_strip():
    import te_sign_v3_walls as walls
    import te_sign_v3_outline as outline
    seam = _seam(W95, H95)
    op = outline.outline_polygon_mm(W95, H95)
    boards, _lc, _g, _s = walls.wall_boards_mm(W95, H95, seam)
    pieces = {p["piece_id"]: p for p in walls.board_runs(boards)}
    band = stack.OUTER_WALL_THICKNESS_MM
    for b in dowels.board_dowel_axes(W95, H95, seam):
        p = pieces[b["piece_id"]]
        if p["kind"] != "silhouette":
            continue
        strip = walls.piece_strip_polygon_mm(op, p["edge_indices"], band)
        for ax in b["axes_mm"]:
            assert walls.point_in_piece(ax, strip), (b["piece_id"], ax)


# --------------------------------------------------------------------------- #
#  DOWEL RIDES THE LIP CENTERLINE — one dowel now registers EVERY layer INCLUDING
#  the top lip layer (wall_L{n}_A/B). Regression guard for the reported defect:
#  "wall L5 A and B don't have the dowel hole."
# --------------------------------------------------------------------------- #
def test_dowel_inset_is_lip_centerline():
    import te_sign_v3_walls as walls
    wt = stack.OUTER_WALL_THICKNESS_MM              # 38.1
    gw = walls.DEFAULT_GROOVE_WIDTH_MM              # 20.5
    lip = wt - gw                                   # 17.6
    inset = dowels._dowel_inset_mm(wt, gw)
    assert inset == pytest.approx(lip / 2.0)        # 8.8
    assert inset == pytest.approx(8.8)


def test_dowel_inset_raises_when_lip_too_narrow():
    wt = stack.OUTER_WALL_THICKNESS_MM
    # a 34 mm groove leaves only a 4.1 mm lip -> too narrow for a 6.35 dowel + margin
    with pytest.raises(ValueError):
        dowels._dowel_inset_mm(wt, wt - 4.1)


def test_lip_layer_is_doweled_and_axes_within_lip_band():
    """The LIP layer (both halves A and B) MUST get through-holes, and every
    silhouette dowel axis must lie within the lip band (min inset <= lip_w) so a
    single dowel passes through the top lip layer too. the fix."""
    import te_sign_v3_walls as walls
    import te_sign_v3_outline as outline
    seam = _seam(W95, H95)
    wt = stack.OUTER_WALL_THICKNESS_MM
    lip_w = wt - walls.DEFAULT_GROOVE_WIDTH_MM      # 17.6

    rows = dowels.layer_through_holes(W95, H95, seam, N)
    lip_rows = [r for r in rows if r["layer"] == N]
    assert {r["half"] for r in lip_rows} == {"A", "B"}, "lip layer must have A and B rows"
    for r in lip_rows:
        assert r["holes_mm"], f"lip layer half {r['half']} has NO dowel holes"

    # every SILHOUETTE dowel axis sits inside the lip band [0, lip_w].
    op = outline.outline_polygon_mm(W95, H95)
    boards, _lc, _g, _s = walls.wall_boards_mm(W95, H95, seam)
    pieces = {p["piece_id"]: p for p in walls.board_runs(boards)}
    seen_silhouette = False
    for b in dowels.board_dowel_axes(W95, H95, seam):
        if pieces[b["piece_id"]]["kind"] != "silhouette":
            continue
        seen_silhouette = True
        for ax in b["axes_mm"]:
            d = outline.min_distance_to_boundary(ax, op)
            assert d <= lip_w + 1e-6, (b["piece_id"], ax, d, lip_w)
    assert seen_silhouette, "no silhouette pieces to check"
