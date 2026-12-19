"""CHUNK 2 (5 labels) acceptance — TE Sign V3 etched type-tag hole labels (OFFLINE, pure).

te_sign_v3_hole_schedule is THE single source of the FIVE type-tag ids + label
anchors + faces that the three pieces etch beside their holes (R4 / the build book
reuse it). Fusion is DOWN for this task, so these tests exercise the PURE schedule
(no adsk called) at the level it can be:

  tag  family            piece      etch FACE (z)
  D1   dowel             BP_A/BP_B  back-panel LED-mount top (BACK_PANEL_Z1_MM)
  F1   tier1_clearance   PB_A/PB_B  panels_base BOTTOM (wall_groove_z0_mm(n))
  F2   tier2_clearance   BP_A/BP_B  back-panel LED-mount top (BACK_PANEL_Z1_MM)
  T1   insert_top        TD_A/TD_B  top-design BOTTOM (top_design_v3_z0_mm(n))
  T2   insert_base       PB_A/PB_B  panels_base BOTTOM (wall_groove_z0_mm(n))

  * the ids are the fixed family tag repeated (NOT unique per hole), family-major
    (all D1, then F1, F2, T1, T2; within a family A-half before B-half);
  * the counts at defaults (D1 == total dowel axes, F1/T1 == 12, F2/T2 == 8);
  * F1↔T1 iterate the SAME tier1 placement (coaxial) and F2↔T2 the SAME tier2;
  * the hole centers EXACTLY equal the single sources the consumers cut;
  * every label_xy sits inside its OWNING half polygon, offset radially INWARD;
  * each row carries the correct piece + face (z) for its family;
  * the three consumers' schema expose the new hole-label keys with the documented
    defaults (import-under-stub, like test_two_tier_consumers.py).
"""
import math

import pytest

import te_sign_v3_seams as seams
import te_sign_v3_stack as stack
import te_sign_v3_fasteners as fast
import te_sign_v3_dowels as dowels
import te_sign_v3_outline as outline
import te_sign_v3_hole_schedule as hs

import te_sign_v3_back_panel as back_panel
import te_sign_v3_panels_base as panels_base
import te_sign_v3_top_design as top_design


# The default sign (ground truth): 6' 5.6625" x 8' 2.8" — the size the manager builds.
WBASE, HBASE = stack.sign_size_mm(6, 5.6625, 8, 2.8)
N = 5
# The reconciled groove the back panel uses for its dowel pockets = pb_border+pb_fit.
GROOVE_W = (float(fast.FASTENER_DEFAULTS["pb_border_width_mm"])
            + float(fast.FASTENER_DEFAULTS["pb_fit_clearance_mm"]))

_TAG_FOR_FAMILY = {
    "dowel": "D1",
    "tier1_clearance": "F1",
    "tier2_clearance": "F2",
    "insert_top": "T1",
    "insert_base": "T2",
}
_PIECE_PREFIX_FOR_FAMILY = {
    "dowel": "BP",
    "tier1_clearance": "PB",
    "tier2_clearance": "BP",
    "insert_top": "TD",
    "insert_base": "PB",
}


def _seam(w, h, mode="custom"):
    return seams.get_seam_polyline(mode, sign_wh_mm=(w, h))


def _sched(w=WBASE, h=HBASE, n=N, mode="custom", cfg=None):
    return hs.hole_schedule(w, h, _seam(w, h, mode), n, cfg=cfg, groove_w=GROOVE_W)


# --------------------------------------------------------------------------- #
#  ids: fixed type tag per family, family-major continuous
# --------------------------------------------------------------------------- #
def test_ids_are_type_tags():
    # Rule: ONE fixed tag per family (repeated), not unique per hole.
    sc = _sched()
    for r in sc["rows"]:
        assert r["id"] == _TAG_FOR_FAMILY[r["family"]], "each hole's label names its TYPE"
    assert set(r["id"] for r in sc["rows"]) <= {"D1", "F1", "F2", "T1", "T2"}


def test_family_major_order():
    sc = _sched()
    order = {"dowel": 0, "tier1_clearance": 1, "tier2_clearance": 2,
             "insert_top": 3, "insert_base": 4}
    fams = [order[r["family"]] for r in sc["rows"]]
    assert fams == sorted(fams), "rows family-major: all D1, then F1, F2, T1, T2"
    # within a family the rows are still emitted all-A then all-B.
    for family in order:
        halves = [r["half"] for r in sc["rows"] if r["family"] == family]
        assert halves == sorted(halves, key=lambda x: 0 if x == "A" else 1)


def test_no_ab_suffix():
    sc = _sched()
    assert not any(r["id"].endswith("A") or r["id"].endswith("B")
                   for r in sc["rows"]), "ids carry NO A/B suffix"


# --------------------------------------------------------------------------- #
#  counts at defaults
# --------------------------------------------------------------------------- #
def test_counts_keys():
    sc = _sched()
    assert set(sc["counts"].keys()) == {"D1", "F1", "F2", "T1", "T2"}


def test_counts_at_defaults():
    sc = _sched()
    axes = dowels.dowel_axes(WBASE, HBASE, _seam(WBASE, HBASE), groove_w=GROOVE_W)
    total_dowels = len(axes["A"]) + len(axes["B"])
    assert sc["counts"]["D1"] == total_dowels
    assert sc["counts"]["F1"] == 12         # 6 per half (tier-1 clearance)
    assert sc["counts"]["T1"] == 12         # T1 rides the SAME tier-1 list as F1
    assert sc["counts"]["F2"] == 8          # 4 per half (tier-2 clearance)
    assert sc["counts"]["T2"] == 8          # T2 rides the SAME tier-2 list as F2


def test_piece_per_family_and_half():
    sc = _sched()
    for r in sc["rows"]:
        want = f"{_PIECE_PREFIX_FOR_FAMILY[r['family']]}_{r['half']}"
        assert r["piece"] == want, f"{r['family']} row must be piece {want}"


# --------------------------------------------------------------------------- #
#  per-family etch FACE routing
# --------------------------------------------------------------------------- #
def test_face_per_family():
    sc = _sched()
    z_bp = round(stack.BACK_PANEL_Z1_MM, 3)          # LED-mount top
    z_pb = round(stack.wall_groove_z0_mm(N), 3)      # panels_base bottom
    z_td = round(stack.top_design_v3_z0_mm(N), 3)    # top-design bottom
    face_for = {
        "dowel": z_bp, "tier2_clearance": z_bp,
        "tier1_clearance": z_pb, "insert_base": z_pb,
        "insert_top": z_td,
    }
    for r in sc["rows"]:
        assert r["face"] == face_for[r["family"]], \
            f"{r['family']} etch face {r['face']} != {face_for[r['family']]}"
    # sanity: the three faces are distinct known planes (95.25 / 114.3 / 19.05).
    assert z_pb == pytest.approx(95.25, abs=0.01)
    assert z_td == pytest.approx(114.3, abs=0.01)
    assert z_bp == pytest.approx(19.05, abs=0.01)


# --------------------------------------------------------------------------- #
#  the labels point at the REAL holes (schedule xy == the single sources)
# --------------------------------------------------------------------------- #
def test_dowel_xy_equals_back_panel_pockets():
    sc = _sched()
    pk = dowels.back_panel_pockets(WBASE, HBASE, _seam(WBASE, HBASE), groove_w=GROOVE_W)
    for h in ("A", "B"):
        want = [(round(x, 3), round(y, 3)) for x, y in pk[h]["holes_mm"]]
        got = [r["xy_mm"] for r in sc["rows"]
               if r["family"] == "dowel" and r["half"] == h]
        assert got == want, f"D holes on half {h} must equal back_panel_pockets"


def test_fastener_xy_equals_placers():
    seam = _seam(WBASE, HBASE)
    sc = _sched()
    t1 = fast.place_fasteners(WBASE, HBASE, seam, N)
    t2 = fast.place_base_fasteners(WBASE, HBASE, seam, N, tier1_placement=t1)
    for family, placement in (("tier1_clearance", t1), ("tier2_clearance", t2)):
        for h in ("A", "B"):
            want = [(round(x, 3), round(y, 3))
                    for x, y in (f["xy_mm"] for f in placement[h])]
            got = [r["xy_mm"] for r in sc["rows"]
                   if r["family"] == family and r["half"] == h]
            assert got == want, f"{family} holes on half {h} must equal the placer"


# --------------------------------------------------------------------------- #
#  F1↔T1 and F2↔T2 are COAXIAL (identical xy lists) — clearance+insert on one axis
# --------------------------------------------------------------------------- #
def test_f1_t1_coaxial():
    sc = _sched()
    for h in ("A", "B"):
        f1 = [r["xy_mm"] for r in sc["rows"]
              if r["family"] == "tier1_clearance" and r["half"] == h]
        t1 = [r["xy_mm"] for r in sc["rows"]
              if r["family"] == "insert_top" and r["half"] == h]
        assert f1 == t1, f"F1 (clearance) and T1 (insert) must share the axis, half {h}"


def test_f2_t2_coaxial():
    sc = _sched()
    for h in ("A", "B"):
        f2 = [r["xy_mm"] for r in sc["rows"]
              if r["family"] == "tier2_clearance" and r["half"] == h]
        t2 = [r["xy_mm"] for r in sc["rows"]
              if r["family"] == "insert_base" and r["half"] == h]
        assert f2 == t2, f"F2 (clearance) and T2 (insert) must share the axis, half {h}"


# --------------------------------------------------------------------------- #
#  label anchors: inside the OWNING half, offset inward by insert_od/2 + 4 mm
# --------------------------------------------------------------------------- #
def test_label_xy_inside_half_and_offset_inward():
    sc = _sched()
    seam = _seam(WBASE, HBASE)
    poly = {"A": [(float(x), float(y)) for x, y in seam["poly_A_mm"]],
            "B": [(float(x), float(y)) for x, y in seam["poly_B_mm"]]}
    off = float(fast.FASTENER_DEFAULTS["insert_od_mm"]) / 2.0 + hs.LABEL_CLEAR_MM
    assert off == pytest.approx(10.35)
    for r in sc["rows"]:
        lp = r["label_xy_mm"]
        hp = r["xy_mm"]
        # inside its own seam-half polygon (valid for BP/PB/TD alike — one seam).
        assert outline.point_in_polygon(lp, poly[r["half"]]), \
            f"label {r['id']} at {lp} not inside half {r['half']}"
        # exactly insert_od/2 + 4 from the hole center
        d = math.hypot(lp[0] - hp[0], lp[1] - hp[1])
        assert d == pytest.approx(off, abs=1e-3), \
            f"label {r['id']} offset {d} != {off}"
        # offset points toward the interior: the label is FARTHER from the
        # nearest boundary than the hole itself.
        assert (outline.min_distance_to_boundary(lp, poly[r["half"]])
                > outline.min_distance_to_boundary(hp, poly[r["half"]]) - 1e-6), \
            f"label {r['id']} not offset toward the interior"


def test_boundary_foot_lands_on_boundary():
    # the pure helper returns a point ON the polygon boundary (min-distance foot).
    square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    foot = hs._boundary_foot((2.0, 2.0), square)
    # nearest boundary to (2,2) is the bottom edge y=0 -> foot (2,0).
    assert foot == pytest.approx((2.0, 0.0))
    assert outline.min_distance_to_boundary(foot, square) == pytest.approx(0.0, abs=1e-6)


def test_face_key_loud_on_unknown():
    with pytest.raises(ValueError):
        hs._face_z("no_such_face", N)


# --------------------------------------------------------------------------- #
#  determinism (same source run-to-run — why every consumer is coaxial)
# --------------------------------------------------------------------------- #
def test_schedule_is_deterministic():
    a = _sched()
    b = _sched()
    assert [r["id"] for r in a["rows"]] == [r["id"] for r in b["rows"]]
    assert [r["xy_mm"] for r in a["rows"]] == [r["xy_mm"] for r in b["rows"]]
    assert [r["label_xy_mm"] for r in a["rows"]] == [r["label_xy_mm"] for r in b["rows"]]


# --------------------------------------------------------------------------- #
#  back_panel schema: D1 + F2 only (etch keys unchanged from CHUNK 1)
# --------------------------------------------------------------------------- #
def test_back_panel_schema_has_hole_label_keys():
    schema = back_panel.TeSignV3BackPanel.get_schema()
    by_key = {p["key"]: p for p in schema if "key" in p}
    assert by_key["enable_hole_labels"]["type"] == "bool"
    assert by_key["enable_hole_labels"]["default"] is True
    assert by_key["hole_label_char_mm"]["default"] == 10.0
    assert by_key["hole_label_char_mm"]["min"] == 4.0
    assert by_key["hole_label_char_mm"]["max"] == 20.0
    assert by_key["hole_label_depth_mm"]["default"] == 0.3
    assert by_key["hole_label_depth_mm"]["min"] == 0.1
    assert by_key["hole_label_depth_mm"]["max"] == 2.0
    d = back_panel.TeSignV3BackPanel.get_defaults()
    assert d["enable_hole_labels"] is True
    assert d["hole_label_char_mm"] == 10.0
    assert d["hole_label_depth_mm"] == 0.3
    keys = back_panel.TeSignV3BackPanel.get_param_keys()
    for k in ("enable_hole_labels", "hole_label_char_mm", "hole_label_depth_mm"):
        assert k in keys


def test_back_panel_has_etch_method():
    assert hasattr(back_panel.TeSignV3BackPanel, "_etch_hole_labels")


# --------------------------------------------------------------------------- #
#  panels_base schema + etch method (F1 + T2, mirrored, base bottom)
# --------------------------------------------------------------------------- #
def test_panels_base_hole_label_schema_and_method():
    schema = panels_base.TeSignV3PanelsBase.get_schema()
    by_key = {p["key"]: p for p in schema if "key" in p}
    assert by_key["pb_hole_labels"]["type"] == "bool"
    assert by_key["pb_hole_labels"]["default"] is True
    assert by_key["pb_hole_label_char_mm"]["default"] == 10.0
    assert by_key["pb_hole_label_depth_mm"]["default"] == 0.3
    d = panels_base.TeSignV3PanelsBase.get_defaults()
    assert d["pb_hole_labels"] is True
    assert d["pb_hole_label_char_mm"] == 10.0
    assert d["pb_hole_label_depth_mm"] == 0.3
    for k in ("pb_hole_labels", "pb_hole_label_char_mm", "pb_hole_label_depth_mm"):
        assert k in panels_base.TeSignV3PanelsBase.get_param_keys()
    assert hasattr(panels_base.TeSignV3PanelsBase, "_etch_hole_labels")


# --------------------------------------------------------------------------- #
#  top_design schema + etch method (T1, mirrored, top-design bottom)
# --------------------------------------------------------------------------- #
def test_top_design_hole_label_schema_and_method():
    schema = top_design.TeSignV3TopDesign.get_schema()
    by_key = {p["key"]: p for p in schema if "key" in p}
    assert by_key["td_hole_labels"]["type"] == "bool"
    assert by_key["td_hole_labels"]["default"] is True
    assert by_key["td_hole_label_char_mm"]["default"] == 10.0
    assert by_key["td_hole_label_depth_mm"]["default"] == 0.3
    d = top_design.TeSignV3TopDesign.get_defaults()
    assert d["td_hole_labels"] is True
    assert d["td_hole_label_char_mm"] == 10.0
    assert d["td_hole_label_depth_mm"] == 0.3
    for k in ("td_hole_labels", "td_hole_label_char_mm", "td_hole_label_depth_mm"):
        assert k in top_design.TeSignV3TopDesign.get_param_keys()
    assert hasattr(top_design.TeSignV3TopDesign, "_etch_hole_labels")
