"""T2 acceptance — te_sign_v3_walls.py layered-wall params + board cut (PURE).

De-shapely : the wall layer geometry is now PURE — layer_specs
(per-layer params), offset_polygon_inward (mitred inward offset), and
seam_ribbon_polygon_mm (the one-sided ribbon closed loop) replace the old
shapely footprint/ribbon booleans. These tests exercise the pure API + keep the
board-miter and centerline tests, and add the shapely-poison import regression
guard (the test that would have caught the empty-config-UI bug).
"""
import importlib
import math
import sys

import pytest

import te_sign_v3_outline as outline
import te_sign_v3_seams as seams
import te_sign_v3_stack as stack
import te_sign_v3_walls as walls


# 95% defaults (schema default sign size) and FULL GT size (the JSON GT).
W95, H95 = 1972.6275, 2509.52
WFULL, HFULL = 2076.45, 2641.60
N = 5


def _seam(w, h):
    return seams.get_seam_polyline("custom", sign_wh_mm=(w, h))


def _poly_area(poly):
    s = 0.0
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        s += ax * by - bx * ay
    return abs(s / 2.0)


# --------------------------------------------------------------------------- #
#  layer_specs — the pure per-layer inventory (replaces layer_footprints)
# --------------------------------------------------------------------------- #
def test_layer_specs_seat_and_lip_counts():
    ls = walls.layer_specs(5)
    assert len(ls) == 5
    seats = [s for s in ls if s["kind"] == "seat"]
    lips = [s for s in ls if s["kind"] == "lip"]
    # layers 1..4 = seat (has_ribbon), layer 5 = lip (no ribbon)
    assert len(seats) == 4
    assert len(lips) == 1
    assert [s["layer"] for s in seats] == [1, 2, 3, 4]
    assert lips[0]["layer"] == 5
    assert all(s["has_ribbon"] is True for s in seats)
    assert lips[0]["has_ribbon"] is False


def test_layer_specs_band_widths():
    ls = walls.layer_specs(5)
    wall_thk = stack.OUTER_WALL_THICKNESS_MM
    groove_w = walls.DEFAULT_GROOVE_WIDTH_MM  # 20.5
    assert abs(groove_w - 20.5) < 1e-9
    for s in ls:
        if s["kind"] == "seat":
            assert abs(s["band_width_mm"] - wall_thk) < 1e-6
        else:
            # lip band = 38.1 - 20.5 = 17.6 mm (narrower groove -> wider lip)
            assert abs(s["band_width_mm"] - (wall_thk - groove_w)) < 1e-6
            assert abs(s["band_width_mm"] - 17.6) < 1e-6


def test_layer_specs_lip_width_guard_raises():
    # groove_w >= wall_thk -> lip width <= 0 -> loud
    with pytest.raises(ValueError):
        walls.layer_specs(5, wall_thk=38.1, groove_w=38.1)


def test_layer_specs_single_layer_raises():
    with pytest.raises(ValueError):
        walls.layer_specs(1)


# --------------------------------------------------------------------------- #
#  offset_polygon_inward — pure mitred inward offset
# --------------------------------------------------------------------------- #
def test_offset_polygon_inward_shrinks():
    poly = outline.outline_polygon_mm(W95, H95)
    inset = walls.offset_polygon_inward(poly, stack.SEAM_WALL_THICKNESS_MM)
    assert len(inset) == len(poly)
    # an inward offset must strictly shrink the area
    assert _poly_area(inset) < _poly_area(poly)


def test_offset_polygon_inward_perpendicular_distance():
    """A convex-ish square: every offset edge sits exactly `dist` inside."""
    square = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    inset = walls.offset_polygon_inward(square, 10.0)
    # the inset square is [10,90] x [10,90]
    xs = sorted(set(round(p[0], 6) for p in inset))
    ys = sorted(set(round(p[1], 6) for p in inset))
    assert xs == [10.0, 90.0]
    assert ys == [10.0, 90.0]


def test_offset_polygon_inward_too_large_raises():
    square = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    # inset by 60 everts the 100x100 square -> loud
    with pytest.raises(ValueError):
        walls.offset_polygon_inward(square, 60.0)


def test_offset_polygon_inward_bad_args_raise():
    with pytest.raises(ValueError):
        walls.offset_polygon_inward([(0, 0), (1, 0)], 1.0)     # < 3 pts
    with pytest.raises(ValueError):
        walls.offset_polygon_inward(
            [(0, 0), (10, 0), (10, 10), (0, 10)], 0.0)         # non-positive dist


# --------------------------------------------------------------------------- #
#  seam_ribbon_polygon_mm — the one-sided ribbon; A/B butt to a full wall
# --------------------------------------------------------------------------- #
def _perp_offset_at_mid(seam, toward):
    """Signed perpendicular offset (mm) of the ribbon's offset side at the seam's
    mid-segment — pure math replacing the old shapely cross-section probe."""
    line = [tuple(p) for p in seam["polyline_mm"]]
    mid = len(line) // 2
    a = line[max(1, mid - 1)]
    b = line[min(len(line) - 1, mid)]
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / L, dx / L                       # seam left-normal
    off = seams.offset_polyline_one_side(
        line, stack.SEAM_WALL_THICKNESS_MM, toward)
    base = line[mid]
    return (off[mid][0] - base[0]) * nx + (off[mid][1] - base[1]) * ny


def test_seam_ribbon_polygon_is_closed_loop():
    seam = _seam(W95, H95)
    tA = walls._half_interior_pt(seam["poly_A_mm"])
    rib = walls.seam_ribbon_polygon_mm(seam, tA)
    # seam polyline + reversed offset -> 2 * len(polyline) vertices, >= 3
    assert len(rib) == 2 * len(seam["polyline_mm"])
    assert len(rib) >= 3


def test_seam_ribbons_butt_to_full_wall_thickness_95():
    seam = _seam(W95, H95)
    tA = walls._half_interior_pt(seam["poly_A_mm"])
    tB = walls._half_interior_pt(seam["poly_B_mm"])
    sA = _perp_offset_at_mid(seam, tA)
    sB = _perp_offset_at_mid(seam, tB)
    # A and B offset to OPPOSITE sides of the seam
    assert sA * sB < 0.0
    # combined perpendicular span == full wall thickness (2 * 19.05 = 38.1)
    assert abs((abs(sA) + abs(sB)) - stack.OUTER_WALL_THICKNESS_MM) < 1e-6
    assert abs((abs(sA) + abs(sB)) - 38.1) < 1e-6


def test_full_size_ribbons_butt():
    seam = _seam(WFULL, HFULL)
    tA = walls._half_interior_pt(seam["poly_A_mm"])
    tB = walls._half_interior_pt(seam["poly_B_mm"])
    sA = _perp_offset_at_mid(seam, tA)
    sB = _perp_offset_at_mid(seam, tB)
    assert sA * sB < 0.0
    assert abs((abs(sA) + abs(sB)) - stack.OUTER_WALL_THICKNESS_MM) < 1e-6


# --------------------------------------------------------------------------- #
#  layer_boards — mitred cut list + sliver guard  (unchanged pure math)
# --------------------------------------------------------------------------- #
def test_layer_boards_one_per_edge_no_breaks():
    poly = outline.outline_polygon_mm(W95, H95)
    rows, total = walls.layer_boards(poly)
    assert len(rows) == len(poly)          # one board per silhouette edge
    assert total > 0.0
    # mitre = half the joint angle at each real corner
    for r in rows:
        assert abs(r["start_miter_deg"] - r["start_joint_deg"] / 2.0) < 0.1


def test_layer_boards_flags_inherent_slivers_not_fatal():
    """The traced silhouette has a few sub-min edges (sharp notches). Those are
    FLAGGED (is_sliver) but do NOT raise — only break-induced slivers raise."""
    poly = outline.outline_polygon_mm(W95, H95)
    rows, _ = walls.layer_boards(poly)      # must not raise
    assert any(r["is_sliver"] for r in rows)


def test_no_break_induced_sliver_on_seam_crossings():
    """Splitting the outline boards at the seam's outline crossings must NOT create
    a sub-min board (the seam is placed to cross clear of corners)."""
    seam = _seam(W95, H95)
    poly = outline.outline_polygon_mm(W95, H95)
    entry, exit_ = seam["entry_exit_mm"]
    rows, _ = walls.layer_boards(poly, breaks=[entry, exit_], strict_breaks=True)
    # the break-created segments (start_break/end_break) must all be >= min
    for r in rows:
        if r["start_break"] or r["end_break"]:
            assert not r["is_sliver"], r


def test_near_corner_break_snaps_no_sliver():
    """A break a hair from a corner is SNAPPED to the corner (no sub-min board),
    so it does not raise (physical: the half boundary is taken at the corner)."""
    poly = outline.outline_polygon_mm(W95, H95)
    lens = [(math.hypot(poly[(i + 1) % len(poly)][0] - poly[i][0],
                        poly[(i + 1) % len(poly)][1] - poly[i][1]), i)
            for i in range(len(poly))]
    _, i = max(lens)
    a = poly[i]
    b = poly[(i + 1) % len(poly)]
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    bp = (a[0] + dx / L * 2.0, a[1] + dy / L * 2.0)   # 2 mm in -> snapped
    rows, _ = walls.layer_boards(poly, breaks=[bp], strict_breaks=True)  # no raise
    assert not any(r["is_sliver"] and (r["start_break"] or r["end_break"])
                   for r in rows)


def test_two_close_mid_edge_breaks_raise():
    """Two GENUINE mid-edge breaks close together (both far from corners) leave a
    sub-min board between them -> loud (P0)."""
    poly = outline.outline_polygon_mm(W95, H95)
    lens = [(math.hypot(poly[(i + 1) % len(poly)][0] - poly[i][0],
                        poly[(i + 1) % len(poly)][1] - poly[i][1]), i)
            for i in range(len(poly))]
    Lmax, i = max(lens)
    assert Lmax > 200.0
    a = poly[i]
    b = poly[(i + 1) % len(poly)]
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    # two breaks at the middle, 10 mm apart -> a 10 mm board between them
    bp1 = (a[0] + dx / L * (L / 2.0), a[1] + dy / L * (L / 2.0))
    bp2 = (a[0] + dx / L * (L / 2.0 + 10.0), a[1] + dy / L * (L / 2.0 + 10.0))
    with pytest.raises(ValueError):
        walls.layer_boards(poly, breaks=[bp1, bp2], strict_breaks=True)


# --------------------------------------------------------------------------- #
#  groove-band centerline (T3 fastener placement source)  — now pure
# --------------------------------------------------------------------------- #
def test_groove_band_centerline_per_half():
    seam = _seam(W95, H95)
    cl = walls.groove_band_centerline(W95, H95, seam)
    assert "A" in cl and "B" in cl
    assert cl["A"] and cl["B"]
    for tag in ("A", "B"):
        for line in cl[tag]:
            assert len(line) >= 2


def test_groove_band_centerline_signature_and_shape_full_size():
    """Signature + return shape are the dowels/fasteners contract: a dict of two
    halves, each a LIST of open polylines (list of (x,y))."""
    seam = _seam(WFULL, HFULL)
    cl = walls.groove_band_centerline(WFULL, HFULL, seam, wall_thk=None)
    assert set(cl.keys()) == {"A", "B"}
    for tag in ("A", "B"):
        assert isinstance(cl[tag], list) and cl[tag]
        for line in cl[tag]:
            assert isinstance(line, list) and len(line) >= 2
            for pt in line:
                assert len(pt) == 2


# --------------------------------------------------------------------------- #
#  REGRESSION GUARD — the bug that emptied the config UI: a Fusion-path module
#  that imports shapely raises ModuleNotFoundError inside Fusion (no shapely),
#  so get_model_schema() fell back to empty. Poison shapely and assert EVERY
#  Fusion-path module still imports.
# --------------------------------------------------------------------------- #
def test_fusion_path_modules_import_without_shapely():
    fusion_path_modules = [
        "te_sign_v3_walls", "te_sign_v3_fasteners", "te_sign_v3_dowels",
        "te_sign_v3_seams", "te_sign_v3_stack", "te_sign_v3_outline",
    ]
    poisoned = ("shapely", "shapely.geometry", "shapely.ops",
                "shapely.geometry.base")
    saved = {name: sys.modules.get(name) for name in poisoned}
    saved_targets = {m: sys.modules.get(m) for m in fusion_path_modules}
    try:
        for name in poisoned:
            sys.modules[name] = None       # any `import shapely...` now raises
        for m in fusion_path_modules:
            sys.modules.pop(m, None)       # force a fresh import under the poison
            importlib.import_module(m)      # must NOT raise
    finally:
        # restore the real (or absent) shapely + reload the modules clean so the
        # rest of the suite (and shapely cross-checks) is unaffected.
        for name, mod in saved.items():
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod
        for m in fusion_path_modules:
            sys.modules.pop(m, None)
            importlib.import_module(m)


# --------------------------------------------------------------------------- #
#  V3 — pure wall-PIECE API (the Fusion-side twin of the CNC enumeration):
#  wall_boards_mm / board_runs / piece_strip_polygon_mm / piece_centerline_mm /
#  point_in_piece. The miter-exact partition (piece strips tile the ring) is the
#  geometry proof that the per-piece Fusion wall (V4) butt-joins with no overlap.
# --------------------------------------------------------------------------- #
def _poly_area(poly):
    s = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def _gt_wh():
    return seams.load_custom_seam()["json_gt_mm"]


def test_wall_boards_mm_reads_gt_grouping():
    w, h = _gt_wh()
    boards, lc, groups, src = walls.wall_boards_mm(w, h, _seam(w, h))
    assert src == "walls_block"
    assert lc == 5
    assert set(groups) == {"G1", "G2", "G3", "G4", "G5", "G6"}
    sil = [b for b in boards if b["kind"] == "silhouette"]
    seam = [b for b in boards if b["kind"] == "seam"]
    assert len(sil) == 32 and len(seam) == 2
    # every outline edge 0..31 claimed exactly once.
    assert sorted(b["edge_index"] for b in sil) == list(range(32))


def test_board_runs_designer_grouping_is_six_contiguous_pieces():
    w, h = _gt_wh()
    boards, _lc, _g, _s = walls.wall_boards_mm(w, h, _seam(w, h))
    pieces = walls.board_runs(boards)
    sil = [p for p in pieces if p["kind"] == "silhouette"]
    seam = [p for p in pieces if p["kind"] == "seam"]
    # 6 named single-run pieces (WA2 folded into G1 -> all contiguous), 0 default
    # silhouette pieces, 2 seam pieces (one per half).
    assert {p["piece_id"] for p in sil} == {"G1", "G2", "G3", "G4", "G5", "G6"}
    assert len(seam) == 2 and {p["half"] for p in seam} == {"A", "B"}
    # each named piece's edge_indices are a single consecutive run.
    n = 32
    for p in sil:
        run = p["edge_indices"]
        assert all((b - a) % n == 1 for a, b in zip(run, run[1:])), (p["piece_id"], run)
        assert all(boards[0] is not None for boards in [run])  # non-empty


def test_piece_strip_polygons_partition_the_ring():
    w, h = _gt_wh()
    op = outline.outline_polygon_mm(w, h)
    boards, _lc, _g, _s = walls.wall_boards_mm(w, h, _seam(w, h))
    pieces = [p for p in walls.board_runs(boards) if p["kind"] == "silhouette"]
    for band in (stack.OUTER_WALL_THICKNESS_MM, 17.6):  # seat band + lip band
        off = walls.offset_polygon_inward(op, band)
        ring = _poly_area(op) - _poly_area(off)
        strip_sum = sum(_poly_area(
            walls.piece_strip_polygon_mm(op, p["edge_indices"], band)) for p in pieces)
        assert abs(ring - strip_sum) < 1e-4, (band, ring, strip_sum)


def test_piece_interiors_pairwise_disjoint():
    w, h = _gt_wh()
    op = outline.outline_polygon_mm(w, h)
    boards, _lc, _g, _s = walls.wall_boards_mm(w, h, _seam(w, h))
    pieces = [p for p in walls.board_runs(boards) if p["kind"] == "silhouette"]
    band = stack.OUTER_WALL_THICKNESS_MM
    strips = {p["piece_id"]: walls.piece_strip_polygon_mm(op, p["edge_indices"], band)
              for p in pieces}
    cents = {p["piece_id"]: walls.piece_centerline_mm(op, p["edge_indices"],
                                                      stack.OUTER_WALL_THICKNESS_MM)
             for p in pieces}
    for pid, cl in cents.items():
        mid = cl[len(cl) // 2]
        assert walls.point_in_piece(mid, strips[pid]), pid
        for other, strip in strips.items():
            if other != pid:
                assert not walls.point_in_piece(mid, strip), (pid, other)


def test_wall_boards_derived_fallback_no_block():
    w, h = _gt_wh()
    boards, lc, groups, src = walls.wall_boards_mm(w, h, _seam(w, h), block={})
    assert src == "derived"
    assert lc == stack.WALL_LAYER_COUNT_DEFAULT
    assert groups == {}
    sil = [b for b in boards if b["kind"] == "silhouette"]
    assert len(sil) == 32 and all(b["group"] == "default" for b in sil)
    assert {b["half"] for b in boards if b["kind"] == "seam"} == {"A", "B"}


def test_wall_boards_parity_with_exporter():
    """The pure enumeration's per-edge group assignment matches the (shapely)
    CNC exporter's, so the Fusion wall and the cut files agree on the grouping."""
    import os as _os
    cnc = _os.path.normpath(_os.path.join(
        _os.path.dirname(_os.path.abspath(__file__)), "..", "04_cnc"))
    if cnc not in sys.path:
        sys.path.insert(0, cnc)
    import te_sign_v3_cnc_export as ex
    w, h = _gt_wh()
    fp = ex._Footprints(w, h)
    seam = ex.seams.get_seam_polyline("custom", sign_wh_mm=(w, h))
    halves = ex._split_sil_by_seam(fp, seam)
    edges, _lc, _g, src = ex._enumerate_wall_boards(fp, seam, halves)
    assert src == "walls_block"
    boards, _lc2, _g2, _s2 = walls.wall_boards_mm(w, h, _seam(w, h))
    # map pure edge midpoint -> group; compare to exporter's per-edge group.
    pure = {}
    for b in boards:
        if b["kind"] != "silhouette":
            continue
        (x0, y0), (x1, y1) = b["endpoints_mm"]
        pure[(round((x0 + x1) / 2.0, 1), round((y0 + y1) / 2.0, 1))] = b["group"]
    matched = 0
    for eb in edges:
        if eb["kind"] != "silhouette":
            continue
        (x0, y0), (x1, y1) = eb["endpoints_mm"]
        key = (round((x0 + x1) / 2.0, 1), round((y0 + y1) / 2.0, 1))
        assert key in pure, key
        assert pure[key] == eb["group"], (key, pure[key], eb["group"])
        matched += 1
    assert matched == 32


def test_new_piece_api_runs_under_shapely_poison():
    """wall_boards_mm/board_runs/piece_strip must execute with shapely poisoned
    (they run inside Fusion, which has no shapely)."""
    poisoned = ("shapely", "shapely.geometry", "shapely.ops", "shapely.geometry.base")
    saved = {n: sys.modules.get(n) for n in poisoned}
    saved_w = sys.modules.get("te_sign_v3_walls")
    try:
        for n in poisoned:
            sys.modules[n] = None
        sys.modules.pop("te_sign_v3_walls", None)
        w2 = importlib.import_module("te_sign_v3_walls")
        w, h = _gt_wh()
        boards, _lc, _g, _s = w2.wall_boards_mm(w, h, _seam(w, h))
        pieces = w2.board_runs(boards)
        op = outline.outline_polygon_mm(w, h)
        sp = [p for p in pieces if p["kind"] == "silhouette"][0]
        poly = w2.piece_strip_polygon_mm(op, sp["edge_indices"], 38.1)
        assert len(poly) >= 4
    finally:
        for n, mod in saved.items():
            if mod is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = mod
        sys.modules.pop("te_sign_v3_walls", None)
        if saved_w is not None:
            importlib.import_module("te_sign_v3_walls")
