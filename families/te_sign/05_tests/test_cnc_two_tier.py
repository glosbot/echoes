"""Two-tier fastening (chunk 3) — CNC drill-mark parity.

Asserts the TIER-2 base-fastening DRILL marks the CNC exporter stamps:
  * `insert2` marks land ONLY on the panels_base border pieces (panels_base_A/B),
  * `screw2` marks land ONLY on the SEAT wall boards + the back-panel parts
    (BP_A/BP_B) — never on the LIP wall boards,
  * counts are 4 per half (FASTENER_DEFAULTS.base_fastener_count_per_half),
  * write_dxf accepts the new kinds and rejects unknown ones (loud, P0).

OFFLINE: pure python (shapely + ezdxf); conftest wires the adsk stub +
01_components; here we ALSO add 04_cnc so the exporter imports.
"""
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CNC_DIR = os.path.normpath(os.path.join(_HERE, "..", "04_cnc"))
if _CNC_DIR not in sys.path:
    sys.path.insert(0, _CNC_DIR)

import te_sign_v3_cnc_export as ex          # noqa: E402  (path wired above)
import te_sign_v3_fasteners as fasteners    # noqa: E402


_BASE_PER_HALF = fasteners.FASTENER_DEFAULTS["base_fastener_count_per_half"]


@pytest.fixture(scope="module")
def parts():
    ps, _meta = ex.build_parts("custom")
    return {p.part_id: p for p in ps}, ps


def _count_kind(part, kind):
    return sum(1 for (_x, _y, k) in part.drill_marks if k == kind)


# --------------------------------------------------------------------------- #
#  insert2 — panels_base border pieces only, 4 per half                        #
# --------------------------------------------------------------------------- #
def test_insert2_marks_on_panels_base_border_pieces(parts):
    by_id, _ = parts
    for side in ("A", "B"):
        part = by_id[f"panels_base_{side}"]
        assert _count_kind(part, "insert2") == _BASE_PER_HALF, (
            f"panels_base_{side} should carry {_BASE_PER_HALF} insert2 marks")


def test_insert2_marks_nowhere_else(parts):
    by_id, all_parts = parts
    for p in all_parts:
        if p.part_id in ("panels_base_A", "panels_base_B"):
            continue
        assert _count_kind(p, "insert2") == 0, (
            f"insert2 mark leaked onto {p.part_id}")


# --------------------------------------------------------------------------- #
#  screw2 — seat wall boards + back panel; 4 per half; NOT on lip boards        #
# --------------------------------------------------------------------------- #
def test_screw2_marks_on_back_panel_parts(parts):
    by_id, _ = parts
    for side in ("A", "B"):
        part = by_id[f"BP_{side}"]
        assert _count_kind(part, "screw2") == _BASE_PER_HALF, (
            f"BP_{side} should carry {_BASE_PER_HALF} screw2 marks")


def test_screw2_marks_land_on_seat_wall_boards(parts):
    _by_id, all_parts = parts
    seat = [p for p in all_parts
            if p.layer_kind == "wall" and p.part_id.startswith("wall_L1_")]
    total = sum(_count_kind(p, "screw2") for p in seat)
    # Each base fastener axis lands on exactly one edge board per seat layer;
    # summed across a single seat layer's boards -> 2 halves * 4/half = 8.
    assert total == 2 * _BASE_PER_HALF, (
        f"seat layer L1 screw2 total {total} != {2 * _BASE_PER_HALF}")


def test_screw2_marks_absent_from_lip_wall_boards(parts):
    _by_id, all_parts = parts
    # lip layer is the highest wall_L index; find it from the part ids.
    layers = set()
    for p in all_parts:
        if p.layer_kind == "wall" and p.part_id.startswith("wall_L"):
            try:
                layers.add(int(p.part_id.split("_")[1][1:]))
            except (IndexError, ValueError):
                pass
    lip_idx = max(layers)
    lip = [p for p in all_parts
           if p.layer_kind == "wall" and p.part_id.startswith(f"wall_L{lip_idx}_")]
    assert lip, "expected some lip-layer wall boards"
    assert sum(_count_kind(p, "screw2") for p in lip) == 0, (
        "lip wall boards must carry NO screw2 marks (base screw stops at the "
        "seat stack)")


def test_screw2_marks_nowhere_but_seat_walls_and_back_panel(parts):
    _by_id, all_parts = parts
    for p in all_parts:
        if p.part_id in ("BP_A", "BP_B"):
            continue
        if p.layer_kind == "wall":
            continue          # covered by the seat/lip tests above
        assert _count_kind(p, "screw2") == 0, (
            f"screw2 mark leaked onto {p.part_id}")


# --------------------------------------------------------------------------- #
#  DRILL enum + write_dxf                                                       #
# --------------------------------------------------------------------------- #
def test_drill_kinds_enum_includes_tier2():
    assert "screw2" in ex.DRILL_KINDS
    assert "insert2" in ex.DRILL_KINDS
    assert ex.DRILL_KINDS_TIER2 == frozenset({"screw2", "insert2"})


def test_write_dxf_rejects_unknown_drill_kind(tmp_path):
    # write_dxf validates each mark kind against DRILL_KINDS (loud, P0).
    from shapely.geometry import Polygon
    sq = Polygon([(0, 0), (100, 0), (100, 100), (0, 100)])
    part = ex.Part("junk", ex.MAT_PLY_BACK, sq,
                   drill_marks=[(50.0, 50.0, "bogus")])
    with pytest.raises(ValueError):
        ex.write_dxf(part, str(tmp_path))


def test_write_dxf_accepts_tier2_kinds(tmp_path):
    from shapely.geometry import Polygon
    sq = Polygon([(0, 0), (100, 0), (100, 100), (0, 100)])
    part = ex.Part("ok", ex.MAT_PLY_HOLDER, sq,
                   drill_marks=[(50.0, 50.0, "insert2"), (60.0, 60.0, "screw2")])
    path = ex.write_dxf(part, str(tmp_path))
    assert os.path.isfile(path)
