"""Wall cut-GROUP fusion in the OFFLINE CNC exporter.

Named cut-groups (each wall edge-board carries a `group` id, or "default" when
ungrouped) are CUT AS ONE physical board per layer via the MITER-EXACT partition
strip (te_sign_v3_walls.wall_group_strip_polygons_mm): a contiguous run of edges
becomes ONE connected polygon, because both the outer (outline) and inner (inward
offset) loops come from the same offset call so adjacent groups share the exact
miter segment. Ungrouped ("default") edges keep the one-board-per-edge-per-layer
behavior, so the v4 fallback (every edge "default") is byte-for-byte identical to
before groups existed. A NON-CONTIGUOUS named group is not silently welded: each
disjoint run is cut as its own board {g}_p{k} with a LOUD warning.

The committed GT now carries a v5 walls block (the grouping), so the DERIVED
fallback is exercised by monkeypatching `_walls_block_from_json` -> None. Synthetic
group blocks are authored in the GT/json space and built at that same size, so the
exporter's GT-space->build-size scaling is the identity (no double-scale).

OFFLINE / pure-python: conftest wires the adsk stub + 01_components; here we add
04_cnc so the exporter imports.
"""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CNC_DIR = os.path.normpath(os.path.join(_HERE, "..", "04_cnc"))
if _CNC_DIR not in sys.path:
    sys.path.insert(0, _CNC_DIR)

import te_sign_v3_cnc_export as ex
import te_sign_v3_seams as seams


def _gt_size():
    """The GT/json sign size — build at this size so the walls-block GT-space ->
    build-size scaling is the identity (scale factor 1.0)."""
    return seams.load_custom_seam()["json_gt_mm"]


def _derived_edges():
    """The DERIVED edge boards (what the v4 fallback enumerates), at the GT size,
    with the committed walls block forced OFF. Returns (edge_boards, layer_count,
    (w, h))."""
    w, h = _gt_size()
    fp = ex._Footprints(w, h)
    seam = seams.get_seam_polyline("custom", sign_wh_mm=(w, h))
    halves = ex._split_sil_by_seam(fp, seam)
    orig = ex._walls_block_from_json
    ex._walls_block_from_json = lambda: None          # force the derived fallback
    try:
        edges, layer_count, _groups, source = ex._enumerate_wall_boards(fp, seam, halves)
    finally:
        ex._walls_block_from_json = orig
    assert source == "derived"
    return edges, layer_count, (w, h)


def _block_from_edges(edges, layer_count, group_of):
    """A synthetic v5 walls block: same boards/endpoints as `edges` (GT space),
    each board's `group` set by `group_of(index, edge) -> group_id`."""
    boards = []
    for i, eb in enumerate(edges):
        boards.append({
            "id": eb["id"],
            "half": eb["half"],
            "kind": eb["kind"],
            "endpoints_mm": [list(eb["endpoints_mm"][0]),
                             list(eb["endpoints_mm"][1])],
            "group": group_of(i, eb),
        })
    group_ids = sorted({b["group"] for b in boards if b["group"] != "default"})
    return {
        "layer_count": layer_count,
        "boards": boards,
        "groups": [{"id": g, "label": g} for g in group_ids],
        "dowel": {},
    }


# --------------------------------------------------------------------------- #
#  (a) BASELINE — the DERIVED v4 fallback: every edge "default", one board/edge.
# --------------------------------------------------------------------------- #
def test_baseline_all_default_one_board_per_edge(monkeypatch):
    # Force the derived fallback (the committed GT now carries a walls block).
    monkeypatch.setattr(ex, "_walls_block_from_json", lambda: None)
    parts, meta = ex.build_parts("custom")
    m = meta["walls"]
    assert m["walls_source"] == "derived"
    assert m["group_count"] == 0
    n = m["layer_count"]
    n_seat = m["seat_layer_count"]
    assert n_seat == n - 1                       # exactly one LIP layer on top
    # v4 fallback: one silhouette board per edge at EVERY layer, plus TWO seam
    # ribbon boards (half A + half B) per SEAT layer only (the lip layer has none).
    n_sil_edges = m["edge_board_count"] - 2      # 2 seam boards (A + B)
    assert m["group_board_count"] == n_sil_edges * n
    assert m["seam_board_count"] == 2 * n_seat
    assert m["wall_part_count"] == n_sil_edges * n + 2 * n_seat
    wall = [p for p in parts if p.layer_kind == "wall"]
    assert len(wall) == m["wall_part_count"]
    assert all(p.group == "default" for p in wall)
    # part ids keep the legacy silhouette shape + per-half seam boards.
    l1 = [p.part_id for p in wall if p.part_id.startswith("wall_L1_")]
    assert any(pid.startswith(("wall_L1_A_", "wall_L1_B_")) for pid in l1)
    assert {"wall_L1_seam_A", "wall_L1_seam_B"} <= set(l1)


# --------------------------------------------------------------------------- #
#  (b) NAMED GROUPS — contiguous edges fuse to ONE board; leftovers per-edge.
# --------------------------------------------------------------------------- #
def test_named_groups_reduce_wall_part_count(monkeypatch):
    edges, layer_count, (w, h) = _derived_edges()
    base_edge_count = len(edges)
    # Assign the first 6 silhouette edges (ADJACENT in outline order) to 3 named
    # groups of 2 each -> each group is a contiguous run -> ONE board per layer.
    sil_idx = [i for i, e in enumerate(edges) if e["kind"] != "seam"]
    grouped = {}
    for k, i in enumerate(sil_idx[:6]):
        grouped[i] = f"G{k // 2 + 1}"       # i0,i1->G1 ; i2,i3->G2 ; i4,i5->G3
    n_grouped_edges = len(grouped)
    expected_groups = {"G1", "G2", "G3"}

    block = _block_from_edges(edges, layer_count, lambda i, eb: grouped.get(i, "default"))
    monkeypatch.setattr(ex, "_walls_block_from_json", lambda: block)

    # Build at the GT size so the walls-block scaling is the identity.
    parts, meta = ex.build_parts("custom", width_mm=w, height_mm=h)
    m = meta["walls"]
    n = m["layer_count"]
    n_seat = m["seat_layer_count"]

    assert m["walls_source"] == "walls_block"
    assert m["edge_board_count"] == base_edge_count      # raw edge count unchanged
    assert m["group_count"] == len(expected_groups)

    # SILHOUETTE boards-per-layer = (#named groups) + (#leftover default sil edges).
    # (Seam boards are separate: 2 half-ribbons per SEAT layer.)
    n_sil_edges = base_edge_count - 2                    # drop the 2 seam boards
    n_default_edges = n_sil_edges - n_grouped_edges
    expected_group_per_layer = len(expected_groups) + n_default_edges
    assert m["group_board_count"] == expected_group_per_layer * n
    assert m["seam_board_count"] == 2 * n_seat
    assert m["wall_part_count"] == expected_group_per_layer * n + 2 * n_seat
    # strictly fewer than an all-per-edge cut (grouping merged contiguous edges).
    assert m["group_board_count"] < n_sil_edges * n

    wall = [p for p in parts if p.layer_kind == "wall"]
    assert len(wall) == m["wall_part_count"]

    # exactly ONE merged board per named group per layer, id wall_L{i}_{group}.
    for g in expected_groups:
        g_parts = [p for p in wall if p.group == g]
        assert {p.part_id for p in g_parts} == {
            f"wall_L{i}_{g}" for i in range(1, n + 1)}, (g, [p.part_id for p in g_parts])

    # each named-group board is NARROWER on the LIP layer (Ln) than a SEAT layer.
    for g in expected_groups:
        seat = next(p for p in wall if p.part_id == f"wall_L1_{g}")
        lip = next(p for p in wall if p.part_id == f"wall_L{n}_{g}")
        assert lip.area_mm2 < seat.area_mm2, (g, lip.area_mm2, seat.area_mm2)

    default_parts = [p for p in wall if p.group == "default"]
    # default silhouette boards (all layers) + seam ribbons (seat layers only).
    assert len(default_parts) == n_default_edges * n + 2 * n_seat


# --------------------------------------------------------------------------- #
#  P0 — a NON-CONTIGUOUS named group: LOUD warning, and each disjoint run is cut
#  as its OWN board {g}_p{k} (never dropped — no silent loss of metal).
# --------------------------------------------------------------------------- #
def test_non_contiguous_group_warns_loud(monkeypatch, capsys):
    edges, layer_count, (w, h) = _derived_edges()
    sil_idx = [i for i, e in enumerate(edges) if e["kind"] != "seam"]
    assert len(sil_idx) >= 4
    far_a = sil_idx[0]
    far_b = sil_idx[len(sil_idx) // 2]     # roughly opposite side -> non-adjacent

    block = _block_from_edges(
        edges, layer_count,
        lambda i, eb: "SPLIT" if i in (far_a, far_b) else "default")
    monkeypatch.setattr(ex, "_walls_block_from_json", lambda: block)

    parts, meta = ex.build_parts("custom", width_mm=w, height_mm=h)
    out = capsys.readouterr().out

    # LOUD, unmissable warning that NAMES the group + that it is non-contiguous.
    assert "NON-CONTIGUOUS" in out
    assert "SPLIT" in out
    assert "CNC_WARN" in out
    assert "separate runs" in out

    # each disjoint run is kept as its own board per layer: SPLIT_p1 / SPLIT_p2.
    m = meta["walls"]
    n = m["layer_count"]
    split_parts = [p for p in parts if p.group == "SPLIT"]
    assert len(split_parts) == 2 * n
    assert {p.part_id for p in split_parts} == {
        f"wall_L{i}_SPLIT_p{k}" for i in range(1, n + 1) for k in (1, 2)}


# --------------------------------------------------------------------------- #
#  LIP LAYER — the top (lip) layer boards are cut at the NARROW lip band, not the
#  full seat band, and (since the dowel now rides the LIP centerline, ~8.8 mm inset)
#  DO carry their piece's dowel marks like the seat boards. Uses the committed v5
#  walls block (G1..G6).
# --------------------------------------------------------------------------- #
def test_lip_layer_boards_narrower_than_seat():
    parts, meta = ex.build_parts("custom")
    m = meta["walls"]
    n = m["layer_count"]
    n_seat = m["seat_layer_count"]
    assert n_seat == n - 1
    # the lip band is strictly narrower than the full seat band.
    assert m["lip_band_mm"] < m["seat_band_mm"]
    # narrower groove (20.5) -> wider lip band (38.1 - 20.5 = 17.6 mm).
    assert m["lip_band_mm"] == pytest.approx(17.6, abs=0.2)
    wall = [p for p in parts if p.layer_kind == "wall"]
    groups = sorted(meta["walls"]["groups"])
    assert groups, "expected the committed v5 walls block groups"
    for g in groups:
        seat = next(p for p in wall if p.part_id == f"wall_L1_{g}")
        lip = next(p for p in wall if p.part_id == f"wall_L{n}_{g}")
        # a full-38.1 vs ~12.6 band -> the lip ring is ~1/3 the seat ring area.
        assert lip.area_mm2 < seat.area_mm2
        assert lip.area_mm2 < 0.5 * seat.area_mm2


def test_lip_layer_boards_have_dowel_marks():
    # the fix: wall_L{n}_* (the top lip layer) MUST now carry dowel marks — the
    # dowel rides the LIP centerline (~8.8 mm inset), inside the lip band, so one
    # dowel registers every layer including the lip. Regression guard for
    # "wall L5 A and B don't have the dowel hole".
    parts, meta = ex.build_parts("custom")
    n = meta["walls"]["layer_count"]
    wall = [p for p in parts if p.layer_kind == "wall"]
    lip = [p for p in wall if p.part_id.startswith(f"wall_L{n}_")]
    assert lip, "no lip-layer boards found"
    lip_dowels = [(x, y) for p in lip for (x, y, k) in p.drill_marks if k == "dowel"]
    assert lip_dowels, "lip boards MUST carry dowel marks (dowel rides the lip centerline)"
    # seat-layer boards keep their dowel marks too (parity).
    seat_dowels = [(x, y) for p in wall if p.part_id.startswith("wall_L1_")
                   for (x, y, k) in p.drill_marks if k == "dowel"]
    assert seat_dowels, "seat-layer boards must keep their dowel marks"


# --------------------------------------------------------------------------- #
#  SEAM RIBBON BOARDS — 2 (half A + B) per SEAT layer, each the real jagged
#  ribbon polygon (vertex count > 4, NOT a 4-corner straight chord). The lip
#  layer has NONE.
# --------------------------------------------------------------------------- #
def test_seam_boards_are_jagged_ribbons_per_half_per_seat_layer():
    parts, meta = ex.build_parts("custom")
    m = meta["walls"]
    n = m["layer_count"]
    n_seat = m["seat_layer_count"]
    wall = [p for p in parts if p.layer_kind == "wall"]
    seam = [p for p in wall if "_seam_" in p.part_id]
    # 2 halves x seat layers (lip layer has none).
    assert len(seam) == 2 * n_seat
    assert m["seam_board_count"] == 2 * n_seat
    expected = {f"wall_L{i}_seam_{h}"
                for i in range(1, n_seat + 1) for h in ("A", "B")}
    assert {p.part_id for p in seam} == expected
    # NO seam board on the lip layer.
    assert not any(p.part_id.startswith(f"wall_L{n}_seam_") for p in wall)
    # each seam board is a JAGGED ribbon: > 4 vertices (a straight chord is 4).
    for p in seam:
        nverts = len(list(p.cut_poly.exterior.coords)) - 1     # drop closing dup
        assert nverts > 4, (p.part_id, nverts)
    # each seam ribbon carries its own <=3 dowel marks, all inside the board.
    for p in seam:
        dm = [(x, y) for (x, y, k) in p.drill_marks if k == "dowel"]
        assert 1 <= len(dm) <= 3, (p.part_id, len(dm))
        for (x, y) in dm:
            assert p.cut_poly.buffer(1e-6).contains(ex._pt(x, y)), (p.part_id, x, y)
