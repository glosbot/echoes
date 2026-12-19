"""TE Sign v3 — CNC HANDOVER package coverage (2026-07-17 handover, gaps 1-5).

OFFLINE / pure python (shapely + ezdxf + reportlab; conftest wires the adsk stub
+ 01_components, this module also adds 04_cnc). Asserts the shop-handover
hardening added to te_sign_v3_cnc_export:

  1. hardened DXF layer names (CUT_THROUGH / POCKET_D6.35 / DRILL_D<dia>_* /
     REF_NO_CUT) appear in a written DXF, with the REF calibration square.
  2. drills are FULL CIRCLES at the REAL finished diameters (dowel 6.35,
     screw-clearance 7.5, insert 12.7).
  3. per-piece SVG is mm-true (width number == viewBox number, unit "mm") and
     carries a <path> cut outline + the REF square; loud on degenerate geometry.
  4. nesting_placements.json exists, every placement is in-bounds of its sheet,
     and the placed pieces match the built part list.
  5. README carries the UNITS + do-NOT-offset sentence.

The full-package fixture runs export() ONCE (write_pdfs=False for speed, ~9 s)
into a temp dir and the package tests read from it.
"""
import json
import os
import re
import sys

import pytest
from shapely.geometry import Polygon

_HERE = os.path.dirname(os.path.abspath(__file__))
_CNC_DIR = os.path.normpath(os.path.join(_HERE, "..", "04_cnc"))
if _CNC_DIR not in sys.path:
    sys.path.insert(0, _CNC_DIR)

import te_sign_v3_cnc_export as ex          # noqa: E402  (path wired above)

# Placeholder contact text injected for the contact-rendering assertions.
TEST_CONTACT = "Example Contact Line"


def _rect(w, h):
    return Polygon([(0, 0), (w, 0), (w, h), (0, h)])


# --------------------------------------------------------------------------- #
#  Gap 1 — hardened DXF layer names + REF square
# --------------------------------------------------------------------------- #
def test_dxf_hardened_layer_names(tmp_path):
    import ezdxf
    # a holder-like part (has a pocket) carrying every drill kind.
    part = ex.Part("LAYERTEST", ex.MAT_PLY_HOLDER, _rect(400, 300),
                   pocket_poly=_rect(100, 80),
                   drill_marks=[(50, 50, "dowel"), (80, 80, "screw"),
                                (120, 120, "insert"), (160, 160, "screw2"),
                                (200, 200, "insert2")])
    path = ex.write_dxf(part, str(tmp_path))
    doc = ezdxf.readfile(path)
    layers = {l.dxf.name for l in doc.layers}
    assert ex.CUT_LAYER == "CUT_THROUGH" and ex.CUT_LAYER in layers
    assert ex.POCKET_LAYER == "POCKET_D6.35" and ex.POCKET_LAYER in layers
    assert ex.REF_LAYER == "REF_NO_CUT" and ex.REF_LAYER in layers
    # every distinct drill layer present, and each encodes depth in the name.
    for dl in ex.DRILL_LAYERS:
        assert dl in layers, f"missing drill layer {dl}"
        assert dl.endswith("_THRU") or re.search(r"_D[0-9.]+$", dl), dl
    assert "DRILL_D6.35_THRU" in layers      # dowel
    assert "DRILL_D7.5_THRU" in layers       # 1/4-20 screw clearance
    assert "DRILL_D12.7_D12.7" in layers     # insert blind bore


def test_dxf_layer_colors_kept(tmp_path):
    import ezdxf
    part = ex.Part("COLORTEST", ex.MAT_PLY_HOLDER, _rect(300, 200),
                   pocket_poly=_rect(50, 50), drill_marks=[(40, 40, "dowel")])
    doc = ezdxf.readfile(ex.write_dxf(part, str(tmp_path)))
    color = {l.dxf.name: l.dxf.color for l in doc.layers}
    assert color[ex.CUT_LAYER] == 1        # red
    assert color[ex.POCKET_LAYER] == 5     # blue
    assert color["DRILL_D6.35_THRU"] == 3  # green
    assert color[ex.REF_LAYER] == 8        # grey


def test_dxf_has_ref_calibration_square(tmp_path):
    import ezdxf
    part = ex.Part("REFTEST", ex.MAT_BB_WALL, _rect(500, 120))
    doc = ezdxf.readfile(ex.write_dxf(part, str(tmp_path)))
    # find a closed 100x100 LWPOLYLINE on REF_NO_CUT.
    found = False
    for e in doc.modelspace().query("LWPOLYLINE"):
        if e.dxf.layer != ex.REF_LAYER:
            continue
        pts = [(p[0], p[1]) for p in e.get_points()]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if abs((max(xs) - min(xs)) - 100.0) < 1e-6 and abs((max(ys) - min(ys)) - 100.0) < 1e-6:
            found = True
    assert found, "no 100 mm REF_NO_CUT calibration square in the DXF"
    # part-ID text on the REF layer.
    texts = [e.dxf.text for e in doc.modelspace().query("TEXT")
             if e.dxf.layer == ex.REF_LAYER]
    assert "REFTEST" in texts


# --------------------------------------------------------------------------- #
#  Gap 2 — drills as full circles at finished diameter
# --------------------------------------------------------------------------- #
def test_dxf_drills_are_circles_at_finished_diameter(tmp_path):
    import ezdxf
    part = ex.Part("DRILLTEST", ex.MAT_BB_WALL, _rect(400, 400),
                   drill_marks=[(50, 50, "dowel"), (100, 100, "screw"),
                                (150, 150, "insert")])
    doc = ezdxf.readfile(ex.write_dxf(part, str(tmp_path)))
    circles = list(doc.modelspace().query("CIRCLE"))
    assert len(circles) == 3, "one CIRCLE per drill mark expected"
    dias = sorted(round(c.dxf.radius * 2.0, 3) for c in circles)
    assert dias == [6.35, 7.5, 12.7], dias
    # source-of-truth diameters (not invented).
    assert ex.DRILL_SPECS["dowel"]["dia_mm"] == 6.35
    assert ex.DRILL_SPECS["screw"]["dia_mm"] == 7.5
    assert ex.DRILL_SPECS["insert"]["dia_mm"] == 12.7
    assert ex.DRILL_SPECS["insert"]["through"] is False
    assert ex.DRILL_SPECS["dowel"]["through"] is True


def test_write_dxf_loud_on_unknown_kind(tmp_path):
    part = ex.Part("BAD", ex.MAT_PLY_BACK, _rect(100, 100),
                   drill_marks=[(50, 50, "mystery")])
    with pytest.raises(ValueError):
        ex.write_dxf(part, str(tmp_path))


# --------------------------------------------------------------------------- #
#  Gap 3 — per-piece SVG, mm-true
# --------------------------------------------------------------------------- #
def _parse_svg_header(text):
    m_w = re.search(r'width="([0-9.]+)mm"', text)
    m_h = re.search(r'height="([0-9.]+)mm"', text)
    m_vb = re.search(r'viewBox="0 0 ([0-9.]+) ([0-9.]+)"', text)
    assert m_w and m_h and m_vb, "SVG header missing mm width/height/viewBox"
    return (float(m_w.group(1)), float(m_h.group(1)),
            float(m_vb.group(1)), float(m_vb.group(2)))


def test_svg_is_mm_true(tmp_path):
    part = ex.Part("SVGMM", ex.MAT_BB_WALL, _rect(600, 250),
                   drill_marks=[(60, 60, "dowel")])
    path = ex.write_svg(part, str(tmp_path))
    text = open(path, encoding="utf-8").read()
    w, h, vbw, vbh = _parse_svg_header(text)
    # width/height numbers (in mm) == the viewBox numbers -> 1 user unit = 1 mm.
    assert abs(w - vbw) < 1e-6 and abs(h - vbh) < 1e-6
    # a real cut path + the REF square + a drill circle.
    assert "<path" in text and 'class="cut"' in text
    assert 'class="ref-square"' in text
    assert 'width="100"' in text and 'height="100"' in text  # 100 mm REF square
    assert "<circle" in text                                  # drill at finished dia


def test_svg_polycarb_has_no_grain_arrow(tmp_path):
    poly = ex.Part("SVGPC", ex.MAT_POLY, _rect(300, 400))
    wood = ex.Part("SVGWD", ex.MAT_BB_WALL, _rect(300, 400))
    tp = open(ex.write_svg(poly, str(tmp_path)), encoding="utf-8").read()
    tw = open(ex.write_svg(wood, str(tmp_path)), encoding="utf-8").read()
    assert 'class="grain"' not in tp     # polycarb is isotropic — no grain arrow
    assert 'class="grain"' in tw         # wood carries a grain arrow


def test_svg_loud_on_degenerate(tmp_path):
    part = ex.Part("DEGEN", ex.MAT_POLY, _rect(0.5, 0.5))   # area < 1 mm^2
    with pytest.raises(ValueError):
        ex.write_svg(part, str(tmp_path))


# --------------------------------------------------------------------------- #
#  Combined part-pack PDF (quick, synthetic)
# --------------------------------------------------------------------------- #
def test_part_pack_pdf_written(tmp_path):
    parts = [ex.Part("A", ex.MAT_PLY_BACK, _rect(400, 300)),
             ex.Part("B", ex.MAT_BB_WALL, _rect(500, 120),
                     drill_marks=[(50, 50, "dowel")])]
    summary = ex.build_materials_summary(
        parts, {"plywood": [[]], "baltic_birch": [[], []]})
    path = ex.write_part_pack_pdf(parts, str(tmp_path), "custom", summary)
    assert os.path.isfile(path) and os.path.getsize(path) > 1000


# --------------------------------------------------------------------------- #
#  Gaps 4 + 5 — full package: placement JSON + README (export once, module-scope)
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    # Export at the PRODUCTION envelope — the size the handover ships. Every stock
    # sheet is 4x8 now; the wide plywood/birch halves fit only WITH ROTATION, and
    # the oversized GT-SVG default scale would (correctly, P0) not fit 4x8.
    import te_sign_v3_make_handover as mh
    out = str(tmp_path_factory.mktemp("cnc_pkg"))
    ex.CONTACT = TEST_CONTACT
    res = ex.export("custom", out, width_mm=mh.PRODUCTION_SIGN_W_MM,
                    height_mm=mh.PRODUCTION_SIGN_H_MM, write_pdfs=False)  # ~9 s
    return out, res


def test_package_structure(exported):
    out, _res = exported
    for sub in ("dxf", "svg", "nesting"):
        assert os.path.isdir(os.path.join(out, sub)), f"missing {sub}/"
    for f in ("manifest.csv", "README.txt", "nesting_placements.json"):
        assert os.path.isfile(os.path.join(out, f)), f"missing {f}"
    # DXF foldered by material+thickness.
    dxf_subs = os.listdir(os.path.join(out, "dxf"))
    assert any(d.startswith("baltic_birch_") for d in dxf_subs)
    assert any(d.startswith("polycarb_") for d in dxf_subs)


def test_placement_json_in_bounds_and_matches_parts(exported):
    out, res = exported
    doc = json.load(open(os.path.join(out, "nesting_placements.json"),
                         encoding="utf-8"))
    assert doc["units"] == "mm"
    part_ids = {p.part_id for p in res["parts"]}
    placed_ids = {pl["part_id"] for pl in doc["placements"]}
    # every physical piece was placed on some sheet.
    assert placed_ids == part_ids, part_ids ^ placed_ids
    # every placement lies within its material's sheet (small tolerance).
    sheet_mm = {m: info["sheet_mm"] for m, info in doc["materials"].items()}
    for pl in doc["placements"]:
        W, H = sheet_mm[pl["material"]]
        assert pl["x"] >= -0.5 and pl["y"] >= -0.5
        assert pl["x"] + pl["w"] <= W + 0.5, pl
        assert pl["y"] + pl["h"] <= H + 0.5, pl
        assert "rotation_deg" in pl
    # per-material nested structure mirrors the flat list count.
    total = sum(len(sheet) for info in doc["materials"].values()
                for sheet in info["sheets"])
    assert total == len(doc["placements"])
    # Baltic birch is present (required coverage) with its 4x8 sheet.
    assert doc["materials"]["baltic_birch"]["sheet_mm"] == [1219.2, 2438.4]


def test_readme_units_and_no_offset(exported):
    out, _res = exported
    text = open(os.path.join(out, "README.txt"), encoding="utf-8").read()
    assert "UNITS: MM" in text
    assert "apply your own cutter compensation, do NOT add offsets" in text
    assert "Verify the 100 mm REF_NO_CUT square on import." in text
    assert TEST_CONTACT in text


# --------------------------------------------------------------------------- #
#  4x8-only stock: single stock size, dual units, all fit
# --------------------------------------------------------------------------- #
def test_exporter_stock_is_all_4x8():
    """Every material's stock constant is the ONE 4x8 sheet, and every MAT_* sheet
    name carries BOTH units (ft + mm) with no '5x10' left."""
    assert ex.SHEET_4X8_MM == (1219.2, 2438.4)
    assert ex.PLYWOOD_SHEET_MM == (1219.2, 2438.4)
    assert ex.BB_SHEET_MM == (1219.2, 2438.4)
    # polycarb keeps its panels source (48*25.4 float) — same 4x8 to float noise.
    assert ex.POLYCARB_SHEET_MM[0] == pytest.approx(1219.2)
    assert ex.POLYCARB_SHEET_MM[1] == pytest.approx(2438.4)
    for sm in (ex.PLYWOOD_SHEET_MM, ex.BB_SHEET_MM, ex.POLYCARB_SHEET_MM):
        assert ex.sheet_dual_label(sm) == "4x8 ft (1219.2 x 2438.4 mm)"
    for mat in (ex.MAT_PLY_BACK, ex.MAT_PLY_HOLDER, ex.MAT_PLY_TOP,
                ex.MAT_POLY, ex.MAT_BB_WALL):
        sheet_name = mat[3]
        assert "5x10" not in sheet_name, sheet_name
        assert "4x8 ft (1219.2 x 2438.4 mm)" in sheet_name, sheet_name


def test_every_part_footprint_fits_4x8(exported):
    """P0: every physical part's PLACED footprint sits inside a 1219.2x2438.4 mm
    sheet (the packer rotates the six wide halves to fit the short side)."""
    out, res = exported
    SW, SH = 1219.2, 2438.4
    doc = json.load(open(os.path.join(out, "nesting_placements.json"),
                         encoding="utf-8"))
    # every material nests on the ONE 4x8 stock sheet.
    for material, info in doc["materials"].items():
        assert info["sheet_mm"] == [SW, SH], (material, info["sheet_mm"])
    # every placed footprint fits within the 4x8 sheet (rotation already applied).
    for pl in doc["placements"]:
        assert pl["x"] >= -0.5 and pl["y"] >= -0.5, pl
        assert pl["x"] + pl["w"] <= SW + 0.5, pl
        assert pl["y"] + pl["h"] <= SH + 0.5, pl
    # the six widest halves fit NEITHER axis unrotated -> they must have a real
    # (non-axis) rotation in the shipped placement (proves the min-width fallback).
    wide = {"BP_A", "BP_B", "panels_base_A", "panels_base_B",
            "top_design_A", "top_design_B"}
    by_part = {p.part_id: p for p in res["parts"]}
    for pid in wide:
        assert pid in by_part, pid
        w, h = by_part[pid].bbox_wh
        fits_unrotated = ((w <= SW + 1e-6 and h <= SH + 1e-6) or
                          (w <= SH + 1e-6 and h <= SW + 1e-6))
        assert not fits_unrotated, (pid, w, h)  # genuinely needs rotation
    placed_wide = {pl["part_id"] for pl in doc["placements"]} & wide
    assert placed_wide == wide


def test_no_5x10_in_generated_readme(exported):
    """No '5x10' / 5x10-mm dims survive in the generated README, and the dual-unit
    4x8 sheet label is present in the material schedule."""
    out, _res = exported
    text = open(os.path.join(out, "README.txt"), encoding="utf-8").read()
    assert "5x10" not in text
    assert "1524" not in text and "3048" not in text
    assert "4x8 ft (1219.2 x 2438.4 mm)" in text
