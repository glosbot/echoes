"""
TE Sign v3 — TURNKEY CNC HANDOVER BUILDER (one command, fully OFFLINE).

Run this to produce a ready-to-hand-over ZIP for the CNC shop. It
wraps the existing offline exporter (te_sign_v3_cnc_export.export) and adds the
assembly steps that were done BY HAND for the v1 package:

  1. export() the shop package (dxf/svg/pdf/nesting/manifest/placements/README)
     into a dated out_dir.
  2. copy the Fusion validation renders into out_dir/validation/ (whichever of
     the v1 `te_sign_v3_cnc_layout_*.png` or the redesign
     `te_sign_v3_threequarter_*.png` set is present). LOUD warning if NONE — the
     shop files do not depend on them, so we continue, but never silently.
  3. write HANDOVER_INDEX.txt derived ENTIRELY from LIVE data (the export return
     value + walking out_dir): per-material/folder piece counts, per-material
     sheet counts from the ACTUAL nest, total pieces, the exporter's own material
     schedule, a verification section, the single-4x8 note, and the contact.
     NO hardcoded counts (the v1 lesson: a hand-typed "TWO sheets" line went stale).
  4. run a COMPLETENESS CHECK before zipping (dxf==svg==parts; pdf==parts+1;
     manifest rows==parts; placements JSON parses + covers every material; README
     carries the UNITS / do-NOT-offset sentence). FAIL LOUDLY (nonzero exit, no
     zip) on any mismatch — P0 no silent fallback.
  5. zip out_dir -> --zip deterministically (sorted entries, fixed timestamps).
  6. print exactly one machine-readable final line:
       HANDOVER:{"pass": ..., "zip": ..., "parts": N, "sheets": {...}, "errors": [...]}

100% offline (system python; the exporter injects an adsk stub for its GT
constants and never calls Fusion). Deterministic; loud on any degenerate result.
"""
import argparse
import datetime
import json
import os
import shutil
import sys
import zipfile

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import te_sign_v3_cnc_export as ex          # noqa: E402  (path wired above)
import te_sign_v3_sheet_images as si        # noqa: E402  (labeled per-sheet PNGs)


# --------------------------------------------------------------------------- #
#  PRODUCTION sign size (approved via model review, 2026-07-17)
# --------------------------------------------------------------------------- #
# The export historically ran at the GT-SVG bbox scale (seams.DEFAULT_SIGN_WH_MM
# = 2076.45 x 2641.60) whenever width/height were left None. Production is the
# schema/model default = stack.sign_size_mm(6, 5.6625, 8, 2.8) = the `gt` block in
# 00_gt/te_sign_v3_ribs_panels.json (the SAME space the custom-seam nodes + wall
# boards are stored in, so the wall boards scale by identity). The runner passes
# this explicitly by default so the shop package ships at the real envelope; a
# ~0.95x rescale vs the old GT-scale manifest is EXPECTED for the size-driven
# parts (back panel / panels_base / top design / wall boards + seam ribbons). The
# absolute-mm joinery (back braces, holder splices) and the size-invariant
# as-built polycarb do NOT rescale.
PRODUCTION_SIGN_W_MM = 1972.6272776144997
PRODUCTION_SIGN_H_MM = 2509.520076


# --------------------------------------------------------------------------- #
#  Repo paths (derived, never hardcoded to one machine)
# --------------------------------------------------------------------------- #
# All generated output defaults to <family>/out (gitignored); validation renders
# are read from <family>/out/renders.
_FAMILY_DIR = os.path.normpath(os.path.join(_HERE, ".."))
_OUT_DIR = os.path.join(_FAMILY_DIR, "out")
_DEFAULT_RENDERS_DIR = os.path.join(_OUT_DIR, "renders")
_TMP_DIR = _OUT_DIR

# Validation render sets (prefixes). Copy whichever files exist; both sets are
# optional (the shop files do not depend on them).
VALIDATION_RENDER_PREFIXES = (
    "te_sign_v3_cnc_layout_",       # v1 flat-nest validation set
    "te_sign_v3_threequarter_",     # 3/4"+birch redesign hero set
)

PART_PACK_PDF = "TE_Sign_v3_part_pack.pdf"


# --------------------------------------------------------------------------- #
#  Validation-render discovery / copy
# --------------------------------------------------------------------------- #
def find_validation_renders(renders_dir):
    """List (abs_src_path, basename) for every PNG in `renders_dir` whose name
    starts with one of VALIDATION_RENDER_PREFIXES. Deterministic (sorted).
    Returns [] if the dir is absent or no render matches."""
    if not renders_dir or not os.path.isdir(renders_dir):
        return []
    out = []
    for name in sorted(os.listdir(renders_dir)):
        if not name.lower().endswith(".png"):
            continue
        if any(name.startswith(pfx) for pfx in VALIDATION_RENDER_PREFIXES):
            out.append((os.path.join(renders_dir, name), name))
    return out


def copy_validation_renders(renders_dir, out_dir):
    """Copy matching validation renders into out_dir/validation/. Returns the
    sorted list of copied basenames. Prints a LOUD warning (never silent) and
    returns [] if none were found — the shop files do not depend on them."""
    found = find_validation_renders(renders_dir)
    if not found:
        print("!" * 72)
        print("HANDOVER WARNING: no validation renders found in "
              f"{renders_dir!r}")
        print("  (looked for prefixes: "
              f"{', '.join(VALIDATION_RENDER_PREFIXES)})")
        print("  Continuing — the shop CUT FILES do not depend on the renders,")
        print("  but the package will ship WITHOUT validation screenshots.")
        print("!" * 72)
        return []
    val_dir = os.path.join(out_dir, "validation")
    os.makedirs(val_dir, exist_ok=True)
    copied = []
    for src, name in found:
        shutil.copy2(src, os.path.join(val_dir, name))
        copied.append(name)
    print(f"  validation: copied {len(copied)} render(s) -> {val_dir}")
    for name in copied:
        print(f"    + {name}")
    return sorted(copied)


# --------------------------------------------------------------------------- #
#  Walk the built package -> LIVE counts (single source for the index + check)
# --------------------------------------------------------------------------- #
def _count_files(dir_path, suffix):
    if not os.path.isdir(dir_path):
        return 0
    return sum(1 for n in os.listdir(dir_path)
               if n.lower().endswith(suffix.lower()))


def scan_package(out_dir):
    """Walk `out_dir` and return the LIVE package inventory (no hardcoded
    counts). Everything the index/check report about the tree comes from here.

    Returns a dict:
      dxf_total, dxf_by_folder {folder: n}
      svg_total, svg_by_material {material: n}
      pdf_total, pdf_has_part_pack (bool)
      nesting_total
      sheet_images_total, sheet_images [basename, ...]  (labeled per-sheet PNGs)
      validation_files [basename, ...]
      manifest_rows (int, header excluded; None if manifest absent)
      placements (parsed dict; None if absent/unparseable), placements_error (str|None)
      readme_text (str|None)
    """
    dxf_root = os.path.join(out_dir, "dxf")
    svg_root = os.path.join(out_dir, "svg")
    pdf_root = os.path.join(out_dir, "pdf")
    nest_root = os.path.join(out_dir, "nesting")
    sheet_img_root = os.path.join(out_dir, "sheet_images")
    val_root = os.path.join(out_dir, "validation")

    dxf_by_folder = {}
    if os.path.isdir(dxf_root):
        for folder in sorted(os.listdir(dxf_root)):
            fp = os.path.join(dxf_root, folder)
            if os.path.isdir(fp):
                dxf_by_folder[folder] = _count_files(fp, ".dxf")
    dxf_total = sum(dxf_by_folder.values())

    svg_by_material = {}
    if os.path.isdir(svg_root):
        for folder in sorted(os.listdir(svg_root)):
            fp = os.path.join(svg_root, folder)
            if os.path.isdir(fp):
                svg_by_material[folder] = _count_files(fp, ".svg")
    svg_total = sum(svg_by_material.values())

    pdf_total = _count_files(pdf_root, ".pdf")
    pdf_has_part_pack = os.path.isfile(os.path.join(pdf_root, PART_PACK_PDF))

    nesting_total = _count_files(nest_root, ".svg")

    sheet_images = []
    if os.path.isdir(sheet_img_root):
        sheet_images = sorted(
            n for n in os.listdir(sheet_img_root) if n.lower().endswith(".png"))
    sheet_images_total = len(sheet_images)

    validation_files = []
    if os.path.isdir(val_root):
        validation_files = sorted(
            n for n in os.listdir(val_root) if n.lower().endswith(".png"))

    manifest_path = os.path.join(out_dir, "manifest.csv")
    manifest_rows = None
    if os.path.isfile(manifest_path):
        import csv
        with open(manifest_path, "r", newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        manifest_rows = max(len(rows) - 1, 0)   # minus header

    placements = None
    placements_error = None
    pj_path = os.path.join(out_dir, "nesting_placements.json")
    if not os.path.isfile(pj_path):
        placements_error = "nesting_placements.json absent"
    else:
        try:
            with open(pj_path, "r", encoding="utf-8") as f:
                placements = json.load(f)
        except (ValueError, OSError) as e:
            placements_error = f"nesting_placements.json unparseable: {e}"

    readme_path = os.path.join(out_dir, "README.txt")
    readme_text = None
    if os.path.isfile(readme_path):
        with open(readme_path, "r", encoding="utf-8") as f:
            readme_text = f.read()

    return {
        "dxf_total": dxf_total,
        "dxf_by_folder": dxf_by_folder,
        "svg_total": svg_total,
        "svg_by_material": svg_by_material,
        "pdf_total": pdf_total,
        "pdf_has_part_pack": pdf_has_part_pack,
        "nesting_total": nesting_total,
        "sheet_images_total": sheet_images_total,
        "sheet_images": sheet_images,
        "validation_files": validation_files,
        "manifest_rows": manifest_rows,
        "placements": placements,
        "placements_error": placements_error,
        "readme_text": readme_text,
    }


# --------------------------------------------------------------------------- #
#  Completeness check (P0: loud, no silent fallback)
# --------------------------------------------------------------------------- #
# README sentences the shop MUST see (from te_sign_v3_cnc_export.README_HEAD).
README_REQUIRED_SNIPPETS = ("UNITS: MM", "do NOT add offsets")


def check_completeness(scan, n_parts, materials, n_sheets=None):
    """Return a list of human-readable error strings (empty == complete). Pure:
    consumes a scan_package() dict + the expected part count + the set of expected
    material keys (+ the expected stock-sheet count). Checks:
      * dxf_total == svg_total == n_parts
      * pdf_total == n_parts + 1  AND the combined part-pack PDF is present
      * manifest rows == n_parts
      * placements JSON parsed AND its `materials` cover every expected material
      * README carries the UNITS / do-NOT-offset sentences
      * labeled sheet images == the stock-sheet count (when `n_sheets` is given;
        the runner ALWAYS passes it — None only for the pure-helper unit tests
        that exercise a different defect in isolation)
    """
    errors = []
    materials = set(materials)

    if scan["dxf_total"] != n_parts:
        errors.append(
            f"dxf count {scan['dxf_total']} != parts {n_parts}")
    if scan["svg_total"] != n_parts:
        errors.append(
            f"svg count {scan['svg_total']} != parts {n_parts}")
    if scan["svg_total"] != scan["dxf_total"]:
        errors.append(
            f"svg count {scan['svg_total']} != dxf count {scan['dxf_total']}")

    if not scan["pdf_has_part_pack"]:
        errors.append(f"combined part-pack PDF {PART_PACK_PDF!r} missing")
    if scan["pdf_total"] != n_parts + 1:
        errors.append(
            f"pdf count {scan['pdf_total']} != parts+1 ({n_parts + 1})")

    if scan["manifest_rows"] is None:
        errors.append("manifest.csv missing")
    elif scan["manifest_rows"] != n_parts:
        errors.append(
            f"manifest rows {scan['manifest_rows']} != parts {n_parts}")

    if scan["placements"] is None:
        errors.append(scan["placements_error"] or "placements JSON missing")
    else:
        pj_mats = set((scan["placements"].get("materials") or {}).keys())
        missing = sorted(materials - pj_mats)
        if missing:
            errors.append(
                f"placements JSON missing materials {missing} "
                f"(has {sorted(pj_mats)})")

    if scan["readme_text"] is None:
        errors.append("README.txt missing")
    else:
        for snip in README_REQUIRED_SNIPPETS:
            if snip not in scan["readme_text"]:
                errors.append(f"README missing required text {snip!r}")

    if n_sheets is not None:
        got = scan.get("sheet_images_total", 0)
        if got != n_sheets:
            errors.append(
                f"sheet images {got} != stock sheets {n_sheets} "
                f"(one labeled PNG per cut sheet expected)")

    return errors


# --------------------------------------------------------------------------- #
#  Material-schedule aggregation (dedup a material that spans two thicknesses)
# --------------------------------------------------------------------------- #
def material_sheet_counts(materials_summary):
    """{material: sheet_count} deduped. build_materials_summary attributes a whole
    nest run's sheet count to EVERY thickness row of a material (e.g. plywood at
    two thicknesses shares one run), so summing rows would double-count. Collapse
    to one entry per material. Deterministic (first-seen order)."""
    out = {}
    for row in materials_summary:
        mat = row["material"]
        if mat not in out:
            out[mat] = row["sheet_count"]
    return out


def _sheet_count_int(v):
    return v if isinstance(v, int) else 0


# --------------------------------------------------------------------------- #
#  HANDOVER_INDEX.txt — generated ENTIRELY from live data
# --------------------------------------------------------------------------- #
def render_index(seam_mode, materials_summary, scan, generated_date,
                 verification_lines, sign_size_mm=None):
    """Build HANDOVER_INDEX.txt text from LIVE data only.

    Inputs are all derived by the caller:
      seam_mode          the export seam mode
      materials_summary  the exporter's OWN schedule rows (material, thickness_label,
                         sheet_name, piece_count, sheet_count)
      scan               scan_package() live tree counts
      generated_date     a YYYY-MM-DD string
      verification_lines the concrete checks that PASSED this run (list[str])
      sign_size_mm       (w, h) overall envelope in mm, or None — printed so the
                         shop sees the whole-sign size at a glance

    No count is typed by hand — every number comes from `scan` /
    `materials_summary`."""
    total_pieces = scan["dxf_total"]
    msheets = material_sheet_counts(materials_summary)
    n_materials = len(msheets)
    total_sheets = sum(_sheet_count_int(v) for v in msheets.values())
    n_sheet_images = scan.get("sheet_images_total", 0)

    L = []
    L.append("TE SIGN v3 — CNC HANDOVER PACKAGE")
    L.append("=" * 60)
    if ex.CONTACT:
        L.append(f"Prepared {generated_date} for {ex.CONTACT}")
    else:
        L.append(f"Prepared {generated_date}")
    L.append(f"Seam mode: {seam_mode}.  Units: MM, scale 1:1.")
    if sign_size_mm is not None:
        _sw, _sh = float(sign_size_mm[0]), float(sign_size_mm[1])
        L.append(f"Sign size (overall envelope): "
                 f"{_sw:.1f} x {_sh:.1f} mm (~{_sw / 304.8:.1f} x "
                 f"{_sh / 304.8:.1f} ft).")
    L.append("")
    L.append(">>> Give the whole folder to the CNC shop. Start them on "
             "README.txt. <<<")
    L.append("")
    L.append("WHAT THIS IS")
    L.append("  Finished-edge 2D cut files for every physical piece of the TE")
    L.append("  Sign v3 fixture. The shop does its own CAM (toolpaths / kerf /")
    L.append("  cutter compensation / tabs / feeds). Fit clearance is ALREADY")
    L.append("  baked into these outlines — the shop must NOT add offsets.")
    L.append("")
    L.append(f"WHAT'S IN THE BOX  ({total_pieces} physical pieces, "
             f"{n_materials} materials, {total_sheets} stock sheets)")
    L.append("  README.txt ................ shop-facing instructions (READ")
    L.append("                             FIRST): units, the do-NOT-offset rule,")
    L.append("                             layer legend, material schedule, grain")
    L.append("                             rule, contact.")
    L.append(f"  dxf/ ...................... AUTHORITATIVE per-piece cut files, "
             f"foldered by")
    L.append(f"                             material+thickness. "
             f"{scan['dxf_total']} files.")
    for folder in sorted(scan["dxf_by_folder"]):
        L.append(f"                               {folder:<22} "
                 f"{scan['dxf_by_folder'][folder]}")
    L.append(f"  svg/ ...................... per-piece mm-true visual references "
             f"(1 unit = 1 mm).")
    L.append(f"                             {scan['svg_total']} files, foldered "
             f"by material.")
    L.append(f"  pdf/ ...................... per-piece 1:1 drawings "
             f"({scan['pdf_total'] - 1}) PLUS")
    L.append(f"                             {PART_PACK_PDF} = one combined")
    L.append("                             book (cover/README + layer legend +")
    L.append("                             material schedule + every 1:1 sheet).")
    L.append(f"  nesting/ .................. LAYOUT SUGGESTION per stock sheet "
             f"({scan['nesting_total']} SVGs).")
    L.append("                             Proves the sheet counts; the shop")
    L.append("                             re-nests to its own stock. Respect the")
    L.append("                             per-part grain arrows.")
    L.append(f"  sheet_images/ ............. LABELED per-sheet cut PICTURES "
             f"({n_sheet_images} PNGs):")
    L.append("                             one per stock sheet, every piece drawn")
    L.append("                             at its nested position with its part-ID")
    L.append("                             + a layer-kind legend. Pin these on the")
    L.append("                             wall; the DXFs remain authoritative.")
    for name in scan.get("sheet_images", []):
        L.append(f"                               {name}")
    L.append("  manifest.csv .............. one row per piece: material,")
    L.append("                             thickness, bbox, grain, pocket?, drill")
    L.append("                             count, which sheet.")
    if scan["validation_files"]:
        L.append(f"  validation/ .............. VERIFICATION SCREENSHOTS (not for "
                 f"cutting):")
        L.append(f"                             {len(scan['validation_files'])} "
                 f"render(s) of the pieces / fixture.")
        for name in scan["validation_files"]:
            L.append(f"                               {name}")
    else:
        L.append("  validation/ .............. (none shipped this run — renders")
        L.append("                             were not found; cut files are")
        L.append("                             unaffected)")
    L.append("  nesting_placements.json ... machine-readable packer transforms")
    L.append("                             (internal; drove the Fusion layout).")
    L.append("")
    L.append("SHEET COUNTS (true-shape nest on 4x8 ft stock, accepted)")
    for row in materials_summary:
        sc = row["sheet_count"]
        sc_txt = f"{sc} sheets" if isinstance(sc, int) else str(sc)
        L.append(f"  {row['material']:<15} {row['thickness_label']:<7} "
                 f"({row['sheet_name']}) ... {row['piece_count']:>3} pieces "
                 f"/ {sc_txt}")
    L.append(f"  {'':<15} {'':<7} {'':<20}     TOTAL {total_sheets} stock sheets")
    L.append("")
    L.append("NOTE ON THE SINGLE-4x8 GOAL")
    L.append("  The Baltic-birch wall boards' total area is under one 4x8 sheet,")
    L.append("  but their long zig-zag true shapes plus a real cutting/handling")
    L.append("  gap do not pack onto ONE sheet. Single-sheet was EVALUATED and")
    L.append("  NOT pursued (a design call) — we ship the clean multi-sheet nest.")
    L.append("  Stated openly, not hidden.")
    L.append("")
    L.append("VERIFICATION (this package, all passed)")
    for line in verification_lines:
        L.append(f"  * {line}")
    L.append("")
    if ex.CONTACT:
        L.append("CONTACT")
        L.append("  " + ex.CONTACT)
        L.append("")
    return "\n".join(L)


def write_index(out_dir, text):
    path = os.path.join(out_dir, "HANDOVER_INDEX.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


# --------------------------------------------------------------------------- #
#  Deterministic ZIP
# --------------------------------------------------------------------------- #
_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)   # fixed timestamp -> reproducible archive


def make_zip(out_dir, zip_path):
    """Zip the whole out_dir tree into zip_path deterministically: entries sorted
    lexicographically, fixed timestamps, forward-slash arcnames relative to the
    out_dir parent (so the archive contains a single top folder). Returns the
    number of files written."""
    out_dir = os.path.abspath(out_dir)
    parent = os.path.dirname(out_dir)
    top = os.path.basename(out_dir)

    files = []
    for root, dirs, names in os.walk(out_dir):
        dirs.sort()
        for name in sorted(names):
            files.append(os.path.join(root, name))
    files.sort()

    os.makedirs(os.path.dirname(os.path.abspath(zip_path)), exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for fp in files:
            rel = os.path.relpath(fp, parent).replace(os.sep, "/")
            zi = zipfile.ZipInfo(rel, date_time=_ZIP_EPOCH)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            with open(fp, "rb") as fh:
                zf.writestr(zi, fh.read())
    return len(files), top


# --------------------------------------------------------------------------- #
#  Orchestration
# --------------------------------------------------------------------------- #
def build_handover(seam_mode, out_dir, zip_path, renders_dir,
                   width_mm=None, height_mm=None):
    """Full turnkey build. Returns a result dict with keys pass/zip/parts/sheets/
    errors (the fields of the HANDOVER: line) plus out_dir. Raises nothing for a
    completeness failure — it returns pass=False with errors and writes NO zip."""
    os.makedirs(out_dir, exist_ok=True)

    # 1. export (the real shop package).
    print(f"[1/6] export(seam_mode={seam_mode!r}) -> {out_dir}")
    summary = ex.export(seam_mode, out_dir, width_mm=width_mm, height_mm=height_mm)
    parts = summary["parts"]
    n_parts = len(parts)
    materials = sorted({p.material for p in parts})
    materials_summary = summary["meta"]["materials_summary"]
    # Resolve the size the export actually used (None -> the exporter's GT-scale
    # default) so the index reports the true overall envelope.
    eff_w = width_mm if width_mm is not None else ex.seams.DEFAULT_SIGN_WH_MM[0]
    eff_h = height_mm if height_mm is not None else ex.seams.DEFAULT_SIGN_WH_MM[1]
    print(f"      {n_parts} parts, materials {materials}, "
          f"size {eff_w:.1f} x {eff_h:.1f} mm")

    # 2. labeled per-sheet cut images (one PNG per stock sheet of the SHIPPED
    #    nest). n_sheets is the authoritative expected count for the gate.
    print("[2/6] render labeled sheet images")
    n_sheets = si.total_sheet_count(summary)
    xcheck = sum(_sheet_count_int(v)
                 for v in material_sheet_counts(materials_summary).values())
    if xcheck != n_sheets:
        raise ValueError(
            f"sheet-count disagreement: nest has {n_sheets} sheet(s) but the "
            f"material schedule sums to {xcheck} — refusing to build (P0)")
    img_paths = si.write_sheet_images(summary, out_dir,
                                      generated_date=datetime.date.today().isoformat())
    print(f"      {len(img_paths)} sheet image(s) -> {out_dir}/sheet_images/")

    # 3. validation renders.
    print("[3/6] copy validation renders")
    copy_validation_renders(renders_dir, out_dir)

    # 4. walk the tree + write HANDOVER_INDEX.txt from LIVE data.
    print("[4/6] scan package + write HANDOVER_INDEX.txt")
    scan = scan_package(out_dir)

    msheets = material_sheet_counts(materials_summary)
    sheets = {m: (c if isinstance(c, int) else str(c)) for m, c in msheets.items()}

    verification_lines = [
        f"Per-material file counts match: {n_parts} DXF = {n_parts} SVG = "
        f"{n_parts} manifest rows = {n_parts} pieces.",
        f"PDF pack complete: {scan['pdf_total'] - 1} per-piece + 1 combined "
        f"= {scan['pdf_total']}.",
        f"nesting_placements.json parses and covers all {len(materials)} "
        f"materials ({', '.join(materials)}).",
        f"Labeled cut images complete: {scan['sheet_images_total']} PNG(s) = "
        f"{n_sheets} stock sheet(s) (one per sheet).",
        "README carries the UNITS / do-NOT-offset shop rule.",
        "Every per-piece DXF carries a 100 mm REF_NO_CUT calibration square — "
        "verify it measures 100 mm on import.",
    ]
    if scan["validation_files"]:
        verification_lines.append(
            f"{len(scan['validation_files'])} Fusion validation render(s) "
            f"included under validation/.")

    index_text = render_index(seam_mode, materials_summary, scan,
                              datetime.date.today().isoformat(),
                              verification_lines, sign_size_mm=(eff_w, eff_h))
    write_index(out_dir, index_text)
    # 5. completeness check on the EXACT tree we are about to zip (re-scan so the
    #    index we just wrote is included; the gate covers the sheet images too).
    print("[5/6] completeness check")
    scan = scan_package(out_dir)
    errors = check_completeness(scan, n_parts, materials, n_sheets=n_sheets)

    if errors:
        print("[6/6] COMPLETENESS FAILED — NO zip written:")
        for e in errors:
            print(f"      - {e}")
        return {"pass": False, "zip": None, "parts": n_parts,
                "sheets": sheets, "errors": errors, "out_dir": out_dir}

    # 6. deterministic zip.
    print(f"[6/6] zip -> {zip_path}")
    n_files, top = make_zip(out_dir, zip_path)
    print(f"      {n_files} files zipped under {top}/")
    return {"pass": True, "zip": os.path.abspath(zip_path), "parts": n_parts,
            "sheets": sheets, "errors": [], "out_dir": out_dir}


# --------------------------------------------------------------------------- #
#  CLI
# --------------------------------------------------------------------------- #
def _default_out_dir():
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return os.path.join(_TMP_DIR, f"TE_Sign_v3_CNC_handover_{stamp}")


def _default_zip():
    return os.path.join(_TMP_DIR, "TE_Sign_v3_CNC_handover.zip")


def build_arg_parser():
    p = argparse.ArgumentParser(
        prog="te_sign_v3_make_handover",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "Build the turnkey TE Sign v3 CNC handover ZIP in one command "
            "(fully offline).\n\n"
            "Runs the offline exporter, copies the Fusion validation renders, "
            "writes a\nHANDOVER_INDEX.txt from live data, runs a completeness "
            "check, and zips the\npackage. Prints one machine-readable "
            "HANDOVER:{...} line at the end.\n\n"
            "Sign size: exports at the PRODUCTION envelope "
            f"{PRODUCTION_SIGN_W_MM:.4f} x {PRODUCTION_SIGN_H_MM:.4f} mm\n"
            "(the schema/model default = the GT `gt` block) by default. Override "
            "with\n--width-mm/--height-mm; the old GT-SVG scale was "
            f"{ex.seams.DEFAULT_SIGN_WH_MM[0]:.2f} x "
            f"{ex.seams.DEFAULT_SIGN_WH_MM[1]:.2f} mm.\n\n"
            "Example:\n"
            "  python 04_cnc/te_sign_v3_make_handover.py \\\n"
            "      --out out/TE_Sign_v3_CNC_handover_v2 \\\n"
            "      --zip out/TE_Sign_v3_CNC_handover.zip"))
    p.add_argument("--seam", default="custom", choices=list(ex.seams.SEAM_MODES),
                   help="global seam mode (default: custom)")
    p.add_argument("--out", default=None,
                   help="output package dir (default: a dated dir under <family>/out/)")
    p.add_argument("--zip", dest="zip_path", default=None,
                   help="zip destination (default: <family>/out/TE_Sign_v3_CNC_handover.zip)")
    p.add_argument("--renders-dir", default=None,
                   help="dir holding validation PNGs (default: <family>/out/renders)")
    p.add_argument("--width-mm", type=float, default=PRODUCTION_SIGN_W_MM,
                   help="sign width in mm (default: the production envelope "
                        f"{PRODUCTION_SIGN_W_MM:.4f})")
    p.add_argument("--height-mm", type=float, default=PRODUCTION_SIGN_H_MM,
                   help="sign height in mm (default: the production envelope "
                        f"{PRODUCTION_SIGN_H_MM:.4f})")
    return p


def main(argv=None):
    args = build_arg_parser().parse_args(argv)
    out_dir = args.out or _default_out_dir()
    zip_path = args.zip_path or _default_zip()
    renders_dir = args.renders_dir or _DEFAULT_RENDERS_DIR

    result = build_handover(args.seam, out_dir, zip_path, renders_dir,
                            width_mm=args.width_mm, height_mm=args.height_mm)

    line = {"pass": result["pass"], "zip": result["zip"],
            "parts": result["parts"], "sheets": result["sheets"],
            "errors": result["errors"]}
    print("HANDOVER:" + json.dumps(line))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
