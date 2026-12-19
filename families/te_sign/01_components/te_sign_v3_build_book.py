"""
TE Sign — Build Book data extraction (fabrication package data path), v4.

The one-press "Export Build Book" flow rebuilds the fixture, then this module
collects EVERYTHING a builder / CNC shop needs into ONE structured JSON on disk
(out/te_sign_v3_build_book_data.json, `schema te_sign_v3_build_book/5`). An external
reportlab composer (design/TE_Sign/04_build_book/te_sign_v3_compose_build_book.py)
turns that JSON into the print-ready picture-style PDF.

v4 (2026-07-03 W7) brings the emitted data current with the
v3.3 PANELIZED fixture — 11 cut polycarb panels + a CNC "came" HOLDER
(panels_base) recessed FLUSH in the wall groove + a welded full-trace top-design
lattice + a 2-piece split of back/holder/top along ONE shared seam
(seam_mode = jagged / vertical / horizontal). vs v2/v3 (a single polycarb sheet,
ribs ON, no holder, no seam) the data changed shape substantially:

  - v3.1 stack z from te_sign_v3_stack (incl. the LIVE top thickness), reported from
    the ACTUAL built body z-spans (holder + back panel extend below/behind for
    splices/braces — the stack constants alone would be wrong).
  - 11-panel table (id, bbox, area, sheet-fit, holder-pocket note).
  - panels_base section (came params, the active seam mode + polyline, splice
    positions, A/B halves + bboxes).
  - back-panel pieces (BP_A/BP_B) + rear splice braces.
  - top-design A/B halves.
  - a WALL-GROOVE spec row ("rout 25.4 deep BEFORE wall assembly").
  - a fastener / hardware BOM group.
  - corrected stock strings (1/4" polycarb PANELS, 3/4" holder, 3/4" birch top).
  - a part-level ID scheme (book + filenames only; engraving was declined).
  - the seam polyline + cut nodes for the ONE-SEAM diagram page.

Single source of truth (P0: no second hardcoded copy):
  - stock / material strings and thicknesses come from te_sign_v3_stack.py + each
    layer component's schema header,
  - the seam (mode, polyline, cut nodes, half bboxes) comes from te_sign_v3_seams —
    the SAME ONE seam every split layer + the CNC exporter consume,
  - panel polygons + sheet sizes come from te_sign_v3_panels (the SAME faces
    te_sign_v3_front_panel builds),
  - came / holder params come from the built panels_base `res` dict,
  - the segment centerline cut list is read from the ACTUAL TE_Sign sketch lines,
  - the 2x2 rib ACTUAL cut length (only if ribs are enabled) is MEASURED from the
    built body (oriented bounding box), not read from the JSON.

ADSK-FREE GUARANTEE (for offline unit tests): every PURE calculation
(feet-inches, wall cut list, rib crossings, part-ID assignment, panel table,
stack z, seam data, stock, BOM, hardware) is a module-level function that does
NOT touch adsk. Only `collect` and the two small measurement helpers
(`_measure_ribs`, `_segment_cut_list`) read BRep bodies / the measureManager /
sketch curves. NO modals — callers print tracebacks to stdout.
"""
import json
import math
import os

try:                              # adsk is only needed by the measurement path.
    import adsk.core
    import adsk.fusion
    _HAVE_ADSK = True
except Exception:                 # offline (unit tests) — pure functions still run.
    _HAVE_ADSK = False

import te_sign_v3
import te_sign_v3_stack as stack
import te_sign_v3_dowels as dowels
import te_sign_v3_outline as outline
import te_sign_v3_seams as seams
import te_sign_v3_panels as panels
import te_sign_v3_latch_guides


# Generated build-book data lands in <family>/out (gitignored).
DATA_JSON_PATH = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..", "out", "te_sign_v3_build_book_data.json"))

RIB_JSON_RELPATH = os.path.join("..", "00_gt", "te_sign_v3_ribs_panels.json")

SCHEMA_VERSION = "te_sign_v3_build_book/5"


# --------------------------------------------------------------------------- #
#  Imperial formatting helpers (PURE)
# --------------------------------------------------------------------------- #
def mm_to_ft_in(mm):
    """mm -> (feet:int, inches:float remainder) e.g. 2076.45 -> (6, 9.75)."""
    total_in = float(mm) / stack.MM_PER_IN
    feet = int(total_in // 12)
    inches = total_in - feet * 12
    return feet, inches


def ft_in_text(mm):
    """mm -> a builder-friendly feet-inches string, e.g. 6'-9 3/4\"."""
    feet, inches = mm_to_ft_in(mm)
    return te_sign_v3.format_feet_inches(feet, inches)


def in_text(mm):
    return f"{float(mm) / stack.MM_PER_IN:.2f} in"


def _thk_label(mm):
    """A '3/4\"'-style actual-inch label for a thickness/section dim."""
    return f'{float(mm) / stack.MM_PER_IN:.3g}"'


# --------------------------------------------------------------------------- #
#  Geometry helpers (PURE — pure math on mm polygons)
# --------------------------------------------------------------------------- #
def _polygon_perimeter_mm(polygon):
    n = len(polygon)
    return sum(
        math.hypot(polygon[(i + 1) % n][0] - polygon[i][0],
                   polygon[(i + 1) % n][1] - polygon[i][1])
        for i in range(n))


def _polygon_area_mm2(polygon):
    return abs(outline.signed_area(polygon))


def _bbox_mm(polygon):
    x0, y0, x1, y1 = outline.polygon_bbox(polygon)
    return {"w_mm": round(x1 - x0, 2), "h_mm": round(y1 - y0, 2)}


# --------------------------------------------------------------------------- #
#  Stock strings — pulled from te_sign_v3_stack (single source of truth) (PURE)
# --------------------------------------------------------------------------- #
def stock_summary(top_thickness_mm=None, n=stack.WALL_LAYER_COUNT_DEFAULT):
    """The GT stock table, derived from te_sign_v3_stack constants (not a second
    hardcoded copy). v4 corrects the stock strings to the PANELIZED fixture:
    the polycarb is 1/4" PANELS (not a 3/4" sheet), the holder is 3/4" ply, and the
    top design defaults to 3/4" birch (tunable). `top_thickness_mm` (live) overrides the
    module default so the label tracks the built part. `n` (wall_layer_count)
    drives the LAYERED-wall total height (n-dependent; the old fixed OUTER_WALL
    height constant is retired)."""
    top_thk = stack.top_design_thickness_mm(top_thickness_mm)
    wall_height_mm = stack.wall_stack_height_mm(n)
    return {
        "back_panel": {
            "material": '3/4" plywood',
            "thickness_mm": round(stack.BACK_PANEL_THICKNESS_MM, 2),
            "thickness_in": _thk_label(stack.BACK_PANEL_THICKNESS_MM),
            "sheet": "5x10 plywood (1524 x 3048 mm)",
        },
        "ribs": {
            "material": "2x2 rod (lumber)",
            "section_mm": [round(stack.RIB_STOCK_MM, 2), round(stack.RIB_STOCK_MM, 2)],
            "section_in": f"{_thk_label(stack.RIB_STOCK_MM)} x {_thk_label(stack.RIB_STOCK_MM)}",
        },
        "outer_wall": {
            "material": '3/4" Baltic birch (layered wall)',
            "section_mm": [round(stack.WALL_LAYER_THICKNESS_MM, 2),
                           round(wall_height_mm, 2)],
            "section_in": f"{n} layers x {_thk_label(stack.WALL_LAYER_THICKNESS_MM)}",
        },
        "panels_base": {
            "material": '3/4" plywood (CNC holder)',
            "thickness_mm": round(stack.PANEL_BASE_THICKNESS_MM, 2),
            "thickness_in": _thk_label(stack.PANEL_BASE_THICKNESS_MM),
            "sheet": "5x10 plywood (1524 x 3048 mm)",
        },
        "front_panel": {
            "material": '1/4" B48 polycarbonate panels',
            "thickness_mm": round(stack.PANEL_POLY_THICKNESS_MM, 2),
            "thickness_in": _thk_label(stack.PANEL_POLY_THICKNESS_MM),
            "sheet": "4x8 polycarb (1219.2 x 2438.4 mm)",
        },
        "top_design": {
            "material": '3/4" birch plywood (opaque cut)',
            "thickness_mm": round(top_thk, 2),
            "thickness_in": _thk_label(top_thk),
            "sheet": "5x10 birch (1524 x 3048 mm)",
        },
    }


# --------------------------------------------------------------------------- #
#  Stack z-spans (PURE) — the v3.1 panelized stack, live top thickness.
# --------------------------------------------------------------------------- #
def stack_z(top_thickness_mm=None, back_z0_mm=None, panels_base_z0_mm=None,
            n=stack.WALL_LAYER_COUNT_DEFAULT, poly_thickness_mm=None):
    """The v3.1 PANELIZED layer stack z-spans (mm). `top_thickness_mm` (live)
    drives the top-design span; `back_z0_mm` / `panels_base_z0_mm` (live, from the
    built bodies) let the reported spans include the rear back-panel splice braces
    and the underside holder splices (which extend the built z below the nominal
    stack constants). Falls back to the stack constants when not supplied.

    `n` (wall_layer_count) drives every n-DEPENDENT plane: the wall top, the flush
    plane, the emergent groove, the panels_base and polycarb rebate spans, and the
    top-design z0 (the old FIXED z-plane constants are retired). `poly_thickness_mm`
    (live) drives the polycarb rebate depth.

    Everything else is a stack constant (single source: te_sign_v3_stack)."""
    top_thk = stack.top_design_thickness_mm(top_thickness_mm)
    flush_z = stack.flush_top_z_mm(n)
    pb_z0_nominal = stack.panel_base_z_span_mm(n)[0]
    poly_z0 = stack.panel_rebate_z(n, poly_thickness_mm)[0]
    back_z0 = stack.BACK_PANEL_Z0_MM if back_z0_mm is None else float(back_z0_mm)
    pb_z0 = pb_z0_nominal if panels_base_z0_mm is None else float(panels_base_z0_mm)
    top_z0 = stack.top_design_v3_z0_mm(n)
    top_z1 = top_z0 + top_thk
    return {
        # (back panel rear face may drop below 0 when the rear braces are on.)
        "back_panel_z": [round(back_z0, 2), round(stack.BACK_PANEL_Z1_MM, 2)],
        "ribs_z": [round(stack.RIBS_Z0_MM, 2), round(stack.RIBS_Z1_MM, 2)],
        "outer_wall_z": [round(stack.OUTER_WALL_Z0_MM, 2), round(stack.wall_z1_mm(n), 2)],
        "wall_groove_z": [round(stack.wall_groove_z0_mm(n), 2), round(flush_z, 2)],
        # (holder bottom may drop below the nominal span when the underside splices are on.)
        "panels_base_z": [round(pb_z0, 2), round(flush_z, 2)],
        "front_panel_z": [round(poly_z0, 2), round(flush_z, 2)],
        "top_design_z": [round(top_z0, 2), round(top_z1, 2)],
        "flush_plane_z_mm": round(flush_z, 2),
        "total_depth_mm": round(top_z1 - back_z0, 2),
    }


# --------------------------------------------------------------------------- #
#  Wall inner-top groove spec row (PURE)
# --------------------------------------------------------------------------- #
def wall_groove_spec(pb_border_width_mm=None, pb_fit_clearance_mm=None,
                     n=stack.WALL_LAYER_COUNT_DEFAULT):
    """The wall inner-top groove the panels_base holder seats FLUSH into. The
    groove WIDTH == border + fit clearance (reconciled by the model so the border
    seats and the outer lip conceals it); the groove DEPTH (in z) == the groove
    depth constant (25.4 = 1", routable). `n` (wall_layer_count) drives the
    n-DEPENDENT z-span (z1 = the flush plane). Rout it BEFORE wall assembly."""
    pb_defaults = _pb_defaults()
    border = pb_defaults["pb_border_width_mm"] if pb_border_width_mm is None else float(pb_border_width_mm)
    fit = pb_defaults["pb_fit_clearance_mm"] if pb_fit_clearance_mm is None else float(pb_fit_clearance_mm)
    groove_w = border + fit
    z0, z1 = stack.wall_groove_z_span_mm(n)
    depth = z1 - z0
    return {
        "depth_mm": round(depth, 2),
        "depth_in": _thk_label(depth),
        "width_mm": round(groove_w, 2),
        "width_in": round(groove_w / stack.MM_PER_IN, 3),
        "z_span_mm": [round(z0, 2), round(z1, 2)],
        "on_face": "inner-top (cut DOWN from the wall top on the inner face)",
        "note": (f"Rout a {round(groove_w, 1)} mm wide x {round(depth, 1)} mm deep groove "
                 "into the INNER TOP edge of the top wall layer BEFORE stacking the walls; "
                 f"the 1\" panels_base holder drops in and seats flush at z {round(z1, 2)}."),
    }


def _pb_defaults():
    """panels_base schema defaults WITHOUT importing the adsk-touching component
    (so this stays pure). Kept in sync with te_sign_v3_panels_base.get_defaults();
    the values are re-derived from the same constants where possible."""
    return {
        "pb_strip_width_in": 1.5,
        "pb_border_width_mm": 25.0,
        "pb_fit_clearance_mm": 0.5,
        "pb_rebate_width_in": 0.375,
        "pb_splice_span_mm": 300.0,
        "pb_splice_thickness_mm": 19.05,
    }


# --------------------------------------------------------------------------- #
#  Seam data (PURE) — the ONE shared seam every split layer + the CNC use.
# --------------------------------------------------------------------------- #
def seam_data(seam_mode, width_mm, height_mm):
    """The ONE global seam (te_sign_v3_seams) for the whole fixture: the mode, the mm
    polyline (drives the one-seam diagram), the cut nodes (jagged only), and the
    two silhouette halves' bboxes + 5x10 fit. Single source — the same seam the
    back panel, panels_base holder, and top design all split along."""
    seam = seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
    return {
        "mode": seam_mode,
        "polyline_mm": [[round(x, 2), round(y, 2)] for (x, y) in seam["polyline_mm"]],
        "cut_nodes_mm": [[round(x, 2), round(y, 2)] for (x, y) in seam["cut_nodes_mm"]],
        "num_cut_nodes": seam["num_cut_nodes"],
        "entry_exit_mm": [[round(seam["entry_exit_mm"][0][0], 2),
                           round(seam["entry_exit_mm"][0][1], 2)],
                          [round(seam["entry_exit_mm"][1][0], 2),
                           round(seam["entry_exit_mm"][1][1], 2)]],
        "poly_A_mm": [[round(x, 2), round(y, 2)] for (x, y) in seam["poly_A_mm"]],
        "poly_B_mm": [[round(x, 2), round(y, 2)] for (x, y) in seam["poly_B_mm"]],
        "half_bbox_mm": {"A": [round(v, 2) for v in seam["half_bbox_mm"]["A"]],
                         "B": [round(v, 2) for v in seam["half_bbox_mm"]["B"]]},
        "half_area_mm2": {"A": seam["half_area_mm2"]["A"],
                          "B": seam["half_area_mm2"]["B"]},
        "half_fit_margin_mm": {"A": seam["half_fit_margin_mm"]["A"],
                               "B": seam["half_fit_margin_mm"]["B"]},
        "halves_fit_5x10": bool(seam["halves_fit_5x10"]),
        "sheet_5x10_mm": [round(panels.PLYWOOD_SHEET_MM[0], 1),
                          round(panels.PLYWOOD_SHEET_MM[1], 1)],
    }


# --------------------------------------------------------------------------- #
#  11-panel table (PURE) — the SAME faces te_sign_v3_front_panel builds.
# --------------------------------------------------------------------------- #
def panel_table(width_mm, height_mm):
    """The polycarb panel table: id, bbox, area, and 4x8-sheet fit. Reads the
    LOCKED designer panel polygons from the panels JSON — the SAME `panels[]`
    array te_sign_v3_front_panel.load_panels() and the CNC exporter consume (single
    source; these 11 faces are FINAL per the design, not re-traced here). Bboxes/areas
    are the nominal panel faces (the as-built CNC fit shape trims 0.5 mm seat
    clearance + holder/wall intrusions — see the CNC manifest for as-built)."""
    faces = _load_locked_panels()
    rows = []
    total_area = 0.0
    sheet = panels.POLYCARB_SHEET_MM
    for f in faces:
        poly = f["polygon_mm"]
        x0, y0, x1, y1 = outline.polygon_bbox(poly)
        w, h = round(x1 - x0, 2), round(y1 - y0, 2)
        area = round(abs(outline.signed_area(poly)), 1)
        total_area += area
        cx = round(sum(p[0] for p in poly) / len(poly), 2)
        cy = round(sum(p[1] for p in poly) / len(poly), 2)
        rows.append({
            "id": f["id"],
            "bbox_w_mm": w, "bbox_h_mm": h,
            "x0_mm": round(x0, 2), "y0_mm": round(y0, 2),
            "area_mm2": area,
            "area_ft2": round(area / (304.8 * 304.8), 3),
            "fits_4x8": bool(panels.fits_sheet(w, h, sheet)),
            "centroid_mm": [cx, cy],
        })
    return {
        "count": len(rows),
        "rows": rows,
        "total_area_mm2": round(total_area, 1),
        "total_area_ft2": round(total_area / (304.8 * 304.8), 2),
        "sheet_4x8_mm": [round(sheet[0], 1), round(sheet[1], 1)],
        "all_fit_4x8": all(r["fits_4x8"] for r in rows),
        "pocket_note": ("Each panel seats top-flush in the holder rebate (pocket depth "
                        f"{round(stack.PANEL_POLY_THICKNESS_MM, 2)} mm); the shop cuts each "
                        "panel to the AS-BUILT fit shape (0.5 mm seat clearance already in "
                        "the CNC DXF)."),
    }


def _load_locked_panels(path=None):
    """The LOCKED polycarb panel polygons (mm) from the panels JSON `panels[]`
    array — the SAME faces te_sign_v3_front_panel.load_panels() + the CNC exporter
    consume (single source; these 11 faces are locked). Returns
    [{id, polygon_mm}] with each polygon de-closed (no duplicated closing vertex)."""
    p = path or os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), RIB_JSON_RELPATH))
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    entries = data.get("panels")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"panels JSON {p}: no non-empty 'panels' array (need the locked faces)")
    out = []
    for k, entry in enumerate(entries):
        poly = entry["polygon_mm"]
        pts = [(float(px), float(py)) for px, py in poly]
        if len(pts) >= 2 and pts[0] == pts[-1]:
            pts = pts[:-1]
        pid = str(entry.get("id") or f"P{k + 1}")
        if pid and pid[0] in ("P", "p") and pid[1:].isdigit():
            pid = f"P{int(pid[1:]):02d}"
        out.append({"id": pid, "polygon_mm": pts})
    return out


# --------------------------------------------------------------------------- #
#  Wall board cut list (PURE)
# --------------------------------------------------------------------------- #
def wall_board_cut_list(polygon):
    """Per-board 2x6 wall cut list, one board per polygon edge, from the SAME
    outline the wall layer builds from (single source). Each row carries the
    board's cut length plus the joint (included) angle between it and each
    neighbouring board; each end is mitred to HALF that joint angle so the boards
    close the corner. `convex_*` flags a peak (miter cut on the outside) vs a notch
    (cut on the inside). Pure math on the mm polygon."""
    n = len(polygon)
    if n < 3:
        return [], 0.0

    def corner(prev, cur, nxt):
        v1 = (prev[0] - cur[0], prev[1] - cur[1])
        v2 = (nxt[0] - cur[0], nxt[1] - cur[1])
        d1 = math.hypot(*v1) or 1.0
        d2 = math.hypot(*v2) or 1.0
        cosv = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (d1 * d2)))
        ang = math.degrees(math.acos(cosv))
        ax, ay = cur[0] - prev[0], cur[1] - prev[1]
        bx, by = nxt[0] - cur[0], nxt[1] - cur[1]
        return ang, (ax * by - ay * bx) > 0.0

    rows = []
    total = 0.0
    for i in range(n):
        a = polygon[i]
        b = polygon[(i + 1) % n]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        total += L
        a_ang, a_convex = corner(polygon[(i - 1) % n], a, b)
        b_ang, b_convex = corner(a, b, polygon[(i + 2) % n])
        feet, inches = mm_to_ft_in(L)
        rows.append({
            "id": f"W{i + 1:02d}",
            "length_mm": round(L, 1),
            "length_in": round(L / stack.MM_PER_IN, 2),
            "length_ftin": te_sign_v3.format_feet_inches(feet, inches),
            "start_joint_deg": round(a_ang, 1), "start_miter_deg": round(a_ang / 2.0, 1),
            "start_convex": bool(a_convex),
            "end_joint_deg": round(b_ang, 1), "end_miter_deg": round(b_ang / 2.0, 1),
            "end_convex": bool(b_convex),
        })
    return rows, round(total, 1)


# --------------------------------------------------------------------------- #
#  Rib crossings (PURE)
# --------------------------------------------------------------------------- #
def count_rib_crossings(rib_rows):
    """Number of rib-vs-rib crossings (sticks that intersect and would need a
    half-lap notch). Strict segment intersection on the measured rib endpoints;
    ribs sharing an endpoint are not counted."""
    def ccw(o, p, q):
        return (q[1] - o[1]) * (p[0] - o[0]) - (p[1] - o[1]) * (q[0] - o[0])

    def crosses(p1, p2, p3, p4):
        d1, d2 = ccw(p3, p4, p1), ccw(p3, p4, p2)
        d3, d4 = ccw(p1, p2, p3), ccw(p1, p2, p4)
        return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))

    segs = [((r["x1_mm"], r["y1_mm"]), (r["x2_mm"], r["y2_mm"])) for r in rib_rows]
    cnt = 0
    for i in range(len(segs)):
        a, b = segs[i]
        for j in range(i + 1, len(segs)):
            c, d = segs[j]
            if a in (c, d) or b in (c, d):
                continue
            if crosses(a, b, c, d):
                cnt += 1
    return cnt


# --------------------------------------------------------------------------- #
#  Latch marker positions (PURE)
# --------------------------------------------------------------------------- #
def latch_positions(width_mm, height_mm, count):
    """Latch marker positions (x,y mm on the outline perimeter + outward normal),
    reusing the SAME sampler the latch_guides layer builds from, so the wall-plan
    latch ticks land exactly where the physical latch markers are. CCW polygon ->
    outward normal is to the RIGHT of travel (nx,ny)=(uy,-ux)."""
    if not count or count < 2:
        return []
    polygon = outline.outline_polygon_mm(width_mm, height_mm)  # CCW
    samples = te_sign_v3_latch_guides.TeSignV3LatchGuides._perimeter_points(polygon, count)
    out = []
    for k, ((px, py), (ux, uy)) in enumerate(samples):
        nx, ny = uy, -ux
        out.append({
            "id": f"L{k + 1:02d}",
            "x_mm": round(px, 1), "y_mm": round(py, 1),
            "nx": round(nx, 4), "ny": round(ny, 4),
        })
    return out


# --------------------------------------------------------------------------- #
#  Part-level ID scheme (PURE) — book / filenames ONLY, NOT engraved.
# --------------------------------------------------------------------------- #
#  engraving was declined; these IDs label parts in the book + the CNC DXF
#  filenames only. They mirror the physical parts the CNC exporter emits
#  (te_sign_v3_cnc_export): back panel BP_A/BP_B + back_brace_##, holder
#  panels_base_A/B + pb_splice_##, top_design_A/B, polycarb P01..P11.
def part_id_scheme(seam_mode, panel_count, brace_count, splice_count,
                   ribs_present=False, rib_count=0, latch_count=0):
    """The full part-ID list for the book, grouped by physical piece. Returns a
    list of {group, ids, material, note} rows. Deterministic; matches the CNC
    exporter's part_ids so the book cross-references the manifest cleanly."""
    groups = []
    groups.append({
        "group": "Back panel (3/4\" ply)",
        "ids": ["BP_A", "BP_B"] + [f"back_brace_{i:02d}" for i in range(1, brace_count + 1)],
        "note": "2 halves on the shared seam + rear splice plates (hidden behind).",
    })
    groups.append({
        "group": "Panels base / holder (1\" ply)",
        "ids": ["panels_base_A", "panels_base_B"]
               + [f"pb_splice_{i:02d}" for i in range(1, splice_count + 1)],
        "note": "2 halves on the shared seam + underside splice plates (hidden in the strip shadow).",
    })
    groups.append({
        "group": "Top design (1\" ply)",
        "ids": ["top_design_A", "top_design_B"],
        "note": "2 halves on the shared seam; glue-laminated flat on the flush top.",
    })
    groups.append({
        "group": "Polycarb panels (1/4\")",
        "ids": [f"P{i:02d}" for i in range(1, panel_count + 1)],
        "note": "cut-to-fit panels seated flush in the holder rebates.",
    })
    if ribs_present and rib_count:
        groups.append({
            "group": "Internal ribs (2x2)",
            "ids": [f"S{i:02d}" for i in range(1, rib_count + 1)],
            "note": "optional 2x2 stiffeners on the back panel (default OFF).",
        })
    if latch_count:
        groups.append({
            "group": "Side draw latches (hardware)",
            "ids": [f"L{i:02d}" for i in range(1, latch_count + 1)],
            "note": "positions only — the latches are bought hardware, not cut parts.",
        })
    return groups


# --------------------------------------------------------------------------- #
#  Fastener / hardware BOM (PURE)
# --------------------------------------------------------------------------- #
def hardware_bom(brace_count, splice_count, latch_count,
                 f1_screw_count=0, f2_screw_count=0, dowel_count=0,
                 f2_screw_length_mm=None, dowel_length_mm=None):
    """The fastener / hardware bill for the assembly the model can't cut for you.
    Counts derive from the built splice / brace / latch / fastener / dowel counts
    (single source). Quantities are per-plate estimates flagged as such.

    CHUNK 3: the NEW two-tier fastening bill —
      * F1 = base->top SANDWICH screw (1/4"-20 x 1" BUTTON-HEAD, BHCS), driven UP
        from the panels_base bottom into a knife-thread insert in the top design
        (T1). Qty = the placed F1 clearance count (== 2*fastener_count_per_half).
      * F2 = base->wall screw (1/4"-20 x n", SHCS; 4" at n=5), driven from the back
        through the stack into a knife-thread insert in the panels_base border ring
        (T2). Qty = the placed F2 clearance count (== 2*base_fastener_count_per_half).
      * Threaded inserts: T1 (top design) qty 12; T2 (panels_base) qty 8. In the
        3/4" stock the T1/T2 pockets leave a 5.35 mm web — DEPTH-STOP DRILL.
      * Dowel alignment pins qty D1 (the placed dowel count), length `dowel_length_mm`.
    `f2_screw_length_mm` (live, from stack.recommended_screw_length_mm(2, n))
    drives the F2 screw length label; `dowel_length_mm` (live, stack height + max
    pocket depth) drives the dowel-pin length label."""
    rows = []
    if f1_screw_count:
        rows.append({
            "item": "F1 sandwich screws", "qty": f1_screw_count,
            "spec": '1/4"-20 x 1" button-head cap screw (BHCS)',
            "note": ("drive UP from the panels_base BOTTOM through the top sandwich "
                     "(base + polycarb + top design) into the T1 top-design inserts."),
        })
        rows.append({
            "item": "F1 top-design inserts", "qty": 12,
            "spec": '1/4"-20 knife-thread threaded insert',
            "note": ("pressed into the T1 bores on the top-design BOTTOM face (receives F1). "
                     "5.35 mm web in the 3/4\" top — DEPTH-STOP DRILL the pocket."),
        })
    if f2_screw_count:
        len_txt = (f'{f2_screw_length_mm / stack.MM_PER_IN:.2g}"'
                   if f2_screw_length_mm else 'n"')
        rows.append({
            "item": "F2 base-to-wall screws", "qty": f2_screw_count,
            "spec": f'1/4"-20 x {len_txt} socket-head cap screw',
            "note": ("drive from the BACK through the back panel + wall seat layers "
                     "into the T2 panels_base border-ring inserts."),
        })
        rows.append({
            "item": "F2 panels_base inserts", "qty": 8,
            "spec": '1/4"-20 knife-thread threaded insert',
            "note": ("pressed into the T2 bores on the panels_base BOTTOM face (receives F2). "
                     "5.35 mm web in the 3/4\" holder — DEPTH-STOP DRILL the pocket."),
        })
    if dowel_count:
        dowel_spec = ("wood/steel dowel pin (D1 pockets)"
                      if dowel_length_mm is None
                      else f"1/4\" wood/steel dowel pin, ~{dowel_length_mm:.1f} mm (D1 pockets)")
        rows.append({
            "item": "Alignment dowel pins", "qty": dowel_count,
            "spec": dowel_spec,
            "note": "seat the walls onto the back panel at the D1 dowel pockets during glue-up.",
        })
    if latch_count:
        rows.append({
            "item": "Strong side draw latches", "qty": latch_count,
            "spec": "surface-mount draw latch (e.g. toggle/over-centre)",
            "note": "clamp the polycarb + top sandwich down to the walls at the L## marks.",
        })
    if brace_count:
        rows.append({
            "item": "Back splice screws", "qty": brace_count * 6,
            "spec": "#8 x 1-1/4\" wood screws (~6 per plate)",
            "note": f"glue + screw each of the {brace_count} rear back-panel splice plates across the seam.",
        })
    if splice_count:
        rows.append({
            "item": "Holder splice screws", "qty": splice_count * 6,
            "spec": "#8 x 1-1/4\" wood screws (~6 per plate)",
            "note": f"glue + screw each of the {splice_count} underside holder splice plates across the seam (from below).",
        })
    rows.append({
        "item": "Wood glue", "qty": 1,
        "spec": "PVA / construction adhesive",
        "note": "top-design lamination onto the flush plane; splice plates; wall miters.",
    })
    rows.append({
        "item": "Panel seat / assembly consumables", "qty": 1,
        "spec": "clamps, brads, finish as required",
        "note": "dry-fit every panel before glue; verify the flush plane (wall top) with a straightedge.",
    })
    return rows


# --------------------------------------------------------------------------- #
#  Per-layer walk-through prose (PURE) — the book walks each layer + its purpose.
# --------------------------------------------------------------------------- #
#  CHUNK 3: fixed prose per layer (what the layer IS + why it exists). The book's
#  per-layer pages render this beside the isolated render + part-ID list.
LAYER_TITLES = {
    "back_panel": "Back panel",
    "ribs": "Internal ribs (2x2)",
    "outer_wall": "Outer wall (layered birch)",
    "panels_base": "Panels base / holder (came)",
    "front_panel": "Polycarb panels",
    "top_design": "Top design (opaque lattice)",
    "latch_guides": "Side draw latches",
}

LAYER_PURPOSE = {
    "back_panel": (
        "The 3/4\" plywood back plate that carries the whole fixture and mounts the "
        "LED strands. It is CNC-cut in two halves (BP_A / BP_B) on the one shared seam "
        "and rejoined with rear splice plates hidden behind the light path. Its "
        "LED-mount top face is etched with the D1 dowel tags (where the walls seat) and "
        "the F2 tags (where the base-to-wall screws enter from the back)."),
    "ribs": (
        "Optional 2x2 lumber stiffeners glued and screwed to the back panel. They are "
        "OFF by default — the recessed holder took over their diffusion-plane role — and "
        "appear only when explicitly enabled for a large sign that needs extra bracing."),
    "outer_wall": (
        "The perimeter wall that gives the sign its depth and hides the LED cavity. It is "
        "built from 5 stacked 3/4\" Baltic-birch layers (n tunable), each layer CUT INTO "
        "perimeter SEGMENTS (L{layer}_G{seg}) rather than one solid ring. The segments are "
        "glued edge-to-edge and the layers laminated into a solid wall. The emergent groove "
        "in the top layer receives the holder so it drops in and seats flush at the wall top."),
    "panels_base": (
        "The 3/4\" plywood CNC 'came' holder — a lattice of strips plus a perimeter border "
        "ring — recessed flush in the wall groove. It seats every polycarb panel in its "
        "rebate ledges and is the structural core of the top sandwich. Its BOTTOM face "
        "carries the F1 sandwich-screw counterbores and the T2 wall-screw insert pockets."),
    "front_panel": (
        "The 1/4\" polycarbonate diffusion panels (P01..P##) cut to fit the holder "
        "rebates. They seat top-flush in the holder so the diffused LED light reads as "
        "one continuous glowing face; each is cut to its as-built fit shape on the CNC."),
    "top_design": (
        "The 3/4\" birch plywood opaque full-trace lattice laminated flat on the flush top plane. "
        "It is the visible face of the sign and covers every seam below it. Cut in two "
        "halves (TD_A / TD_B) on the shared seam; its BOTTOM face receives the T1 "
        "knife-thread inserts the F1 sandwich screws thread up into."),
    "latch_guides": (
        "Positions for the bought side draw latches that clamp the polycarb + top "
        "sandwich down onto the walls. These are hardware, not cut parts — the layer "
        "marks where each latch mounts around the perimeter."),
}


def layer_purpose(layer_id):
    """The fixed purpose prose for a layer id (PURE). Loud on an unknown id (P0:
    a new layer must get its own prose, not a silent generic blurb)."""
    if layer_id not in LAYER_PURPOSE:
        raise ValueError(f"layer_purpose: no prose for layer {layer_id!r} — add it")
    return LAYER_PURPOSE[layer_id]


def _layer_callouts(layer_id, res):
    """The per-layer callout counts lifted from the built layer `res` dict (PURE
    on an already-extracted dict). Only the three etched/fastened layers carry
    callouts; every other layer returns {}. Single source — the counts come
    straight from the layer component's own res, not recomputed here."""
    res = res or {}
    if layer_id == "back_panel":
        return {
            "D1": res.get("dowel_pocket_count", 0),
            "F2": res.get("tier2_screw_hole_count", 0),
            "etch": res.get("hole_label_counts", {}),
        }
    if layer_id == "panels_base":
        return {
            "F1": res.get("screw_hole_count", 0),
            "F1_cb": res.get("f1_counterbore_count", 0),
            "T2": res.get("base_insert_pocket_count", 0),
            "etch": res.get("pb_hole_label_counts", {}),
        }
    if layer_id == "top_design":
        return {
            "T1": (res.get("insert_info", {}) or {}).get("pocket_count", 0),
            "etch": res.get("td_hole_label_counts", {}),
        }
    return {}


# --------------------------------------------------------------------------- #
#  Hole schedule (PURE) — the 5 type-tag families, computed via the single source.
# --------------------------------------------------------------------------- #
def hole_schedule_section(width_mm, height_mm, seam_mode, n,
                          pb_border_width_mm=None):
    """The 5-tag hole schedule for the SHOP page (PURE), computed via
    te_sign_v3_hole_schedule.hole_schedule (the single source every etch consumer
    uses). Returns {counts: {D1,F1,F2,T1,T2}, families: [{tag, what, piece,
    face}]}. `pb_border_width_mm` (live) sets the reconciled dowel groove_w so the
    D1 count matches the back panel's real pockets."""
    import te_sign_v3_hole_schedule as hs
    import te_sign_v3_fasteners as fasteners
    seam = seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
    cfg = fasteners.get_defaults()
    border = (float(pb_border_width_mm) if pb_border_width_mm is not None
              else float(cfg["pb_border_width_mm"]))
    groove_w = border + float(cfg["pb_fit_clearance_mm"])
    sched = hs.hole_schedule(width_mm, height_mm, seam, n, cfg=cfg, groove_w=groove_w)
    # One family row per tag (what it is + the piece + the etch face), in the
    # fixed family order. Deduped by tag (rows repeat the tag per hole).
    _WHAT = {
        "D1": "dowel alignment pin pocket (walls seat on the back panel)",
        "F1": "sandwich screw clearance (base -> top design insert)",
        "F2": "base-to-wall screw clearance (back -> panels_base insert)",
        "T1": "knife-thread insert bore (receives the F1 sandwich screw)",
        "T2": "knife-thread insert bore (receives the F2 base screw)",
    }
    seen = {}
    for r in sched["rows"]:
        tag = r["id"]
        if tag not in seen:
            seen[tag] = {"tag": tag, "what": _WHAT.get(tag, r["family"]),
                         "piece": r["piece"][:2] + "_A/_B",
                         "face": round(float(r["face"]), 2)}
    families = [seen[t] for t in ("D1", "F1", "F2", "T1", "T2") if t in seen]
    return {"counts": sched["counts"], "families": families}


# --------------------------------------------------------------------------- #
#  Rib actual-cut measurement (ADSK — OBB along each segment direction)
# --------------------------------------------------------------------------- #
def _measure_ribs(app, rib_bodies_by_id, width_mm, height_mm):
    """Per-rib centerline + ACTUAL cut length (mm), measured from the built body
    via the oriented bounding box along the segment direction. Only runs when ribs
    are enabled (default OFF). Reads the measureManager — the one adsk touch here."""
    x0, y0, x1, y1 = te_sign_v3.GT_BBOX_SVG
    sx = width_mm / (x1 - x0)
    sy = height_mm / (y1 - y0)

    def to_mm(pt):
        return ((pt[0] - x0) * sx, (y1 - pt[1]) * sy)

    mmgr = app.measureManager
    rows = []
    for rid in sorted(rib_bodies_by_id, key=lambda s: int(s[1:])):
        body = rib_bodies_by_id[rid]
        i = int(rid[1:]) - 1
        a, b = te_sign_v3.GT_SEGMENTS_SVG[i]
        A, B = to_mm(a), to_mm(b)
        dx, dy = B[0] - A[0], B[1] - A[1]
        L = math.hypot(dx, dy)
        ux, uy = dx / L, dy / L
        ang = math.degrees(math.atan2(dy, dx)) % 180.0
        obb = mmgr.getOrientedBoundingBox(
            body,
            adsk.core.Vector3D.create(ux, uy, 0.0),
            adsk.core.Vector3D.create(-uy, ux, 0.0))
        actual = obb.length * 10.0  # cm -> mm
        feet, inches = mm_to_ft_in(actual)
        rows.append({
            "id": rid,
            "centerline_mm": round(L, 1),
            "actual_cut_mm": round(actual, 1),
            "actual_cut_in": round(actual / stack.MM_PER_IN, 2),
            "actual_cut_ftin": te_sign_v3.format_feet_inches(feet, inches),
            "delta_mm": round(actual - L, 1),
            "angle_deg": round(ang, 1),
            "x1_mm": round(A[0], 1), "y1_mm": round(A[1], 1),
            "x2_mm": round(B[0], 1), "y2_mm": round(B[1], 1),
        })
    return rows


# --------------------------------------------------------------------------- #
#  Segment centerline cut list (ADSK — from the ACTUAL TE_Sign sketch lines)
# --------------------------------------------------------------------------- #
def _segment_cut_list(trace_sketch):
    lines = trace_sketch.sketchCurves.sketchLines
    rows = []
    total = 0.0
    for i in range(lines.count):
        ln = lines.item(i)
        p1 = ln.startSketchPoint.geometry
        p2 = ln.endSketchPoint.geometry
        x1, y1 = p1.x * 10.0, p1.y * 10.0
        x2, y2 = p2.x * 10.0, p2.y * 10.0
        L = math.hypot(x2 - x1, y2 - y1)
        ang = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 180.0
        total += L
        rows.append({
            "id": f"S{i + 1:02d}",
            "x1_mm": round(x1, 2), "y1_mm": round(y1, 2),
            "x2_mm": round(x2, 2), "y2_mm": round(y2, 2),
            "length_mm": round(L, 2), "length_in": round(L / 25.4, 2),
            "angle_deg": round(ang, 1),
        })
    return rows, round(total, 2)


# --------------------------------------------------------------------------- #
#  LED info (PURE — from the designer JSON, if strands exist)
# --------------------------------------------------------------------------- #
def led_info(path=None):
    p = path or os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), RIB_JSON_RELPATH))
    if not os.path.isfile(p):
        return {"present": False, "note": "no rib/panel JSON found"}
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        return {"present": False, "note": f"rib/panel JSON unreadable: {e}"}
    strands = data.get("strands") or []
    if not strands:
        return {"present": False,
                "note": "no LED strands laid yet (designer LED mode not exported)"}
    pitch = data.get("led_pitch_mm", 200)
    out = {"present": True, "pitch_mm": pitch,
           "total_pixels": data.get("total_pixels"),
           "strands": []}
    for s in strands:
        out["strands"].append({
            "name": s.get("name"),
            "strategy": s.get("strategy"),
            "pixel_count": s.get("pixel_count"),
            "length_mm": s.get("length_mm"),
        })
    return out


# --------------------------------------------------------------------------- #
#  Bodies -> per-part split records (ADSK-light — reads body names + bboxes).
# --------------------------------------------------------------------------- #
def _body_bbox_mm(body):
    """(w_mm, h_mm, z0_mm, z1_mm) of a BRep body (component-space cm -> mm)."""
    bb = body.boundingBox
    return (round((bb.maxPoint.x - bb.minPoint.x) * 10.0, 2),
            round((bb.maxPoint.y - bb.minPoint.y) * 10.0, 2),
            round(bb.minPoint.z * 10.0, 2),
            round(bb.maxPoint.z * 10.0, 2))


def _split_layer_record(bodies, half_prefix, splice_prefix):
    """Summarize a split layer's built bodies: the A/B halves' bboxes + the
    splice/brace count + their bboxes. `half_prefix` e.g. 'panels_base',
    'top_design', or None (back panel uses BP_A/BP_B). `splice_prefix` e.g.
    'pb_splice', 'back_brace', or None."""
    halves = {}
    splices = []
    for b in bodies:
        name = b.name
        w, h, z0, z1 = _body_bbox_mm(b)
        if half_prefix and name in (f"{half_prefix}_A", f"{half_prefix}_B"):
            halves[name[-1]] = {"bbox_w_mm": w, "bbox_h_mm": h, "z0_mm": z0, "z1_mm": z1}
        elif name in ("BP_A", "BP_B"):
            halves[name[-1]] = {"bbox_w_mm": w, "bbox_h_mm": h, "z0_mm": z0, "z1_mm": z1}
        elif splice_prefix and name.startswith(splice_prefix):
            splices.append({"id": name, "bbox_w_mm": w, "bbox_h_mm": h,
                            "z0_mm": z0, "z1_mm": z1})
    splices.sort(key=lambda s: s["id"])
    return halves, splices


# --------------------------------------------------------------------------- #
#  Top-level collector (ADSK — the only entry point that touches Fusion)
# --------------------------------------------------------------------------- #
def collect(app, artifact_comp, built_layers, width_mm, height_mm,
            generated_iso, out_path=None, seam_mode="jagged",
            n=stack.WALL_LAYER_COUNT_DEFAULT):
    """Collect the full v5 build-book data set from the CURRENT rebuilt design.

    v5 (CHUNK 3, 2026-07-07) adds a per-layer walk-through (`layers`: id, title,
    fixed purpose prose, part_ids, z-span, isolated render name + callout counts)
    and a 5-tag `hole_schedule` (D1/F1/F2/T1/T2 counts + families), and reflects the
    NEW two-tier fastening in the hardware BOM (F1 base->top sandwich screw + T1
    inserts, F2 base->wall screw + T2 inserts, dowel pins).

    built_layers: list of (layer_id, layer_occ, bodies, z0_mm, z1_mm, res) tuples
                  from te_sign_v3_model.build_artifact (the layers actually built).
    seam_mode:    the ACTIVE global seam mode (the model passes p['seam_mode']).
    n:            the wall_layer_count of the built stack (the model passes
                  p['wall_layer_count']). Drives every n-DEPENDENT z-plane (wall
                  top / flush plane / groove / panels_base / polycarb / top design);
                  the old FIXED z-plane constants are retired.
    Returns the data dict AND writes it to out_path (default DATA_JSON_PATH).
    """
    n = stack._validate_wall_layer_count(n)
    out_path = out_path or DATA_JSON_PATH
    layers_by_id = {lid: (occ, bodies, z0, z1, res)
                    for (lid, occ, bodies, z0, z1, res) in built_layers}

    polygon = outline.outline_polygon_mm(width_mm, height_mm)
    perimeter_mm = _polygon_perimeter_mm(polygon)
    area_mm2 = _polygon_area_mm2(polygon)
    footprint = _bbox_mm(polygon)
    outline_polygon = [[round(px, 1), round(py, 1)] for (px, py) in polygon]
    if outline_polygon and outline_polygon[0] != outline_polygon[-1]:
        outline_polygon.append(outline_polygon[0])

    # --- Live top thickness (drives the top stock label + stack z) -----------
    top_thk = None
    if "top_design" in layers_by_id:
        top_thk = layers_by_id["top_design"][4].get("thickness_mm")
    stock = stock_summary(top_thk, n=n)

    # --- Segment centerline cut list (from the TE_Sign trace sketch) ---------
    trace = None
    for i in range(artifact_comp.sketches.count):
        sk = artifact_comp.sketches.item(i)
        if sk.name == "TE_Sign_v3":
            trace = sk
            break
    seg_rows, seg_total = ([], 0.0)
    if trace is not None:
        seg_rows, seg_total = _segment_cut_list(trace)

    # --- 2x2 rib cut list (measured; only when ribs are enabled) -------------
    rib_cut = []
    rib_total_cl = rib_total_actual = 0.0
    ribs_present = "ribs" in layers_by_id
    if ribs_present:
        _occ, bodies, _z0, _z1, res = layers_by_id["ribs"]
        rib_bodies_by_id = {}
        for b in bodies:
            if b.name.startswith("rib_"):
                rib_bodies_by_id[b.name[4:]] = b
        rib_cut = _measure_ribs(app, rib_bodies_by_id, width_mm, height_mm)
        rib_total_cl = round(sum(r["centerline_mm"] for r in rib_cut), 1)
        rib_total_actual = round(sum(r["actual_cut_mm"] for r in rib_cut), 1)
    rib_crossings = count_rib_crossings(rib_cut)

    # --- 2x6 wall board cut list (one board per outline edge) ----------------
    wall_boards, wall_boards_total = wall_board_cut_list(polygon)

    # --- panels_base holder (came params, split halves, splices) -------------
    panels_base_section = None
    pb_z0_live = None
    brace_count = splice_count = 0
    if "panels_base" in layers_by_id:
        _occ, pb_bodies, pb_z0_live, _z1, res = layers_by_id["panels_base"]
        halves, splices = _split_layer_record(pb_bodies, "panels_base", "pb_splice")
        splice_count = len(splices)
        split_info = res.get("split_info", {})
        panels_base_section = {
            "material": stock["panels_base"]["material"],
            "thickness_mm": stock["panels_base"]["thickness_mm"],
            "seam_mode": split_info.get("seam_mode", seam_mode),
            "strip_width_mm": res.get("strip_width_mm"),
            "strip_width_in": (round(res["strip_width_mm"] / stack.MM_PER_IN, 3)
                               if res.get("strip_width_mm") else None),
            "border_width_mm": res.get("border_width_mm"),
            "rebate_width_mm": res.get("rebate_width_mm"),
            "land_width_mm": res.get("land_width_mm"),
            "groove_width_mm": res.get("groove_width_mm"),
            "wall_lip_mm": res.get("wall_lip_mm"),
            "poly_thickness_mm": res.get("poly_thickness_mm"),
            "segment_count": res.get("segment_count"),
            "shared_node_count": res.get("shared_node_count"),
            "whole_bbox_mm": res.get("whole_bbox_mm"),
            "fits_5x10_whole": res.get("fits_5x10_whole"),
            "halves": halves,
            "half_bbox_mm": split_info.get("half_bbox_mm"),
            "splice_count": splice_count,
            "splice_span_mm": _pb_defaults()["pb_splice_span_mm"],
            "splice_thickness_mm": _pb_defaults()["pb_splice_thickness_mm"],
            "splices": splices,
            "z0_mm": round(pb_z0_live, 2),
            "z1_mm": round(stack.flush_top_z_mm(n), 2),
            "note": ("CNC came holder (strips + perimeter border ring) recessed FLUSH in "
                     "the wall groove; the polycarb panels seat in its rebate ledges."),
        }

    # --- back panel pieces + rear splice braces ------------------------------
    back_section = None
    back_z0_live = None
    if "back_panel" in layers_by_id:
        _occ, bp_bodies, back_z0_live, _z1, res = layers_by_id["back_panel"]
        halves, braces = _split_layer_record(bp_bodies, None, "back_brace")
        brace_count = res.get("brace_count", len(braces))
        back_section = {
            "material": stock["back_panel"]["material"],
            "thickness_mm": stock["back_panel"]["thickness_mm"],
            "split": res.get("split", False),
            "piece_count": res.get("piece_count", len(halves)),
            "halves": halves,
            "brace_count": brace_count,
            "braces": braces,
            "z0_mm": round(back_z0_live, 2),
            "z1_mm": round(stack.BACK_PANEL_Z1_MM, 2),
            "note": ("2 halves on the shared seam; rear splice plates behind the light "
                     "path (invisible from the front)."),
        }

    # --- top design halves ---------------------------------------------------
    top_section = None
    if "top_design" in layers_by_id:
        _occ, td_bodies, td_z0, td_z1, res = layers_by_id["top_design"]
        halves, _ = _split_layer_record(td_bodies, "top_design", None)
        split_info = res.get("split_info", {})
        top_section = {
            "material": stock["top_design"]["material"],
            "thickness_mm": res.get("thickness_mm"),
            "seam_mode": split_info.get("seam_mode", seam_mode),
            "split": split_info.get("split", False),
            "strip_width_in": res.get("strip_width_in"),
            "strip_width_mm": res.get("strip_width_mm"),
            "strip_count": res.get("strip_count"),
            "border_strip": res.get("border_strip"),
            "covers_panels_base": res.get("covers_panels_base"),
            "clipped": res.get("clipped"),
            "halves": halves,
            "z0_mm": round(td_z0, 2), "z1_mm": round(td_z1, 2),
            "note": "opaque full-trace lattice, laminated flat on the flush top plane.",
        }

    # --- front panels (polycarb) count ---------------------------------------
    panel_count = 11
    if "front_panel" in layers_by_id:
        panel_count = layers_by_id["front_panel"][4].get("panel_count", panel_count)
    panel_tbl = panel_table(width_mm, height_mm)

    # --- latches -------------------------------------------------------------
    latch_count = (layers_by_id.get("latch_guides", (None, [], 0, 0, {}))[4].get("count")
                   if "latch_guides" in layers_by_id else 0) or 0
    latch_pos = latch_positions(width_mm, height_mm, latch_count)
    latch_z0 = latch_z1 = None
    if "latch_guides" in layers_by_id:
        _lo, _lb, lz0, lz1, _lr = layers_by_id["latch_guides"]
        latch_z0, latch_z1 = round(lz0, 2), round(lz1, 2)

    # --- stack z (live-informed) + seam + wall groove ------------------------
    poly_thk_live = (panels_base_section or {}).get("poly_thickness_mm")
    stack_section = stack_z(top_thk, back_z0_live, pb_z0_live, n=n,
                            poly_thickness_mm=poly_thk_live)
    seam_section = seam_data(seam_mode, width_mm, height_mm)
    groove_section = wall_groove_spec(
        (panels_base_section or {}).get("border_width_mm"),
        (panels_base_section or {}).get("groove_width_mm", 0)
        - (panels_base_section or {}).get("border_width_mm", 0)
        if panels_base_section else None,
        n=n)

    # --- per-layer walk-through (CHUNK 3): one record per BUILT layer, in the
    #     built order — {id, title, purpose, part_ids, z0/z1, render, callouts}.
    layers_walk = []
    for (lid, _occ, bodies, lz0, lz1, res) in built_layers:
        part_names = sorted({b.name for b in bodies if getattr(b, "name", None)})
        layers_walk.append({
            "id": lid,
            "title": LAYER_TITLES.get(lid, lid),
            "purpose": layer_purpose(lid),
            "part_ids": part_names,
            "z0_mm": round(lz0, 2),
            "z1_mm": round(lz1, 2),
            "render": f"te_sign_v3_layer_{lid}.png",
            "callouts": _layer_callouts(lid, res),
        })

    # --- 5-tag hole schedule (CHUNK 3): computed pure via the single source ---
    hole_sched = hole_schedule_section(
        width_mm, height_mm, seam_mode, n,
        pb_border_width_mm=(panels_base_section or {}).get("border_width_mm"))

    # --- Bill of materials (v4 — panelized) ----------------------------------
    bom = _build_bom(stock, footprint, perimeter_mm, area_mm2, seg_rows,
                     panels_base_section, top_section, panel_tbl, latch_count,
                     rib_cut, ribs_present, brace_count, splice_count)
    part_count = sum(int(b.get("qty", 1)) for b in bom)

    # --- part-ID scheme + hardware -------------------------------------------
    part_ids = part_id_scheme(seam_mode, panel_tbl["count"], brace_count,
                              splice_count, ribs_present, len(rib_cut), latch_count)
    # CHUNK 3: the NEW two-tier fastening BOM — F1/F2 screws + inserts + dowels.
    # F1 clearance count == panels_base screw_hole_count; F2 clearance count ==
    # back_panel tier2_screw_hole_count; D1 == the hole-schedule dowel count.
    # The counts come straight from the per-layer callouts (single source).
    _pb_call = next((L["callouts"] for L in layers_walk if L["id"] == "panels_base"), {})
    _bp_call = next((L["callouts"] for L in layers_walk if L["id"] == "back_panel"), {})
    f1_screw_count = _pb_call.get("F1", 0)
    f2_screw_count = _bp_call.get("F2", 0)
    dowel_count = hole_sched["counts"].get("D1", 0)
    f2_len_mm = stack.recommended_screw_length_mm(2, n)
    # Dowel pin length (BOM): the wall stack it passes through + the deepest blind
    # pocket in the back panel (single-sourced from stack + dowels). n=5 -> 108.3.
    dowel_len_mm = stack.wall_stack_height_mm(n) + dowels.dowel_pocket_depth_mm()
    hardware = hardware_bom(brace_count, splice_count, latch_count,
                            f1_screw_count=f1_screw_count,
                            f2_screw_count=f2_screw_count,
                            dowel_count=dowel_count,
                            f2_screw_length_mm=f2_len_mm,
                            dowel_length_mm=dowel_len_mm)

    data = {
        "schema": SCHEMA_VERSION,
        "generated": generated_iso,
        "design": "te_sign",
        "seam_mode": seam_mode,
        "gt": {
            "width_mm": round(width_mm, 2), "height_mm": round(height_mm, 2),
            "width_ftin": ft_in_text(width_mm), "height_ftin": ft_in_text(height_mm),
            "width_in": round(width_mm / stack.MM_PER_IN, 2),
            "height_in": round(height_mm / stack.MM_PER_IN, 2),
        },
        "footprint": {
            "bbox": footprint,
            "perimeter_mm": round(perimeter_mm, 1),
            "perimeter_ftin": ft_in_text(perimeter_mm),
            "area_mm2": round(area_mm2, 1),
            "area_ft2": round(area_mm2 / (304.8 * 304.8), 2),
        },
        "outline_polygon_mm": outline_polygon,
        "layers": layers_walk,
        "hole_schedule": hole_sched,
        "stack": stack_section,
        "stock": stock,
        "seam": seam_section,
        "wall_groove": groove_section,
        "panels_base": panels_base_section,
        "back_panel": back_section,
        "top_design": top_section,
        "bom": bom,
        "part_count": part_count,
        "part_ids": part_ids,
        "hardware": hardware,
        "rib_cut_list": {
            "present": ribs_present,
            "stock": stock["ribs"]["section_in"] + " 2x2 lumber",
            "count": len(rib_cut),
            "rows": rib_cut,
            "total_centerline_mm": rib_total_cl,
            "total_actual_mm": rib_total_actual,
            "total_delta_mm": round(rib_total_actual - rib_total_cl, 1),
            "crossings": rib_crossings,
            "note": ("CUT TO ACTUAL length (wall-flush clip shortens wall-touching sticks)"
                     if ribs_present else
                     "ribs are OFF by default (the holder replaces their diffusion-plane role)"),
        },
        "wall": {
            "run_mm": round(perimeter_mm, 1),
            "run_ftin": ft_in_text(perimeter_mm),
            "section_in": stock["outer_wall"]["section_in"],
        },
        "wall_cut_list": {
            "stock": stock["outer_wall"]["section_in"] + ' 3/4" Baltic birch, layered',
            "count": len(wall_boards),
            "rows": wall_boards,
            "total_run_mm": wall_boards_total,
            "total_run_ftin": ft_in_text(wall_boards_total),
            "note": ("one board per silhouette edge; mitre each end to HALF the joint "
                     "angle (convex=peak, cut outside; concave=notch, cut inside). "
                     "Rout the inner-top groove BEFORE assembly (see wall groove spec)."),
        },
        "panels": {
            "table": panel_tbl,
            "count": panel_tbl["count"],
            "polycarb_sheet": (f"{panel_tbl['sheet_4x8_mm'][0]:.0f} x "
                               f"{panel_tbl['sheet_4x8_mm'][1]:.0f} mm (4x8 polycarb)"),
            "total_area_ft2": panel_tbl["total_area_ft2"],
            "back_panel_area_ft2": round(area_mm2 / (304.8 * 304.8), 2),
        },
        "latches": {
            "count": latch_count,
            "positions": latch_pos,
            "mount_z_mm": round(stack.wall_z1_mm(n), 2),
            "z_span_mm": ([latch_z0, latch_z1] if latch_z0 is not None else None),
        },
        "segment_cut_list": {
            "rows": seg_rows,
            "count": len(seg_rows),
            "total_centerline_mm": seg_total,
        },
        "leds": led_info(),
    }

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return data, out_path


# --------------------------------------------------------------------------- #
#  BOM assembly (PURE — takes already-extracted sections)
# --------------------------------------------------------------------------- #
def _build_bom(stock, footprint, perimeter_mm, area_mm2, seg_rows,
               panels_base_section, top_section, panel_tbl, latch_count,
               rib_cut, ribs_present, brace_count, splice_count):
    """The v4 bill of materials for the PANELIZED fixture. One row per part group,
    grouped by material, with the letter/part keys used in the steps."""
    bom = []
    # Back panel (2 halves + rear braces).
    bom.append({
        "group": "Plywood", "part": "Back panel halves (BP_A/BP_B)", "layer": "back_panel",
        "material": stock["back_panel"]["material"], "qty": 2,
        "thickness_mm": stock["back_panel"]["thickness_mm"],
        "dims": f"split on the seam; {footprint['w_mm']:.0f} x {footprint['h_mm']:.0f} mm overall",
        "note": "CNC cut from the silhouette; LED mounting surface. Each half fits 5x10.",
    })
    if brace_count:
        bom.append({
            "group": "Plywood", "part": "Back rear splice plates", "layer": "back_brace",
            "material": stock["back_panel"]["material"], "qty": brace_count,
            "thickness_mm": stock["back_panel"]["thickness_mm"],
            "dims": f"{brace_count} plates across the seam (rear face)",
            "note": "glue + screw across the back-panel seam; hidden behind the light path.",
        })
    if ribs_present and rib_cut:
        bom.append({
            "group": "Lumber", "part": "Internal ribs (2x2)", "layer": "ribs",
            "material": stock["ribs"]["material"], "qty": len(rib_cut),
            "section": stock["ribs"]["section_in"],
            "dims": f"{len(rib_cut)} sticks (optional)",
            "note": "glued + screwed to the back panel; cut to actual lengths (rib cut list).",
        })
    # Outer wall (layered birch). NOTE: the true segmented-part count is computed
    # OFFLINE by 04_cnc (needs shapely, absent in Fusion); the book's composer
    # sources the wall row's live count/IDs from there. This row carries the honest
    # material/section; the composer overrides the displayed qty from 04_cnc.
    bom.append({
        "group": "Plywood", "part": "Outer wall - layered (segmented)", "layer": "outer_wall",
        "material": stock["outer_wall"]["material"], "qty": len(wall_board_cut_list(
            outline.outline_polygon_mm(footprint['w_mm'], footprint['h_mm']))[0]) or 1,
        "section": stock["outer_wall"]["section_in"],
        "dims": f"perimeter run {perimeter_mm:.0f} mm ({ft_in_text(perimeter_mm)}) per layer",
        "note": "segmented per layer (L{layer}_G{seg}); glue segments edge-to-edge, laminate the layers; see the baltic-birch nest.",
    })
    # Panels base / holder (2 halves + splices).
    if panels_base_section:
        bom.append({
            "group": "Plywood", "part": "Panels base holder halves", "layer": "panels_base",
            "material": stock["panels_base"]["material"], "qty": 2,
            "thickness_mm": stock["panels_base"]["thickness_mm"],
            "dims": (f"came strips {panels_base_section.get('strip_width_mm', '?')} mm + "
                     f"border ring; split on the seam"),
            "note": "CNC came holder recessed FLUSH in the wall groove (at the flush plane / wall top); rebate ledges seat the panels.",
        })
        if splice_count:
            bom.append({
                "group": "Plywood", "part": "Holder underside splices", "layer": "pb_splice",
                "material": stock["panels_base"]["material"], "qty": splice_count,
                "thickness_mm": panels_base_section.get("splice_thickness_mm"),
                "dims": f"{splice_count} plates across the seam (underside)",
                "note": "glue + screw from below in the strip shadow; hidden from the front.",
            })
    # Polycarb panels.
    bom.append({
        "group": "Polycarbonate", "part": "Cut polycarb panels (P01..P##)", "layer": "front_panel",
        "material": stock["front_panel"]["material"], "qty": panel_tbl["count"],
        "thickness_mm": stock["front_panel"]["thickness_mm"],
        "dims": f"{panel_tbl['count']} panels, {panel_tbl['total_area_ft2']:.1f} ft2 total (4x8 sheet)",
        "note": "cut-to-fit; seat top-flush in the holder rebates; semi-transparent diffusion.",
    })
    # Top design (2 halves).
    if top_section:
        bom.append({
            "group": "Plywood", "part": "Top design halves", "layer": "top_design",
            "material": stock["top_design"]["material"], "qty": 2,
            "thickness_mm": stock["top_design"]["thickness_mm"],
            "dims": (f"{len(seg_rows)}-segment opaque lattice; "
                     f"{top_section.get('strip_count', '?')} strips; split on the seam"),
            "note": "opaque full-trace cut; laminated flat on the flush top (covers all seams).",
        })
    # Latches (hardware).
    if latch_count:
        bom.append({
            "group": "Hardware", "part": "Side draw latches", "layer": "latch_guides",
            "material": "strong draw latch", "qty": latch_count,
            "dims": f"{latch_count} positions around the perimeter",
            "note": "clamp the polycarb + top sandwich to the walls (positions only).",
        })
    return bom
