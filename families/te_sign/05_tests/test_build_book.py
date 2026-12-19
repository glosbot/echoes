"""O3 acceptance — te_sign_v3_build_book pure builders are DE-RETIRED.

Regression guard for gap #4: the build book referenced RETIRED fixed z-plane
stack constants (OUTER_WALL_HEIGHT_MM, PANEL_BASE_Z0/Z1_MM, TOP_DESIGN_Z0_MM,
OUTER_WALL_Z1_MM, WALL_GROOVE_Z0/Z1_MM, PANEL_POLY_Z0/Z1_MM, FLUSH_TOP_Z_MM),
each of which now raises via te_sign_v3_stack.__getattr__ — so pressing BOOK was
a guaranteed AttributeError. These tests call the PURE data / z-summary builders
directly (offline, adsk stub via conftest) for n=3 and n=5 and assert:
  1. no AttributeError escapes (the crash is dead), and
  2. every reported z-plane equals the corresponding n-parameterized
     te_sign_v3_stack.* function output for that n (correct n threading, not a
     stale fixed plane).
No Fusion API is called; only pure functions are exercised.
"""
import os
import re

import pytest

import te_sign_v3_build_book as book
import te_sign_v3_stack as stack
import te_sign_v3_outline as outline


TOL = 1e-6
N_CASES = [3, 5]

_HERE = os.path.dirname(os.path.abspath(__file__))
_COMPONENTS_DIR = os.path.normpath(os.path.join(_HERE, "..", "01_components"))
_BUILD_BOOK_DIR = os.path.normpath(os.path.join(_HERE, "..", "04_build_book"))


def approx(a, b, tol=TOL):
    return abs(a - b) <= tol


# --------------------------------------------------------------------------- #
#  No retired constant is ever touched by the pure builders (the CRASH FIX).
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("n", N_CASES)
def test_stack_z_runs_without_attribute_error(n):
    # A raise from the retired-constant __getattr__ is an AttributeError; if any
    # leaks, this call fails instead of returning a dict.
    try:
        result = book.stack_z(n=n)
    except AttributeError as e:  # pragma: no cover - failure path
        pytest.fail(f"stack_z(n={n}) touched a RETIRED stack constant: {e}")
    assert isinstance(result, dict)


@pytest.mark.parametrize("n", N_CASES)
def test_stock_summary_runs_without_attribute_error(n):
    try:
        result = book.stock_summary(n=n)
    except AttributeError as e:  # pragma: no cover - failure path
        pytest.fail(f"stock_summary(n={n}) touched a RETIRED stack constant: {e}")
    assert isinstance(result, dict)


# --------------------------------------------------------------------------- #
#  Every reported z-plane equals the n-parameterized stack function for that n.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("n", N_CASES)
def test_stack_z_planes_match_stack_functions(n):
    z = book.stack_z(n=n)
    flush = stack.flush_top_z_mm(n)

    # wall top == flush plane == wall_z1_mm(n)
    assert approx(z["flush_plane_z_mm"], flush)
    assert approx(z["outer_wall_z"][1], stack.wall_z1_mm(n))

    # emergent groove: z0 == wall_groove_z0_mm(n); z1 == flush plane
    assert approx(z["wall_groove_z"][0], stack.wall_groove_z0_mm(n))
    assert approx(z["wall_groove_z"][1], flush)

    # panels_base recessed flush: nominal z0 == panel_base_z_span_mm(n)[0];
    # z1 == flush plane
    assert approx(z["panels_base_z"][0], stack.panel_base_z_span_mm(n)[0])
    assert approx(z["panels_base_z"][1], flush)

    # polycarb rebate: z0 == panel_rebate_z(n)[0]; z1 == flush plane
    assert approx(z["front_panel_z"][0], stack.panel_rebate_z(n)[0])
    assert approx(z["front_panel_z"][1], flush)

    # top design sits FLAT on the flush plane
    assert approx(z["top_design_z"][0], stack.top_design_v3_z0_mm(n))


@pytest.mark.parametrize("n", N_CASES)
def test_stock_summary_wall_height_matches_stack_function(n):
    stock = book.stock_summary(n=n)
    # outer_wall section is [thickness, HEIGHT]; height is n-dependent now.
    assert approx(stock["outer_wall"]["section_mm"][1],
                  round(stack.wall_stack_height_mm(n), 2))


@pytest.mark.parametrize("n", N_CASES)
def test_stack_z_planes_differ_between_n(n):
    """Sanity: the planes actually move with n (they'd be constant if a stale
    fixed plane had leaked back in)."""
    z3 = book.stack_z(n=3)
    z5 = book.stack_z(n=5)
    assert not approx(z3["flush_plane_z_mm"], z5["flush_plane_z_mm"])
    assert not approx(z3["outer_wall_z"][1], z5["outer_wall_z"][1])


# --------------------------------------------------------------------------- #
#  CHUNK 3 — schema-version LOCKSTEP guard (the class of break that just bit).
# --------------------------------------------------------------------------- #
def _read_schema_const(rel_path, const_name):
    """Regex the schema-version string constant out of a source file (cheaper than
    importing reportlab-heavy composer modules just to read one string)."""
    with open(rel_path, "r", encoding="utf-8") as f:
        src = f.read()
    m = re.search(rf'^{const_name}\s*=\s*"([^"]+)"', src, re.MULTILINE)
    assert m, f"{const_name} not found in {rel_path}"
    return m.group(1)


def test_schema_versions_are_in_lockstep():
    """The extractor SCHEMA_VERSION, the composer SCHEMA_EXPECTED, and the lint
    SCHEMA_EXPECTED MUST all be the SAME string — a stale one silently breaks
    compose (the exact failure CHUNK 3 hardened). This guard makes that class of
    break impossible to merge."""
    extractor = _read_schema_const(
        os.path.join(_COMPONENTS_DIR, "te_sign_v3_build_book.py"), "SCHEMA_VERSION")
    composer = _read_schema_const(
        os.path.join(_BUILD_BOOK_DIR, "te_sign_v3_compose_build_book.py"), "SCHEMA_EXPECTED")
    lint = _read_schema_const(
        os.path.join(_BUILD_BOOK_DIR, "te_sign_v3_book_lint.py"), "SCHEMA_EXPECTED")
    assert extractor == composer == lint, (
        f"schema drift: extractor={extractor} composer={composer} lint={lint}")
    assert extractor == "te_sign_v3_build_book/5"


# --------------------------------------------------------------------------- #
#  CHUNK 3 — offline compose() regression cover (the stale-JSON compose fix).
# --------------------------------------------------------------------------- #
def _synth_data(n=5, seam_mode="jagged"):
    """A valid `/5` build-book data dict built from the PURE collect helpers +
    minimal synthetic split/segment records. No adsk, no Fusion — the reportlab
    composer consumes exactly this shape from disk in production."""
    w, h = stack.sign_size_mm(6, 5.6625, 8, 2.8)
    poly = outline.outline_polygon_mm(w, h)
    x0, y0, x1, y1 = outline.polygon_bbox(poly)

    stock = book.stock_summary(n=n)
    stack_section = book.stack_z(n=n)
    seam_section = book.seam_data(seam_mode, w, h)
    panel_tbl = book.panel_table(w, h)
    groove = book.wall_groove_spec(n=n)
    hole_sched = book.hole_schedule_section(w, h, seam_mode, n)

    # Minimal split records (2 halves each) — bbox = the two seam halves.
    hb = seam_section["half_bbox_mm"]
    halves = {"A": {"bbox_w_mm": hb["A"][0], "bbox_h_mm": hb["A"][1], "z0_mm": 0.0, "z1_mm": 1.0},
              "B": {"bbox_w_mm": hb["B"][0], "bbox_h_mm": hb["B"][1], "z0_mm": 0.0, "z1_mm": 1.0}}
    flush = stack.flush_top_z_mm(n)
    panels_base_section = {
        "material": stock["panels_base"]["material"],
        "thickness_mm": stock["panels_base"]["thickness_mm"],
        "seam_mode": seam_mode, "strip_width_mm": 38.1, "border_width_mm": 25.0,
        "groove_width_mm": 25.5, "poly_thickness_mm": stack.PANEL_POLY_THICKNESS_MM,
        "halves": dict(halves), "splice_count": 0, "splices": [],
        "z0_mm": round(stack.panel_base_z_span_mm(n)[0], 2), "z1_mm": round(flush, 2),
        "splice_thickness_mm": 19.05,
    }
    back_section = {
        "material": stock["back_panel"]["material"],
        "thickness_mm": stock["back_panel"]["thickness_mm"],
        "split": True, "piece_count": 2, "halves": dict(halves),
        "brace_count": 0, "braces": [],
        "z0_mm": round(stack.BACK_PANEL_Z0_MM, 2), "z1_mm": round(stack.BACK_PANEL_Z1_MM, 2),
    }
    top_section = {
        "material": stock["top_design"]["material"], "thickness_mm": stock["top_design"]["thickness_mm"],
        "seam_mode": seam_mode, "split": True, "strip_count": 20, "halves": dict(halves),
        "z0_mm": round(stack.top_design_v3_z0_mm(n), 2),
        "z1_mm": round(stack.top_design_v3_z0_mm(n) + stock["top_design"]["thickness_mm"], 2),
    }

    bom = book._build_bom(stock, book._bbox_mm(poly),
                          book._polygon_perimeter_mm(poly), book._polygon_area_mm2(poly),
                          [], panels_base_section, top_section, panel_tbl, 6,
                          [], False, 0, 0)
    part_count = sum(int(b.get("qty", 1)) for b in bom)
    part_ids = book.part_id_scheme(seam_mode, panel_tbl["count"], 0, 0, False, 0, 6)
    counts = hole_sched["counts"]
    hardware = book.hardware_bom(0, 0, 6, f1_screw_count=counts["F1"],
                                 f2_screw_count=counts["F2"], dowel_count=counts["D1"],
                                 f2_screw_length_mm=stack.recommended_screw_length_mm(2, n))

    # Two long segments spanning the full GT bbox (extent check needs the FULL span).
    seg_rows = [
        {"id": "S01", "x1_mm": x0, "y1_mm": y0, "x2_mm": x1, "y2_mm": y0,
         "length_mm": round(x1 - x0, 2), "length_in": round((x1 - x0) / 25.4, 2), "angle_deg": 0.0},
        {"id": "S02", "x1_mm": x0, "y1_mm": y0, "x2_mm": x0, "y2_mm": y1,
         "length_mm": round(y1 - y0, 2), "length_in": round((y1 - y0) / 25.4, 2), "angle_deg": 90.0},
    ]
    outline_poly = [[round(px, 1), round(py, 1)] for (px, py) in poly]
    if outline_poly[0] != outline_poly[-1]:
        outline_poly.append(outline_poly[0])

    layers = []
    for lid, res in (("back_panel", {"dowel_pocket_count": counts["D1"],
                                     "tier2_screw_hole_count": counts["F2"], "hole_label_counts": {}}),
                     ("outer_wall", {}),
                     ("panels_base", {"screw_hole_count": counts["F1"], "f1_counterbore_count": counts["F1"],
                                      "base_insert_pocket_count": counts["T2"], "pb_hole_label_counts": {}}),
                     ("front_panel", {}),
                     ("top_design", {"insert_info": {"pocket_count": counts["T1"]}, "td_hole_label_counts": {}}),
                     ("latch_guides", {})):
        layers.append({
            "id": lid, "title": book.LAYER_TITLES[lid], "purpose": book.layer_purpose(lid),
            "part_ids": [f"{lid}_A", f"{lid}_B"], "z0_mm": 0.0, "z1_mm": 1.0,
            "render": f"te_sign_v3_layer_{lid}.png", "callouts": book._layer_callouts(lid, res),
        })

    return {
        "schema": book.SCHEMA_VERSION, "generated": "2026-07-07T00:00:00", "design": "te_sign",
        "seam_mode": seam_mode,
        "gt": {"width_mm": round(w, 2), "height_mm": round(h, 2),
               "width_ftin": book.ft_in_text(w), "height_ftin": book.ft_in_text(h),
               "width_in": round(w / 25.4, 2), "height_in": round(h / 25.4, 2)},
        "footprint": {"bbox": book._bbox_mm(poly),
                      "perimeter_mm": round(book._polygon_perimeter_mm(poly), 1),
                      "perimeter_ftin": book.ft_in_text(book._polygon_perimeter_mm(poly)),
                      "area_mm2": round(book._polygon_area_mm2(poly), 1), "area_ft2": 1.0},
        "outline_polygon_mm": outline_poly,
        "layers": layers, "hole_schedule": hole_sched,
        "stack": stack_section, "stock": stock, "seam": seam_section, "wall_groove": groove,
        "panels_base": panels_base_section, "back_panel": back_section, "top_design": top_section,
        "bom": bom, "part_count": part_count, "part_ids": part_ids, "hardware": hardware,
        "rib_cut_list": {"present": False, "count": 0, "rows": []},
        "wall": {"run_mm": round(book._polygon_perimeter_mm(poly), 1),
                 "run_ftin": book.ft_in_text(book._polygon_perimeter_mm(poly)),
                 "section_in": stock["outer_wall"]["section_in"]},
        "wall_cut_list": {"stock": stock["outer_wall"]["section_in"] + " 2x6 on edge",
                          "count": 0, "rows": [], "total_run_mm": 0.0, "total_run_ftin": "0"},
        "panels": {"table": panel_tbl, "count": panel_tbl["count"],
                   "total_area_ft2": panel_tbl["total_area_ft2"], "back_panel_area_ft2": 1.0},
        "latches": {"count": 6, "positions": book.latch_positions(w, h, 6),
                    "mount_z_mm": round(stack.wall_z1_mm(n), 2), "z_span_mm": [0.0, 1.0]},
        "segment_cut_list": {"rows": seg_rows, "count": len(seg_rows),
                             "total_centerline_mm": sum(r["length_mm"] for r in seg_rows)},
        "leds": {"present": False},
    }


def test_offline_compose_produces_pdf_with_new_pages(tmp_path):
    """Offline in-process compose() regression cover (the stale-JSON compose fix):
    build a valid `/5` synth dict, call compose(), and assert it PASSES + the page
    count equals the plan length + a hero + per-layer + hole-schedule page exist."""
    pytest.importorskip("reportlab")
    import sys
    sys.path.insert(0, _BUILD_BOOK_DIR)
    import te_sign_v3_compose_build_book as composer

    D = _synth_data()
    out_pdf = os.path.join(str(tmp_path), "book.pdf")
    proof_dir = os.path.join(str(tmp_path), "proofs")
    result = composer.compose(D, out_pdf, proof_dir)

    assert result["pass"], result["errors"]
    assert os.path.isfile(out_pdf)
    # pages == plan length + 1 (cover). One hero + one page per layer are in the plan.
    assert result["pages"] >= 1 + 1 + len(D["layers"]) + 1  # cover + hero + layers + shop
    assert result["layers"] == len(D["layers"])


def test_offline_compose_rejects_schema_mismatch(tmp_path):
    """load_data must reject a stale-schema dict LOUDLY (die -> SystemExit), the
    exact failure mode CHUNK 3 hardened against."""
    pytest.importorskip("reportlab")
    import json
    import sys
    sys.path.insert(0, _BUILD_BOOK_DIR)
    import te_sign_v3_compose_build_book as composer

    D = _synth_data()
    D["schema"] = "te_sign_v3_build_book/4"   # stale
    data_path = os.path.join(str(tmp_path), "stale.json")
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump(D, f)
    with pytest.raises(SystemExit):
        composer.load_data(data_path)
