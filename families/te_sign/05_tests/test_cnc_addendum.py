"""TE Sign v3 — build-book ADDENDUM coverage (2026-07-20; single-page split 2026-07-22;
1" margin / 0.5" gap / 2-sheet nest 2026-07-22).

OFFLINE / pure python (shapely + ezdxf + reportlab; conftest wires the adsk stub +
01_components + driver/ops, this module also adds 04_cnc). Asserts the numbered
machining exports (te_sign_v3_cnc_addendum) that imported into VCarve Pro.
Current cut set:

  * registry integrity (10 ordered entries; wall page count DERIVED from the
    golden nest, ids/slugs/kinds/export_enabled).
  * NEW LED-only back-panel sheets 01/02 ("no fastener no dowels"): the half
    PROFILE as ONE closed CUT_THROUGH_OUTER loop (windowless — asserted) + the
    LED dip circles on POCKET_D1.5_LED (ACI 5, Ø6.35 = r3.175, pocket 1.5 mm)
    and NOTHING else — ZERO dowel pockets, ZERO F2 clearance holes, ZERO DRILL
    layers (tripwired). LED xy == the GT single source (load_led_positions_mm)
    routed per half; counts DERIVED (currently 40 A / 34 B) and A+B == loaded.
  * WALL cut sheets: 24 boards = G1-G6 x L1-L4 — the index-4 seam ribbons (all
    layers) AND the L5 lip layer are EXCLUDED (latest-wins 2026-07-29; the
    interim "keep the seams" is reversed); ZERO circles. 24 boards do NOT fit
    one 4x8 under the wood contract (1" margin / 0.5" gap / 5 mm grid,
    deterministic packer) -> 2 sheets (17 + 7), golden-gated.
  * per-side LED wiring maps in Assembly/ (led_path_side_A/B) drawn from THE DESIGNER'S
    STRING PLAN in the GT (leds.string_plan/string_order, installed 2026-07-29):
    dots numbered 1..N in GLOBAL wiring order (40 A / 34 B), solid in-panel runs
    that ARE the per_panel strands (forward or reversed per the plan), dashed
    jumps with mm labels (6 A / 3 B) exactly per string_plan.jumps, ENTRY/TERM
    markers, P-id labels shared with the polycarb maps; a broken plan HARD-FAILS.
  * every circle center strictly inside its half; DXF opens clean (R2000,
    $INSUNITS=4); NO TEXT entities in any cut DXF; 22 files produced (7 DXF +
    15 PDF across Cuts/ + Assembly/); every PDF is exactly ONE page.
  * 03 back braces (export-disabled): exactly 4 closed CUT_THROUGH loops.

The build fixture runs build_addendums / export ONCE and the tests read from it.
"""
import os
import sys

import pytest
from shapely.geometry import Point

_HERE = os.path.dirname(os.path.abspath(__file__))
_CNC_DIR = os.path.normpath(os.path.join(_HERE, "..", "04_cnc"))
if _CNC_DIR not in sys.path:
    sys.path.insert(0, _CNC_DIR)

_PACKED_GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "te_sign_v3_polycarb_packed_golden.json")
if not os.path.isfile(_PACKED_GOLDEN):
    # The CNC addendum refuses to import without this pinned fixture (a loud, deliberate error). The
    # hand-packed polycarbonate arrangement it records is not in this repository, so the whole module
    # is skipped with the reason shown, instead of failing collection.
    pytest.skip("needs 05_tests/te_sign_v3_polycarb_packed_golden.json (hand-packed polycarbonate nest, "
                "not shipped): CNC addendum tests skipped", allow_module_level=True)

import te_sign_v3_cnc_addendum as ad          # noqa: E402  (path wired above)
import te_sign_v3_cnc_export as ex            # noqa: E402
import te_sign_v3_back_panel as back_panel    # noqa: E402


# --------------------------------------------------------------------------- #
#  Shared build fixtures (built once)
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def built():
    addendums, meta = ad.build_addendums()
    return addendums, meta


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    out = tmp_path_factory.mktemp("cnc_addendums")
    addendums, meta, files = ad.export(str(out), write_pdfs=True)
    return out, addendums, meta, files


def _by_num(addendums):
    return {a.num: a for a in addendums}


# export tree: everything the default export writes lands in
# Cuts/ (VCarve DXFs + their PDFs) or Assembly/ (labeled reference maps).
def _cuts(out, name):
    return os.path.join(str(out), "Cuts", name)


def _asm(out, name):
    return os.path.join(str(out), "Assembly", name)


@pytest.fixture(scope="module")
def offset_dxfs(built, tmp_path_factory):
    """DXFs of the EXPORT-DISABLED registry pages (braces 03, panels_base 06/07),
    written via ad.write_dxf into a temp dir — the pages stay in code 'for later'
    and the writer path for them must keep working even though
    the default export skips them. (BP 01/02 left this set 2026-07-29: re-enabled
    as the NEW LED-only cut sheets, read from Cuts/ like every live page.)"""
    out = tmp_path_factory.mktemp("disabled_pages")
    addendums, _meta = built
    paths = {}
    for a in addendums:
        if not a.export_enabled:
            paths[a.slug] = ad.write_dxf(a, str(out))
    return paths


# --------------------------------------------------------------------------- #
#  Registry integrity — 3 ordered entries
# --------------------------------------------------------------------------- #
def test_registry_ten_ordered_entries():
    # 3 fixed pages + 2 walls_sheet (num 4-5) + 5 nested lid/polycarb sheets
    # (num 6-10: PB_A, PB_B, TD_A, TD_B, polycarb_packed — ONE packed polycarb
    # sheet since 2026-07-29, pinned hand-packed arrangement). Counts DERIVED from the
    # committed goldens, never hardcoded.
    assert ad.WALL_SHEET_COUNT == 2
    assert len(ad.REGISTRY) == 10
    assert [e["num"] for e in ad.REGISTRY] == list(range(1, 11))
    assert [e["slug"] for e in ad.REGISTRY] == [
        "backpanel_A", "backpanel_B", "back_braces_profile",
        "walls_sheet_1", "walls_sheet_2",
        "panels_base_A", "panels_base_B", "top_design_A", "top_design_B",
        "polycarb_hand_packed"]
    assert [e["half"] for e in ad.REGISTRY] == ["A", "B"] + [None] * 8
    assert [e["kind"] for e in ad.REGISTRY] == [
        "front", "front", "braces_profile",
        "walls_sheet", "walls_sheet",
        "nested_sheet", "nested_sheet", "nested_sheet", "nested_sheet",
        "nested_sheet"]
    # Rule: BP 01/02 are RE-ENABLED as the NEW LED-only cut sheets
    # (no fasteners, no dowels); braces (already cut) and panels_base (not cut
    # now) stay EXPORT-DISABLED; walls + top_design + the packed polycarb sheet
    # complete the current cut set.
    assert [e["export_enabled"] for e in ad.REGISTRY] == [
        True, True, False,            # 01/02 LED-only BP sheets, 03 braces
        True, True,                   # 04/05 walls sheets
        False, False,                 # 06/07 panels_base
        True, True, True]             # 08/09 top_design, 10 polycarb_packed


def test_lid_registry_nest_and_sheet_tags():
    lid = [e for e in ad.REGISTRY if e["kind"] == "nested_sheet"]
    assert len(lid) == 5
    assert [e["num"] for e in lid] == [6, 7, 8, 9, 10]
    assert [e["nest"] for e in lid] == ["pb", "pb", "td", "td", "polycarb"]
    assert [e["sheet_index"] for e in lid] == [1, 2, 1, 2, 1]


def test_addendum_filenames(built):
    addendums, _ = built
    stems = [a.stem for a in addendums]
    # Rule: "addendum" is gone from every filename; wall sheets are
    # named by sheet; the page numbers 08-11 are pinned stable identifiers.
    assert stems == [
        "TE_Sign_v3_01_backpanel_A",
        "TE_Sign_v3_02_backpanel_B",
        "TE_Sign_v3_03_back_braces_profile",
        "TE_Sign_v3_walls_sheet1",
        "TE_Sign_v3_walls_sheet2",
        "TE_Sign_v3_06_panels_base_A",
        "TE_Sign_v3_07_panels_base_B",
        "TE_Sign_v3_08_top_design_A",
        "TE_Sign_v3_09_top_design_B",
        "TE_Sign_v3_10_polycarb_hand_packed"]
    for a in addendums:
        assert a.dxf_filename.endswith(".dxf")
        assert a.pdf_filename.endswith(".pdf")


# --------------------------------------------------------------------------- #
#  LED-only back-panel pages (01/02), no fasteners and no dowels:
#  circles = LED dip pockets ONLY (POCKET_D1.5_LED), plus ONE closed
#  CUT_THROUGH_OUTER profile loop = the windowless seam half. The dowel pockets
#  and F2 clearance holes of the old (already-cut) fronts are GONE — tripwired.
# --------------------------------------------------------------------------- #
def test_front_pages_led_only_circle_counts(built):
    addendums, meta = built
    by = _by_num(addendums)
    for num, side in ((1, "A"), (2, "B")):
        page = by[num]
        led = [c for c in page.circles if c[3] == ad.POCKET_LED_LAYER]
        # LED count == the DERIVED per-half routed count in the meta dict
        assert len(led) == meta["counts"]["led_" + side]
        # TRIPWIRE: the page carries the LED family and NOTHING else — zero
        # dowel pockets, zero F2 clearance holes, zero circles on ANY other layer.
        assert len(page.circles) == len(led)
        assert [c for c in page.circles if c[3] != ad.POCKET_LED_LAYER] == []
        assert [c for c in page.circles if c[3] == ad.DOWEL_LAYER] == []
        assert [c for c in page.circles if c[3] == ad.DRILL_FAST_LAYER] == []
    # the dowel/F2 DESIGN TRUTH is still validated at build time (structural
    # counts live on in the meta dict even though nothing is emitted).
    for side in ("A", "B"):
        assert meta["counts"]["dowel_" + side] == 12
        assert meta["counts"]["fast_" + side] == 4


def test_front_pages_led_xy_gt_identity(built):
    # LED xy on the cut sheets == the GT single source (load_led_positions_mm)
    # routed per half — coordinate IDENTITY, not just counts. The current GT
    # routing pins 40 A / 34 B (by design for these sheets; a GT re-plan
    # re-derives both sides and the total stays == loaded).
    addendums, meta = built
    by = _by_num(addendums)
    halves = meta["halves"]
    gt = [(float(x), float(y)) for (x, y) in back_panel.load_led_positions_mm()]
    routed = {"A": [], "B": []}
    for (x, y) in gt:
        side = "A" if halves["A"].buffer(1e-6).contains(Point(x, y)) else "B"
        routed[side].append((round(x, 6), round(y, 6)))
    assert len(routed["A"]) == 40 and len(routed["B"]) == 34
    for num, side in ((1, "A"), (2, "B")):
        got = sorted((round(cx, 6), round(cy, 6))
                     for (cx, cy, _r, layer, _a) in by[num].circles
                     if layer == ad.POCKET_LED_LAYER)
        assert got == sorted(routed[side]), \
            f"BP_{side} LED xy differ from the GT single source"


def test_led_counts_match_routed_and_total(built):
    addendums, meta = built
    by = _by_num(addendums)
    led_total = len(back_panel.load_led_positions_mm())
    led_a = len([c for c in by[1].circles if c[3] == ad.POCKET_LED_LAYER])
    led_b = len([c for c in by[2].circles if c[3] == ad.POCKET_LED_LAYER])
    assert led_a == meta["counts"]["led_A"]
    assert led_b == meta["counts"]["led_B"]
    # A + B == total loaded (no drop / no duplicate); DERIVED from the GT JSON
    assert led_a + led_b == led_total
    assert led_total == meta["led_total"]
    assert led_a > 0 and led_b > 0


def test_front_pages_radii_layers_aci(built):
    addendums, _ = built
    by = _by_num(addendums)
    led_r = float(back_panel.TeSignV3BackPanel.get_defaults()["led_dip_diameter_mm"]) / 2.0
    assert round(led_r, 6) == 3.175
    for num in (1, 2):
        page = by[num]
        led = [c for c in page.circles if c[3] == ad.POCKET_LED_LAYER]
        assert led and len(led) == len(page.circles)     # LED-only page
        assert {round(r, 6) for (_x, _y, r, _l, _a) in led} == {round(led_r, 6)}
        for (_x, _y, _r, layer, aci) in led:
            # the layer names the OPERATION + depth + family: one VCarve
            # selection == one Pocket toolpath @ 1.5 mm (NOT a drill layer).
            assert layer == "POCKET_D1.5_LED" and aci == 5


def test_layer_name_constants(built):
    assert ad.POCKET_LED_LAYER == "POCKET_D1.5_LED" and ad.POCKET_LED_ACI == 5
    assert ad.DRILL_FAST_LAYER == "DRILL_D7.5_THRU" and ad.DRILL_FAST_ACI == 3
    assert ad.CUT_LAYER == "CUT_THROUGH" and ad.CUT_ACI == 1
    assert ad.CUT_OUTER_LAYER == "CUT_THROUGH_OUTER" and ad.CUT_OUTER_ACI == 1


# --------------------------------------------------------------------------- #
#  Dowel blind depth encoded in the layer name — component-derived, not hardcoded
# --------------------------------------------------------------------------- #
def test_dowel_depth_layer_name(built):
    _, meta = built
    comp_depth = ex.dowels.dowel_pocket_depth_mm()
    assert round(meta["dowel_pocket_depth_mm"], 6) == round(comp_depth, 6)
    expect_layer = f"DRILL_D{ex._fmt_dim(ex.dowels.DOWEL_DIAMETER_MM)}" \
                   f"_D{ex._fmt_dim(comp_depth)}"
    assert ad.DOWEL_LAYER == expect_layer


# --------------------------------------------------------------------------- #
#  "No fastener no dowels" TRIPWIRE — the F2/dowel design truth stays validated
#  at build time (exporter agreement on counts), but ZERO of those circles may
#  ever reach the LED-only back-panel pages again.
# --------------------------------------------------------------------------- #
def test_front_pages_zero_non_led_circles_tripwire(built):
    addendums, meta = built
    by = _by_num(addendums)
    fp = ex._Footprints(meta["width_mm"], meta["height_mm"])
    seam = ex.seams.get_seam_polyline(meta["seam_mode"],
                                      sign_wh_mm=(meta["width_mm"], meta["height_mm"]))
    halves = ex._split_sil_by_seam(fp, seam)
    n = ex.stack._validate_wall_layer_count(
        ex._resolve_wall_layer_count(fp, seam, halves))
    base = ex._base_fastener_marks(fp, seam, n)
    for num, side in ((1, "A"), (2, "B")):
        hp = halves[side].buffer(1e-6)
        # the exporter path still derives 4 F2 marks per half (design truth)...
        expect = [(x, y) for (x, y) in base["screw2"] if hp.contains(Point(x, y))]
        assert len(expect) == 4 == meta["counts"]["fast_" + side]
        # ...but the LED-only page emits NONE of them, and no dowels either.
        layers_on_page = {layer for (_x, _y, _r, layer, _a) in by[num].circles}
        assert layers_on_page == {ad.POCKET_LED_LAYER}
        assert not any(layer.startswith("DRILL_") for layer in layers_on_page)


# --------------------------------------------------------------------------- #
#  Centers strictly inside their half
# --------------------------------------------------------------------------- #
def test_centers_strictly_inside_half(built):
    addendums, meta = built
    halves = meta["halves"]
    for a in addendums:
        if not a.circles:
            continue                        # 03 braces_profile carries no circles
        hp = halves[a.half]
        for (cx, cy, _r, _l, _a) in a.circles:
            assert hp.contains(Point(cx, cy)), \
                f"addendum {a.num} center ({cx},{cy}) not strictly inside half {a.half}"


# --------------------------------------------------------------------------- #
#  Profile — exactly one closed CUT_THROUGH loop matching the seam-half outline
# --------------------------------------------------------------------------- #
def test_profile_matches_half_outline(built):
    addendums, meta = built
    by = _by_num(addendums)
    halves = meta["halves"]
    for num, side in ((1, "A"), (2, "B")):
        prof = by[num].profile
        assert prof is not None
        assert prof.geom_type == "Polygon" and prof.is_valid
        assert not list(prof.interiors)          # one closed loop, no holes
        assert prof.equals(halves[side])         # IS the seam-half outline


# --------------------------------------------------------------------------- #
#  DXF read-back — R2000, $INSUNITS=4, NO TEXT
# --------------------------------------------------------------------------- #
def test_dxf_readback_clean_and_no_text(exported, offset_dxfs):
    import ezdxf
    out, addendums, _meta, _files = exported
    for a in addendums:
        path = (_cuts(out, a.dxf_filename) if a.export_enabled
                else offset_dxfs[a.slug])
        doc = ezdxf.readfile(path)
        assert doc.dxfversion == "AC1015"            # R2000
        assert doc.header.get("$INSUNITS") == 4      # mm
        msp = doc.modelspace()
        # NO TEXT entities of any kind (the simplicity rule).
        for e in msp:
            assert e.dxftype() not in ("TEXT", "MTEXT", "ATTRIB", "ATTDEF"), \
                f"{a.dxf_filename} contains a {e.dxftype()} entity"


def test_dxf_front_pages_loop_plus_led_circles_only(exported):
    # The NEW LED-only BP sheets ship in Cuts/ (export re-ENABLED 2026-07-29):
    # ONE closed CUT_THROUGH_OUTER release loop + the LED dip circles on
    # POCKET_D1.5_LED — and NOTHING else (dowels/F2 tripwired out).
    import ezdxf
    out, addendums, _meta, _files = exported
    by = _by_num(addendums)
    for num, side in ((1, "A"), (2, "B")):
        a = by[num]
        doc = ezdxf.readfile(_cuts(out, a.dxf_filename))
        msp = doc.modelspace()
        polylines = [e for e in msp if e.dxftype() == "LWPOLYLINE"]
        circles = [e for e in msp if e.dxftype() == "CIRCLE"]
        # exactly ONE closed CUT_THROUGH_OUTER loop (windowless half profile)
        assert len(polylines) == 1
        pl = polylines[0]
        assert pl.dxf.layer == "CUT_THROUGH_OUTER"
        assert pl.closed is True
        # circles: the LED dip pockets ONLY, all of them, at the finished Ø6.35.
        led = [e for e in circles if e.dxf.layer == "POCKET_D1.5_LED"]
        assert len(led) == len(circles) == len(a.circles)
        assert {round(e.dxf.radius, 6) for e in led} == {3.175}
        # only LWPOLYLINE + CIRCLE on the page
        assert set(e.dxftype() for e in msp) == {"LWPOLYLINE", "CIRCLE"}
        layers = {l.dxf.name: l.dxf.color for l in doc.layers}
        assert layers["CUT_THROUGH_OUTER"] == 1
        assert layers["POCKET_D1.5_LED"] == 5
        # TRIPWIRE: zero drill layers, zero dowel layer, no bare POCKET_D1.5,
        # no unsplit CUT_THROUGH — the no-fasteners / no-dowels rule holds in the file.
        assert not any(n.startswith("DRILL_") for n in layers)
        assert ad.DOWEL_LAYER not in layers
        assert "POCKET_D1.5" not in layers
        assert "CUT_THROUGH" not in layers


# --------------------------------------------------------------------------- #
#  The export TREE (restructure; BP re-enable + seam drop + LED
#  path maps 2026-07-29) — 22 files, two folders:
#    Cuts/     7 DXF (01/02 LED-only backpanels + walls_sheet1/2 + 08/09
#              top_design + 10 polycarb_packed)
#              9 PDF (01/02 1:1 backpanel PDFs + walls sheet1/2 CLEAN+LABELED +
#              the 3 nested-sheet 1:1 PDFs)
#    Assembly/ 6 PDF (walls_map_placements + polycarb placement + 2 polycarb
#              side maps + 2 LED wiring path maps)
#  Braces 03 and panels_base 06/07 are EXPORT-DISABLED (kept in code for later);
#  cover/seats/seams/step/xref wall pages are RETIRED. (Tests export to a temp
#  dir, so nothing kept in a real Cuts/ folder ever appears here.)
# --------------------------------------------------------------------------- #
def _expected_cuts_dxf_names():
    return [
        "TE_Sign_v3_01_backpanel_A.dxf",
        "TE_Sign_v3_02_backpanel_B.dxf",
        "TE_Sign_v3_walls_sheet1.dxf",
        "TE_Sign_v3_walls_sheet2.dxf",
        "TE_Sign_v3_08_top_design_A.dxf",
        "TE_Sign_v3_09_top_design_B.dxf",
        "TE_Sign_v3_10_polycarb_hand_packed.dxf"]


def _expected_cuts_pdf_names():
    sheets = range(1, ad.WALL_SHEET_COUNT + 1)
    return (
        ["TE_Sign_v3_01_backpanel_A.pdf",
         "TE_Sign_v3_02_backpanel_B.pdf"]
        + [ad.walls_sheet_clean_pdf_filename(n) for n in sheets]
        + [ad.walls_sheet_labeled_pdf_filename(n) for n in sheets]
        + ["TE_Sign_v3_08_top_design_A.pdf",
           "TE_Sign_v3_09_top_design_B.pdf",
           "TE_Sign_v3_10_polycarb_hand_packed.pdf"])


def _expected_assembly_pdf_names():
    return [
        ad.WALLS_MAP_PLACEMENTS_PDF_FILENAME,
        ad.POLYCARB_PLACEMENT_PDF_FILENAME,
        ad.polycarb_assembly_map_pdf_filename("A"),
        ad.polycarb_assembly_map_pdf_filename("B"),
        ad.led_path_pdf_filename("A"),
        ad.led_path_pdf_filename("B")]


def test_files_produced(exported):
    out, addendums, _meta, files = exported
    assert len(files) == 22
    for f in files:
        assert os.path.isfile(f) and os.path.getsize(f) > 0
    dxfs = sorted(f for f in files if f.endswith(".dxf"))
    pdfs = sorted(f for f in files if f.endswith(".pdf"))
    assert len(dxfs) == 7 and len(pdfs) == 15
    # every expected file present exactly once, in its folder.
    for nm in _expected_cuts_dxf_names() + _expected_cuts_pdf_names():
        assert sum(1 for f in files if f.endswith(nm)) == 1, f"{nm} not produced once"
        assert os.path.isfile(_cuts(out, nm))
    for nm in _expected_assembly_pdf_names():
        assert sum(1 for f in files if f.endswith(nm)) == 1, f"{nm} not produced once"
        assert os.path.isfile(_asm(out, nm))
    # the EXPORT-DISABLED pages are NOT written anywhere in the tree, and no file
    # carries the retired "addendum" naming.
    for sub in ("Cuts", "Assembly"):
        listing = os.listdir(os.path.join(str(out), sub))
        assert not any("addendum" in nm for nm in listing)
        assert not any("panels_base" in nm for nm in listing)
        assert not any("BP_" in nm for nm in listing)     # old BP_A_front naming
        assert not any("braces" in nm for nm in listing)
    # the tree is EXACTLY the expected set (nothing extra lingers).
    assert sorted(os.listdir(os.path.join(str(out), "Cuts"))) == sorted(
        _expected_cuts_dxf_names() + _expected_cuts_pdf_names())
    assert sorted(os.listdir(os.path.join(str(out), "Assembly"))) == sorted(
        _expected_assembly_pdf_names())
    # retired wall pages are gone from the export set.
    retired = ([ad.WALLS_COVER_PDF_FILENAME, ad.WALLS_MAP_SEATS_PDF_FILENAME,
                ad.WALLS_MAP_SEAMS_PDF_FILENAME, ad.WALLS_XREF_PDF_FILENAME]
               + [ad.walls_step_pdf_filename(L) for L in range(1, 6)]
               + list(ad.WALLS_STALE_PDF_FILENAMES))
    for nm in retired:
        assert not any(f.endswith(nm) for f in files)


def test_cli_pass_line(tmp_path):
    import io
    import contextlib
    import json as _json
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = ad.main(["--out", str(tmp_path)])
    assert rc == 0
    line = [l for l in buf.getvalue().splitlines() if l.startswith("ADDENDUM:")][-1]
    payload = _json.loads(line[len("ADDENDUM:"):])
    assert payload["pass"] is True
    assert payload["errors"] == []
    assert payload["counts"]["fast_A"] == 4 and payload["counts"]["fast_B"] == 4
    assert payload["counts"]["led_A"] > 0 and payload["counts"]["led_B"] > 0
    assert payload["counts"]["dowel_A"] == 12 and payload["counts"]["dowel_B"] == 12
    assert payload["counts"]["brace"] == 4
    # rear counterbores are DROPPED — no cb_* counts anywhere
    assert "cb_A" not in payload["counts"] and "cb_B" not in payload["counts"]
    # the export tree: 7 DXF + 15 PDF = 22 files (Cuts/ + Assembly/; polycarb on
    # ONE packed sheet + the 2 LED path maps since 2026-07-29).
    assert len(payload["files"]) == 22
    # wall cut set: 24 boards (index-4 seam ribbons AND the L5
    # lip layer excluded), ZERO drill circles of any kind.
    assert payload["counts"]["wall_board_total"] == 24
    assert payload["counts"]["wall_dowel"] == 0
    assert payload["counts"]["wall_screw2"] == 0
    assert payload["counts"]["wall_circle_total"] == 0
    assert payload["counts"]["wall_relief_total"] > 0
    # lid + polycarb (pages 06+): 2 PB sheets (6 splices, ZERO F1 — hand-drilled
    # since 2026-07-26), 2 TD sheets, 2 polycarb sheets, 11 polycarb pieces == the
    # GT panel count.
    assert payload["counts"]["pb_sheets"] == 2
    assert payload["counts"]["td_sheets"] == 2
    assert payload["counts"]["polycarb_sheets"] == 1
    assert payload["counts"]["pb_f1"] == 0
    assert payload["counts"]["pb_splice"] == 6
    assert payload["counts"]["polycarb_pieces"] == 11


# --------------------------------------------------------------------------- #
#  03 Back braces — exactly 4 closed CUT_THROUGH loops, nothing else
# --------------------------------------------------------------------------- #
def test_braces_four_closed_loops(built):
    addendums, meta = built
    by = _by_num(addendums)
    page = by[3]
    assert page.half is None
    assert page.profile is None            # no single CUT profile
    assert not page.circles                # no circles
    assert len(page.loops) == ex.BACK_BRACE_COUNT == 4
    for (poly, layer, aci) in page.loops:
        assert layer == "CUT_THROUGH" and aci == 1
        assert poly.geom_type == "Polygon" and poly.is_valid
        assert not poly.is_empty and poly.area > 1.0
        assert not list(poly.interiors)


def test_braces_dxf_four_loops_only(built, offset_dxfs):
    # braces page 03 is EXPORT-DISABLED (already cut) — writer checked via the
    # temp-dir fixture, kept working for later.
    import ezdxf
    addendums, _meta = built
    by = _by_num(addendums)
    doc = ezdxf.readfile(offset_dxfs[by[3].slug])
    msp = doc.modelspace()
    polylines = [e for e in msp if e.dxftype() == "LWPOLYLINE"]
    assert len(polylines) == 4
    assert set(e.dxftype() for e in msp) == {"LWPOLYLINE"}   # nothing else
    for e in polylines:
        assert e.dxf.layer == "CUT_THROUGH"
        assert e.closed is True
    layers = {l.dxf.name: l.dxf.color for l in doc.layers}
    assert layers["CUT_THROUGH"] == 1


# --------------------------------------------------------------------------- #
#  Zero TEXT entities across ALL three DXFs (the simplicity rule holds)
# --------------------------------------------------------------------------- #
def test_no_text_entities_anywhere(exported, offset_dxfs):
    import ezdxf
    out, addendums, _meta, _files = exported
    assert len(addendums) == 10
    for a in addendums:
        path = (_cuts(out, a.dxf_filename) if a.export_enabled
                else offset_dxfs[a.slug])
        doc = ezdxf.readfile(path)
        for e in doc.modelspace():
            assert e.dxftype() not in ("TEXT", "MTEXT", "ATTRIB", "ATTDEF"), \
                f"{a.dxf_filename} contains a {e.dxftype()} entity"


# --------------------------------------------------------------------------- #
#  04/05 Wall cut sheets — nested boards, sheet frame, corner relief.
# --------------------------------------------------------------------------- #
def _wall_pages(addendums):
    return [a for a in addendums if a.kind == "walls_sheet"]


def test_wall_pages_boards_sheet_frame(built):
    addendums, meta = built
    wp = _wall_pages(addendums)
    assert len(wp) == 2
    # sheet frame: page bbox origin is the sheet bottom-left (0, 0), size == 4x8.
    sw, sh = ad.BB_SHEET_MM
    for a in wp:
        assert a.profile is None and not a.circles and not a.loops
        assert a.page_bbox == (0.0, 0.0, float(sw), float(sh))
        assert a.boards
    by_sheet = {a.sheet_index: a for a in wp}
    # Cut set: 24 boards = G1-G6 x L1-L4 (index-4 seam ribbons and L5 lip boards
    # excluded). The long diagonal ribbons do NOT fit ONE 4x8 under the wood
    # contract (1" margin + 0.5" gap, deterministic packer) -> 17 + 7 on 2 sheets.
    assert len(by_sheet[1].boards) == 17
    assert len(by_sheet[2].boards) == 7
    assert meta["walls"]["board_total"] == 24


def test_wall_cut_set_exclusions(built):
    # (latest wins — the interim "keep the seams" is REVERSED):
    # the SEAM RIBBONS (index-4 pieces, ALL their layers) and the L5 lip layer
    # are excluded; the cut set is exactly G1-G6 x L1-L4 = 24 boards.
    addendums, meta = built
    nested = [b["part_id"] for a in _wall_pages(addendums) for b in a.boards]
    assert sorted(nested) == sorted(f"wall_L{L}_G{g}"
                                    for L in (1, 2, 3, 4) for g in range(1, 7))
    # zero seam boards, zero L5 boards; the L4 SEAT layer of every perimeter
    # stack IS cut (dropping it would leave 3-high walls — physically wrong).
    assert not any(ad._parse_wall_part_id(pid)[1].startswith("seam_")
                   for pid in nested)
    assert all(ad._parse_wall_part_id(pid)[0] in (1, 2, 3, 4) for pid in nested)
    assert sum(1 for pid in nested if ad._parse_wall_part_id(pid)[0] == 4) == 6
    # the excluded boards: 8 seam ribbons (wall_L1..4_seam_A/B) + 6 L5 lip boards.
    assert sorted(meta["walls"]["excluded_seam_boards"]) == sorted(
        f"wall_L{L}_seam_{s}" for L in (1, 2, 3, 4) for s in ("A", "B"))
    assert sorted(meta["walls"]["excluded_l5_boards"]) == sorted(
        f"wall_L5_G{g}" for g in range(1, 7))
    # zero circles on every board dict (holes removed completely).
    for a in _wall_pages(addendums):
        for b in a.boards:
            assert b["circles"] == []
    assert meta["walls"]["dowel_total"] == 0
    assert meta["walls"]["screw2_total"] == 0
    assert meta["walls"]["circle_total"] == 0


def test_wall_nest_matches_golden(built):
    addendums, _meta = built
    golden = ad._load_golden_nest()
    gmap = {e["part_id"]: e for e in golden["placements"]}
    assert len(gmap) == 24
    # every board on each page is on the golden's sheet for that id (the fidelity
    # gate inside build_wall_sheets already HALTS on drift; this pins it in a test).
    for a in _wall_pages(addendums):
        for board in a.boards:
            g = gmap[board["part_id"]]
            assert int(g["sheet_index"]) == a.sheet_index, (
                f"{board['part_id']} on sheet {a.sheet_index} != golden "
                f"{g['sheet_index']}")


def test_wall_dxf_layers_loops_and_drills(exported):
    # Rule: wall sheets are PURE OUTLINES — one closed CUT_THROUGH
    # LWPOLYLINE per board, ZERO circles, ZERO drill layers (tripwire against the
    # holes creeping back).
    import ezdxf
    out, addendums, _meta, _files = exported
    total_loops = 0
    per_sheet_loops = {}
    for a in _wall_pages(addendums):
        doc = ezdxf.readfile(_cuts(out, a.dxf_filename))
        msp = doc.modelspace()
        lw = [e for e in msp if e.dxftype() == "LWPOLYLINE"]
        assert set(e.dxftype() for e in msp) == {"LWPOLYLINE"}   # outlines ONLY
        assert not any(e.dxftype() == "CIRCLE" for e in msp)     # zero circles
        assert all(e.closed for e in lw)
        assert all(e.dxf.layer == "CUT_THROUGH" for e in lw)
        per_sheet_loops[a.sheet_index] = len(lw)
        total_loops += len(lw)
        layers = {l.dxf.name: l.dxf.color for l in doc.layers}
        assert layers["CUT_THROUGH"] == 1
        assert not any(n.startswith("DRILL_") for n in layers), \
            f"{a.dxf_filename} carries a DRILL layer — wall holes were removed"
        assert not any("12.7" in n for n in layers)
    # the accepted 2-sheet arrangement of the 24-board cut set: 17 + 7 loops.
    assert per_sheet_loops == {1: 17, 2: 7}
    assert total_loops == 24


def test_wall_relief_unit_behavior():
    from shapely.geometry import Polygon
    # a plain rectangle has NO concave corner -> no reliefs, no bulges.
    rect = Polygon([(0, 0), (100, 0), (100, 60), (0, 60)])
    coords, reliefs = ad._relief_outline(rect)
    assert reliefs == []
    assert all(abs(b) < 1e-12 for (_x, _y, b) in coords)
    # a re-entrant notch (concave, sharp) -> exactly one relief at that vertex, and a
    # single bulged outline vertex; the relief apex sits OUTSIDE the material.
    from shapely.geometry import Point
    notch = Polygon([(0, 0), (100, 0), (100, 60), (50, 8), (0, 60)])
    coords, reliefs = ad._relief_outline(notch)
    assert len(reliefs) == 1
    assert sum(1 for (_x, _y, b) in coords if abs(b) > 1e-12) == 1
    r = reliefs[0]
    assert r["angle_deg"] < ad.RELIEF_ANGLE_MAX_DEG
    assert not notch.contains(Point(*r["apex"]))       # relief cuts into the WASTE


def test_wall_relief_audit_sanity(built):
    from shapely.geometry import Polygon
    addendums, meta = built
    relieved_total = 0
    for a in _wall_pages(addendums):
        for board in a.boards:
            outline = board["outline"]
            reliefs = board["reliefs"]
            # every outline expands to a VALID, closed polygon.
            pts = ad._expand_bulge_coords(outline)
            poly = Polygon(pts)
            assert poly.is_valid and not poly.is_empty and poly.area > 1.0, \
                f"{board['part_id']} relieved outline is not a valid closed polygon"
            # a relief inserts exactly one bulged vertex; boards without reliefs carry
            # no bulge at all (reliefs exist ONLY at flagged concave vertices).
            nb = sum(1 for (_x, _y, b) in outline if abs(b) > 1e-12)
            assert nb == len(reliefs), \
                f"{board['part_id']}: {nb} bulges != {len(reliefs)} reliefs"
            # seam-ribbon boards legitimately do not trigger any relief.
            if "seam" in board["part_id"]:
                assert not reliefs, f"{board['part_id']} unexpectedly relieved"
            relieved_total += len(reliefs)
    # total reliefs agree with the wall meta and are > 0 (the lip-seat fix fired).
    assert relieved_total == meta["walls"]["relief_total"] > 0
    assert meta["walls"]["max_interference_mm"] > 0.0


# --------------------------------------------------------------------------- #
#  SPOILBOARD-SCREW EDGE MARGIN + PART GAP (rev 2) — every wall board
#  vertex must sit >= 1" (25.4 mm) off EVERY sheet edge (a screw border OUTSIDE the
#  cut area), and every pair of parts stays >= 0.5" (12.7 mm) apart (two full 1/4"-bit
#  passes meeting exactly — no sliver, no grazing). Explicit every-vertex / every-pair
#  checks on the placed SHEET-frame outlines.
# --------------------------------------------------------------------------- #
def test_wall_edge_margin_constants():
    assert ad.WALL_SHEET_EDGE_MARGIN_MM == 25.4         # 1 inch spoilboard-screw border
    assert ad.NEST_GAP_MM == 12.7                       # 0.5 inch = two 1/4"-bit passes
    assert ad.NEST_GRID_MM == 5.0


def test_wall_boards_edge_margin_every_vertex(built):
    addendums, meta = built
    sw, sh = ad.BB_SHEET_MM
    margin = ad.WALL_SHEET_EDGE_MARGIN_MM               # 38.1
    tol = 0.25
    worst = sw
    for a in _wall_pages(addendums):
        for board in a.boards:
            pts = ad._expand_bulge_coords(board["outline"])
            # EVERY vertex of the placed, relieved outline (relief cuts inward, toward
            # the board center — never toward an edge — so vertices govern the border).
            for (x, y) in pts:
                clear = min(x, y, sw - x, sh - y)
                worst = min(worst, clear)
                assert clear >= margin - tol, (
                    f"{board['part_id']} vertex ({x:.2f},{y:.2f}) only {clear:.3f} mm "
                    f"from a sheet edge (< 1\" margin {margin} mm)")
    # the meta report agrees and the achieved min clears the 1" border.
    assert meta["walls"]["edge_margin_mm"] == margin
    assert meta["walls"]["min_edge_margin_mm"] >= margin - tol
    assert worst >= margin - tol


def test_wall_boards_pairwise_gap_in_sheet_frame(built):
    from shapely.geometry import Polygon
    addendums, _meta = built
    for a in _wall_pages(addendums):
        polys = [Polygon(ad._expand_bulge_coords(b["outline"])) for b in a.boards]
        for i in range(len(polys)):
            for j in range(i + 1, len(polys)):
                d = polys[i].distance(polys[j])
                assert d >= ad.NEST_GAP_MM - 0.25, (
                    f"sheet {a.sheet_index} boards {i}/{j} only {d:.3f} mm apart "
                    f"(< 0.5\" gap {ad.NEST_GAP_MM} mm)")


def test_golden_fixture_records_new_contract():
    # RE-CAPTURED 2026-07-29 (design-directed, latest wins): 24-board cut set —
    # index-4 seam ribbons AND the L5 lip layer excluded, zero drills. Same
    # nest contract (12.7 gap / 25.4 edge margin / 5.0 grid, deterministic).
    golden = ad._load_golden_nest()
    assert "RE-CAPTURED 2026-07-29" in golden["note"]
    assert golden["sheet_count"] == 2
    assert golden["part_count"] == 24
    assert golden["gap"] == ad.NEST_GAP_MM
    assert golden.get("edge_margin_mm") == ad.WALL_SHEET_EDGE_MARGIN_MM
    assert golden.get("grid_mm") == ad.NEST_GRID_MM
    ids = [p["part_id"] for p in golden["placements"]]
    assert sorted(ids) == sorted(f"wall_L{L}_G{g}"
                                 for L in (1, 2, 3, 4) for g in range(1, 7))
    assert not any("seam_" in pid for pid in ids)
    assert not any(ad._parse_wall_part_id(pid)[0] == 5 for pid in ids)
    from collections import Counter
    per = Counter(int(p["sheet_index"]) for p in golden["placements"])
    assert dict(per) == {1: 17, 2: 7}


def _pdf_page_count(path):
    """Page count via pypdfium2 when available, else a robust /Type /Page tally."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        with open(path, "rb") as f:
            data = f.read()
        return data.count(b"/Type /Page") - data.count(b"/Type /Pages")
    doc = pdfium.PdfDocument(path)
    try:
        return len(doc)
    finally:
        doc.close()


def test_every_exported_pdf_is_exactly_one_page(exported):
    # single-page rule, held across the 2026-07-28 tree: every
    # PDF in Cuts/ and Assembly/ is exactly ONE page.
    out, _addendums, _meta, files = exported
    pdfs = [f for f in files if f.endswith(".pdf")]
    assert len(pdfs) == 15
    for path in pdfs:
        assert os.path.isfile(path) and os.path.getsize(path) > 0
        n = _pdf_page_count(path)
        assert n == 1, f"{os.path.basename(path)} has {n} pages (expected 1)"


def test_no_multipage_wall_pdf_remains(exported):
    # the superseded multi-page ASSEMBLY / CLEAN / legacy docs are gone from the
    # tree (no stale multi-page file lingers beside the single-page files).
    out, _addendums, _meta, _files = exported
    for stale in ad.WALLS_STALE_PDF_FILENAMES:
        for sub in ("", "Cuts", "Assembly"):
            assert not os.path.isfile(os.path.join(str(out), sub, stale))


def test_wall_pages_no_text_in_dxf(exported):
    import ezdxf
    out, addendums, _meta, _files = exported
    for a in _wall_pages(addendums):
        doc = ezdxf.readfile(_cuts(out, a.dxf_filename))
        for e in doc.modelspace():
            assert e.dxftype() not in ("TEXT", "MTEXT", "ATTRIB", "ATTDEF"), \
                f"{a.dxf_filename} contains a {e.dxftype()} entity (ids live in PDF)"


# --------------------------------------------------------------------------- #
#  WALL-BOARD LABEL SCHEME — S-I-L human + SIL 3-digit code.
#  Pure formatter, deterministic group-index derivation, 38-board completeness,
#  <=4 indices per side, seam ribbon = last index. Labels are PDF-only (DXF stays
#  pure geometry — the DXF tests above still hold unchanged).
# --------------------------------------------------------------------------- #
def test_wall_piece_label_pure_formatter():
    lab = ad.wall_piece_label("A", 2, 1)
    assert lab["human"] == "A-2-1" and lab["code"] == "121"
    assert (lab["side"], lab["side_num"], lab["index"], lab["layer"]) == ("A", 1, 2, 1)
    assert ad.wall_piece_label("B", 1, 1)["human"] == "B-1-1"
    assert ad.wall_piece_label("B", 1, 1)["code"] == "211"      # B -> side_num 2
    assert ad.wall_piece_label("B", 4, 5)["code"] == "245"
    # every code is exactly three digits (single-digit S, I, L)
    for s in ("A", "B"):
        for i in range(1, 5):
            for l in range(1, 6):
                code = ad.wall_piece_label(s, i, l)["code"]
                assert len(code) == 3 and code.isdigit()


def test_wall_piece_label_rejects_out_of_range():
    for bad in [("C", 1, 1), ("a", 1, 1), ("A", 0, 1), ("A", 5, 1),
                ("A", 1, 0), ("A", 1, 6)]:
        with pytest.raises(ValueError):
            ad.wall_piece_label(*bad)


def test_group_index_matches_committed_v5_gt(built):
    # DERIVED from geometry (not assumed), pinned here so a silhouette/seam drift is
    # loud: side A = G1,G2,G3,seam_A (1..4 CW from the seam start anchor); side B =
    # G6,G5,G4,seam_B (1..4, the mirror arc from the same anchor).
    _, meta = built
    gi = meta["walls_group_index"]
    assert gi["G1"] == ("A", 1)
    assert gi["G2"] == ("A", 2)
    assert gi["G3"] == ("A", 3)
    assert gi["seam_A"] == ("A", 4)
    assert gi["G6"] == ("B", 1)
    assert gi["G5"] == ("B", 2)
    assert gi["G4"] == ("B", 3)
    assert gi["seam_B"] == ("B", 4)


def test_index_single_digit_and_seam_is_last(built):
    _, meta = built
    gi = meta["walls_group_index"]
    by_side = {"A": [], "B": []}
    for gk, (s, i) in gi.items():
        by_side[s].append((i, gk))
    for s in ("A", "B"):
        idxs = sorted(i for i, _gk in by_side[s])
        assert idxs == [1, 2, 3, 4]                 # exactly 4, single-digit
        assert max(idxs) <= ad.MAX_PIECE_INDEX
        seam_idx = [i for i, gk in by_side[s] if gk.startswith("seam_")]
        assert seam_idx == [max(idxs)]              # seam ribbon takes the LAST index


def test_label_map_unique_labels_cut_set(built):
    # 24 nested boards (cut set) -> 24 unique labels. The S-I-L
    # identity scheme is UNCHANGED — the excluded index-4 seam ribbons and L5
    # pieces keep their reserved labels (S-4-* / S-I-5), they simply don't
    # appear on the sheets (no re-indexing).
    _, meta = built
    lm = meta["walls_label_map"]
    assert len(lm) == 24
    assert len({v["code"] for v in lm.values()}) == 24     # unique 3-digit codes
    assert len({v["human"] for v in lm.values()}) == 24    # unique human labels
    for v in lm.values():
        assert len(v["code"]) == 3 and v["code"].isdigit()
        # no index-4 (seam) and no L5 on the sheets; the L4 SEAT layer stays.
        assert 1 <= v["index"] <= 3 and 1 <= v["layer"] <= 4
    # the full human-label set: both sides, perimeter indexes 1-3, layers 1-4.
    assert {v["human"] for v in lm.values()} == \
        {f"{s}-{i}-{L}" for s in ("A", "B") for i in (1, 2, 3) for L in (1, 2, 3, 4)}
    # zero seam-ribbon part ids in the map (they are NOT in the cut set).
    assert not any("seam_" in pid for pid in lm)


def test_label_map_consistent_with_internal_ids(built):
    _, meta = built
    lm = meta["walls_label_map"]
    gi = meta["walls_group_index"]
    for pid, lab in lm.items():
        layer, grp = ad._parse_wall_part_id(pid)
        side, idx = gi[grp]
        assert lab["human"] == f"{side}-{idx}-{layer}"
        assert lab["code"] == f"{ad.SIDE_NUM[side]}{idx}{layer}"
        assert lab["layer"] == layer


def test_group_index_derivation_is_deterministic(built):
    _, meta = built
    amap = meta["walls_assembly_map"]
    a = ad.derive_group_index(amap)
    b = ad.derive_group_index(amap)
    assert a == b
    assert a == meta["walls_group_index"]


def test_wall_boards_annotated_with_label(built):
    addendums, meta = built
    lm = meta["walls_label_map"]
    seen = set()
    for a in _wall_pages(addendums):
        for board in a.boards:
            assert board["label"] == lm[board["part_id"]]
            seen.add(board["part_id"])
    assert len(seen) == 24                          # every nested board is labeled


# --------------------------------------------------------------------------- #
#  LID + POLYCARB cut sheets (pages 06+) — nested single-setup front/top files.
#  pb/td (06-09): profiles split by operation into CUT_THROUGH_OUTER (release) /
#  CUT_THROUGH_INNER (window cutouts); pb adds the POCKET_D6.35_POLYCARB_SEAT
#  rebate. NO drills anywhere (F1 hand-drilled since 2026-07-26). polycarb (10/11):
#  corner-rounded (r>=3.7) release outlines on plain CUT_THROUGH. Sheet frame.
# --------------------------------------------------------------------------- #
def _lid_pages(addendums):
    return [a for a in addendums if a.kind == "nested_sheet"]


def _lid_by_slug(addendums):
    return {a.slug: a for a in _lid_pages(addendums)}


def test_lid_pages_sheet_frame(built):
    addendums, _meta = built
    lp = _lid_pages(addendums)
    assert len(lp) == 5
    sw, sh = ad.LID_SHEET_MM
    for a in lp:
        # the addendum object stores lid geometry in placed_parts, not the global-frame
        # profile/circles/loops slots (those stay empty for a nested_sheet page).
        assert a.profile is None and not a.circles and not a.loops
        assert a.page_bbox == (0.0, 0.0, float(sw), float(sh))
        assert a.placed_parts
        assert a.nest in ("pb", "td", "polycarb")


def test_pb_sheets_split_profile_pocket_no_drills(built, offset_dxfs):
    # panels_base 06/07 are EXPORT-DISABLED (not being cut now) —
    # the writer + layer scheme stay verified "for later" via the temp-dir DXFs.
    import ezdxf
    _addendums, _meta = built
    for slug in ("panels_base_A", "panels_base_B"):
        doc = ezdxf.readfile(offset_dxfs[slug])
        msp = doc.modelspace()
        outer = [e for e in msp if e.dxftype() == "LWPOLYLINE"
                 and e.dxf.layer == ad.CUT_OUTER_LAYER]
        inner = [e for e in msp if e.dxftype() == "LWPOLYLINE"
                 and e.dxf.layer == ad.CUT_INNER_LAYER]
        pocket = [e for e in msp if e.dxftype() == "LWPOLYLINE"
                  and e.dxf.layer == ad.POCKET_REBATE_LAYER]
        assert outer and inner and pocket
        assert all(e.closed for e in outer + inner + pocket)
        # one layer per OPERATION: outer release / inner cutouts / rebate pocket.
        assert ad.CUT_OUTER_LAYER == "CUT_THROUGH_OUTER"
        assert ad.CUT_INNER_LAYER == "CUT_THROUGH_INNER"
        # the rebate pocket layer names the OPERATION *and* its depth (6.35), so one
        # VCarve layer selection == one Pocket toolpath; ACI 5 (blue).
        assert ad.POCKET_REBATE_LAYER == "POCKET_D6.35_POLYCARB_SEAT"
        assert ad.POCKET_REBATE_DEPTH_MM == 6.35
        layers = {l.dxf.name: l.dxf.color for l in doc.layers}
        assert layers["CUT_THROUGH_OUTER"] == 1
        assert layers["CUT_THROUGH_INNER"] == 30
        assert layers["POCKET_D6.35_POLYCARB_SEAT"] == 5
        # the UNSPLIT layer must be gone (tripwire against a writer regression).
        assert "CUT_THROUGH" not in layers
        # ONE pocket layer only — boundaries AND islands share it (VCarve auto-detects
        # the islands from the nesting of the selection).
        assert [n for n in layers if n.startswith("POCKET")] == [
            "POCKET_D6.35_POLYCARB_SEAT"]
        # ZERO drills of any kind (F1 is hand-drilled since 2026-07-26, like the
        # back-face bores) — tripwire against circles creeping back.
        assert not any(e.dxftype() == "CIRCLE" for e in msp)
        assert not any(n.startswith("DRILL_") for n in layers)
        assert set(e.dxftype() for e in msp) == {"LWPOLYLINE"}
        assert not any("12.7" in n for n in layers)


# --------------------------------------------------------------------------- #
#  POCKET_D6.35_POLYCARB_SEAT structure + CUT despike (sheets 06/07) — recorded
#  2026-07-26 with the single-layer pocket rework. The net pocket area constants
#  were measured from the gated export (A also XOR/Hausdorff-checked against the
#  shipped file at the time of recording).
# --------------------------------------------------------------------------- #
_PB_POCKET_STRUCTURE = {
    "panels_base_A": {"boundaries": 2, "islands": 7, "net_area_mm2": 109273.80},
    "panels_base_B": {"boundaries": 1, "islands": 4, "net_area_mm2": 79058.15},
}
# zero-width CUT_THROUGH needle spikes removed at the export layer (count per half).
_PB_DESPIKE_EXPECT = {"panels_base_A": 6, "panels_base_B": 2}


def _lwp_ring(e):
    """LWPOLYLINE -> (x, y) ring without a duplicate closing vertex."""
    pts = [(p[0], p[1]) for p in e.get_points("xy")]
    if len(pts) > 1 and abs(pts[0][0] - pts[-1][0]) < 1e-12 \
            and abs(pts[0][1] - pts[-1][1]) < 1e-12:
        pts = pts[:-1]
    return pts


def _pb_sheet_rings(offset_dxfs, slug):
    """(cut_rings, pocket_rings) of one pb sheet DXF — cut = OUTER + INNER (the
    2026-07-26 two-profile split). Reads the temp-dir DXFs (pb pages are
    export-disabled since 2026-07-28)."""
    import ezdxf
    msp = ezdxf.readfile(offset_dxfs[slug]).modelspace()
    cut = [_lwp_ring(e) for e in msp
           if e.dxftype() == "LWPOLYLINE"
           and e.dxf.layer in (ad.CUT_OUTER_LAYER, ad.CUT_INNER_LAYER)]
    pocket = [_lwp_ring(e) for e in msp
              if e.dxftype() == "LWPOLYLINE"
              and e.dxf.layer == ad.POCKET_REBATE_LAYER]
    return cut, pocket


def _pocket_nesting(pocket_rings):
    """(boundary_polys, island_polys) via even-odd containment depth."""
    from shapely.geometry import Polygon
    polys = [Polygon(r) for r in pocket_rings]
    depth = [sum(1 for j, q in enumerate(polys) if j != i and q.contains(p))
             for i, p in enumerate(polys)]
    bnd = [p for p, d in zip(polys, depth) if d % 2 == 0]
    isl = [p for p, d in zip(polys, depth) if d % 2 == 1]
    return bnd, isl


def _vertex_kinds(ring):
    """Per-vertex (t, dev, protrusion) against the chord of its neighbours."""
    import math
    n = len(ring)
    out = []
    for i in range(n):
        a, b, c = ring[(i - 1) % n], ring[i], ring[(i + 1) % n]
        ax, ay = c[0] - a[0], c[1] - a[1]
        seg2 = ax * ax + ay * ay
        la = math.hypot(b[0] - a[0], b[1] - a[1])
        lc = math.hypot(b[0] - c[0], b[1] - c[1])
        if seg2 <= 1e-18:
            out.append((None, 0.0, max(la, lc)))
            continue
        t = ((b[0] - a[0]) * ax + (b[1] - a[1]) * ay) / seg2
        dev = abs((b[0] - a[0]) * ay - (b[1] - a[1]) * ax) / math.sqrt(seg2)
        out.append((t, dev, min(la, lc)))
    return out


def _count_needle_spikes(ring):
    """Zero-width needles: collinear (dev <= tol) reversal (t outside [0,1])
    vertices protruding >= the minimum needle length past their chord."""
    n = 0
    for (t, dev, prot) in _vertex_kinds(ring):
        rev = (t is None) or not (0.0 < t < 1.0)
        if rev and dev <= ad.CUT_DESPIKE_DEV_TOL_MM \
                and prot >= ad.CUT_DESPIKE_MIN_LEN_MM:
            n += 1
    return n


def _count_redundant_collinear(ring):
    """Vertices _drop_collinear would remove: within tol of the chord AND the
    chord foot strictly between the neighbours."""
    return sum(1 for (t, dev, _prot) in _vertex_kinds(ring)
               if t is not None and 0.0 < t < 1.0
               and dev <= ad.POCKET_SIMPLIFY_TOL_MM)


def test_pb_pocket_ring_structure_counts(built, offset_dxfs):
    # A = 2 boundaries + 7 islands, B = 1 + 4 — from the DXF nesting itself, and
    # lid_meta's audit must agree (the palette/handover reads lid_meta).
    _addendums, meta = built
    counts = meta["lids"]["pocket_ring_counts"]
    for slug, want in _PB_POCKET_STRUCTURE.items():
        _cut, pocket = _pb_sheet_rings(offset_dxfs, slug)
        bnd, isl = _pocket_nesting(pocket)
        assert len(bnd) == want["boundaries"]
        assert len(isl) == want["islands"]
        assert len(pocket) == want["boundaries"] + want["islands"]
        assert counts[slug]["boundaries"] == want["boundaries"]
        assert counts[slug]["islands"] == want["islands"]


def test_pb_pocket_island_nesting_parity(offset_dxfs):
    # Every island strictly inside EXACTLY one boundary; boundaries disjoint;
    # every ring a simple valid polygon — the invariants VCarve's island auto-
    # detection relies on when the whole layer is selected at once.
    for slug in _PB_POCKET_STRUCTURE:
        _cut, pocket = _pb_sheet_rings(offset_dxfs, slug)
        bnd, isl = _pocket_nesting(pocket)
        from shapely.geometry import Polygon
        assert all(Polygon(r).is_valid for r in pocket)
        for p in isl:
            assert sum(1 for b in bnd if b.contains(p)) == 1
        for i in range(len(bnd)):
            for j in range(i + 1, len(bnd)):
                assert bnd[i].intersection(bnd[j]).area <= 1e-6


def test_pb_pocket_net_area_parity(offset_dxfs):
    # The even-odd region of the emitted rings must reproduce the recorded net
    # rebate area (tol 0.5 mm^2) — the pocket cannot silently move or shrink.
    from shapely.ops import unary_union
    for slug, want in _PB_POCKET_STRUCTURE.items():
        _cut, pocket = _pb_sheet_rings(offset_dxfs, slug)
        bnd, isl = _pocket_nesting(pocket)
        net = unary_union(bnd)
        if isl:
            net = net.difference(unary_union(isl))
        assert abs(net.area - want["net_area_mm2"]) <= 0.5


def test_pb_pocket_rings_collinear_free(offset_dxfs):
    # Zero redundant collinear vertices on the pocket layer (the emitter runs
    # _drop_collinear; a regression here re-bloats the VCarve selection).
    for slug in _PB_POCKET_STRUCTURE:
        _cut, pocket = _pb_sheet_rings(offset_dxfs, slug)
        assert sum(_count_redundant_collinear(r) for r in pocket) == 0


def test_pb_cut_rings_no_needle_spikes(built, offset_dxfs):
    # pb cut rings must carry ZERO zero-width needle spikes (the export-layer
    # despike removes them under hard area/deviation gates), and lid_meta must
    # carry the audit: expected per-half spike counts, every spike within the
    # zero-area / boundary-deviation budgets.
    _addendums, meta = built
    for slug in _PB_POCKET_STRUCTURE:
        cut, _pocket = _pb_sheet_rings(offset_dxfs, slug)
        assert sum(_count_needle_spikes(r) for r in cut) == 0
    despike = meta["lids"]["cut_despike"]
    assert set(despike) == set(_PB_DESPIKE_EXPECT)
    for slug, n in _PB_DESPIKE_EXPECT.items():
        spikes = despike[slug]["spikes"]
        assert len(spikes) == n
        for s in spikes:
            assert s["spike_len_mm"] >= ad.CUT_DESPIKE_MIN_LEN_MM
            assert s["dev_mm"] <= ad.CUT_DESPIKE_DEV_TOL_MM
            assert s["tri_area_mm2"] <= ad.CUT_DESPIKE_AREA_TOL_MM2


def test_td_polycarb_cut_rings_untouched_no_despike(built):
    # The despike is scoped to the pb nest: td/polycarb placed parts must report
    # an EMPTY despike audit (their sheets ship untouched in this pass).
    addendums, meta = built
    for a in _lid_pages(addendums):
        if a.nest == "pb":
            continue
        for pp in a.placed_parts:
            assert pp["cut_despike"] == []
    assert set(meta["lids"]["cut_despike"]) == set(_PB_DESPIKE_EXPECT)


def test_td_sheets_profile_only(exported):
    import ezdxf
    out, addendums, _meta, _files = exported
    by = _lid_by_slug(addendums)
    for slug in ("top_design_A", "top_design_B"):
        a = by[slug]
        doc = ezdxf.readfile(_cuts(out, a.dxf_filename))
        msp = doc.modelspace()
        # profile + interior windows only, split by operation — exactly ONE outer
        # release loop (single part per td sheet) + the window cutouts; NO drills,
        # NO pocket, NO unsplit CUT_THROUGH.
        assert set(e.dxftype() for e in msp) == {"LWPOLYLINE"}
        assert all(e.dxf.layer in (ad.CUT_OUTER_LAYER, ad.CUT_INNER_LAYER)
                   and e.closed for e in msp)
        assert sum(1 for e in msp if e.dxf.layer == ad.CUT_OUTER_LAYER) == 1
        assert sum(1 for e in msp if e.dxf.layer == ad.CUT_INNER_LAYER) >= 1
        layers = {l.dxf.name: l.dxf.color for l in doc.layers}
        assert layers[ad.CUT_OUTER_LAYER] == 1
        assert layers[ad.CUT_INNER_LAYER] == 30
        assert "CUT_THROUGH" not in layers
        assert not any(n.startswith("POCKET") for n in layers)
        assert not any(n.startswith("DRILL_") for n in layers)


def test_lid_inner_outer_split_counts(exported, offset_dxfs):
    # Per sheet: OUTER loop count == placed part count, INNER == the parts' window
    # interiors, OUTER + INNER == the part structure's total loop count. Derived
    # from the placed-part structure (the classification single source), checked
    # against the DXF layer census.
    import ezdxf
    out, addendums, _meta, _files = exported
    for a in _lid_pages(addendums):
        if a.nest == "polycarb":
            continue
        # td sheets ship in Cuts/; pb sheets are export-disabled — read via the
        # temp-dir writer fixture so the split stays verified for later.
        path = (_cuts(out, a.dxf_filename) if a.export_enabled
                else offset_dxfs[a.slug])
        doc = ezdxf.readfile(path)
        msp = doc.modelspace()
        outer = [e for e in msp if e.dxftype() == "LWPOLYLINE"
                 and e.dxf.layer == ad.CUT_OUTER_LAYER]
        inner = [e for e in msp if e.dxftype() == "LWPOLYLINE"
                 and e.dxf.layer == ad.CUT_INNER_LAYER]
        n_parts = len(a.placed_parts)
        n_windows = sum(len(pp["cut_inner_loops"]) for pp in a.placed_parts)
        assert len(outer) == n_parts                 # one release loop per part
        assert len(inner) == n_windows
        # every placed part carries exactly ONE exterior ring.
        assert all(len(pp["cut_outer_loops"]) == 1 for pp in a.placed_parts)
        assert (len(outer) + len(inner)
                == sum(len(pp["cut_loops"]) for pp in a.placed_parts))
    # recorded structure (production geometry, golden-gated): 06 = 7 parts
    # (panels_base_A + 6 splices) + 7 windows; 07 = 1 + 4; 08 = 1 + 22; 09 = 1 + 14.
    by = _lid_by_slug(addendums)
    struct = {slug: (len(by[slug].placed_parts),
                     sum(len(pp["cut_inner_loops"])
                         for pp in by[slug].placed_parts))
              for slug in ("panels_base_A", "panels_base_B",
                           "top_design_A", "top_design_B")}
    assert struct == {"panels_base_A": (7, 7), "panels_base_B": (1, 4),
                      "top_design_A": (1, 22), "top_design_B": (1, 14)}


def test_pb_splice_exteriors_classified_outer(built, offset_dxfs):
    # TRIPWIRE for the semantic-vs-parity classification: on sheet 06 the pb_splice
    # plates nest INSIDE panels_base_A window openings — nesting-parity-by-depth
    # would call their exteriors "inner". They must classify as OUTER release loops
    # (every part's exterior ring, regardless of where the packer put it).
    from shapely.geometry import Polygon
    addendums, _meta = built
    a = _lid_by_slug(addendums)["panels_base_A"]
    parts = {pp["part_id"]: pp for pp in a.placed_parts}
    big = parts["panels_base_A"]
    windows = [Polygon(r) for r in big["cut_inner_loops"]]
    splices = [pid for pid in parts if pid.startswith("pb_splice_")]
    assert len(splices) == 6
    nested_in_window = 0
    for pid in splices:
        pp = parts[pid]
        assert len(pp["cut_outer_loops"]) == 1       # classified as OUTER
        assert pp["cut_inner_loops"] == []           # splices have no windows
        ext = Polygon(pp["cut_outer_loops"][0])
        nested_in_window += any(w.contains(ext) for w in windows)
    # the misclassification hazard is REAL on this sheet: at least one splice sits
    # fully inside a window opening, yet still cuts as an OUTER release loop.
    assert nested_in_window >= 1
    # and the DXF agrees: every splice exterior landed on CUT_THROUGH_OUTER
    # (count check: 7 outer loops on sheet 06 = big half + 6 splices).
    import ezdxf
    msp = ezdxf.readfile(offset_dxfs[a.slug]).modelspace()
    outer_rings = [frozenset(_lwp_ring(e)) for e in msp
                   if e.dxftype() == "LWPOLYLINE"
                   and e.dxf.layer == ad.CUT_OUTER_LAYER]
    for pid in splices:
        assert frozenset(map(tuple, parts[pid]["cut_outer_loops"][0])) \
            in outer_rings


def test_polycarb_sheets_stay_plain_cut_through(exported):
    # The packed sheet is pure release cuts: NO interior cutouts (verified at
    # build time by a P0 gate), so it keeps the single unsplit CUT_THROUGH layer
    # and must NOT grow OUTER/INNER layers.
    import ezdxf
    out, addendums, _meta, _files = exported
    a = _lid_by_slug(addendums)["polycarb_hand_packed"]
    assert all(pp["cut_inner_loops"] == [] for pp in a.placed_parts)
    doc = ezdxf.readfile(_cuts(out, a.dxf_filename))
    layers = {l.dxf.name for l in doc.layers}
    assert "CUT_THROUGH" in layers
    assert ad.CUT_OUTER_LAYER not in layers
    assert ad.CUT_INNER_LAYER not in layers


def test_polycarb_packed_profile_only_and_piece_count(exported):
    import ezdxf
    out, addendums, meta, _files = exported
    a = _lid_by_slug(addendums)["polycarb_hand_packed"]
    doc = ezdxf.readfile(_cuts(out, a.dxf_filename))
    msp = doc.modelspace()
    lw = [e for e in msp if e.dxftype() == "LWPOLYLINE"]
    # one closed CUT_THROUGH loop per panel piece; nothing else. ALL 11 pieces on
    # the ONE packed sheet (hand-packed arrangement, pinned 2026-07-29).
    assert set(e.dxftype() for e in msp) == {"LWPOLYLINE"}
    assert all(e.dxf.layer == "CUT_THROUGH" and e.closed for e in lw)
    assert len(lw) == 11
    assert meta["lids"]["polycarb_piece_count"] == 11
    assert meta["lids"]["polycarb_sheet_count"] == 1
    led_panels = len(ex._load_panels_json())
    assert len(lw) == led_panels                    # == GT panel count


def test_polycarb_packed_placement_pinned(built):
    # The hand packing is pinned DATA: 11 placed pieces on ONE sheet, all
    # transforms from the golden, every fit residual <= 0.02 mm; no overlaps
    # (gated at build); measured clearances recorded in lid_meta so the shop
    # knows the workholding: min gap ~26.7 mm, min edge margin ~15.8 mm, NO gap
    # under the 6.35 mm bit.
    from shapely.geometry import Polygon
    addendums, meta = built
    a = _lid_by_slug(addendums)["polycarb_hand_packed"]
    assert a.sheet_index == 1 and a.num == 10
    assert len(a.placed_parts) == 11
    golden = ad._read_golden(ad._POLYCARB_PACKED_GOLDEN_PATH, "test")
    assert "PINNED 2026-07-29" in golden["note"]
    assert golden["sheet_count"] == 1 and golden["part_count"] == 11
    assert {e["part_id"] for e in golden["placements"]} == \
        {pp["part_id"] for pp in a.placed_parts}
    for e in golden["placements"]:
        assert e["sheet_index"] == 1
        assert float(e["fit_hausdorff_mm"]) <= 0.02      # transform fit residual
    audit = meta["lids"]["polycarb_packed_audit"]
    assert 26.0 < audit["min_gap_mm"] < 27.5
    assert 15.0 < audit["min_edge_margin_mm"] < 16.5
    assert audit["thin_gaps_lt_bit"] == []
    # independent overlap / in-sheet re-check on the placed exteriors.
    sw, sh = ad.LID_SHEET_MM
    polys = [Polygon(pp["cut_outer_loops"][0]) for pp in a.placed_parts]
    for p in polys:
        b = p.bounds
        assert b[0] >= 0 and b[1] >= 0 and b[2] <= sw and b[3] <= sh
    for i in range(len(polys)):
        for j in range(i + 1, len(polys)):
            assert polys[i].intersection(polys[j]).area <= \
                ad.POLYCARB_PACKED_OVERLAP_EPS_MM2


def test_polycarb_corner_rounding_radius(built):
    _, meta = built
    audit = meta["lids"]["polycarb_round_audit"]
    assert len(audit) == 11
    assert meta["lids"]["polycarb_corner_radius_mm"] == ad.POLYCARB_CORNER_RADIUS_MM
    assert ad.POLYCARB_CORNER_RADIUS_MM >= 3.7      # >= the rebate's r3.175 fillet
    for pid, rec in audit.items():
        # rounding actually removed convex-corner material (did not pass sharp corners)
        assert rec["area_removed_mm2"] > 0.0, f"{pid} not rounded"
        # and the rounded outline is r-OPEN: opening it again by r is near-idempotent
        # (no convex corner sharper than r survives). Small chord-noise tolerance.
        assert rec["reopen_diff_mm2"] < 5.0, f"{pid} not r{ad.POLYCARB_CORNER_RADIUS_MM}-open"


def test_polycarb_round_helper_unit_behavior():
    from shapely.geometry import Polygon, Point
    # a square with sharp convex corners -> opening rounds them; a disc of radius r
    # must roll into each corner (opening is near-idempotent), and corner material is
    # removed vs the sharp square.
    r = ad.POLYCARB_CORNER_RADIUS_MM
    sq = Polygon([(0, 0), (200, 0), (200, 200), (0, 200)])
    rp = ad.round_polycarb_outline(sq, r)
    assert rp.geom_type == "Polygon" and rp.is_valid
    assert sq.area - rp.area > 0.0                  # corners shaved
    reopen = rp.buffer(-r, join_style=1).buffer(r, join_style=1)
    assert reopen.symmetric_difference(rp).area < 5.0
    # a sharp corner does NOT fit an r-disc: the sharp square is NOT r-open.
    assert sq.buffer(-r, join_style=1).buffer(r, join_style=1).symmetric_difference(
        sq).area > 5.0
    # a too-thin sliver cannot be rounded without dropping metal -> loud (P0).
    with pytest.raises(ValueError):
        ad.round_polycarb_outline(Polygon([(0, 0), (100, 0), (100, 1.0), (0, 1.0)]), r)


def test_lid_dxf_readback_clean_no_text(exported, offset_dxfs):
    import ezdxf
    out, addendums, _meta, _files = exported
    for a in _lid_pages(addendums):
        path = (_cuts(out, a.dxf_filename) if a.export_enabled
                else offset_dxfs[a.slug])
        doc = ezdxf.readfile(path)
        assert doc.dxfversion == "AC1015"           # R2000
        assert doc.header.get("$INSUNITS") == 4      # mm
        msp = doc.modelspace()
        assert set(e.dxftype() for e in msp) <= {"LWPOLYLINE", "CIRCLE"}
        for e in msp:
            assert e.dxftype() not in ("TEXT", "MTEXT", "ATTRIB", "ATTDEF"), \
                f"{a.dxf_filename} contains a {e.dxftype()} entity"
        layers = {l.dxf.name for l in doc.layers}
        assert not any("12.7" in n for n in layers)   # no F1/T2 back-face bores


def test_lid_nest_matches_goldens(built):
    addendums, _meta = built
    by = _lid_by_slug(addendums)
    for golden_path, slugs, big in (
            (ad._PB_GOLDEN_PATH, ("panels_base_A", "panels_base_B"), True),
            (ad._TD_GOLDEN_PATH, ("top_design_A", "top_design_B"), True),
            (ad._POLYCARB_PACKED_GOLDEN_PATH, ("polycarb_hand_packed",), False)):
        golden = ad._read_golden(golden_path, "test")
        gmap = {e["part_id"]: int(e["sheet_index"]) for e in golden["placements"]}
        # every placed part on a page sits on the sheet the golden pins it to.
        for slug in slugs:
            a = by[slug]
            for pp in a.placed_parts:
                assert gmap[pp["part_id"]] == a.sheet_index, (
                    f"{pp['part_id']} on sheet {a.sheet_index} != golden "
                    f"{gmap[pp['part_id']]}")


def test_lid_goldens_contract():
    # pb/td: packer nests under the wood contract. polycarb: the PINNED hand-packed
    # packing (transforms are DATA — no gap/margin/grid contract fields).
    for path, npart, nsheet in ((ad._PB_GOLDEN_PATH, 8, 2),
                                (ad._TD_GOLDEN_PATH, 2, 2)):
        g = ad._read_golden(path, "test")
        assert g["sheet_mm"] == [ad.LID_SHEET_MM[0], ad.LID_SHEET_MM[1]]
        assert g["gap"] == ad.LID_NEST_GAP_MM == 12.7
        assert g["edge_margin_mm"] == ad.LID_NEST_EDGE_MARGIN_MM == 25.4
        assert g["grid_mm"] == ad.LID_NEST_GRID_MM == 5.0
        assert g["part_count"] == npart
        assert g["sheet_count"] == nsheet
    g = ad._read_golden(ad._POLYCARB_PACKED_GOLDEN_PATH, "test")
    assert g["sheet_mm"] == [ad.LID_SHEET_MM[0], ad.LID_SHEET_MM[1]]
    assert g["part_count"] == 11 and g["sheet_count"] == 1
    assert "gap" not in g                # the wood-nest contract does not govern
    for e in g["placements"]:
        assert set(e) == {"part_id", "sheet_index", "rotation_deg", "dx", "dy",
                          "fit_hausdorff_mm"}


def test_lid_big_halves_fit_4x8(built):
    # STOP gate: each big lid half fits ONE 4x8 sheet (with the 25.4 mm
    # margin) at a deterministic packer rotation. build_lid_sheets raises if not; here
    # we pin the positive result so a geometry change that breaks the fit is loud.
    parts, _ = ex.build_parts("custom", ad.PRODUCTION_SIGN_W_MM, ad.PRODUCTION_SIGN_H_MM)
    by = {p.part_id: p for p in parts}
    for pid in ad.LID_BIG_HALVES:
        assert ad._fits_4x8_at_some_rotation(by[pid].cut_poly), \
            f"{pid} no longer fits a 4x8 sheet — STOP condition"


def test_lid_coordinate_identity_single_source(built):
    # PB / TD cut-file loops derive from the SAME build_parts single source the
    # Fusion components mirror (the BP-identity pattern). The F1
    # clearance bores left the cut files 2026-07-26 (hand-drilled; their xy single
    # source lives on in fasteners/hole_schedule, covered by test_fasteners /
    # test_hole_schedule) — the lid sheets must stay drill-free.
    addendums, meta = built
    by = _lid_by_slug(addendums)
    W, H = meta["width_mm"], meta["height_mm"]
    parts, _ = ex.build_parts(meta["seam_mode"], W, H)
    bp = {p.part_id: p for p in parts}

    def _loops(part):
        return 1 + len(list(part.cut_poly.interiors))

    # TD sheets are single-part: CUT loops == 1 exterior + window interiors of the
    # build_parts top_design half.
    for slug in ("top_design_A", "top_design_B"):
        a = by[slug]
        got = sum(len(pp["cut_loops"]) for pp in a.placed_parts)
        assert got == _loops(bp[slug])
    # PB sheets: CUT loops == the big half's loops + one per splice on the sheet.
    for slug in ("panels_base_A", "panels_base_B"):
        a = by[slug]
        expect = sum(_loops(bp[pp["part_id"]]) for pp in a.placed_parts)
        got = sum(len(pp["cut_loops"]) for pp in a.placed_parts)
        assert got == expect

    # NO drills on any lid sheet: every placed part ships an empty circle list and
    # lid_meta records the deliberate zero (F1 hand-drilled since 2026-07-26).
    for a in _lid_pages(addendums):
        assert all(pp["circles"] == [] for pp in a.placed_parts)
    assert meta["lids"]["f1_per_half"] == 0
    assert meta["lids"]["f1_total"] == 0


def test_polycarb_placement_map_present(exported):
    out, _addendums, _meta, files = exported
    nm = ad.POLYCARB_PLACEMENT_PDF_FILENAME
    assert any(f.endswith(nm) for f in files)
    assert os.path.isfile(_asm(out, nm))


# --------------------------------------------------------------------------- #
#  Per-side polycarb ASSEMBLY maps (side -> panels -> placements)
# --------------------------------------------------------------------------- #
def test_polycarb_side_assembly_maps(exported):
    # Geometric side split vs the SAME seam halves panels_base uses; counts sum to
    # 11; NO straddlers in production geometry; ONE id scheme shared by the side
    # lists, the placement map, and the parts nested on cut sheets 10/11.
    out, addendums, meta, files = exported
    lids = meta["lids"]
    sides = lids["polycarb_sides"]
    sheet_of = lids["polycarb_sheet_of"]
    assert sides["A"] == ["P01", "P02", "P03", "P04", "P09", "P10", "P11"]
    assert sides["B"] == ["P05", "P06", "P07", "P08"]
    assert sides["straddle"] == []
    assert len(sides["A"]) + len(sides["B"]) + len(sides["straddle"]) == 11
    # single labeling source: side lists == placement-map ids == the part ids on
    # the ONE packed cut sheet == the sheet-of audit keys (all sheet 1 now).
    map_ids = {p["id"] for p in lids["polycarb_map"]["panels"]}
    a = _lid_by_slug(addendums)["polycarb_hand_packed"]
    nested_ids = {pp["part_id"] for pp in a.placed_parts}
    union = set(sides["A"]) | set(sides["B"]) | set(sides["straddle"])
    assert union == map_ids == nested_ids == set(sheet_of)
    # every piece lives on the single packed sheet.
    assert set(sheet_of.values()) == {1}
    # the geometric side truly is exclusive: each panel footprint sits inside its
    # half and clear of the other (within the straddle budget).
    halves = meta["halves"]
    panels = {p["id"]: p["poly"] for p in lids["polycarb_map"]["panels"]}
    for side in ("A", "B"):
        other = "B" if side == "A" else "A"
        for pid in sides[side]:
            assert panels[pid].intersection(halves[other]).area <= \
                ad.POLYCARB_SIDE_STRADDLE_EPS_MM2
    # both files produced, in Assembly/.
    for side in ("A", "B"):
        nm = ad.polycarb_assembly_map_pdf_filename(side)
        assert any(f.endswith(nm) for f in files)
        assert os.path.isfile(_asm(out, nm))


def test_polycarb_side_assembly_map_labels(exported):
    # The rendered page carries the big side title, EVERY panel label of ITS side,
    # the single-packed-sheet legend (per-sheet S-tags DROPPED 2026-07-29 — one
    # sheet, so the tag carried no information), and NONE of the other side's ids
    # (no straddlers in production geometry).
    import pypdfium2 as pdfium
    out, _addendums, meta, _files = exported
    lids = meta["lids"]
    sides = lids["polycarb_sides"]
    for side in ("A", "B"):
        path = _asm(out, ad.polycarb_assembly_map_pdf_filename(side))
        doc = pdfium.PdfDocument(path)
        assert len(doc) == 1
        text = doc[0].get_textpage().get_text_range()
        doc.close()
        assert f"SIDE {side}" in text
        assert "polycarb_packed" in text             # the one-sheet legend
        for pid in sides[side] + sides["straddle"]:
            assert pid in text                       # placement label present
        other = "B" if side == "A" else "A"
        for pid in sides[other]:
            assert pid not in text                   # other side's panels absent


# --------------------------------------------------------------------------- #
#  Per-side LED wiring path maps — Assembly/ reference pages
#  a builder follows to physically place + screw the LEDs on the cut back panels.
#  SOURCE OF TRUTH: the MANUAL STRING PLAN in the GT (additive
#  leds.string_plan / string_order blocks from the string planner,
#  installed 2026-07-29), read by ad.load_led_string_plan — NOT a default
#  per-panel chaining. Each side is ONE string; inside a panel the run IS that
#  panel's per_panel strand (forward, or reversed when entry=='end'); between
#  panels a wire jump. A re-plan + re-export regenerates the pages, no code edit.
# --------------------------------------------------------------------------- #
# the plan as installed (GT version 5). Pinned here so a silent GT swap is
# caught, and cross-checked against the GT's own block by the first test.
_PLAN_EXPECTED = {
    "A": {"order": [("P09", False), ("P10", False), ("P01", False),
                    ("P02", False), ("P03", True), ("P04", True), ("P11", True)],
          "leds": 40, "jumps": 6, "entry": "P09", "term": "P11",
          "run_mm": 5743.8, "jump_mm": 2163.8, "total_mm": 7907.7},
    "B": {"order": [("P08", False), ("P07", False), ("P06", False),
                    ("P05", True)],
          "leds": 34, "jumps": 3, "entry": "P08", "term": "P05",
          "run_mm": 5122.0, "jump_mm": 1170.6, "total_mm": 6292.6},
}


def _gt_json():
    import json
    with open(ad._GT_JSON_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def test_led_string_plan_is_the_installed_plan(built):
    # the loaded plan == the pinned expectation AND == the GT's own string_plan
    # block (so neither the constant above nor the GT can drift alone).
    _addendums, meta = built
    paths = meta["led_paths"]
    assert set(paths) == {"A", "B"}
    gt_plan = _gt_json()["leds"]["string_plan"]
    for side, want in _PLAN_EXPECTED.items():
        p = paths[side]
        got = [(s["id"], s["reversed"]) for s in p["segments"]]
        assert got == want["order"], f"side {side} string order"
        assert (p["entry_panel"], p["term_panel"]) == (want["entry"], want["term"])
        assert p["led_count"] == want["leds"]
        assert len(p["jumps"]) == want["jumps"] == len(p["segments"]) - 1
        for k in ("run_mm", "jump_mm", "total_mm"):
            assert p[k] == pytest.approx(want[k], abs=0.05), f"side {side} {k}"
        # ... and the same facts straight out of the GT json.
        g = gt_plan[side]
        assert [(ad._norm_pid(o["panel_id"]), o["entry"] == "end")
                for o in g["order"]] == want["order"]
        assert int(g["led_count"]) == want["leds"]
        assert len(g["jumps"]) == want["jumps"]
        assert (ad._norm_pid(g["entry_panel"]),
                ad._norm_pid(g["term_panel"])) == (want["entry"], want["term"])
        # run + jump == total, and the jump records sum to the jump_mm
        # (0.1 mm export rounding per record).
        assert p["run_mm"] + p["jump_mm"] == pytest.approx(p["total_mm"], abs=0.15)
        assert sum(j["len_mm"] for j in p["jumps"]) == \
            pytest.approx(p["jump_mm"], abs=0.05 * want["jumps"] + 0.05)


def test_led_paths_meta_single_source(built):
    _addendums, meta = built
    paths = meta["led_paths"]
    # coverage: A+B strings carry EVERY GT LED exactly once (no drop, no dup).
    n = {side: sum(len(s["points"]) for s in paths[side]["segments"])
         for side in ("A", "B")}
    assert n["A"] == paths["A"]["led_count"] == meta["counts"]["led_A"]
    assert n["B"] == paths["B"]["led_count"] == meta["counts"]["led_B"]
    assert n["A"] + n["B"] == len(back_panel.load_led_positions_mm()) \
        == meta["led_total"]
    # the per-side panel id sets match the polycarb side split (ONE id scheme),
    # and the plan visits each panel of its side exactly once.
    sides = meta["lids"]["polycarb_sides"]
    for side in ("A", "B"):
        ids = [s["id"] for s in paths[side]["segments"]]
        assert len(ids) == len(set(ids))
        assert set(ids) == set(sides[side])
        # every LED sits inside ITS side's seam half (no cross-seam wiring).
        hp = meta["halves"][side].buffer(1e-6)
        for s in paths[side]["segments"]:
            assert s["points"], f"{s['id']} carries an empty run"
            for (x, y) in s["points"]:
                assert hp.contains(Point(x, y)), \
                    f"{s['id']} LED ({x:.1f},{y:.1f}) outside half {side}"


def test_led_paths_points_match_gt_strands(built):
    # coordinate identity: each drawn in-panel run IS that panel's GT per_panel
    # strand — forward, or exactly reversed where the plan enters at 'end'.
    _addendums, meta = built
    gt = {}
    for s in back_panel.load_led_strands_mm():
        raw = str(s["panel"]).strip()
        disp = f"P{int(raw[1:]):02d}" if raw[1:].isdigit() else raw
        gt[disp] = [(round(float(x), 6), round(float(y), 6))
                    for (x, y) in s["points"]]
    seen = {}
    for side in ("A", "B"):
        for s in meta["led_paths"][side]["segments"]:
            pts = [(round(x, 6), round(y, 6)) for (x, y) in s["points"]]
            want = list(reversed(gt[s["id"]])) if s["reversed"] else gt[s["id"]]
            assert pts == want, f"{s['id']} run != its GT strand"
            seen[s["id"]] = True
    assert set(seen) == set(gt)                      # every GT panel drawn once


def test_led_string_plan_jump_endpoints_match_gt(built):
    # every dashed jump connects the PREVIOUS run's exit LED to the NEXT run's
    # entry LED, and its endpoints/length are the GT's own jump record.
    _addendums, meta = built
    gt_plan = _gt_json()["leds"]["string_plan"]
    for side in ("A", "B"):
        p = meta["led_paths"][side]
        segs, jumps = p["segments"], p["jumps"]
        assert len(jumps) == len(segs) - 1
        for k, j in enumerate(jumps):
            g = gt_plan[side]["jumps"][k]
            assert (j["from_id"], j["to_id"]) == (segs[k]["id"], segs[k + 1]["id"])
            assert (j["from_id"], j["to_id"]) == (ad._norm_pid(g["from_panel"]),
                                                  ad._norm_pid(g["to_panel"]))
            for got, want in ((j["from"], g["from_mm"]), (j["to"], g["to_mm"])):
                assert got[0] == pytest.approx(float(want[0]), abs=1e-6)
                assert got[1] == pytest.approx(float(want[1]), abs=1e-6)
            assert j["len_mm"] == pytest.approx(float(g["len_mm"]), abs=1e-6)
            # geometry: endpoints ARE the adjacent LEDs, length is their distance.
            a_end, b_start = segs[k]["points"][-1], segs[k + 1]["points"][0]
            assert j["from"] == pytest.approx(a_end, abs=0.05)
            assert j["to"] == pytest.approx(b_start, abs=0.05)
            d = ((a_end[0] - b_start[0]) ** 2 + (a_end[1] - b_start[1]) ** 2) ** 0.5
            assert j["len_mm"] == pytest.approx(d, abs=0.1)


@pytest.mark.parametrize("break_it,msg", [
    ("drop_plan", "no string plan"),
    ("drop_jump", "jumps for"),
    ("move_jump", "does not connect"),
    ("drop_led", "led_count"),
    ("wrong_panel", "panel sequence"),
])
def test_led_string_plan_rejects_a_broken_gt(tmp_path, break_it, msg):
    # P0 / no silent fallback: a plan that disagrees with the GT geometry must
    # HARD-FAIL rather than draw a wrong shop document.
    import json
    gt = _gt_json()
    leds = gt["leds"]
    if break_it == "drop_plan":
        leds.pop("string_plan")
    elif break_it == "drop_jump":
        leds["string_plan"]["B"]["jumps"].pop()
    elif break_it == "move_jump":
        leds["string_plan"]["B"]["jumps"][0]["to_mm"][0] += 25.0
    elif break_it == "drop_led":
        leds["string_order"]["A"].pop()
    elif break_it == "wrong_panel":
        leds["string_plan"]["A"]["order"][2]["panel_id"] = "P4"
    bad = tmp_path / "broken_gt.json"
    bad.write_text(json.dumps(gt), encoding="utf-8")
    with pytest.raises(ValueError) as err:
        ad.load_led_string_plan(str(bad))
    assert msg in str(err.value)


def test_led_path_pdfs_present_one_page_and_labeled(exported):
    import re
    import pypdfium2 as pdfium
    out, _addendums, meta, files = exported
    sides = meta["lids"]["polycarb_sides"]
    for side in ("A", "B"):
        p = meta["led_paths"][side]
        n_leds = p["led_count"]
        nm = ad.led_path_pdf_filename(side)
        assert any(f.endswith(nm) for f in files)
        path = _asm(out, nm)
        assert os.path.isfile(path)
        doc = pdfium.PdfDocument(path)
        assert len(doc) == 1
        text = doc[0].get_textpage().get_text_range()
        doc.close()
        assert f"SIDE {side}" in text and "wiring" in text
        # legend semantics named on the page (solid run / dashed jump / order).
        assert "SOLID" in text and "DASHED" in text and "wiring order" in text
        # the string is announced: LED + panel + jump counts, entry, term.
        assert f"{n_leds} LEDs across {len(p['segments'])} panels" in text
        assert f"{len(p['jumps'])} wire jump(s)" in text
        assert f"ENTRY ({p['entry_panel']})" in text
        assert f"TERM ({p['term_panel']})" in text
        # the legend spells the traversal, '(rev)' on the reversed runs only.
        order_line = " → ".join(s["id"] + (" (rev)" if s["reversed"] else "")
                                for s in p["segments"])
        assert f"String order: {order_line}" in text
        assert f"({n_leds} LEDs)" in text
        # every panel id of THIS side present; the other side's absent.
        for pid in sides[side]:
            assert pid in text
        other = "B" if side == "A" else "A"
        for pid in sides[other]:
            assert pid not in text
        # mm labels: exactly one per jump (plan order + values) plus the three
        # legend lengths at the end — no stray, no missing jump annotation.
        labels = re.findall(r"\d+\.\d+ mm", text)
        legend = [f"{p['run_mm']:.1f} mm", f"{p['jump_mm']:.1f} mm",
                  f"{p['total_mm']:.1f} mm"]
        assert labels[-3:] == legend
        assert sorted(labels[:-3]) == sorted(f"{j['len_mm']:.1f} mm"
                                             for j in p["jumps"])
        # the dot numbering is the GLOBAL wiring order: every number 1..N is on
        # the page and nothing overruns N.
        plain = {int(m) for m in re.findall(r"(?<![\dP.])([1-9]\d*)(?![\d.])",
                                            text)}
        assert set(range(1, n_leds + 1)) <= plain
        assert max(plain) == n_leds
