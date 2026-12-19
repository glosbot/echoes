"""TE Sign v3 — turnkey CNC handover RUNNER coverage (te_sign_v3_make_handover).

OFFLINE / pure python. Exercises the runner's PURE helpers on SYNTHETIC trees +
a synthetic export summary — NO full export() here (that is the slow end-to-end
path; the runner was verified end-to-end by hand). Covers:

  * scan_package: walks a synthetic package tree and returns live counts.
  * check_completeness: passes a well-formed tree; flags each individual defect
    (dxf!=svg, missing part-pack, pdf!=parts+1, manifest mismatch, unparseable /
    material-short placements JSON, README missing the do-NOT-offset sentence).
  * material_sheet_counts: dedups a material spanning two thickness rows.
  * render_index: derives all counts from live data (no hardcoded numbers; the
    stale-count regression from v1 cannot recur), and reflects a missing-renders
    run.
  * find_validation_renders: matches both render-set prefixes, ignores others.
  * make_zip: deterministic (byte-identical across two runs), single top folder.
"""
import csv
import json
import os
import sys

import pytest
pytest.importorskip("matplotlib", reason="per-sheet PNG rendering needs matplotlib (optional dependency)")

_HERE = os.path.dirname(os.path.abspath(__file__))
_CNC_DIR = os.path.normpath(os.path.join(_HERE, "..", "04_cnc"))
if _CNC_DIR not in sys.path:
    sys.path.insert(0, _CNC_DIR)

import te_sign_v3_make_handover as mh          # noqa: E402  (path wired above)

# Placeholder contact text injected for the contact-rendering assertions.
TEST_CONTACT = "Example Contact Line"


# --------------------------------------------------------------------------- #
#  Synthetic-tree helpers
# --------------------------------------------------------------------------- #
def _touch(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


_GOOD_README = (
    "TE Sign v3 — CNC cut package\n"
    "  UNITS: MM. Scale 1:1.\n"
    "  Finished-edge outlines ... apply your own cutter compensation, "
    "do NOT add offsets.\n")


def _make_good_tree(root, folders, materials, n_parts, with_validation=True):
    """Build a well-formed synthetic package: `folders` = {dxf_folder: count}
    summing to n_parts, `materials` = svg subfolders (also placements keys)."""
    # dxf/
    for folder, count in folders.items():
        for i in range(count):
            _touch(os.path.join(root, "dxf", folder, f"P{folder}_{i}.dxf"), "0")
    # svg/ (n_parts total spread across material folders)
    per = n_parts // len(materials)
    rem = n_parts - per * len(materials)
    for k, mat in enumerate(materials):
        c = per + (1 if k < rem else 0)
        for i in range(c):
            _touch(os.path.join(root, "svg", mat, f"{mat}_{i}.svg"), "<svg/>")
    # pdf/ (n_parts per-piece + the combined pack)
    for i in range(n_parts):
        _touch(os.path.join(root, "pdf", f"part_{i}.pdf"), "%PDF")
    _touch(os.path.join(root, "pdf", mh.PART_PACK_PDF), "%PDF")
    # nesting/
    for i in range(3):
        _touch(os.path.join(root, "nesting", f"nest_{i}.svg"), "<svg/>")
    # manifest.csv (header + n_parts rows)
    with open(os.path.join(root, "manifest.csv"), "w", newline="",
              encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["part_id", "material"])
        for i in range(n_parts):
            w.writerow([f"p{i}", materials[i % len(materials)]])
    # placements JSON
    _touch(os.path.join(root, "nesting_placements.json"),
           json.dumps({"units": "mm",
                       "materials": {m: {"sheets": []} for m in materials},
                       "placements": []}))
    # README
    _touch(os.path.join(root, "README.txt"), _GOOD_README)
    if with_validation:
        _touch(os.path.join(root, "validation",
                            "te_sign_v3_cnc_layout_overview.png"), "PNG")


# --------------------------------------------------------------------------- #
#  scan_package
# --------------------------------------------------------------------------- #
def test_scan_package_counts(tmp_path):
    root = str(tmp_path / "pkg")
    _make_good_tree(root, {"baltic_birch_19.05mm": 4, "polycarb_6.35mm": 2},
                    ["baltic_birch", "polycarb"], n_parts=6)
    scan = mh.scan_package(root)
    assert scan["dxf_total"] == 6
    assert scan["dxf_by_folder"] == {"baltic_birch_19.05mm": 4,
                                     "polycarb_6.35mm": 2}
    assert scan["svg_total"] == 6
    assert scan["pdf_total"] == 7 and scan["pdf_has_part_pack"] is True
    assert scan["nesting_total"] == 3
    assert scan["manifest_rows"] == 6
    assert scan["validation_files"] == ["te_sign_v3_cnc_layout_overview.png"]
    assert set(scan["placements"]["materials"]) == {"baltic_birch", "polycarb"}
    assert scan["placements_error"] is None
    assert "do NOT add offsets" in scan["readme_text"]


def test_scan_package_missing_pieces(tmp_path):
    root = str(tmp_path / "empty")
    os.makedirs(root)
    scan = mh.scan_package(root)
    assert scan["dxf_total"] == 0 and scan["svg_total"] == 0
    assert scan["manifest_rows"] is None
    assert scan["placements"] is None
    assert scan["placements_error"] is not None
    assert scan["readme_text"] is None


# --------------------------------------------------------------------------- #
#  check_completeness
# --------------------------------------------------------------------------- #
def test_check_completeness_clean(tmp_path):
    root = str(tmp_path / "pkg")
    _make_good_tree(root, {"a_1mm": 4, "b_2mm": 2}, ["a", "b"], n_parts=6)
    scan = mh.scan_package(root)
    assert mh.check_completeness(scan, 6, ["a", "b"]) == []


def test_check_completeness_dxf_svg_mismatch(tmp_path):
    root = str(tmp_path / "pkg")
    _make_good_tree(root, {"a_1mm": 6}, ["a", "b"], n_parts=6)
    # add a stray extra svg so svg != dxf
    _touch(os.path.join(root, "svg", "a", "extra.svg"), "<svg/>")
    scan = mh.scan_package(root)
    errs = mh.check_completeness(scan, 6, ["a", "b"])
    assert any("svg count 7 != dxf count 6" in e for e in errs)


def test_check_completeness_missing_part_pack(tmp_path):
    root = str(tmp_path / "pkg")
    _make_good_tree(root, {"a_1mm": 6}, ["a"], n_parts=6)
    os.remove(os.path.join(root, "pdf", mh.PART_PACK_PDF))
    scan = mh.scan_package(root)
    errs = mh.check_completeness(scan, 6, ["a"])
    assert any("part-pack PDF" in e for e in errs)
    assert any("pdf count 6 != parts+1 (7)" in e for e in errs)


def test_check_completeness_manifest_mismatch(tmp_path):
    root = str(tmp_path / "pkg")
    _make_good_tree(root, {"a_1mm": 6}, ["a"], n_parts=6)
    # rewrite manifest with the wrong row count
    with open(os.path.join(root, "manifest.csv"), "w", newline="",
              encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["part_id"])
        w.writerow(["only_one"])
    scan = mh.scan_package(root)
    errs = mh.check_completeness(scan, 6, ["a"])
    assert any("manifest rows 1 != parts 6" in e for e in errs)


def test_check_completeness_placements_material_short(tmp_path):
    root = str(tmp_path / "pkg")
    _make_good_tree(root, {"a_1mm": 6}, ["a"], n_parts=6)
    # placements JSON only covers "a"; expect "b" too -> flagged
    scan = mh.scan_package(root)
    errs = mh.check_completeness(scan, 6, ["a", "b"])
    assert any("missing materials ['b']" in e for e in errs)


def test_check_completeness_placements_unparseable(tmp_path):
    root = str(tmp_path / "pkg")
    _make_good_tree(root, {"a_1mm": 6}, ["a"], n_parts=6)
    _touch(os.path.join(root, "nesting_placements.json"), "{not json")
    scan = mh.scan_package(root)
    errs = mh.check_completeness(scan, 6, ["a"])
    assert any("unparseable" in e for e in errs)


def test_check_completeness_readme_missing_sentence(tmp_path):
    root = str(tmp_path / "pkg")
    _make_good_tree(root, {"a_1mm": 6}, ["a"], n_parts=6)
    _touch(os.path.join(root, "README.txt"), "no rule here\n")
    scan = mh.scan_package(root)
    errs = mh.check_completeness(scan, 6, ["a"])
    assert any("do NOT add offsets" in e for e in errs)
    assert any("UNITS: MM" in e for e in errs)


# --------------------------------------------------------------------------- #
#  material_sheet_counts (dedup a two-thickness material)
# --------------------------------------------------------------------------- #
def test_material_sheet_counts_dedup():
    summary = [
        {"material": "plywood", "thickness_label": '3/4"',
         "sheet_name": "4x8 ft (1219.2 x 2438.4 mm) ply",
         "piece_count": 6, "sheet_count": 6},
        {"material": "plywood", "thickness_label": '1"',
         "sheet_name": "4x8 ft (1219.2 x 2438.4 mm) ply",
         "piece_count": 10, "sheet_count": 6},   # same run -> same 6, not +6
        {"material": "polycarb", "thickness_label": '1/4"',
         "sheet_name": "4x8 ft (1219.2 x 2438.4 mm) poly",
         "piece_count": 11, "sheet_count": 2},
    ]
    counts = mh.material_sheet_counts(summary)
    assert counts == {"plywood": 6, "polycarb": 2}
    # total sheets must NOT double-count plywood
    assert sum(counts.values()) == 8


# --------------------------------------------------------------------------- #
#  render_index — all counts LIVE, no hardcoded numbers
# --------------------------------------------------------------------------- #
def _synthetic_summary_and_scan():
    materials_summary = [
        {"material": "baltic_birch", "thickness_label": '3/4"',
         "sheet_name": "4x8 ft (1219.2 x 2438.4 mm) BB",
         "piece_count": 38, "sheet_count": 3},
        {"material": "birch_ply", "thickness_label": '3/4"',
         "sheet_name": "4x8 ft (1219.2 x 2438.4 mm) birch",
         "piece_count": 2, "sheet_count": 1},
        {"material": "plywood", "thickness_label": '3/4"',
         "sheet_name": "4x8 ft (1219.2 x 2438.4 mm) ply",
         "piece_count": 16, "sheet_count": 6},
        {"material": "plywood", "thickness_label": '1"',
         "sheet_name": "4x8 ft (1219.2 x 2438.4 mm) ply",
         "piece_count": 4, "sheet_count": 6},
        {"material": "polycarb", "thickness_label": '1/4"',
         "sheet_name": "4x8 ft (1219.2 x 2438.4 mm) poly",
         "piece_count": 11, "sheet_count": 2},
    ]
    scan = {
        "dxf_total": 71,
        "dxf_by_folder": {"baltic_birch_19.05mm": 38, "birch_ply_19.05mm": 2,
                          "plywood_19.05mm": 16, "plywood_25.4mm": 4,
                          "polycarb_6.35mm": 11},
        "svg_total": 71, "svg_by_material": {},
        "pdf_total": 72, "pdf_has_part_pack": True,
        "nesting_total": 12,
        "validation_files": ["te_sign_v3_threequarter_iso.png"],
        "manifest_rows": 71, "placements": {"materials": {}},
        "placements_error": None, "readme_text": _GOOD_README,
    }
    return materials_summary, scan


def test_render_index_derives_live_counts():
    materials_summary, scan = _synthetic_summary_and_scan()
    mh.ex.CONTACT = TEST_CONTACT
    text = mh.render_index("custom", materials_summary, scan, "2026-07-17",
                           ["check A passed", "check B passed"])
    # header + contact
    assert "TE SIGN v3 — CNC HANDOVER PACKAGE" in text
    assert "Seam mode: custom." in text
    assert TEST_CONTACT in text
    # LIVE piece/material/sheet totals (71 pieces, 4 materials, 3+1+6+2=12 sheets)
    assert "71 physical pieces, 4 materials, 12 stock sheets" in text
    # per-folder dxf breakdown is present verbatim from scan
    assert "baltic_birch_19.05mm" in text and "birch_ply_19.05mm" in text
    # birch_ply folder present (the redesign material)
    assert "birch_ply" in text
    # per-run verification lines echoed
    assert "check A passed" in text and "check B passed" in text
    # single-4x8 note present and honest
    assert "Single-sheet was EVALUATED" in text
    # validation render listed
    assert "te_sign_v3_threequarter_iso.png" in text


def test_render_index_no_hardcoded_stale_counts():
    """Change the live counts -> the rendered totals change with them (guards the
    v1 stale 'TWO sheets' regression)."""
    materials_summary, scan = _synthetic_summary_and_scan()
    # bump baltic_birch to 5 sheets; totals must follow.
    materials_summary[0]["sheet_count"] = 5
    scan["dxf_total"] = 40
    text = mh.render_index("jagged", materials_summary, scan, "2026-07-17", [])
    assert "40 physical pieces" in text
    assert "14 stock sheets" in text   # 5+1+6+2
    assert "Seam mode: jagged." in text


def test_render_index_missing_validation():
    materials_summary, scan = _synthetic_summary_and_scan()
    scan["validation_files"] = []
    text = mh.render_index("custom", materials_summary, scan, "2026-07-17", [])
    assert "none shipped this run" in text


def test_render_index_dual_units_no_5x10():
    """The generated index carries dual-unit 4x8 sheet labels and no '5x10' (all
    stock is 4x8 now)."""
    materials_summary, scan = _synthetic_summary_and_scan()
    text = mh.render_index("custom", materials_summary, scan, "2026-07-17", [],
                           sign_size_mm=(1972.6, 2509.5))
    assert "5x10" not in text
    assert "4x8 ft (1219.2 x 2438.4 mm)" in text
    # the overall envelope note carries a ft approximation too.
    assert "mm (~6.5 x 8.2 ft)" in text


# --------------------------------------------------------------------------- #
#  find_validation_renders
# --------------------------------------------------------------------------- #
def test_find_validation_renders_matches_both_sets(tmp_path):
    rd = str(tmp_path / "renders")
    os.makedirs(rd)
    for name in ("te_sign_v3_cnc_layout_overview.png",
                 "te_sign_v3_threequarter_iso.png",
                 "unrelated_render.png",
                 "te_sign_v3_cnc_layout_notes.txt"):
        _touch(os.path.join(rd, name), "x")
    found = mh.find_validation_renders(rd)
    names = [n for _, n in found]
    assert names == ["te_sign_v3_cnc_layout_overview.png",
                     "te_sign_v3_threequarter_iso.png"]


def test_find_validation_renders_absent_dir(tmp_path):
    assert mh.find_validation_renders(str(tmp_path / "nope")) == []


# --------------------------------------------------------------------------- #
#  make_zip — deterministic
# --------------------------------------------------------------------------- #
def test_make_zip_deterministic_and_single_top(tmp_path):
    root = str(tmp_path / "pkg")
    _make_good_tree(root, {"a_1mm": 3}, ["a"], n_parts=3, with_validation=False)
    z1 = str(tmp_path / "one.zip")
    z2 = str(tmp_path / "two.zip")
    n1, top1 = mh.make_zip(root, z1)
    n2, top2 = mh.make_zip(root, z2)
    assert n1 == n2 and top1 == top2 == "pkg"
    with open(z1, "rb") as f1, open(z2, "rb") as f2:
        assert f1.read() == f2.read()          # byte-identical -> deterministic
    import zipfile
    with zipfile.ZipFile(z1) as zf:
        tops = {name.split("/", 1)[0] for name in zf.namelist()}
        assert tops == {"pkg"}                  # single top folder
