"""TE Sign v3 — LABELED per-sheet cut IMAGES coverage (te_sign_v3_sheet_images).

OFFLINE / pure python, matplotlib Agg. Exercises the sheet-image module on a
SYNTHETIC 3-part / 3-sheet fixture built by hand (NO export(), NO 00_gt content —
these tests are independent of the polycarb re-capture the other agent is doing).
Covers:

  * material_cut_order / total_sheet_count / iter_sheets on the synthetic nest.
  * sheet_image_filename deterministic zero-padded global numbering.
  * placed_outline: greedy-bbox reconstruction lands at (x, y); true-shape
    placement returns the packer's own polygon verbatim.
  * write_sheet_images: one PNG per stock sheet, count == total_sheet_count,
    deterministic filenames across two runs, PNGs are non-empty.
  * loud (P0) on an unknown placed part / degenerate cut_poly.
  * the runner gate (mh.check_completeness) flags images != stock sheets.
"""
import os
import sys

import pytest
pytest.importorskip("matplotlib", reason="per-sheet PNG rendering needs matplotlib (optional dependency)")

_HERE = os.path.dirname(os.path.abspath(__file__))
_CNC_DIR = os.path.normpath(os.path.join(_HERE, "..", "04_cnc"))
if _CNC_DIR not in sys.path:
    sys.path.insert(0, _CNC_DIR)

import pytest                                    # noqa: E402
from shapely.geometry import Polygon             # noqa: E402
from shapely import affinity                     # noqa: E402

import te_sign_v3_cnc_export as ex               # noqa: E402
import te_sign_v3_sheet_images as si             # noqa: E402
import te_sign_v3_make_handover as mh            # noqa: E402


# --------------------------------------------------------------------------- #
#  Synthetic fixture (no export, no 00_gt)
# --------------------------------------------------------------------------- #
def _rect(w, h):
    return Polygon([(0, 0), (w, 0), (w, h), (0, h)])


MAT_PLY = ("plywood", 19.05, '3/4"', "4x8 ft (1219.2 x 2438.4 mm) ply", (1000.0, 2000.0))
MAT_BB = ("baltic_birch", 19.05, '3/4"', "4x8 BB", (800.0, 1600.0))


def _synthetic_summary():
    """Two plywood parts on two plywood sheets + one Baltic-birch part on its own
    sheet = 3 stock sheets across 2 materials. plywood placements are greedy
    (pid,x,y,w,h); the BB placement is true-shape (…, placed_poly, ang)."""
    pA = ex.Part("A1", MAT_PLY, _rect(200, 300), layer_kind="back")
    pB = ex.Part("A2", MAT_PLY, _rect(400, 100), layer_kind="holder")
    pC = ex.Part("W1", MAT_BB, _rect(150, 600), layer_kind="wall")

    # greedy: bbox (w,h) equals the part's own bbox -> rotation 0, lands at (x,y).
    ply_sheets = [[("A1", 10.0, 10.0, 200.0, 300.0)],
                  [("A2", 10.0, 10.0, 400.0, 100.0)]]
    # true-shape: the packer's actual placed polygon (rect translated to 20,20).
    placed_C = affinity.translate(_rect(150, 600), 20.0, 20.0)
    bb_sheets = [[("W1", 20.0, 20.0, 150.0, 600.0, placed_C, 0.0)]]

    summary = {
        "seam_mode": "custom",
        "parts": [pA, pB, pC],
        "nesting_sheets": {"plywood": ply_sheets, "baltic_birch": bb_sheets},
        "meta": {"materials_summary": [
            {"material": "plywood", "thickness_label": '3/4"',
             "sheet_name": "4x8 ft (1219.2 x 2438.4 mm) ply", "piece_count": 2, "sheet_count": 2},
            {"material": "baltic_birch", "thickness_label": '3/4"',
             "sheet_name": "4x8 BB", "piece_count": 1, "sheet_count": 1},
        ]},
    }
    return summary, placed_C


# --------------------------------------------------------------------------- #
#  ordering / counting
# --------------------------------------------------------------------------- #
def test_material_cut_order_matches_schedule():
    summary, _ = _synthetic_summary()
    assert si.material_cut_order(summary) == ["plywood", "baltic_birch"]


def test_total_sheet_count():
    summary, _ = _synthetic_summary()
    assert si.total_sheet_count(summary) == 3


def test_iter_sheets_global_numbering():
    summary, _ = _synthetic_summary()
    rows = list(si.iter_sheets(summary))
    assert [(k, m) for (k, m, _pl) in rows] == [
        (1, "plywood"), (2, "plywood"), (3, "baltic_birch")]
    # each yields the actual placements for that sheet
    assert rows[0][2][0][0] == "A1"
    assert rows[2][2][0][0] == "W1"


# --------------------------------------------------------------------------- #
#  filenames
# --------------------------------------------------------------------------- #
def test_sheet_image_filename_zero_padded():
    assert si.sheet_image_filename(1, "plywood") == "cut_sheet_01_plywood.png"
    assert si.sheet_image_filename(10, "baltic_birch") == \
        "cut_sheet_10_baltic_birch.png"


# --------------------------------------------------------------------------- #
#  placed_outline reconstruction
# --------------------------------------------------------------------------- #
def test_placed_outline_greedy_reconstructs_position():
    summary, _ = _synthetic_summary()
    pA = summary["parts"][0]
    g = si.placed_outline(pA, ("A1", 10.0, 10.0, 200.0, 300.0))
    x0, y0, x1, y1 = g.bounds
    assert abs(x0 - 10.0) < 1e-6 and abs(y0 - 10.0) < 1e-6
    assert abs((x1 - x0) - 200.0) < 1e-6 and abs((y1 - y0) - 300.0) < 1e-6


def test_placed_outline_true_shape_uses_packer_polygon():
    summary, placed_C = _synthetic_summary()
    pC = summary["parts"][2]
    g = si.placed_outline(pC, ("W1", 20.0, 20.0, 150.0, 600.0, placed_C, 0.0))
    assert g.equals(placed_C)          # verbatim, not reconstructed


def test_placed_outline_greedy_rotated():
    """A greedy placement whose (w,h) is the part's bbox SWAPPED -> 90-deg
    reconstruction (bbox becomes h x w) still lands at (x, y)."""
    p = ex.Part("R", MAT_PLY, _rect(200, 300), layer_kind="back")
    g = si.placed_outline(p, ("R", 5.0, 7.0, 300.0, 200.0))   # swapped bbox
    x0, y0, x1, y1 = g.bounds
    assert abs(x0 - 5.0) < 1e-6 and abs(y0 - 7.0) < 1e-6
    assert abs((x1 - x0) - 300.0) < 1e-6 and abs((y1 - y0) - 200.0) < 1e-6


def test_placed_outline_degenerate_is_loud():
    p = ex.Part("Z", MAT_PLY, Polygon(), layer_kind="back")
    with pytest.raises(ValueError):
        si.placed_outline(p, ("Z", 0.0, 0.0, 0.0, 0.0))


# --------------------------------------------------------------------------- #
#  write_sheet_images — files, count, deterministic names
# --------------------------------------------------------------------------- #
def test_write_sheet_images_one_per_sheet(tmp_path):
    summary, _ = _synthetic_summary()
    out = str(tmp_path / "pkg")
    paths = si.write_sheet_images(summary, out, generated_date="2026-07-17")
    assert len(paths) == si.total_sheet_count(summary) == 3
    names = sorted(os.path.basename(p) for p in paths)
    assert names == ["cut_sheet_01_plywood.png",
                     "cut_sheet_02_plywood.png",
                     "cut_sheet_03_baltic_birch.png"]
    for p in paths:
        assert os.path.isfile(p) and os.path.getsize(p) > 0
    # every PNG lives under out/sheet_images/
    img_dir = os.path.join(out, "sheet_images")
    assert sorted(os.listdir(img_dir)) == names


def test_write_sheet_images_deterministic_filenames(tmp_path):
    summary, _ = _synthetic_summary()
    a = si.write_sheet_images(summary, str(tmp_path / "a"), generated_date="2026-07-17")
    b = si.write_sheet_images(summary, str(tmp_path / "b"), generated_date="2026-07-17")
    assert [os.path.basename(p) for p in a] == [os.path.basename(p) for p in b]


def test_write_sheet_images_unknown_part_is_loud(tmp_path):
    summary, _ = _synthetic_summary()
    # inject a placement referencing a part not in the list
    summary["nesting_sheets"]["plywood"][0].append(("GHOST", 0.0, 0.0, 1.0, 1.0))
    with pytest.raises(ValueError):
        si.write_sheet_images(summary, str(tmp_path / "pkg"),
                              generated_date="2026-07-17")


# --------------------------------------------------------------------------- #
#  runner gate: images must equal the stock-sheet count
# --------------------------------------------------------------------------- #
def _min_good_scan(n_images):
    """A scan dict that passes every OTHER completeness check, with a chosen
    sheet-image count so only the image gate can fail."""
    return {
        "dxf_total": 3, "svg_total": 3,
        "pdf_total": 4, "pdf_has_part_pack": True,
        "manifest_rows": 3,
        "placements": {"materials": {"plywood": {}, "baltic_birch": {}}},
        "placements_error": None,
        "readme_text": "UNITS: MM\ndo NOT add offsets\n",
        "sheet_images_total": n_images,
    }


def test_check_completeness_sheet_images_match():
    scan = _min_good_scan(3)
    errs = mh.check_completeness(scan, 3, ["plywood", "baltic_birch"], n_sheets=3)
    assert errs == []


def test_check_completeness_sheet_images_mismatch_is_flagged():
    scan = _min_good_scan(2)                       # one image short
    errs = mh.check_completeness(scan, 3, ["plywood", "baltic_birch"], n_sheets=3)
    assert any("sheet images 2 != stock sheets 3" in e for e in errs)


def test_check_completeness_sheet_gate_skipped_when_none():
    """n_sheets=None (pure-helper callers) skips the image gate entirely."""
    scan = _min_good_scan(0)
    errs = mh.check_completeness(scan, 3, ["plywood", "baltic_birch"])
    assert not any("sheet images" in e for e in errs)
