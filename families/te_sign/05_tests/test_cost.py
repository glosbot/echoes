"""T11 acceptance — te_sign_v3_cost.py (pure wood-cost model) + the CNC exporter's
wall-board / group-nesting / cost hook.

OFFLINE: pure python (shapely + ezdxf + reportlab for the exporter integration
checks; the cost module itself is adsk/shapely/ezdxf-free). conftest.py wires the
adsk stub + 01_components onto sys.path; here we ALSO add 04_cnc so the cost +
exporter modules import.
"""
import os
import sys

import pytest

# 04_cnc holds te_sign_v3_cost + te_sign_v3_cnc_export (not on the default path).
_HERE = os.path.dirname(os.path.abspath(__file__))
_CNC_DIR = os.path.normpath(os.path.join(_HERE, "..", "04_cnc"))
if _CNC_DIR not in sys.path:
    sys.path.insert(0, _CNC_DIR)

import te_sign_v3_cost as cost


# --------------------------------------------------------------------------- #
#  Fakes (cost is pure: it only needs .material + .cut_poly.bounds / .bbox_wh)
# --------------------------------------------------------------------------- #
class _FakePart:
    def __init__(self, part_id, material, w_mm=100.0, h_mm=100.0):
        self.part_id = part_id
        self.material = material
        self._w = w_mm
        self._h = h_mm

    @property
    def bbox_wh(self):
        return (self._w, self._h)


def _sheets(n):
    """A nesting_sheets material value == a list of n per-sheet placement lists."""
    return [[("x", 0, 0, 1, 1)] for _ in range(n)]


# --------------------------------------------------------------------------- #
#  Budget constants (design choice)
# --------------------------------------------------------------------------- #
def test_budget_constants():
    # No fixed dollar budget: optimize on SHEET COUNT.
    assert cost.WOOD_BUDGET_USD is None
    assert cost.WOOD_BUDGET_BASIS == "total_fixture"


def test_sheets_only_mode_when_no_budget():
    # Default (budget None) -> SHEETS_ONLY verdict, never over-budget, and the
    # primary metric total_wood_sheets is reported.
    nesting = {"baltic_birch": _sheets(3), "plywood": _sheets(6),
               "polycarb": _sheets(2)}
    rep = cost.cost_report([], nesting)          # no budget_usd -> None
    assert rep["verdict"] == "SHEETS_ONLY"
    assert rep["over_budget"] is False
    assert rep["headroom_usd"] is None
    assert rep["budget_usd"] is None
    assert rep["total_wood_sheets"] == 9         # 3 BB + 6 plywood (polycarb excluded)


def test_sheet_costs_marked_estimate():
    assert cost.SHEET_COSTS_ARE_ESTIMATES is True
    for m in ("baltic_birch", "plywood", "birch_ply", "polycarb"):
        assert m in cost.SHEET_COSTS_USD
    assert cost.SHEET_COSTS_USD["polycarb"] == 0.0


def test_sheet_price_unpriced_material_raises():
    with pytest.raises(ValueError):
        cost.sheet_price_usd("titanium")


def test_birch_ply_is_priced_wood_material():
    # 2026-07-17: the top design is 3/4" birch-veneer ply on 4x8 (all stock is 4x8
    # now) — its own priced key ($115 ESTIMATE, rescaled from the old $175 5x10 by
    # area), counted as a wood material (P0: an unpriced key raises).
    assert cost.sheet_price_usd("birch_ply") == pytest.approx(115.0)
    assert "birch_ply" in cost.WOOD_MATERIALS


def test_all_wood_stock_priced_4x8():
    # Single stock size: the 4x8 ESTIMATE prices.
    assert cost.SHEET_COSTS_USD["plywood"] == pytest.approx(80.0)
    assert cost.SHEET_COSTS_USD["birch_ply"] == pytest.approx(115.0)
    assert cost.SHEET_COSTS_USD["baltic_birch"] == pytest.approx(95.0)


# --------------------------------------------------------------------------- #
#  Wood total = sheets * price ; polycarb = $0
# --------------------------------------------------------------------------- #
def test_wood_total_and_polycarb_zero():
    parts = [_FakePart("P01", "polycarb", 500, 500)]
    nesting = {"baltic_birch": _sheets(2), "plywood": _sheets(1),
               "polycarb": _sheets(3)}
    rep = cost.cost_report(parts, nesting, budget_usd=1000.0)
    exp = (2 * cost.SHEET_COSTS_USD["baltic_birch"] +
           1 * cost.SHEET_COSTS_USD["plywood"])
    assert rep["wood_total_usd"] == pytest.approx(exp)
    assert rep["polycarb_cost_usd"] == 0.0
    # polycarb never appears in the wood breakdown.
    mats = {ln["material"] for ln in rep["breakdown"]}
    assert "polycarb" not in mats
    assert rep["polycarb_sheets"] == 3


def test_verdict_ok_when_under_budget():
    nesting = {"baltic_birch": _sheets(1), "polycarb": _sheets(1)}
    rep = cost.cost_report([], nesting, budget_usd=1000.0)
    assert rep["over_budget"] is False
    assert rep["verdict"] == "OK"
    assert rep["headroom_usd"] > 0


def test_tiny_budget_trips_flag_no_raise():
    nesting = {"baltic_birch": _sheets(5), "polycarb": _sheets(1)}
    rep = cost.cost_report([], nesting, budget_usd=1.0)
    assert rep["over_budget"] is True
    assert rep["verdict"] == "OVER_BUDGET"
    assert rep["headroom_usd"] < 0


def test_tiny_budget_raises_when_asked():
    nesting = {"baltic_birch": _sheets(5)}
    with pytest.raises(ValueError, match="WOOD BUDGET BREACH"):
        cost.cost_report([], nesting, budget_usd=1.0, raise_on_breach=True)


def test_budget_boundary_exact_is_ok():
    # 2 BB sheets exactly == budget -> OK (not over).
    price = cost.SHEET_COSTS_USD["baltic_birch"]
    nesting = {"baltic_birch": _sheets(2)}
    rep = cost.cost_report([], nesting, budget_usd=2 * price)
    assert rep["over_budget"] is False
    assert rep["headroom_usd"] == pytest.approx(0.0)


def test_price_override():
    nesting = {"baltic_birch": _sheets(2)}
    rep = cost.cost_report([], nesting, budget_usd=1000.0,
                           sheet_costs_usd={"baltic_birch": 10.0})
    assert rep["wood_total_usd"] == pytest.approx(20.0)


def test_group_dimension_sheets_counted():
    # baltic_birch value is a dict {group: [sheets...]} -> counts sum across groups.
    nesting = {"baltic_birch": {"G1": _sheets(2), "G2": _sheets(3)},
               "polycarb": _sheets(1)}
    rep = cost.cost_report([], nesting, budget_usd=10000.0)
    bb = [ln for ln in rep["breakdown"] if ln["material"] == "baltic_birch"][0]
    assert bb["sheets"] == 5


def test_unpriced_material_in_nesting_raises():
    nesting = {"unobtanium": _sheets(1)}
    with pytest.raises(ValueError):
        cost.cost_report([], nesting, budget_usd=1000.0)


# --------------------------------------------------------------------------- #
#  Polycarb transport-size WARNING (a flag, not a cost)
# --------------------------------------------------------------------------- #
def test_transport_warning_flags_oversize_panel():
    mw, mh = cost.POLYCARB_MAX_TRANSPORT_MM
    big = _FakePart("Pbig", "polycarb", mw + 100.0, mh + 100.0)
    ok = _FakePart("Pok", "polycarb", mw - 10.0, mh - 10.0)
    warns = cost.polycarb_transport_warnings([big, ok])
    ids = {wdict["part_id"] for wdict in warns}
    assert "Pbig" in ids
    assert "Pok" not in ids


def test_transport_warning_rotation_fits():
    mw, mh = cost.POLYCARB_MAX_TRANSPORT_MM
    # tall-thin: w<mh, h>mw but fits rotated -> NOT flagged.
    rot = _FakePart("Prot", "polycarb", mh - 5.0, mw - 5.0)
    warns = cost.polycarb_transport_warnings([rot])
    assert warns == []


def test_transport_ignores_wood_parts():
    mw, mh = cost.POLYCARB_MAX_TRANSPORT_MM
    wood = _FakePart("BP_A", "plywood", mw + 500.0, mh + 500.0)
    warns = cost.polycarb_transport_warnings([wood])
    assert warns == []


def test_cost_line_printed(capsys):
    nesting = {"baltic_birch": _sheets(1), "polycarb": _sheets(1)}
    cost.cost_report([], nesting, budget_usd=1000.0)
    out = capsys.readouterr().out
    cost_lines = [ln for ln in out.splitlines() if ln.startswith("COST:")]
    assert len(cost_lines) == 1
    import json
    payload = json.loads(cost_lines[0][len("COST:"):])
    for k in ("wood_total_usd", "budget_usd", "verdict", "over_budget",
              "headroom_usd", "sheets", "polycarb_cost_usd",
              "polycarb_transport_warnings", "prices_are_estimates"):
        assert k in payload
    assert payload["polycarb_cost_usd"] == 0.0
    assert payload["prices_are_estimates"] is True


# --------------------------------------------------------------------------- #
#  Exporter integration (wall boards, group nesting, cost hook)
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def exporter():
    import te_sign_v3_cnc_export as ex
    return ex


def test_exporter_emits_wall_boards(exporter):
    parts, meta = exporter.build_parts("custom")
    wall = [p for p in parts if p.layer_kind == "wall"]
    assert wall, "no wall boards emitted"
    # every wall board is Baltic birch on the 4x8 sheet.
    for p in wall:
        assert p.material == "baltic_birch"
        assert p.sheet_mm == exporter.BB_SHEET_MM
        assert p.group  # non-empty (default or a real group)
    assert any(p.part_id.startswith("wall_L1_") for p in wall)
    # With the committed v5 walls block, named cut-groups fuse a whole edge run
    # into ONE board per layer, so parts <= edge_boards*layers (equal only for an
    # all-"default" GT). The exact grouped count is checked in test_wall_groups.
    m = meta["walls"]
    assert len(wall) == m["wall_part_count"]
    assert m["wall_part_count"] <= m["edge_board_count"] * m["layer_count"]
    # committed v5 GT (G1..G6, n=5): 30 group boards (24 seat @38.1 + 6 lip @ narrow
    # band) + 8 seam ribbon boards (2 halves x 4 seat layers) = 38 wall parts.
    assert m["group_board_count"] == 30
    assert m["seam_board_count"] == 8
    assert m["wall_part_count"] == 38


def test_wall_boards_carry_drill_marks(exporter):
    parts, _ = exporter.build_parts("custom")
    wall = [p for p in parts if p.layer_kind == "wall"]
    kinds = {k for p in wall for (_x, _y, k) in p.drill_marks}
    # CHUNK 1 (design intent 13 §4): F1 fastens ONLY the top sandwich and NEVER
    # crosses the walls, so wall boards carry NO Tier-1 insert/screw mark. They carry
    # ONLY the <=3 registration dowels + the Tier-2 base-screw clearance ("screw2")
    # on the seat layers. The stale retired-v1 insert/screw stamping was removed.
    assert kinds == {"dowel", "screw2"}, (
        f"wall boards must carry ONLY dowel + screw2 (CHUNK 1), got {sorted(kinds)}")
    assert "insert" not in kinds and "screw" not in kinds


def test_seam_boards_per_half_per_seat_layer(exporter):
    parts, meta = exporter.build_parts("custom")
    n = meta["walls"]["layer_count"]
    n_seat = meta["walls"]["seat_layer_count"]
    # Each transport half needs its OWN jagged seam ribbon board on each SEAT layer
    # (the lip layer has none) -> 2 seam boards per seat layer (NOT deduped).
    l1_seam = [p for p in parts if p.part_id.startswith("wall_L1_seam_")]
    assert {p.part_id for p in l1_seam} == {"wall_L1_seam_A", "wall_L1_seam_B"}
    # no seam board on the lip layer.
    assert not any(p.part_id.startswith(f"wall_L{n}_seam_") for p in parts)
    all_seam = [p for p in parts if "_seam_" in p.part_id and p.layer_kind == "wall"]
    assert len(all_seam) == 2 * n_seat


def test_group_nesting_separate_runs(exporter, tmp_path):
    """Two cut-groups must nest as INDEPENDENT runs (no group shares a sheet)."""
    parts, _ = exporter.build_parts("custom")
    wall = [p for p in parts if p.material == "baltic_birch"]
    # Split the wall boards into two synthetic groups.
    for i, p in enumerate(wall):
        p.group = "G1" if i % 2 == 0 else "G2"
    _paths, sheets = exporter.write_nesting_svgs(
        parts, str(tmp_path), "baltic_birch", exporter.BB_SHEET_MM,
        "nest_bb", by_group=True)
    assert set(sheets.keys()) == {"G1", "G2"}
    # every G1 part landed on a G1 sheet index range disjoint from G2 (global
    # sheet_index is 1-based across the material; each group's parts are stamped).
    g1_idx = {p.sheet_index for p in wall if p.group == "G1"}
    g2_idx = {p.sheet_index for p in wall if p.group == "G2"}
    assert g1_idx and g2_idx
    assert g1_idx.isdisjoint(g2_idx)


def test_export_writes_cost_and_manifest(exporter, tmp_path, capsys):
    # Export at the PRODUCTION envelope (the size the handover ships). All stock is
    # 4x8; the wide plywood/birch halves fit only WITH ROTATION, so the export runs
    # at production — the oversized GT-SVG default legitimately would not fit 4x8.
    import te_sign_v3_make_handover as mh
    summ = exporter.export("custom", str(tmp_path),
                           width_mm=mh.PRODUCTION_SIGN_W_MM,
                           height_mm=mh.PRODUCTION_SIGN_H_MM, write_pdfs=False)
    assert "cost" in summ
    # exporter uses the default (no fixed budget) -> SHEETS_ONLY; an explicit
    # budget would give OK/OVER_BUDGET.
    assert summ["cost"]["verdict"] in ("OK", "OVER_BUDGET", "SHEETS_ONLY")
    assert summ["cost"]["total_wood_sheets"] >= 1
    # exactly one COST: line printed by the export.
    out = capsys.readouterr().out
    assert len([ln for ln in out.splitlines() if ln.startswith("COST:")]) == 1
    # manifest has the new group + sheet_index columns.
    with open(os.path.join(str(tmp_path), "manifest.csv"), encoding="utf-8") as f:
        header = f.readline().strip().split(",")
    assert "group" in header
    assert "sheet_index" in header
    # baltic_birch nests ALL cut-groups TOGETHER (nest-together optimization,
    # 2026-07: a flat per-sheet list, no per-group dict) — and far fewer sheets
    # than the old one-run-per-group policy (19 sheets); true-shape packs the
    # 38 wall boards (30 group @ seat/lip band + 8 seam ribbons) onto a few 4x8
    # sheets.
    bb_sheets = summ["nesting_sheets"]["baltic_birch"]
    assert isinstance(bb_sheets, list)
    assert 1 <= len(bb_sheets) <= 5
    # every wall board landed on a sheet, and cut-groups DO share sheets.
    wall = [p for p in summ["parts"] if p.material == "baltic_birch"]
    assert all(p.sheet_index is not None for p in wall)
    sheets_of_group = {}
    for p in wall:
        sheets_of_group.setdefault(p.sheet_index, set()).add(p.group)
    assert any(len(gs) > 1 for gs in sheets_of_group.values())
