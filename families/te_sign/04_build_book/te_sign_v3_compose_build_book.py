"""
TE Sign Build Book — picture-style builder + CNC package composer (v3, schema /4).

Reads the structured data JSON the Fusion model emits
(01_components/te_sign_v3_build_book.py -> out/te_sign_v3_build_book_data.json,
`schema te_sign_v3_build_book/5`) plus assembly-step / exploded renders, and composes a
print-ready picture-style build book on US Letter for the v3.3 PANELIZED fixture:
11 cut polycarb panels + a CNC came HOLDER (panels_base) recessed flush in the wall
groove + a welded full-trace top-design lattice + a 2-piece split of back / holder /
top along ONE shared seam (jagged / vertical / horizontal).

STRUCTURE (v6 layered-wall redesign):
  FRONT — visual assembly manual (part-level IDs, ACTION-level steps, low text):
    * Cover (iso render, GT dims, seam mode, part count) + assembled HERO
    * WHAT WE CUT — the OPTIMIZED true-shape nesting for all 3 materials (polycarb
      4x8, plywood 5x10, Baltic-birch wall 4x8) up front: "these are the cuts we
      need" (embedded *_optimized.png, real outlines + IDs + per-sheet utilization)
    * Per-layer walk-through (one page per built layer + purpose + hole tags)
    * Parts inventory ("what's in the box": vector pictograms from real geometry;
      the wall reads as an n-layer SEGMENTED frame, from 04_cnc)
    * Panel pocket map (numbered P01..P## over the holder)
    * ONE-SEAM diagram (the shared seam through all three split layers + splices)
    * TOP-SANDWICH side section (holder + polycarb-in-channel + top design, F1 from
      below) + 1:1 groove/tongue detail — flush z from the data stack (n-dependent)
    * WALL + BACK-PANEL side section (n stacked 3/4" birch layers + D1 dowels) — NTS
    * WALL SEGMENT IDENTITY PLATE (which L{layer}_G{seg} piece goes where, by layer)
    * Numbered ACTION steps — assemble each SIDE independently, then join; then the
      screwed (not glued) top sandwich; then latches
    * F1 SCREW-STACK detail (holder counterbore -> T1 insert)
    * Exploded poster
  BACK — shop appendix (measured tables + true-scale cut sheets):
    * BOM, panel table, HOLE SCHEDULE (5 tags + legend), hardware/fastener BOM,
      part-ID cross-ref
    * Overview cut sheet 1:16 (true scale), segment-ID maps 1:8 (true scale)
    * Top-design centerline cut list, LED sheet (only if strands exist)

The retired 2x6 wall cut list is GONE — the wall is now a 5-layer segmented
Baltic-birch stack; see the identity plate + the front baltic-birch nesting.

TWO KINDS OF DRAWING, never confused:
  * CUT SHEETS + the 1:1 groove/tongue detail are TRUE-TO-SCALE (declared scale +
    scale bar; paper_mm = real_mm/scale).
  * EXPLANATORY diagrams (nesting, pocket map, seam, side sections, steps, exploded)
    are drawn to FIT and are LABELED "NTS".

Emits one machine line:  COMPOSE:{"pass": ..., "pages": N, ...}; nonzero exit on failure.

Usage:
  python te_sign_v3_compose_build_book.py --data out/te_sign_v3_build_book_data.json \
      --out out/te_sign_v3_build_book.pdf --proof-dir out/te_sign_v3_build_book_proofs \
      [--render "<renders>/te_sign_v3_build_book_cover.png"] [--render-dir "<renders>"]
"""
import argparse
import json
import math
import os
import sys

from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas

# ---------------------------------------------------------------- 04_cnc bridge
# The 04_cnc module is the OFFLINE source of truth for the layered-wall parts +
# the true-shape nesting. It auto-stubs adsk, so it imports fine here. We reach
# it by appending its dir to sys.path (match the family's import style). Import is
# LAZY (wrapped) so the composer still works in the unit-test env even if a CNC
# dependency is missing — the wall/nesting pages degrade to a text note, never a
# crash (P3 export hardening). `cnc_parts_for_data(D)` memoizes the part list.
_CNC_DIR = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "04_cnc"))
if _CNC_DIR not in sys.path:
    sys.path.insert(0, _CNC_DIR)

_CNC_CACHE = {}


def _cnc_module():
    """Import the 04_cnc export module (or None if it can't load offline)."""
    if "mod" in _CNC_CACHE:
        return _CNC_CACHE["mod"]
    try:
        import te_sign_v3_cnc_export as cnc
    except Exception:  # noqa: BLE001 - degrade, never crash the composer
        cnc = None
    _CNC_CACHE["mod"] = cnc
    return cnc


def cnc_parts_for_data(D):
    """The 04_cnc physical Part list for THIS data's seam_mode + GT size, memoized.
    Returns [] if 04_cnc can't be imported/built offline (pages degrade to text)."""
    key = (D.get("seam_mode"), round(D["gt"]["width_mm"], 3), round(D["gt"]["height_mm"], 3))
    if key in _CNC_CACHE:
        return _CNC_CACHE[key]
    cnc = _cnc_module()
    parts = []
    if cnc is not None:
        try:
            parts, _meta = cnc.build_parts(
                D["seam_mode"], width_mm=D["gt"]["width_mm"], height_mm=D["gt"]["height_mm"])
        except Exception:  # noqa: BLE001
            parts = []
    _CNC_CACHE[key] = parts
    return parts


def wall_parts_for_data(D):
    """The baltic-birch wall Part list (the 5-layer segmented stack), grouped for
    the identity plate + parts inventory. Returns a dict:
      {"parts": [Part], "count": N, "by_layer": {layer_int: [Part sorted]},
       "layer_count": n, "group_ids": [G1..], "seam_ids": [...]}
    Derived ENTIRELY from 04_cnc (the top-level data `wall` section is STALE 2x6)."""
    parts = [p for p in cnc_parts_for_data(D) if getattr(p, "material", "") == "baltic_birch"]
    import re
    by_layer = {}
    layers = set()
    group_ids = set()
    seam_ids = set()
    for p in parts:
        m = re.match(r"wall_L(\d+)_(.+)$", p.part_id)
        if not m:
            continue
        li = int(m.group(1))
        rest = m.group(2)
        layers.add(li)
        by_layer.setdefault(li, []).append(p)
        if rest.startswith("seam"):
            seam_ids.add(rest)
        else:
            group_ids.add(rest.split("_p")[0])
    for li in by_layer:
        by_layer[li].sort(key=lambda q: q.part_id)
    return {
        "parts": parts,
        "count": len(parts),
        "by_layer": by_layer,
        "layer_count": (max(layers) if layers else 0),
        "group_ids": sorted(group_ids),
        "seam_ids": sorted(seam_ids),
    }


def wall_layer_count_from_stack(D):
    """n = number of stacked 3/4" birch layers, from the data's stack z (NEVER a
    hardcoded flush plane). n = round((wall_top - wall_base) / 19.05)."""
    z0, z1 = D["stack"]["outer_wall_z"]
    return int(round((z1 - z0) / 19.05))


# ---------------------------------------------------------------- palette
INK = (0.10, 0.12, 0.18)
FAINT = (0.55, 0.58, 0.65)
GHOST = (0.74, 0.77, 0.82)
ACCENT = (0.72, 0.15, 0.10)
DIM = (0.20, 0.35, 0.60)
GROUPBG = (0.90, 0.93, 0.97)
FILLTINT = (0.87, 0.90, 0.95)
GROOVEFILL = (0.82, 0.86, 0.92)
POLYFILL = (0.86, 0.92, 0.97)
LANDFILL = (0.70, 0.74, 0.80)

LETTER_W_MM = 215.9
LETTER_H_MM = 279.4
GT_TOL_MM = 0.2

SCHEMA_EXPECTED = "te_sign_v3_build_book/5"

# Assembly-step ACTIONS (v6 narrative). Each step is an ACTION.
# (key, title, needs the layer present to appear). The STORY: assemble each SIDE
# (A + B halves) INDEPENDENTLY, then join. Per side: lay up the back-panel half +
# the wall-layer SEGMENTS (walls are in PIECES per layer) — glue the segments to
# each other, stack the 5 layers, dowel them to the back panel, then GLUE + CLAMP
# the whole back+walls stack tight (glue between layers). Repeat both sides; join
# the two sides. Then the TOP sandwich (holder + polycarb + top design, F1 from
# below — NOT glued, SCREWED) drops on. Then latches.
STEP_ACTIONS = [
    ("side_layup", "Lay up one side: back half + wall segments", "outer_wall"),
    ("side_glue", "Dowel, glue + clamp the back+walls stack", "back_panel"),
    ("join", "Join the two sides (A + B)", "back_panel"),
    ("sandwich", "Build the top sandwich (F1 from below)", "panels_base"),
    ("drop", "Drop the sandwich onto the walls", "top_design"),
    ("f2", "Drive the F2 base-to-wall screws", "back_panel"),
    ("latch", "Clamp with the side latches", "latch_guides"),
]

# Which underlying render step maps to each action (te_sign_v3_step_0k.png; the model
# renders one per _STEP_LAYERS entry: back_panel, ribs, outer_wall, panels_base,
# front_panel, top_design, latch_guides). Best-effort map for the 3D inset.
STEP_RENDER_INDEX = {"side_layup": 3, "side_glue": 3, "join": 3, "sandwich": 5,
                     "drop": 6, "f2": 6, "latch": 7}


def die(msg):
    print("COMPOSE:" + json.dumps({"pass": False, "errors": [msg]}))
    sys.exit(1)


# ================================================================ TOOLKIT
def set_color(c, rgb):
    c.setStrokeColorRGB(*rgb)
    c.setFillColorRGB(*rgb)


def line_mm(c, x1, y1, x2, y2):
    c.line(x1 * mm, y1 * mm, x2 * mm, y2 * mm)


def text_mm(c, x, y, s, size=8, font="Helvetica", anchor="left", rgb=None):
    if rgb is not None:
        c.setFillColorRGB(*rgb)
    c.setFont(font, size)
    if anchor == "left":
        c.drawString(x * mm, y * mm, s)
    elif anchor == "center":
        c.drawCentredString(x * mm, y * mm, s)
    else:
        c.drawRightString(x * mm, y * mm, s)


def page_frame(c, pw, ph):
    c.setPageSize((pw * mm, ph * mm))


def draw_header(c, pw_mm, ph_mm, title, subtitle, page_no, n_pages, section=""):
    set_color(c, INK)
    tag = "TE SIGN - BUILD BOOK" + (f"  -  {section}" if section else "")
    text_mm(c, 8, ph_mm - 10, tag, 9, "Helvetica-Bold")
    text_mm(c, pw_mm - 8, ph_mm - 10, f"SHEET {page_no} / {n_pages}", 9,
            "Helvetica-Bold", anchor="right")
    text_mm(c, 8, ph_mm - 15.5, title, 11, "Helvetica-Bold")
    set_color(c, DIM)
    text_mm(c, pw_mm - 8, ph_mm - 15.5, subtitle, 9, "Helvetica-Bold", anchor="right")
    set_color(c, FAINT)
    c.setLineWidth(0.6)
    line_mm(c, 8, ph_mm - 18, pw_mm - 8, ph_mm - 18)
    return ph_mm - 18


def nts_badge(c, x, y):
    w, h = 15.0, 5.2
    set_color(c, ACCENT)
    c.setLineWidth(0.6)
    c.rect(x * mm, y * mm, w * mm, h * mm, stroke=1, fill=0)
    text_mm(c, x + w / 2, y + 1.4, "N T S", 7.5, "Helvetica-Bold", anchor="center", rgb=ACCENT)


def draw_scale_bars(c, x0, y0, scale):
    m_len = 500.0 / scale
    seg = 100.0 / scale
    set_color(c, INK)
    c.setLineWidth(0.9)
    line_mm(c, x0, y0 + 6, x0 + m_len, y0 + 6)
    for i in range(6):
        line_mm(c, x0 + i * seg, y0 + 6, x0 + i * seg, y0 + 8)
    for i in range(0, 5, 2):
        c.rect((x0 + i * seg) * mm, (y0 + 6) * mm, seg * mm, 1.0 * mm, stroke=0, fill=1)
    text_mm(c, x0, y0 + 9.2, "0", 6)
    text_mm(c, x0 + m_len, y0 + 9.2, "500 mm", 6, anchor="right")
    i_len = (2 * 304.8) / scale
    iseg = 152.4 / scale
    line_mm(c, x0, y0 + 3, x0 + i_len, y0 + 3)
    for i in range(5):
        line_mm(c, x0 + i * iseg, y0 + 3, x0 + i * iseg, y0 + 1)
    for i in range(0, 4, 2):
        c.rect((x0 + i * iseg) * mm, (y0 + 2) * mm, iseg * mm, 1.0 * mm, stroke=0, fill=1)
    text_mm(c, x0 + i_len + 1.5, y0 + 1.5, "2 ft (6\" ticks)", 6)


def scale_note(scale):
    imperial = {16: "3/4\" = 1'-0\"", 8: "1-1/2\" = 1'-0\"", 1: "FULL SIZE (1:1)"}.get(scale)
    base = f"SCALE 1:{scale}"
    if imperial:
        base += f"  ({imperial})"
    return base


# ---- true-scale segment drawing (cut sheets) ----
def draw_geometry(c, segs, window, scale, org_x, org_y, gt_w, gt_h,
                  labels=False, bbox=True, lw=0.8):
    wx0, wy0, wx1, wy1 = window

    def PX(x):
        return org_x + (x - wx0) / scale

    def PY(y):
        return org_y + (y - wy0) / scale

    c.saveState()
    p = c.beginPath()
    p.rect(org_x * mm, org_y * mm, (wx1 - wx0) / scale * mm, (wy1 - wy0) / scale * mm)
    c.clipPath(p, stroke=0, fill=0)
    if bbox:
        set_color(c, FAINT)
        c.setLineWidth(0.35)
        c.setDash(2, 1.6)
        c.rect(PX(0) * mm, PY(0) * mm, gt_w / scale * mm, gt_h / scale * mm, stroke=1, fill=0)
        c.setDash()
    set_color(c, INK)
    c.setLineWidth(lw)
    for s in segs:
        line_mm(c, PX(s["x1"]), PY(s["y1"]), PX(s["x2"]), PY(s["y2"]))
    seen = set()
    for s in segs:
        for x, y in ((s["x1"], s["y1"]), (s["x2"], s["y2"])):
            key = (round(x, 1), round(y, 1))
            if key in seen:
                continue
            seen.add(key)
            c.circle(PX(x) * mm, PY(y) * mm, 0.55 * mm, stroke=0, fill=1)
    if labels:
        _draw_labels(c, segs, window, PX, PY)
    c.restoreState()


def _draw_labels(c, segs, window, PX, PY):
    wx0, wy0, wx1, wy1 = window
    font_size = 6.0
    foot_w, foot_h = 7.6, 3.4
    label_off = 2.6
    items = []
    for s in segs:
        mx, my = (s["x1"] + s["x2"]) / 2.0, (s["y1"] + s["y2"]) / 2.0
        if not (wx0 <= mx <= wx1 and wy0 <= my <= wy1):
            continue
        dx, dy = s["x2"] - s["x1"], s["y2"] - s["y1"]
        L = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / L, dx / L
        items.append({"id": s["id"], "ax": PX(mx), "ay": PY(my),
                      "px": PX(mx) + nx * label_off, "py": PY(my) + ny * label_off})
    pos = [[it["px"], it["py"]] for it in items]
    for _ in range(300):
        moved = False
        for i in range(len(pos)):
            for j in range(i + 1, len(pos)):
                dx = pos[j][0] - pos[i][0]
                dy = pos[j][1] - pos[i][1]
                if abs(dx) < foot_w and abs(dy) < foot_h:
                    push = 0.45
                    if dx == 0.0 and dy == 0.0:
                        dy = 0.1
                    if abs(dx) / foot_w >= abs(dy) / foot_h:
                        sgn = 1.0 if dx >= 0 else -1.0
                        pos[i][0] -= sgn * push
                        pos[j][0] += sgn * push
                    else:
                        sgn = 1.0 if dy >= 0 else -1.0
                        pos[i][1] -= sgn * push
                        pos[j][1] += sgn * push
                    moved = True
        if not moved:
            break
    for it, (lx, ly) in zip(items, pos):
        d = math.hypot(lx - it["ax"], ly - it["ay"])
        if d > 4.5:
            c.setStrokeColorRGB(*FAINT)
            c.setLineWidth(0.25)
            line_mm(c, it["ax"], it["ay"], lx, ly)
        w = 0.6 * font_size * len(it["id"]) * 0.353 + 0.8
        c.setFillColorRGB(1, 1, 1)
        c.rect((lx - w / 2) * mm, (ly - 1.25) * mm, w * mm, 2.7 * mm, stroke=0, fill=1)
        set_color(c, ACCENT)
        text_mm(c, lx, ly - 0.85, it["id"], font_size, "Helvetica-Bold", anchor="center")


def draw_dim_callouts(c, scale, org_x, org_y, gt_w, gt_h, w_txt, h_txt):
    w_p, h_p = gt_w / scale, gt_h / scale
    set_color(c, DIM)
    c.setLineWidth(0.5)

    def arrow(x, y, ux, uy):
        a = 1.6
        px, py = -uy, ux
        line_mm(c, x, y, x - ux * a + px * a * 0.35, y - uy * a + py * a * 0.35)
        line_mm(c, x, y, x - ux * a - px * a * 0.35, y - uy * a - py * a * 0.35)

    yd = org_y - 7
    line_mm(c, org_x, org_y - 2, org_x, yd - 2)
    line_mm(c, org_x + w_p, org_y - 2, org_x + w_p, yd - 2)
    line_mm(c, org_x, yd, org_x + w_p, yd)
    arrow(org_x, yd, -1, 0)
    arrow(org_x + w_p, yd, 1, 0)
    text_mm(c, org_x + w_p / 2, yd - 4.2, f"{gt_w:.2f} mm  ({w_txt})", 8,
            "Helvetica-Bold", anchor="center")
    xd = org_x - 7
    line_mm(c, org_x - 2, org_y, xd - 2, org_y)
    line_mm(c, org_x - 2, org_y + h_p, xd - 2, org_y + h_p)
    line_mm(c, xd, org_y, xd, org_y + h_p)
    arrow(xd, org_y, 0, -1)
    arrow(xd, org_y + h_p, 0, 1)
    c.saveState()
    c.translate((xd - 2.2) * mm, (org_y + h_p / 2) * mm)
    c.rotate(90)
    c.setFillColorRGB(*DIM)
    c.setFont("Helvetica-Bold", 8)
    c.drawCentredString(0, 0, f"{gt_h:.2f} mm  ({h_txt})")
    c.restoreState()


# ---- fit-to-box drawing helpers (NTS explanatory diagrams) ----
def _fit_transform(pts, box):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    ext_w = max(maxx - minx, 1e-6)
    ext_h = max(maxy - miny, 1e-6)
    bx, by, bw, bh = box
    s = min(bw / ext_w, bh / ext_h)
    dw, dh = ext_w * s, ext_h * s
    ox = bx + (bw - dw) / 2.0
    oy = by + (bh - dh) / 2.0

    def PX(x):
        return ox + (x - minx) * s

    def PY(y):
        return oy + (y - miny) * s

    return PX, PY, dw, dh, s


def draw_polyline(c, poly, PX, PY, lw=1.0, rgb=INK, close=False, fill_rgb=None):
    if len(poly) < 2:
        return
    path = c.beginPath()
    path.moveTo(PX(poly[0][0]) * mm, PY(poly[0][1]) * mm)
    for p in poly[1:]:
        path.lineTo(PX(p[0]) * mm, PY(p[1]) * mm)
    if close:
        path.close()
    if fill_rgb is not None:
        c.setFillColorRGB(*fill_rgb)
        c.setStrokeColorRGB(*rgb)
        c.setLineWidth(lw)
        c.drawPath(path, stroke=1, fill=1)
    else:
        c.setStrokeColorRGB(*rgb)
        c.setLineWidth(lw)
        c.drawPath(path, stroke=1, fill=0)


def draw_segments(c, segs, PX, PY, lw=0.8, rgb=INK):
    c.setStrokeColorRGB(*rgb)
    c.setLineWidth(lw)
    for s in segs:
        line_mm(c, PX(s["x1"]), PY(s["y1"]), PX(s["x2"]), PY(s["y2"]))


def draw_image_box(c, path, box, caption=None):
    if not path or not os.path.isfile(path):
        return False
    from reportlab.lib.utils import ImageReader
    img = ImageReader(path)
    iw, ih = img.getSize()
    bx, by, bw, bh = box
    s = min(bw / iw, bh / ih)
    dw, dh = iw * s, ih * s
    c.drawImage(path, (bx + (bw - dw) / 2) * mm, (by + (bh - dh) / 2) * mm,
                dw * mm, dh * mm, preserveAspectRatio=True, mask='auto')
    if caption:
        text_mm(c, bx + bw / 2, by - 3.2, caption, 6.5, anchor="center", rgb=FAINT)
    return True


def shapely_exterior_xy(poly):
    """Outer-loop (x, y) vertices of a shapely Polygon (closing vertex dropped)."""
    try:
        cs = list(poly.exterior.coords)
    except AttributeError:
        return []
    if len(cs) >= 2 and cs[0] == cs[-1]:
        cs = cs[:-1]
    return [(float(x), float(y)) for x, y in cs]


# ================================================================ data helpers
def polygon_from_data(D):
    poly = D.get("outline_polygon_mm")
    if not poly:
        return None
    return [(p[0], p[1]) for p in poly]


def seg_dicts(D):
    return [{"x1": r["x1_mm"], "y1": r["y1_mm"], "x2": r["x2_mm"], "y2": r["y2_mm"],
             "id": r["id"]} for r in D["segment_cut_list"]["rows"]]


def panel_polys(D):
    """Locked panel polygons for the pocket map (id + polygon), from the table if
    it carries polygons, else None."""
    tbl = D.get("panels", {}).get("table", {})
    return tbl.get("rows", [])


# ================================================================ FRONT PAGES
def page_cover(c, D, ctx):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    set_color(c, FAINT)
    c.setLineWidth(0.8)
    c.rect(8 * mm, 8 * mm, (pw - 16) * mm, (ph - 16) * mm, stroke=1, fill=0)
    set_color(c, INK)
    text_mm(c, pw / 2, ph - 30, "TE SIGN", 34, "Helvetica-Bold", anchor="center")
    text_mm(c, pw / 2, ph - 39, "PICTURE-STYLE BUILD BOOK", 13, "Helvetica-Bold", anchor="center")
    set_color(c, DIM)
    text_mm(c, pw / 2, ph - 45.5, "Panelized LED iceberg fixture  -  11 polycarb panels, "
            "CNC holder, welded top, one-seam split", 8.0, anchor="center")

    gt = D["gt"]
    y = ph - 57
    set_color(c, INK)
    rows = [
        ("Overall width (L-R)", f"{gt['width_ftin']}  =  {gt['width_mm']:.1f} mm"),
        ("Overall height (U-D)", f"{gt['height_ftin']}  =  {gt['height_mm']:.1f} mm"),
        ("Total stack depth", f"{D['stack']['total_depth_mm']:.1f} mm (back -> top)"),
        ("Flush plane", f"z = {D['stack']['flush_plane_z_mm']:.2f} mm (wall = holder = panels)"),
        ("Seam mode", f"{D['seam_mode'].upper()}  ({D['seam'].get('num_cut_nodes', 0)} cut nodes)"),
        ("Total parts (BOM qty)", f"{D['part_count']}"),
        ("Polycarb panels", f"{D['panels']['count']}"),
        ("Generated", D.get("generated", "?")),
    ]
    for label, val in rows:
        text_mm(c, 20, y, label, 9, "Helvetica-Bold")
        text_mm(c, 82, y, val, 9)
        y -= 5.6

    box_bottom = 80
    if ctx.get("render"):
        draw_image_box(c, ctx["render"], (22, box_bottom, pw - 44, y - box_bottom - 4),
                       caption="Fusion 360 orthographic view - NOT to scale")
    y2 = box_bottom - 4
    set_color(c, INK)
    text_mm(c, 20, y2, "HOW TO USE THIS BOOK", 10, "Helvetica-Bold")
    y2 -= 6
    for ln in [
        "Front: WHAT WE CUT (optimized nesting), per-layer walk-through, then numbered ACTION steps.",
        "Back (shop appendix): BOM, panel table, hole schedule, hardware, part-ID cross-ref + TRUE-SCALE cut sheets.",
        "Diagrams marked NTS are for understanding only. Cut sheets + the groove detail carry a scale bar.",
    ]:
        set_color(c, DIM)
        text_mm(c, 22, y2, "- " + ln, 8.0)
        y2 -= 5.0
    y2 -= 2
    set_color(c, ACCENT)
    text_mm(c, 20, y2, "PRINT AT 100% (\"Actual Size\") ON US LETTER - verify with the scale"
            " bars before cutting.", 8.5, "Helvetica-Bold")
    c.showPage()


# --------- HERO (full assembled render) ---------
def page_hero(c, D, ctx, page_no, n_pages):
    """A full-page assembled hero. Falls back to a text hero if the assembled
    render PNG is missing — NEVER dies on a missing render (P3 export hardening)."""
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    hdr_y = draw_header(c, pw, ph, "THE ASSEMBLED SIGN",
                        "full build - every layer in place", page_no, n_pages, section="ASSEMBLY")
    gt = D["gt"]
    hero = ctx.get("render") or ctx.get("hero_render")
    box = (14, 40, pw - 28, hdr_y - 40 - 6)
    ok = draw_image_box(c, hero, box, caption="Fusion 360 assembled view - NOT to scale")
    if not ok:
        set_color(c, FAINT)
        c.setLineWidth(0.6)
        c.rect(box[0] * mm, box[1] * mm, box[2] * mm, box[3] * mm, stroke=1, fill=0)
        set_color(c, DIM)
        text_mm(c, pw / 2, box[1] + box[3] / 2 + 4, "ASSEMBLED HERO", 16,
                "Helvetica-Bold", anchor="center")
        text_mm(c, pw / 2, box[1] + box[3] / 2 - 4,
                "(assembled render not available - see the exploded overview)", 8,
                anchor="center", rgb=FAINT)
    y = 34
    set_color(c, INK)
    text_mm(c, 14, y, f"{gt['width_ftin']} W  x  {gt['height_ftin']} H", 12, "Helvetica-Bold")
    set_color(c, DIM)
    text_mm(c, pw - 14, y, f"{D['seam_mode'].upper()} seam  |  {D['panels']['count']} panels  "
            f"|  {D['part_count']} parts", 9, "Helvetica-Bold", anchor="right")
    y -= 6
    set_color(c, DIM)
    text_mm(c, 14, y, "The pages that follow walk each layer back-to-front (what it is + why it "
            "exists), then the shop appendix.", 8.0)
    c.showPage()


# --------- WHAT WE CUT — optimized true-shape nesting (FRONT) ---------
def page_nest_image(c, D, ctx, spec, page_no, n_pages):
    """One material's OPTIMIZED true-shape nest, full-page. `spec` is a dict:
      {render_key, title, sheet, part_count, first (bool)}.
    Embeds the pre-rendered *_optimized.png (real outlines + labels + per-sheet
    utilization — the actual optimization). Falls back to a replot via 04_cnc if
    the PNG is missing; never crashes on a missing asset (P3 export hardening)."""
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    hdr_y = draw_header(c, pw, ph, spec["title"], spec["subtitle"],
                        page_no, n_pages, section="WHAT WE CUT")
    y = hdr_y - 6
    if spec.get("first"):
        set_color(c, ACCENT)
        text_mm(c, 10, y, "THESE ARE THE CNC CUT LAYOUTS (layout suggestion - the shop may "
                "re-nest to its own stock).", 8.0, "Helvetica-Bold")
        y -= 5.0
    set_color(c, DIM)
    text_mm(c, 10, y, spec["blurb"], 7.6)
    y -= 4.0
    render = ctx.get("nest_renders", {}).get(spec["render_key"])
    box = (10, 22, pw - 20, y - 22 - 2)
    ok = draw_image_box(c, render, box)
    if not ok:
        set_color(c, FAINT)
        c.setLineWidth(0.5)
        c.rect(box[0] * mm, box[1] * mm, box[2] * mm, box[3] * mm, stroke=1, fill=0)
        set_color(c, DIM)
        text_mm(c, pw / 2, box[1] + box[3] / 2 + 3, "OPTIMIZED NEST", 14,
                "Helvetica-Bold", anchor="center")
        text_mm(c, pw / 2, box[1] + box[3] / 2 - 4,
                "(optimized nest render not available - see the shop appendix nesting)", 8,
                anchor="center", rgb=FAINT)
    set_color(c, DIM)
    parts_note = f"{spec['part_count']} parts" if spec.get("part_count") else ""
    text_mm(c, pw / 2, 15, f"{spec['material_label']}  -  {spec['sheet_label']}"
            + (f"  -  {parts_note}" if parts_note else "")
            + "   (real part outlines + IDs + per-sheet utilization).",
            7.2, anchor="center")
    nts_badge(c, pw - 26, 12)
    c.showPage()


# --------- per-layer walk-through ---------
def page_layer(c, D, ctx, layer_rec, page_no, n_pages):
    """One page per built layer: the isolated render + a part-ID list + the fixed
    purpose prose + a callout box. Never dies on a missing render."""
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    lid = layer_rec["id"]
    title = layer_rec.get("title", lid)
    hdr_y = draw_header(c, pw, ph, title.upper(),
                        f"layer walk-through - {lid}", page_no, n_pages, section="ASSEMBLY")
    # LEFT: isolated render (fallback to the layer's silhouette hint text)
    lbox = (14, 96, pw / 2 - 20, hdr_y - 96 - 4)
    render = ctx.get("layer_renders", {}).get(lid) or ctx.get("layer_renders", {}).get(
        layer_rec.get("render", ""))
    set_color(c, FAINT)
    c.setLineWidth(0.4)
    c.rect(lbox[0] * mm, lbox[1] * mm, lbox[2] * mm, lbox[3] * mm, stroke=1, fill=0)
    ok = draw_image_box(c, render, (lbox[0] + 2, lbox[1] + 6, lbox[2] - 4, lbox[3] - 10),
                        caption="isolated layer - NOT to scale")
    if not ok:
        set_color(c, FAINT)
        text_mm(c, lbox[0] + lbox[2] / 2, lbox[1] + lbox[3] / 2, "(layer render missing)",
                8, anchor="center")
    # RIGHT: purpose prose + z-span
    rx = pw / 2 + 4
    rw = pw / 2 - 18
    ty = hdr_y - 8
    set_color(c, INK)
    text_mm(c, rx, ty, "WHAT + WHY", 9.5, "Helvetica-Bold")
    ty -= 6
    set_color(c, DIM)
    ty = _wrap_text(c, layer_rec.get("purpose", ""), rx, ty, rw, size=8.0, leading=4.6)
    ty -= 4
    set_color(c, INK)
    z0, z1 = layer_rec.get("z0_mm"), layer_rec.get("z1_mm")
    if z0 is not None and z1 is not None:
        text_mm(c, rx, ty, f"Z span: {z0:.1f} -> {z1:.1f} mm ({z1 - z0:.1f} thk)", 7.5,
                "Helvetica-Bold")
        ty -= 6
    # part-ID list
    set_color(c, INK)
    text_mm(c, 14, 90, "PARTS (body IDs)", 8.5, "Helvetica-Bold")
    set_color(c, ACCENT)
    ids = ", ".join(layer_rec.get("part_ids", []))
    _wrap_text(c, ids or "(none)", 14, 85, pw - 28, size=7.5, leading=4.4,
               font="Helvetica-Bold")
    # callout box
    _layer_callout_box(c, D, layer_rec, 14, 30, pw - 28)
    c.showPage()


# Fixed per-layer callout copy (which tags live on which face of THIS layer).
_LAYER_CALLOUT_COPY = {
    "back_panel": ("etched D1 = dowels, F2 = base screws (on the LED-mount TOP face); "
                   "F1 / T1 / T2 live on the base + top-design BOTTOM faces, not here."),
    "panels_base": ("F1 (sandwich screw clearance + counterbore) and T2 (base-screw inserts) "
                    "are on this holder's BOTTOM face."),
    "top_design": "T1 (sandwich-screw inserts) are on this top design's BOTTOM face.",
}


def _layer_callout_box(c, D, layer_rec, x, y, w):
    lid = layer_rec["id"]
    copy = _LAYER_CALLOUT_COPY.get(lid)
    callouts = layer_rec.get("callouts") or {}
    if not copy and not callouts:
        return
    set_color(c, ACCENT)
    c.setLineWidth(0.6)
    box_h = 22
    c.rect(x * mm, (y - box_h + 6) * mm, w * mm, box_h * mm, stroke=1, fill=0)
    set_color(c, ACCENT)
    text_mm(c, x + 3, y + 2, "HOLE TAGS ON THIS LAYER", 8, "Helvetica-Bold")
    yy = y - 3
    if copy:
        set_color(c, DIM)
        yy = _wrap_text(c, copy, x + 3, yy, w - 6, size=7.2, leading=4.0)
    # numeric counts
    parts = []
    for tag in ("D1", "F1", "F1_cb", "F2", "T1", "T2"):
        if tag in callouts and callouts[tag]:
            label = "F1 counterbores" if tag == "F1_cb" else tag
            parts.append(f"{label} x{callouts[tag]}")
    if parts:
        set_color(c, INK)
        text_mm(c, x + 3, yy - 1, "  |  ".join(parts), 7.2, "Helvetica-Bold")


def _wrap_text(c, text, x, y, w_mm, size=8.0, leading=4.6, font="Helvetica"):
    """Word-wrap `text` into width w_mm at font size; draws each line and returns
    the y after the last line. Pure text layout (approx char width)."""
    if not text:
        return y
    words = text.split()
    approx_char_mm = size * 0.52 * 0.353
    max_chars = max(8, int(w_mm / approx_char_mm))
    line = ""
    for wd in words:
        cand = (line + " " + wd).strip()
        if len(cand) > max_chars and line:
            c.setFont(font, size)
            c.drawString(x * mm, y * mm, line)
            y -= leading
            line = wd
        else:
            line = cand
    if line:
        c.setFont(font, size)
        c.drawString(x * mm, y * mm, line)
        y -= leading
    return y


# --------- 5-tag hole schedule (SHOP) ---------
# ---- polished-table primitives (header band + zebra rows) ----
HEADERBAND = (0.16, 0.28, 0.48)   # deep blue header band
ZEBRA = (0.945, 0.955, 0.975)     # light zebra tint


def table_header_band(c, x0, x1, y, cols, h=6.6, size=7.6):
    """A filled header band with white column titles. `cols`: [(name, x, anchor)].
    Returns the y baseline for the first data row."""
    c.setFillColorRGB(*HEADERBAND)
    c.rect(x0 * mm, (y - 1.9) * mm, (x1 - x0) * mm, h * mm, stroke=0, fill=1)
    for name, x, anch in cols:
        text_mm(c, x, y + 0.4, name, size, "Helvetica-Bold", anchor=anch, rgb=(1, 1, 1))
    return y - h + 1.0


def zebra_row(c, x0, x1, y, i, h):
    if i % 2 == 1:
        c.setFillColorRGB(*ZEBRA)
        c.rect(x0 * mm, (y - h + 3.0) * mm, (x1 - x0) * mm, h * mm, stroke=0, fill=1)


def page_hole_schedule(c, D, page_no, n_pages):
    """The 5-tag hole schedule (tag | what | piece | face | qty) for the shop, with
    a header band, zebra rows, aligned numeric columns, and a legend of the 5 tags
    with counts."""
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    draw_header(c, pw, ph, "HOLE SCHEDULE - 5 TYPE TAGS",
                "D1 / F1 / F2 / T1 / T2 - etched by the CNC", page_no, n_pages, section="SHOP")
    hs = D["hole_schedule"]
    counts = hs.get("counts", {})
    fams = {f["tag"]: f for f in hs.get("families", [])}
    set_color(c, DIM)
    text_mm(c, 10, ph - 23, "Each hole is etched with its TYPE tag (a repeated family label, NOT a unique "
            "number) so glue-up knows what every hole is for.", 7.2)
    cols = [("TAG", 14, "left"), ("WHAT IT IS", 34, "left"), ("PIECE", 150, "left"),
            ("FACE z mm", 182, "right"), ("QTY", 205, "right")]
    x0, x1 = 10, pw - 10
    y = ph - 32
    y = table_header_band(c, x0, x1, y, cols, h=6.8, size=8.0)
    row_h = 6.8
    for i, tag in enumerate(("D1", "F1", "F2", "T1", "T2")):
        f = fams.get(tag, {})
        zebra_row(c, x0, x1, y, i, row_h)
        set_color(c, ACCENT)
        text_mm(c, 14, y, tag, 9, "Helvetica-Bold")
        set_color(c, INK)
        text_mm(c, 34, y, str(f.get("what", ""))[:74], 7.2)
        text_mm(c, 150, y, str(f.get("piece", "")), 7.5)
        face = f.get("face")
        text_mm(c, 182, y, f"{face:.1f}" if isinstance(face, (int, float)) else "-", 7.5,
                anchor="right")
        text_mm(c, 205, y, str(counts.get(tag, 0)), 8.5, "Helvetica-Bold", anchor="right")
        y -= row_h
    y -= 2
    set_color(c, FAINT)
    line_mm(c, x0, y + 3, x1, y + 3)

    # ---- LEGEND of the 5 tags (colored chip + description + count) ----
    y -= 4
    set_color(c, INK)
    text_mm(c, 12, y, "TAG LEGEND", 9, "Helvetica-Bold")
    y -= 6.5
    tag_legend = [
        ("D1", ACCENT, "wall dowels (walls seat on the back panel)"),
        ("F1", (0.75, 0.35, 0.12), "top-sandwich screw clearance (holder -> top design)"),
        ("F2", (0.55, 0.30, 0.55), "base->wall screw clearance (back -> holder insert)"),
        ("T1", (0.20, 0.45, 0.55), "insert the F1 drives into (in the top design)"),
        ("T2", (0.25, 0.50, 0.30), "insert the F2 drives into (in the holder/base)"),
    ]
    for tag, col, desc in tag_legend:
        c.setFillColorRGB(*col)
        c.setStrokeColorRGB(*col)
        c.rect(14 * mm, (y - 1.2) * mm, 8 * mm, 4.4 * mm, stroke=1, fill=1)
        text_mm(c, 18, y - 0.1, tag, 7.0, "Helvetica-Bold", anchor="center", rgb=(1, 1, 1))
        set_color(c, INK)
        text_mm(c, 26, y, desc, 7.6)
        set_color(c, DIM)
        text_mm(c, x1, y, f"x{counts.get(tag, 0)}", 8.0, "Helvetica-Bold", anchor="right")
        y -= 6.0
    y -= 2
    set_color(c, DIM)
    text_mm(c, 14, y, "F1<->T1 and F2<->T2 share a screw axis: the clearance tag rides the ENTRY "
            "piece, the insert tag the RECEIVING piece.", 7.0)
    y -= 5
    text_mm(c, 14, y, "D1 = dowel pockets (walls seat on the back panel). Faces: back-panel top, "
            "panels_base bottom, top-design bottom.", 7.0)
    c.showPage()


# --------- parts inventory (part-level IDs) ---------
INV_GROUPS = [
    ("back_panel", "Back panel", "BP_A / BP_B (+braces)", "back"),
    ("panels_base", "Holder (panels_base)", "PB_A / PB_B (+splices)", "holder"),
    ("front_panel", "Polycarb panels", "P01..P##", "panels"),
    ("top_design", "Top design", "TOP_A / TOP_B", "top"),
    ("outer_wall", "Outer wall (layered)", "L{layer}_G{seg}", "wall"),
    ("latch_guides", "Side draw latches", "L01..L##", "latch"),
]


def page_parts_inventory(c, D, ctx, page_no, n_pages):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    draw_header(c, pw, ph, "PARTS INVENTORY", "what's in the box - part-level IDs",
                page_no, n_pages, section="ASSEMBLY")
    poly = polygon_from_data(D)
    latch_pos = D.get("latches", {}).get("positions", [])
    bom_by_layer = {b.get("layer"): b for b in D["bom"]}
    wall = wall_parts_for_data(D)
    n_layers = wall_layer_count_from_stack(D)

    cols, rows_n = 2, 3
    m = 10
    top = ph - 24
    grid_h = top - 20
    cell_w = (pw - 2 * m) / cols
    cell_h = grid_h / rows_n

    def card(layer_id, title, id_str, art_key, cx, cy, cw, ch):
        b = bom_by_layer.get(layer_id, {})
        set_color(c, FAINT)
        c.setLineWidth(0.5)
        c.rect((cx + 3) * mm, (cy + 3) * mm, (cw - 6) * mm, (ch - 6) * mm, stroke=1, fill=0)
        set_color(c, INK)
        text_mm(c, cx + 8, cy + ch - 9, title, 9.5, "Helvetica-Bold")
        set_color(c, ACCENT)
        text_mm(c, cx + 8, cy + ch - 13.5, id_str, 8.0, "Helvetica-Bold")
        # The wall tile is CNC-derived (the stale 2x6 BOM qty=32 is wrong); the rest
        # read their qty from the (current) BOM.
        if art_key == "wall":
            qty = wall["count"] or "?"
            material = f'{n_layers} layers x 3/4" Baltic birch, segmented'
        else:
            qty = b.get("qty", "?")
            material = b.get("material", "")[:44]
        set_color(c, DIM)
        text_mm(c, cx + cw - 8, cy + ch - 10, f"x {qty}", 13, "Helvetica-Bold",
                anchor="right", rgb=ACCENT)
        set_color(c, DIM)
        text_mm(c, cx + 8, cy + ch - 17.5, material, 6.6)
        pbox = (cx + 6, cy + 7, cw - 12, ch - 27)
        _inv_art(c, art_key, poly, D, latch_pos, pbox, wall)

    for i, (layer_id, title, id_str, art_key) in enumerate(INV_GROUPS):
        col = i % cols
        row = i // cols
        cx = m + col * cell_w
        cy = top - (row + 1) * cell_h
        card(layer_id, title, id_str, art_key, cx, cy, cell_w, cell_h)

    set_color(c, DIM)
    text_mm(c, pw / 2, 12, "Pictograms drawn from the real geometry. Not to scale - see the "
            "cut sheets + nesting for measured drawings.", 7.0, anchor="center")
    nts_badge(c, pw - 26, 15)
    c.showPage()


def _inv_art(c, art_key, poly, D, latch_pos, box, wall=None):
    if poly is None:
        return
    PX, PY, dw, dh, s = _fit_transform(poly, box)
    if art_key == "back":
        draw_polyline(c, poly, PX, PY, lw=1.1, rgb=INK, close=True, fill_rgb=FILLTINT)
        _draw_seam(c, D, PX, PY, lw=1.2)
    elif art_key == "holder":
        draw_polyline(c, poly, PX, PY, lw=1.0, rgb=GHOST, close=True)
        _draw_top_segs(c, D, PX, PY, lw=0.7, rgb=INK)
        _draw_seam(c, D, PX, PY, lw=1.2)
    elif art_key == "panels":
        draw_polyline(c, poly, PX, PY, lw=0.7, rgb=GHOST, close=True)
        for r in panel_polys(D):
            if r.get("polygon_mm"):
                draw_polyline(c, r["polygon_mm"], PX, PY, lw=0.6, rgb=DIM, close=True,
                              fill_rgb=POLYFILL)
    elif art_key == "top":
        draw_polyline(c, poly, PX, PY, lw=1.1, rgb=INK, close=True, fill_rgb=(0.80, 0.83, 0.88))
        _draw_seam(c, D, PX, PY, lw=1.2)
    elif art_key == "wall":
        # Layered + segmented frame: the real wall SEGMENTS from 04_cnc (one layer's
        # boards), so the tile reads as a segmented perimeter, not a single 2x6 ring.
        segs = None
        if wall and wall.get("by_layer"):
            first_layer = min(wall["by_layer"])
            segs = [shapely_exterior_xy(p.cut_poly) for p in wall["by_layer"][first_layer]]
            segs = [sx for sx in segs if len(sx) >= 3]
        if segs:
            draw_polyline(c, poly, PX, PY, lw=0.5, rgb=GHOST, close=True)
            palette = [(0.86, 0.78, 0.72), (0.78, 0.85, 0.78), (0.78, 0.83, 0.90),
                       (0.90, 0.85, 0.74), (0.85, 0.80, 0.88), (0.76, 0.86, 0.87)]
            for k, sx in enumerate(segs):
                draw_polyline(c, sx, PX, PY, lw=0.6, rgb=INK, close=True,
                              fill_rgb=palette[k % len(palette)])
            _draw_seam(c, D, PX, PY, lw=0.9)
        else:
            draw_polyline(c, poly, PX, PY, lw=2.4, rgb=INK, close=True)
    elif art_key == "latch":
        draw_polyline(c, poly, PX, PY, lw=0.9, rgb=GHOST, close=True)
        for lp in latch_pos:
            x, y = lp["x_mm"], lp["y_mm"]
            nx, ny = lp.get("nx", 0), lp.get("ny", 0)
            set_color(c, ACCENT)
            c.setLineWidth(1.4)
            line_mm(c, PX(x), PY(y), PX(x) + nx * 3.0, PY(y) + ny * 3.0)
            c.circle(PX(x) * mm, PY(y) * mm, 0.9 * mm, stroke=0, fill=1)


def _draw_seam(c, D, PX, PY, lw=1.2):
    seam = D.get("seam", {})
    poly = seam.get("polyline_mm")
    if poly and len(poly) >= 2:
        c.setStrokeColorRGB(*ACCENT)
        c.setLineWidth(lw)
        c.setDash(3, 2)
        draw_polyline(c, poly, PX, PY, lw=lw, rgb=ACCENT, close=False)
        c.setDash()
        for (cx, cy) in seam.get("cut_nodes_mm", []):
            c.setFillColorRGB(*ACCENT)
            c.circle(PX(cx) * mm, PY(cy) * mm, 1.0 * mm, stroke=0, fill=1)


def _draw_top_segs(c, D, PX, PY, lw=0.7, rgb=INK):
    draw_segments(c, seg_dicts(D), PX, PY, lw=lw, rgb=rgb)


# --------- panel pocket map (numbered) ---------
def page_pocket_map(c, D, page_no, n_pages):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    draw_header(c, pw, ph, "PANEL POCKET MAP", "where each polycarb panel seats",
                page_no, n_pages, section="ASSEMBLY")
    poly = polygon_from_data(D)
    box = (16, 34, pw - 32, ph - 34 - 30)
    PX, PY, dw, dh, s = _fit_transform(poly, box)
    # holder trace (grey) + silhouette
    draw_polyline(c, poly, PX, PY, lw=1.2, rgb=INK, close=True)
    _draw_top_segs(c, D, PX, PY, lw=0.5, rgb=GHOST)
    # panels filled + numbered
    for r in panel_polys(D):
        pp = r.get("polygon_mm")
        if not pp:
            continue
        draw_polyline(c, pp, PX, PY, lw=0.7, rgb=DIM, close=True, fill_rgb=POLYFILL)
        cx, cy = r.get("centroid_mm", [None, None])
        if cx is not None:
            set_color(c, ACCENT)
            c.circle(PX(cx) * mm, PY(cy) * mm, 3.0 * mm, stroke=0, fill=1)
            text_mm(c, PX(cx), PY(cy) - 1.1, r["id"], 6.5, "Helvetica-Bold",
                    anchor="center", rgb=(1, 1, 1))
    set_color(c, DIM)
    text_mm(c, 16, 24, f"{D['panels']['count']} cut polycarb panels seat top-flush in the holder "
            f"rebate ledges (pocket depth {D['stock']['front_panel']['thickness_mm']:.2f} mm).", 8.0)
    text_mm(c, 16, 19, "Each panel is CUT-TO-FIT (the holder came strips + wall lip are subtracted); "
            "see the shop appendix panel table + nesting.", 7.2)
    nts_badge(c, pw - 26, ph - 34 - 28)
    c.showPage()


# --------- ONE-SEAM diagram ---------
def page_seam_diagram(c, D, page_no, n_pages):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    seam = D["seam"]
    draw_header(c, pw, ph, "THE ONE SEAM", f"{seam['mode'].upper()} - shared by back, holder + top",
                page_no, n_pages, section="ASSEMBLY")
    poly = polygon_from_data(D)
    box = (16, 46, pw - 32, ph - 46 - 30)
    PX, PY, dw, dh, s = _fit_transform(poly, box)
    # two halves shaded differently
    draw_polyline(c, seam["poly_A_mm"], PX, PY, lw=1.0, rgb=INK, close=True, fill_rgb=(0.93, 0.95, 0.98))
    draw_polyline(c, seam["poly_B_mm"], PX, PY, lw=1.0, rgb=INK, close=True, fill_rgb=(0.98, 0.94, 0.92))
    # holder trace faint for context
    _draw_top_segs(c, D, PX, PY, lw=0.35, rgb=GHOST)
    # the seam bold (cut nodes double as the hidden-splice positions on jagged;
    # straight modes splice at strip crossings — the splice count is in the note).
    _draw_seam(c, D, PX, PY, lw=1.8)
    # half labels
    ca = seam["poly_A_mm"]
    cb = seam["poly_B_mm"]
    ax = sum(p[0] for p in ca) / len(ca)
    ay = sum(p[1] for p in ca) / len(ca)
    bx = sum(p[0] for p in cb) / len(cb)
    by = sum(p[1] for p in cb) / len(cb)
    set_color(c, DIM)
    text_mm(c, PX(ax), PY(ay), "HALF A", 11, "Helvetica-Bold", anchor="center", rgb=DIM)
    text_mm(c, PX(bx), PY(by), "HALF B", 11, "Helvetica-Bold", anchor="center", rgb=ACCENT)
    # notes
    y = 34
    hb = seam["half_bbox_mm"]
    set_color(c, INK)
    text_mm(c, 16, y, "ONE seam splits ALL three plywood layers on the SAME line so the "
            "fixture has a single joint.", 8.5, "Helvetica-Bold")
    y -= 5.5
    set_color(c, DIM)
    for ln in [
        f"Mode: {seam['mode']}  |  cut nodes: {seam.get('num_cut_nodes', 0)}  "
        f"|  A half {hb['A'][0]:.0f} x {hb['A'][1]:.0f} mm, B half {hb['B'][0]:.0f} x {hb['B'][1]:.0f} mm "
        f"(both fit 5x10: {seam['halves_fit_5x10']}).",
        "Splice plates bridge the seam HIDDEN: rear back-panel plates + underside holder plates "
        "(in the strip shadow). The top laminates over the seam.",
        "Cut BP_A/BP_B, panels_base_A/B and top_design_A/B on this SAME polyline (identical across the CNC DXFs).",
    ]:
        text_mm(c, 16, y, "- " + ln, 7.4)
        y -= 4.8
    nts_badge(c, pw - 26, ph - 46 - 28)
    c.showPage()


# --------- TOP SANDWICH side-section (holder + polycarb + top design) ---------
def page_groove_section(c, D, page_no, n_pages):
    """The TOP SANDWICH as a clean side profile (NTS), driven by the data's stack
    z-values (n-dependent flush plane). Shows: panels_base (holder) with a CHANNEL /
    rebate holding the polycarb panel, the top design laminated on top, the F1 screw
    driven from the base BOTTOM up into a T1 threaded insert in the top design, and
    the holder border tongue seating into the wall-top groove. Includes a 1:1 groove
    detail with the REAL flush z (never the retired 158.75)."""
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    st = D["stack"]
    wg = D["wall_groove"]
    flush = st["flush_plane_z_mm"]
    draw_header(c, pw, ph, "TOP SANDWICH - SIDE SECTION",
                "holder + polycarb + top design (F1 from below)", page_no, n_pages,
                section="ASSEMBLY")
    set_color(c, ACCENT)
    text_mm(c, 10, ph - 23, "The TOP is a bench sub-assembly: polycarb sits in the holder CHANNEL; "
            "the holder is SCREWED to the top design (F1 from below). NOT glued.", 7.6, "Helvetica-Bold")

    # ---- schematic side profile (NTS), z from the data stack ----------------
    pb_z0, pb_z1 = st["panels_base_z"]          # holder z-span (z1 == flush)
    fp_z0, fp_z1 = st["front_panel_z"]          # polycarb rebate z-span (z1 == flush)
    td_z0, td_z1 = st["top_design_z"]           # top design (z0 == flush)
    wg_z0, wg_z1 = st["wall_groove_z"]          # groove band (z1 == flush)
    z_lo = min(pb_z0, wg_z0) - 6.0
    z_hi = td_z1 + 6.0
    bx = 20.0
    bw = pw - bx - 74.0
    by = 150.0
    bh = ph - 40.0 - by
    zscale = bh / max(z_hi - z_lo, 1.0)

    def ZY(z):
        return by + (z - z_lo) * zscale

    def XX(fx):     # fraction 0..1 across the schematic width
        return bx + fx * bw

    # top design slab (flush..top)
    set_color(c, INK)
    c.setLineWidth(0.5)
    c.setFillColorRGB(0.80, 0.83, 0.88)
    c.rect(XX(0.02) * mm, ZY(td_z0) * mm, (bw * 0.96) * mm, (ZY(td_z1) - ZY(td_z0)) * mm,
           stroke=1, fill=1)
    # holder slab (came) — full width band z pb_z0..flush
    c.setFillColorRGB(*LANDFILL)
    c.rect(XX(0.02) * mm, ZY(pb_z0) * mm, (bw * 0.96) * mm, (ZY(pb_z1) - ZY(pb_z0)) * mm,
           stroke=1, fill=1)
    # polycarb panel seated in the holder CHANNEL/rebate (a recessed pocket near top)
    c.setFillColorRGB(*POLYFILL)
    for fx0, fx1 in [(0.22, 0.44), (0.56, 0.78)]:
        c.rect(XX(fx0) * mm, ZY(fp_z0) * mm, (XX(fx1) - XX(fx0)) * mm,
               (ZY(fp_z1) - ZY(fp_z0)) * mm, stroke=1, fill=1)
    # holder border TONGUE dropping into the wall groove (edges), z wg_z0..flush
    c.setFillColorRGB(*GROOVEFILL)
    tongue_w = bw * 0.05
    for fx in (0.02, 0.93):
        c.rect(XX(fx) * mm, ZY(wg_z0) * mm, tongue_w * mm, (ZY(wg_z1) - ZY(wg_z0)) * mm,
               stroke=1, fill=1)

    # F1 screw axes: from the holder BOTTOM up into a T1 insert in the top design.
    set_color(c, ACCENT)
    for fx in (0.34, 0.66):
        sx = XX(fx)
        c.setLineWidth(1.6)
        line_mm(c, sx, ZY(pb_z0) - 3, sx, ZY(td_z0 + (td_z1 - td_z0) * 0.55))
        # screw head (counterbore under the holder bottom)
        c.setLineWidth(1.0)
        line_mm(c, sx - 2.2, ZY(pb_z0) - 3, sx + 2.2, ZY(pb_z0) - 3)
        # T1 insert marker in the top design
        c.circle(sx * mm, ZY(td_z0 + (td_z1 - td_z0) * 0.5) * mm, 1.4 * mm, stroke=1, fill=0)
    text_mm(c, XX(0.34), ZY(pb_z0) - 6, "F1 screw (up)", 6.4, "Helvetica-Bold",
            anchor="center", rgb=ACCENT)
    text_mm(c, XX(0.66), ZY(td_z1) + 2, "T1 insert", 6.4, "Helvetica-Bold",
            anchor="center", rgb=ACCENT)

    # flush plane
    set_color(c, ACCENT)
    c.setLineWidth(0.7)
    c.setDash(2, 2)
    line_mm(c, bx - 3, ZY(flush), XX(1.0) + 2, ZY(flush))
    c.setDash()
    text_mm(c, XX(1.0) + 30, ZY(flush) - 0.8, f"FLUSH z = {flush:.2f} mm", 6.6,
            "Helvetica-Bold", rgb=ACCENT)
    # right-side layer labels — placed at each band's own mid so they never crowd
    # the flush line (top design is ABOVE flush; holder mid is well BELOW flush).
    set_color(c, INK)
    _sec_label(c, "Top design", "T", XX(1.0) + 4, ZY((td_z0 + td_z1) / 2), td_z0, td_z1)
    _sec_label(c, "Holder (panels_base)", "H", XX(1.0) + 4, ZY((pb_z0 + pb_z1) / 2) - 6,
               pb_z0, pb_z1)
    # polycarb — leader to the pocket (too thin for a sec_label chip here).
    set_color(c, DIM)
    c.setLineWidth(0.4)
    line_mm(c, XX(0.78), ZY((fp_z0 + fp_z1) / 2), XX(1.0) + 3, ZY((fp_z0 + fp_z1) / 2) + 8)
    set_color(c, INK)
    text_mm(c, XX(1.0) + 4, ZY((fp_z0 + fp_z1) / 2) + 7, "Polycarb (in channel)", 7.0,
            "Helvetica-Bold")
    set_color(c, DIM)
    text_mm(c, bx, by - 5, "Side profile (NTS) - z from the model stack; the polycarb seats in the "
            "holder channel/rebate; F1 screws pull holder + top design tight.", 7.0)

    # ---- 1:1 GROOVE + tongue detail (real flush z) --------------------------
    set_color(c, INK)
    text_mm(c, 12, by - 12, "GROOVE + TONGUE DETAIL (1:1 - PRINT AT 100%)", 8.5, "Helvetica-Bold")
    wall_thk = 38.1
    groove_w = wg["width_mm"]
    groove_d = wg["depth_mm"]
    pb_thk = D["stock"]["panels_base"]["thickness_mm"]
    border_w = (D.get("panels_base") or {}).get("border_width_mm", groove_w - 0.5)
    org_x = 24.0
    top_y = by - 30.0
    show_h = min(52.0, top_y - 22.0)
    bot_y = top_y - show_h

    def X(x):
        return org_x + x

    set_color(c, INK)
    c.setLineWidth(0.8)
    c.rect(X(0) * mm, bot_y * mm, wall_thk * mm, (top_y - bot_y) * mm, stroke=1, fill=0)
    gx0 = wall_thk - groove_w
    c.setFillColorRGB(*GROOVEFILL)
    c.setStrokeColorRGB(*ACCENT)
    c.setLineWidth(1.0)
    c.rect(X(gx0) * mm, (top_y - groove_d) * mm, groove_w * mm, groove_d * mm, stroke=1, fill=1)
    c.setFillColorRGB(*LANDFILL)
    c.setStrokeColorRGB(*INK)
    c.setLineWidth(0.6)
    hx0 = wall_thk - groove_w + (groove_w - border_w) / 2.0
    c.rect(X(hx0) * mm, (top_y - pb_thk) * mm, border_w * mm, pb_thk * mm, stroke=1, fill=1)
    set_color(c, DIM)
    c.setLineWidth(0.4)
    dw_y = top_y + 5
    line_mm(c, X(gx0), dw_y, X(wall_thk), dw_y)
    line_mm(c, X(gx0), top_y, X(gx0), dw_y + 1)
    line_mm(c, X(wall_thk), top_y, X(wall_thk), dw_y + 1)
    text_mm(c, X(gx0 + groove_w / 2), dw_y + 1.5,
            f"groove {groove_w:.1f} mm ({wg['width_in']:.3g}\")", 6.5, "Helvetica-Bold",
            anchor="center")
    dd_x = X(wall_thk) + 6
    line_mm(c, dd_x, top_y, dd_x, top_y - groove_d)
    line_mm(c, X(wall_thk), top_y, dd_x + 1, top_y)
    line_mm(c, X(wall_thk), top_y - groove_d, dd_x + 1, top_y - groove_d)
    c.saveState()
    c.translate((dd_x + 3.5) * mm, (top_y - groove_d / 2) * mm)
    c.rotate(90)
    c.setFont("Helvetica-Bold", 6.5)
    c.setFillColorRGB(*DIM)
    c.drawCentredString(0, 0, f"depth {groove_d:.1f} mm ({wg['depth_in']})")
    c.restoreState()
    set_color(c, FAINT)
    text_mm(c, X(0) - 2, (top_y + bot_y) / 2, "OUTER", 6.0, anchor="right")
    text_mm(c, X(wall_thk) + 2, bot_y + 4, "INNER", 6.0, anchor="left")
    text_mm(c, X(wall_thk / 2), top_y + 12, f"z = {flush:.2f} (flush top)", 6.3,
            anchor="center", rgb=DIM)
    # legend
    ly = bot_y + 4
    set_color(c, INK)
    text_mm(c, pw - 66, ly + 20, "LEGEND", 8, "Helvetica-Bold")
    yy = ly + 14
    for col, lbl in [((0.80, 0.83, 0.88), "top design"), (LANDFILL, "holder (came)"),
                     (POLYFILL, "polycarb panel"), (GROOVEFILL, "wall groove / tongue")]:
        c.setFillColorRGB(*col)
        c.rect((pw - 66) * mm, (yy - 1) * mm, 5 * mm, 3.0 * mm, stroke=1, fill=1)
        set_color(c, DIM)
        text_mm(c, pw - 59, yy, lbl, 6.8)
        yy -= 5.0
    draw_scale_bars(c, 12, 12, 1)
    nts_badge(c, pw - 26, by - 4)
    c.showPage()


# --------- WALL + BACK-PANEL side-section (5 stacked birch layers + dowels) ---------
def page_section(c, D, page_no, n_pages):
    """The wall + back-panel unit as a clean side profile (NTS), from the data's
    stack z-values. The back panel carries the 5 STACKED 3/4" Baltic-birch wall layers
    (drawn as n distinct 19.05 mm bands so the layering reads), with D1 dowels
    threading vertically through the layers into the back panel. Flush plane at its
    real n-dependent z (never 158.75)."""
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    draw_header(c, pw, ph, "WALL + BACK PANEL - SIDE SECTION",
                "5 stacked 3/4\" birch layers on the back panel", page_no, n_pages,
                section="ASSEMBLY")
    st = D["stack"]
    n = wall_layer_count_from_stack(D)
    bp_z0, bp_z1 = st["back_panel_z"]
    w_z0, w_z1 = st["outer_wall_z"]             # w_z1 == flush
    flush = st["flush_plane_z_mm"]
    layer_thk = (w_z1 - w_z0) / n               # 19.05
    z_lo = bp_z0 - 6.0
    z_hi = flush + 10.0
    LABEL_GUTTER = 70.0
    bx, by = 24, 46
    bw, bh = pw - bx - LABEL_GUTTER, ph - by - 44
    zscale = bh / max(z_hi - z_lo, 1.0)

    def ZY(z):
        return by + (z - z_lo) * zscale

    def XX(fx):
        return bx + fx * bw

    # back panel slab (full width)
    set_color(c, INK)
    c.setLineWidth(0.5)
    c.setFillColorRGB(0.20, 0.45, 0.30)
    c.rect(XX(0.0) * mm, ZY(bp_z0) * mm, bw * mm, (ZY(bp_z1) - ZY(bp_z0)) * mm, stroke=1, fill=1)
    # the n stacked birch wall layers, two side stiles (LEFT + RIGHT), each a band.
    stile_w = bw * 0.10
    band_cols = [(0.86, 0.78, 0.72), (0.78, 0.85, 0.78), (0.78, 0.83, 0.90),
                 (0.90, 0.85, 0.74), (0.85, 0.80, 0.88), (0.76, 0.86, 0.87)]
    for li in range(n):
        zz0 = w_z0 + li * layer_thk
        zz1 = zz0 + layer_thk
        col = band_cols[li % len(band_cols)]
        set_color(c, INK)
        c.setLineWidth(0.4)
        c.setFillColorRGB(*col)
        for fx in (0.0, 1.0 - 0.10):
            c.rect(XX(fx) * mm, ZY(zz0) * mm, stile_w * mm,
                   (ZY(zz1) - ZY(zz0)) * mm, stroke=1, fill=1)
        # per-layer label between the stiles (left gutter side)
        set_color(c, DIM)
        text_mm(c, XX(0.10) + 3, ZY((zz0 + zz1) / 2) - 1, f"L{li + 1}", 6.2,
                "Helvetica-Bold")
    # D1 dowels threading vertically through the layers into the back panel.
    set_color(c, ACCENT)
    for fx in (0.05, 1.0 - 0.05):
        sx = XX(fx)
        c.setLineWidth(1.6)
        c.setDash(2, 1.4)
        line_mm(c, sx, ZY(bp_z0 + (bp_z1 - bp_z0) * 0.3), sx, ZY(w_z1))
        c.setDash()
    text_mm(c, XX(0.5), ZY(w_z0 + layer_thk * 0.5), "D1 dowels thread through every layer "
            "into the back panel", 7.0, "Helvetica-Bold", anchor="center", rgb=ACCENT)

    # flush plane
    set_color(c, ACCENT)
    c.setLineWidth(0.7)
    c.setDash(2, 2)
    line_mm(c, bx - 3, ZY(flush), XX(1.0) + 2, ZY(flush))
    c.setDash()
    text_mm(c, XX(1.0) + 4, ZY(flush) - 0.8, f"FLUSH z = {flush:.2f} mm", 6.6,
            "Helvetica-Bold", rgb=ACCENT)
    # labels
    set_color(c, INK)
    _sec_label(c, "Back panel", "A", XX(1.0) + 4, ZY((bp_z0 + bp_z1) / 2), bp_z0, bp_z1)
    _sec_label(c, f"Wall - {n} x 3/4\" birch", "W", XX(1.0) + 4, ZY((w_z0 + w_z1) / 2),
               w_z0, w_z1)
    set_color(c, DIM)
    text_mm(c, bx - 4, ZY(bp_z0) - 5, f"z = {bp_z0:.1f} mm (rear)", 7)
    nts_badge(c, 14, 14)
    text_mm(c, pw / 2, 22, f"Side profile (NTS). Each wall layer is a {layer_thk:.1f} mm band; "
            f"{n} laminated layers ride the back panel. Glue between layers, clamp tight.",
            7.0, anchor="center", rgb=DIM)
    c.showPage()


def _sec_label(c, title, letter, x, y, z0, z1):
    set_color(c, ACCENT)
    c.circle((x + 3) * mm, y * mm, 3.0 * mm, stroke=0, fill=1)
    text_mm(c, x + 3, y - 1.1, letter, 7.5, "Helvetica-Bold", anchor="center", rgb=(1, 1, 1))
    set_color(c, INK)
    text_mm(c, x + 8, y + 0.6, title, 7.2, "Helvetica-Bold")
    set_color(c, DIM)
    text_mm(c, x + 8, y - 3.2, f"z {z0:.1f} -> {z1:.1f} ({z1 - z0:.1f} thk)", 6.4)


# --------- ACTION steps ---------
def page_step(c, D, ctx, step_no, action, page_no, n_pages):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    key, title, layer_id = action
    draw_header(c, pw, ph, f"STEP {step_no}  -  {title.upper()}",
                f"assembly step {step_no} of {ctx['n_steps']}", page_no, n_pages, section="ASSEMBLY")
    set_color(c, ACCENT)
    c.circle(24 * mm, (ph - 34) * mm, 9 * mm, stroke=0, fill=1)
    text_mm(c, 24, ph - 37.2, str(step_no), 20, "Helvetica-Bold", anchor="center", rgb=(1, 1, 1))
    set_color(c, INK)
    _wrap_text(c, _step_text(D, key), 38, ph - 30, pw - 38 - 10, size=9.5, leading=4.8,
               font="Helvetica-Bold")

    poly = polygon_from_data(D)
    # LEFT: plan
    lbox = (14, 58, pw / 2 - 20, ph - 40 - 62)
    _step_plan(c, D, poly, key, lbox)
    set_color(c, DIM)
    text_mm(c, lbox[0] + lbox[2] / 2, lbox[1] - 3.5,
            "Plan - new part BOLD, earlier parts grey", 6.6, anchor="center")

    # RIGHT: render inset
    rx = pw / 2 + 4
    rw = pw / 2 - 18
    rh = rw * 0.78
    ry = (ph - 40 - 62) / 2 + 58 - rh / 2 + 8
    set_color(c, FAINT)
    c.setLineWidth(0.4)
    c.rect(rx * mm, ry * mm, rw * mm, rh * mm, stroke=1, fill=0)
    # Render for this step. When the mapped index has no PNG (e.g. more assembly
    # ACTIONS than Fusion step renders — the latch step's index can exceed the
    # available set), fall back to the LAST available step render (the all-layers
    # view), then to the exploded poster, so no step page ever shows a missing-
    # render placeholder (P3 export hardening).
    render = ctx["step_renders"].get(STEP_RENDER_INDEX.get(key))
    caption = "Partial assembly after this step"
    if not (render and os.path.isfile(render)):
        avail = [ctx["step_renders"][i] for i in sorted(ctx["step_renders"])
                 if ctx["step_renders"].get(i) and os.path.isfile(ctx["step_renders"][i])]
        if avail:
            render = avail[-1]              # the last / most-complete step render
            caption = "Assembly reference (all layers)"
        elif ctx.get("exploded_render") and os.path.isfile(ctx["exploded_render"]):
            render = ctx["exploded_render"]
            caption = "Exploded reference"
    ok = draw_image_box(c, render, (rx + 2, ry + 6, rw - 4, rh - 10), caption=caption)
    if not ok:
        set_color(c, FAINT)
        text_mm(c, rx + rw / 2, ry + rh / 2, "(assembly reference not available)", 8, anchor="center")

    # hardware pictogram row + verification callout
    _hardware_row(c, D, key, 14, 40)
    _verify_callout(c, D, key, 14, 24, pw - 28)
    nts_badge(c, pw - 26, 12)
    c.showPage()


def _step_text(D, key):
    hc = D.get("hole_schedule", {}).get("counts", {})
    flush = D["stack"]["flush_plane_z_mm"]
    n = wall_layer_count_from_stack(D)
    t = {
        "side_layup": (f"ASSEMBLE EACH SIDE INDEPENDENTLY. For one side: lay the back-panel "
                       f"half flat, then lay up that side's wall SEGMENTS. The walls are in "
                       f"PIECES (segments per layer, L{{layer}}_G{{seg}}) - glue the segments to "
                       f"each other and stack all {n} layers. See the wall identity plate for "
                       f"which piece goes where."),
        "side_glue": (f"Put the D1 dowels into the wall layers and align them with the back-panel "
                      f"dowel holes. GLUE + CLAMP the whole back+walls stack super tight (glue "
                      f"between every layer). Let it cure square."),
        "join": ("Repeat the whole layup + glue-up for the OTHER side. Then join the two finished "
                 "sides (A + B) along the shared seam - glue + the rear splice plates."),
        "sandwich": (f"On the bench build the top sandwich: holder + all {D['panels']['count']} "
                     f"polycarb panels (seated in the holder channel) + top design, then drive the "
                     f"F1 screws UP from the holder bottom into the T1 top-design inserts. NOT glued."),
        "drop": f"Lower the finished sandwich onto the walls; it seats flush at z = {flush:.2f} mm.",
        "f2": (f"From the BACK, drive the {hc.get('F2', 0)} F2 screws through the back panel + "
               f"seat layers into the T2 holder inserts to lock the sandwich to the walls."),
        "latch": f"Fit the {D['latches']['count']} side draw latches at the L## marks to clamp it all down.",
    }
    return t.get(key, "")


def _step_plan(c, D, poly, key, box):
    PX, PY, dw, dh, s = _fit_transform(poly, box)
    order = ["side_layup", "side_glue", "join", "sandwich", "drop", "f2", "latch"]
    idx = order.index(key)
    prior = set(order[:idx])
    # grey prior (cumulative).
    if prior & {"side_layup", "side_glue", "join"}:
        draw_polyline(c, poly, PX, PY, lw=1.4, rgb=GHOST, close=True)
    if prior & {"sandwich", "drop"}:
        for r in panel_polys(D):
            if r.get("polygon_mm"):
                draw_polyline(c, r["polygon_mm"], PX, PY, lw=0.4, rgb=GHOST, close=True)
        _draw_top_segs(c, D, PX, PY, lw=0.4, rgb=GHOST)
    # bold active
    if key in ("side_layup", "side_glue"):
        # highlight ONE side (half B, the seam-B polygon) to say "one side at a time".
        seam = D.get("seam", {})
        pb = seam.get("poly_B_mm")
        pa = seam.get("poly_A_mm")
        if pa:
            draw_polyline(c, pa, PX, PY, lw=0.7, rgb=GHOST, close=True)
        if pb:
            draw_polyline(c, pb, PX, PY, lw=2.2, rgb=INK, close=True, fill_rgb=FILLTINT)
        else:
            draw_polyline(c, poly, PX, PY, lw=2.2, rgb=INK, close=True)
        _draw_seam(c, D, PX, PY, lw=1.5)
        # wall segment outlines on the active side (from 04_cnc), for "in PIECES".
        wall = wall_parts_for_data(D)
        if wall.get("by_layer"):
            first = min(wall["by_layer"])
            for p in wall["by_layer"][first]:
                sx = shapely_exterior_xy(p.cut_poly)
                if len(sx) >= 3:
                    draw_polyline(c, sx, PX, PY, lw=0.5, rgb=DIM, close=True)
    elif key == "join":
        draw_polyline(c, poly, PX, PY, lw=2.2, rgb=INK, close=True, fill_rgb=FILLTINT)
        _draw_seam(c, D, PX, PY, lw=2.0)
    elif key == "sandwich":
        # holder trace + all panels + top lattice, drawn together as one sub-assembly
        draw_polyline(c, poly, PX, PY, lw=0.6, rgb=GHOST, close=True)
        for r in panel_polys(D):
            if r.get("polygon_mm"):
                draw_polyline(c, r["polygon_mm"], PX, PY, lw=0.7, rgb=DIM, close=True, fill_rgb=POLYFILL)
        _draw_top_segs(c, D, PX, PY, lw=0.9, rgb=INK)
        _draw_seam(c, D, PX, PY, lw=1.5)
    elif key == "drop":
        draw_polyline(c, poly, PX, PY, lw=1.6, rgb=GHOST, close=True)
        _draw_top_segs(c, D, PX, PY, lw=0.9, rgb=INK)
        _draw_seam(c, D, PX, PY, lw=1.4)
    elif key == "f2":
        # everything present (grey) + the F2 screw marks from the hole schedule
        draw_polyline(c, poly, PX, PY, lw=1.4, rgb=INK, close=True)
        _draw_top_segs(c, D, PX, PY, lw=0.4, rgb=GHOST)
        _draw_seam(c, D, PX, PY, lw=1.2)
    elif key == "latch":
        draw_polyline(c, poly, PX, PY, lw=1.2, rgb=GHOST, close=True)
        for lp in D.get("latches", {}).get("positions", []):
            x, y = lp["x_mm"], lp["y_mm"]
            nx, ny = lp.get("nx", 0), lp.get("ny", 0)
            set_color(c, ACCENT)
            c.setLineWidth(2.0)
            line_mm(c, PX(x), PY(y), PX(x) + nx * 6.0, PY(y) + ny * 6.0)
            c.circle((PX(x) + nx * 6.0) * mm, (PY(y) + ny * 6.0) * mm, 1.4 * mm, stroke=0, fill=1)
            text_mm(c, PX(x) + nx * 9.5, PY(y) + ny * 9.5 - 0.9, lp["id"], 5.6,
                    "Helvetica-Bold", anchor="center", rgb=ACCENT)


def _hardware_row(c, D, key, x, y):
    """A small hardware pictogram + qty row for the step (from the hardware BOM)."""
    hw = D.get("hardware", [])
    picks = {
        "side_layup": ["Wood glue"],
        "side_glue": ["Alignment dowel pins", "Wood glue"],
        "join": ["Back splice screws", "Wood glue"],
        "sandwich": ["F1 sandwich screws", "F1 top-design inserts"],
        "drop": ["Wood glue"],
        "f2": ["F2 base-to-wall screws", "F2 panels_base inserts"],
        "latch": ["Strong side draw latches"],
    }.get(key, [])
    if not picks:
        return
    set_color(c, INK)
    text_mm(c, x, y + 4, "HARDWARE:", 7.5, "Helvetica-Bold")
    cx = x + 24
    for item_name in picks:
        row = next((r for r in hw if r["item"] == item_name), None)
        if not row:
            continue
        # pictogram
        set_color(c, DIM)
        if "screw" in item_name.lower():
            _pic_screw(c, cx, y + 3)
        elif "glue" in item_name.lower():
            _pic_glue(c, cx, y + 3)
        elif "latch" in item_name.lower():
            _pic_latch(c, cx, y + 3)
        set_color(c, INK)
        text_mm(c, cx + 7, y + 4, f"{item_name} x{row['qty']}", 7.0)
        cx += 7 + 3.5 * len(f"{item_name} x{row['qty']}") + 6


def _pic_screw(c, x, y):
    c.setLineWidth(0.7)
    c.setStrokeColorRGB(*DIM)
    line_mm(c, x, y + 2.5, x, y - 1.5)
    for i in range(4):
        line_mm(c, x - 1.2, y + 1.8 - i * 1.0, x + 1.2, y + 1.4 - i * 1.0)
    line_mm(c, x - 1.6, y + 2.8, x + 1.6, y + 2.8)


def _pic_glue(c, x, y):
    c.setLineWidth(0.6)
    c.setStrokeColorRGB(*DIM)
    c.rect((x - 1.4) * mm, (y - 1.5) * mm, 2.8 * mm, 3.6 * mm, stroke=1, fill=0)
    line_mm(c, x, y + 2.1, x, y + 3.2)


def _pic_latch(c, x, y):
    c.setLineWidth(0.7)
    c.setStrokeColorRGB(*DIM)
    c.rect((x - 1.8) * mm, (y - 1.0) * mm, 3.6 * mm, 2.4 * mm, stroke=1, fill=0)
    line_mm(c, x + 1.8, y + 0.2, x + 3.2, y + 0.2)


def _verify_callout(c, D, key, x, y, w):
    flush = D["stack"]["flush_plane_z_mm"]
    txt = {
        "side_layup": "VERIFY: each wall segment sits on its mate with no gap; the layer stack is flat + square.",
        "side_glue": "VERIFY: dowels seat fully; clamp the stack tight - no gap between any two layers.",
        "join": "VERIFY: straightedge across the joined seam - no step; both sides coplanar.",
        "sandwich": "VERIFY: every panel seats flush in the holder; F1 screws pull the sandwich tight, no gaps.",
        "drop": f"VERIFY: straightedge across the {flush:.2f} flush plane - sandwich top level with the wall top.",
        "f2": "VERIFY: each F2 screw draws the sandwich down to the walls; no lift at the panel edges.",
        "latch": "VERIFY: each latch pulls the sandwich tight to the wall; no lift at the panel edges.",
    }.get(key)
    if not txt:
        return
    set_color(c, ACCENT)
    c.setLineWidth(0.6)
    c.rect(x * mm, (y - 4) * mm, w * mm, 8 * mm, stroke=1, fill=0)
    text_mm(c, x + 3, y - 1.4, txt, 7.6, "Helvetica-Bold", rgb=ACCENT)


# --------- WALL SEGMENT IDENTITY PLATE (which piece goes where) ---------
def page_wall_identity(c, D, ctx, page_no, n_pages):
    """The EXACT wall segment shapes + part names, so the builder can identify which
    piece goes where. Segments (from 04_cnc baltic_birch parts) drawn to a COMMON
    scale, each labeled L{layer}_G{seg}, grouped BY LAYER (one row of the n layers).
    This is critical: the segments stack + seat in specific spots."""
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    draw_header(c, pw, ph, "WALL SEGMENT IDENTITY PLATE",
                "which piece goes where - L{layer}_G{seg}", page_no, n_pages,
                section="ASSEMBLY")
    set_color(c, ACCENT)
    text_mm(c, 10, ph - 23, "The wall is CUT IN PIECES: each layer is a ring of perimeter SEGMENTS. "
            "Glue the segments edge-to-edge, then stack the layers.", 7.6, "Helvetica-Bold")
    wall = wall_parts_for_data(D)
    by_layer = wall.get("by_layer") or {}
    if not by_layer:
        set_color(c, FAINT)
        text_mm(c, pw / 2, ph / 2, "(wall segments unavailable offline - see the "
                "baltic-birch nesting sheet)", 9, anchor="center")
        nts_badge(c, pw - 26, 14)
        c.showPage()
        return
    layers = sorted(by_layer)
    poly = polygon_from_data(D)
    # common scale: fit the FULL silhouette into one cell so every layer reads at
    # the same size (segments are drawn in true relative position within the frame).
    n_rows = len(layers)
    m = 10.0
    top = ph - 30.0
    grid_h = top - 22.0
    row_h = grid_h / n_rows
    cell_w = pw - 2 * m - 26.0
    palette = [(0.86, 0.78, 0.72), (0.78, 0.85, 0.78), (0.78, 0.83, 0.90),
               (0.90, 0.85, 0.74), (0.85, 0.80, 0.88), (0.76, 0.86, 0.87),
               (0.88, 0.82, 0.78)]
    for ri, li in enumerate(layers):
        cy = top - (ri + 1) * row_h
        box = (m + 24, cy + 3, cell_w, row_h - 6)
        # layer label at the left
        set_color(c, ACCENT)
        text_mm(c, m + 2, cy + row_h / 2 + 1, f"L{li}", 12, "Helvetica-Bold")
        set_color(c, FAINT)
        c.setLineWidth(0.3)
        line_mm(c, m, cy, pw - m, cy)
        # shared transform: fit the whole silhouette so all layers align in scale.
        PX, PY, dw, dh, s = _fit_transform(poly, box)
        draw_polyline(c, poly, PX, PY, lw=0.4, rgb=GHOST, close=True)
        # sign center (silhouette centroid) — labels push OUTWARD from it so the
        # thin perimeter segments' IDs land outside the outline, not stacked in the
        # middle.
        sc_x = sum(q[0] for q in poly) / len(poly)
        sc_y = sum(q[1] for q in poly) / len(poly)
        for k, p in enumerate(by_layer[li]):
            sx = shapely_exterior_xy(p.cut_poly)
            if len(sx) < 3:
                continue
            draw_polyline(c, sx, PX, PY, lw=0.7, rgb=INK, close=True,
                          fill_rgb=palette[k % len(palette)])
        # labels in a SECOND pass (so fills never cover a neighbour's label).
        for k, p in enumerate(by_layer[li]):
            sx = shapely_exterior_xy(p.cut_poly)
            if len(sx) < 3:
                continue
            cx = sum(q[0] for q in sx) / len(sx)
            cyc = sum(q[1] for q in sx) / len(sx)
            dx, dy = cx - sc_x, cyc - sc_y
            L = math.hypot(dx, dy) or 1.0
            # push label ~7 mm (paper) outward past the segment centroid
            lx = PX(cx) + dx / L * 7.0
            ly = PY(cyc) + dy / L * 7.0
            short = p.part_id.replace(f"wall_L{li}_", "").replace("seam_", "seam ")
            set_color(c, FAINT)
            c.setLineWidth(0.25)
            line_mm(c, PX(cx), PY(cyc), lx, ly)
            wt = 0.6 * 5.0 * len(short) * 0.353 + 0.8
            c.setFillColorRGB(1, 1, 1)
            c.rect((lx - wt / 2) * mm, (ly - 1.1) * mm, wt * mm, 2.4 * mm, stroke=0, fill=1)
            set_color(c, ACCENT)
            text_mm(c, lx, ly - 0.7, short, 5.0, "Helvetica-Bold", anchor="center")
    set_color(c, DIM)
    text_mm(c, pw / 2, 14, f"{wall['count']} wall segments total: groups {', '.join(wall['group_ids'])}"
            + (f" + seam ribbons {', '.join(s.replace('seam_','seam ') for s in wall['seam_ids'])}"
               if wall['seam_ids'] else "")
            + f" x {len(layers)} layers. Same scale every row.", 7.0, anchor="center")
    nts_badge(c, pw - 26, 17)
    c.showPage()


# --------- F1 SCREW-STACK DETAIL (top-sandwich fastener) ---------
def page_f1_detail(c, D, ctx, page_no, n_pages):
    """A small F1 screw-stack detail: 1/4\"-20 x 1\" button-head (BHCS), counterbore in
    the panels_base bottom, driven UP into the T1 knife-thread insert in the top
    design. The tops are SCREWED (not glued)."""
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    hw = {r["item"]: r for r in D.get("hardware", [])}
    f1 = hw.get("F1 sandwich screws", {})
    ins = hw.get("F1 top-design inserts", {})
    draw_header(c, pw, ph, "F1 SCREW-STACK DETAIL", "top sandwich - SCREWED, not glued",
                page_no, n_pages, section="ASSEMBLY")
    set_color(c, ACCENT)
    text_mm(c, 10, ph - 23, "The top sandwich is held by F1 screws driven from BELOW - the polycarb "
            "floats in the holder channel; nothing is glued here.", 7.6, "Helvetica-Bold")

    st = D["stack"]
    pb_z0, pb_z1 = st["panels_base_z"]
    fp_z0, fp_z1 = st["front_panel_z"]
    td_z0, td_z1 = st["top_design_z"]
    # big 1:2-ish schematic (NTS), left of the leader gutter
    cx = pw * 0.30
    z_lo = pb_z0 - 20
    z_hi = td_z1 + 10
    by = 70.0
    bh = ph - 60 - by
    zscale = bh / (z_hi - z_lo)

    def ZY(z):
        return by + (z - z_lo) * zscale

    half_w = 46.0
    # top design slab
    set_color(c, INK)
    c.setLineWidth(0.6)
    c.setFillColorRGB(0.80, 0.83, 0.88)
    c.rect((cx - half_w) * mm, ZY(td_z0) * mm, (2 * half_w) * mm,
           (ZY(td_z1) - ZY(td_z0)) * mm, stroke=1, fill=1)
    # holder slab
    c.setFillColorRGB(*LANDFILL)
    c.rect((cx - half_w) * mm, ZY(pb_z0) * mm, (2 * half_w) * mm,
           (ZY(pb_z1) - ZY(pb_z0)) * mm, stroke=1, fill=1)
    # polycarb channel pocket
    c.setFillColorRGB(*POLYFILL)
    c.rect((cx - half_w * 0.5) * mm, ZY(fp_z0) * mm, (half_w) * mm,
           (ZY(fp_z1) - ZY(fp_z0)) * mm, stroke=1, fill=1)
    # F1 screw: shaft up the center + counterbore head under the holder + insert
    set_color(c, ACCENT)
    c.setLineWidth(2.4)
    line_mm(c, cx, ZY(pb_z0) - 8, cx, ZY(td_z0 + (td_z1 - td_z0) * 0.6))
    # counterbore head disc
    c.setLineWidth(0.8)
    c.setFillColorRGB(*ACCENT)
    c.rect((cx - 4) * mm, (ZY(pb_z0) - 11) * mm, 8 * mm, 3 * mm, stroke=1, fill=1)
    # T1 insert as a small threaded box in the top design
    set_color(c, INK)
    c.setLineWidth(0.8)
    c.setFillColorRGB(1, 1, 1)
    c.rect((cx - 3) * mm, ZY(td_z0) * mm, 6 * mm, (ZY(td_z0 + (td_z1 - td_z0) * 0.65) - ZY(td_z0)) * mm,
           stroke=1, fill=1)
    # thread ticks
    set_color(c, INK)
    c.setLineWidth(0.4)
    for i in range(5):
        yy = ZY(td_z0) + i * 2.0
        line_mm(c, cx - 3, yy, cx + 3, yy - 1)

    # leader labels on the RIGHT
    lx = cx + half_w + 10
    def leader(z, label):
        set_color(c, DIM)
        c.setLineWidth(0.4)
        line_mm(c, cx + half_w, ZY(z), lx - 1, ZY(z))
        set_color(c, INK)
        text_mm(c, lx, ZY(z) - 0.8, label[:44], 7.0, "Helvetica-Bold")
    leader(td_z0 + (td_z1 - td_z0) * 0.4, "T1 knife-thread insert")
    leader((td_z0 + td_z1) / 2 + 2, 'Top design (3/4" birch ply)')
    leader((fp_z0 + fp_z1) / 2, "Polycarb in holder CHANNEL")
    leader((pb_z0 + pb_z1) / 2 - 2, 'Holder / panels_base (3/4" ply)')
    leader(pb_z0 - 10, "F1 socket-head cap screw")
    leader(pb_z0 - 3, "Counterbore in holder bottom")

    set_color(c, INK)
    ins_spec = ins.get("spec") or '1/4"-20 knife-thread insert'
    f1_spec = f1.get("spec") or '1/4"-20 x 1" BHCS'
    text_mm(c, 12, 46, f"F1 screw: {f1_spec}  (x{f1.get('qty', '?')})", 8.0, "Helvetica-Bold")
    text_mm(c, 12, 40, f"T1 insert: {ins_spec}  (x{ins.get('qty', '?')})   "
            "-  F1<->T1 share a screw axis.", 8.0, "Helvetica-Bold")
    set_color(c, DIM)
    text_mm(c, 12, 34, "Sequence: seat polycarb -> lay the top design -> drive every F1 UP from the "
            "holder bottom into its T1 insert. Snug in a cross pattern.", 7.4)
    nts_badge(c, pw - 26, 14)
    c.showPage()


def page_exploded(c, D, ctx, page_no, n_pages):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    draw_header(c, pw, ph, "EXPLODED OVERVIEW", "all parts + IDs", page_no, n_pages, section="ASSEMBLY")
    rbox = (14, 54, pw - 28, ph - 54 - 30)
    set_color(c, FAINT)
    c.setLineWidth(0.4)
    c.rect(rbox[0] * mm, rbox[1] * mm, rbox[2] * mm, rbox[3] * mm, stroke=1, fill=0)
    ok = draw_image_box(c, ctx.get("exploded_render"),
                        (rbox[0] + 3, rbox[1] + 3, rbox[2] - 6, rbox[3] - 6))
    if not ok:
        set_color(c, FAINT)
        text_mm(c, pw / 2, rbox[1] + rbox[3] / 2, "(exploded render missing)", 9, anchor="center")
    ly = 46
    set_color(c, INK)
    text_mm(c, 16, ly, "PARTS KEY (see the part-ID cross-ref in the appendix)", 9, "Helvetica-Bold")
    ly -= 7
    col_x = [16, 82, 148]
    ci = 0
    for (layer_id, title, id_str, _art) in INV_GROUPS:
        b = next((bb for bb in D["bom"] if bb.get("layer") == layer_id), None)
        x = col_x[ci % 3]
        yy = ly - (ci // 3) * 8
        set_color(c, ACCENT)
        text_mm(c, x, yy, id_str, 7.5, "Helvetica-Bold")
        set_color(c, INK)
        text_mm(c, x, yy - 3.4, title, 7.0)
        if b:
            set_color(c, DIM)
            text_mm(c, x + 40, yy, f"x{b.get('qty')}", 7.0, anchor="left")
        ci += 1
    nts_badge(c, pw - 26, 14)
    c.showPage()


# ================================================================ SHOP APPENDIX
def page_appendix_divider(c, page_no, n_pages):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    set_color(c, FAINT)
    c.setLineWidth(0.8)
    c.rect(8 * mm, 8 * mm, (pw - 16) * mm, (ph - 16) * mm, stroke=1, fill=0)
    set_color(c, INK)
    text_mm(c, pw / 2, ph / 2 + 12, "SHOP APPENDIX", 26, "Helvetica-Bold", anchor="center")
    set_color(c, DIM)
    text_mm(c, pw / 2, ph / 2 + 2, "Measured tables + TRUE-SCALE cut sheets for the CNC shop.",
            9.5, anchor="center")
    text_mm(c, pw / 2, ph / 2 - 6, "BOM - panel table - hole schedule - hardware - part-ID cross-ref "
            "- cut sheets (1:16, 1:8).  Optimized nesting is up front (WHAT WE CUT).", 7.6,
            anchor="center")
    set_color(c, ACCENT)
    text_mm(c, pw / 2, ph / 2 - 18, "CUT SHEETS PRINT AT 100% - verify the scale bars.",
            9, "Helvetica-Bold", anchor="center")
    text_mm(c, pw - 14, ph - 12, f"SHEET {page_no} / {n_pages}", 9, "Helvetica-Bold",
            anchor="right", rgb=INK)
    c.showPage()


def _bom_rows_for_display(D):
    """DISPLAY-only BOM rows: a shallow copy of D["bom"] with the RETIRED 2x6 wall
    row (layer=="outer_wall") overridden from 04_cnc/stack — the Fusion extractor
    can't compute the true layered-wall count (no shapely), so 04_cnc is the wall's
    source of truth (as the nest + identity pages already use). Never mutates D
    (lint reads D["bom"]/D["part_count"]). Also scrubs any stale "158.75" literal in
    a rendered note -> the real n-dependent flush plane. Returns (rows, total_qty)."""
    wall = wall_parts_for_data(D)
    n = wall_layer_count_from_stack(D)
    flush = D["stack"]["flush_plane_z_mm"]
    flush_txt = f"{flush:.2f}"
    rows = []
    for b in D["bom"]:
        r = dict(b)  # shallow copy — D untouched
        if b.get("layer") == "outer_wall":
            r["group"] = "Baltic birch (wall)"
            r["part"] = "Outer wall - layered (segmented)"
            r["material"] = '3/4" Baltic birch'
            r["qty"] = wall["count"] or b.get("qty", 0)
            r["section"] = f'{n} layers x 1"'
            r["dims"] = f'{n} layers x 3/4" Baltic birch, segmented'
            r["note"] = ("segmented per layer into L{layer}_G{seg} pieces; nested on 2 "
                         "birch 4x8 sheets - see the baltic-birch nest sheet")
        # belt-and-suspenders: sanitize any stale flush-plane literal in the note.
        if r.get("note") and "158.75" in r["note"]:
            r["note"] = r["note"].replace("158.75", flush_txt)
        rows.append(r)
    total = sum(int(r.get("qty", 1)) for r in rows)
    return rows, total


def page_bom(c, D, page_no, n_pages):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    draw_header(c, pw, ph, "BILL OF MATERIALS", "grouped by material", page_no, n_pages, section="SHOP")
    cols = [("PART", 12, "left"), ("MATERIAL / STOCK", 70, "left"),
            ("QTY", 122, "right"), ("KEY DIMS", 132, "left")]
    y = ph - 26
    set_color(c, INK)
    for name, x, anch in cols:
        text_mm(c, x, y, name, 8, "Helvetica-Bold", anchor=anch)
    set_color(c, FAINT)
    c.setLineWidth(0.4)
    line_mm(c, 10, y - 1.8, pw - 10, y - 1.8)
    y -= 7
    display_rows, total_qty = _bom_rows_for_display(D)
    groups = {}
    for b in display_rows:
        groups.setdefault(b["group"], []).append(b)
    for g, parts in groups.items():
        set_color(c, DIM)
        c.setFillColorRGB(*GROUPBG)
        c.rect(10 * mm, (y - 1.4) * mm, (pw - 20) * mm, 5.2 * mm, stroke=0, fill=1)
        set_color(c, DIM)
        text_mm(c, 12, y, g.upper(), 8, "Helvetica-Bold")
        y -= 6.5
        for b in parts:
            set_color(c, INK)
            text_mm(c, 12, y, b["part"][:44], 8, "Helvetica-Bold")
            text_mm(c, 70, y, b["material"][:40], 8)
            text_mm(c, 122, y, str(b["qty"]), 8, anchor="right")
            text_mm(c, 132, y, b.get("dims", "")[:46], 7.3)
            y -= 4.6
            note = b.get("note")
            if note:
                set_color(c, FAINT)
                text_mm(c, 14, y, note[:110], 6.6, "Helvetica-Oblique")
                y -= 4.8
        y -= 2
    set_color(c, FAINT)
    line_mm(c, 10, y + 2, pw - 10, y + 2)
    set_color(c, INK)
    text_mm(c, 12, y - 3, f"TOTAL PARTS (sum of qty, layered wall): {total_qty}", 9,
            "Helvetica-Bold")
    c.showPage()


def page_panel_table(c, D, page_no, n_pages):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    tbl = D["panels"]["table"]
    draw_header(c, pw, ph, "POLYCARB PANEL TABLE", f"{tbl['count']} cut panels - 4x8 sheet",
                page_no, n_pages, section="SHOP")
    set_color(c, ACCENT)
    text_mm(c, 10, ph - 23, "Cut EACH panel to the AS-BUILT fit shape (CNC DXF) - the nominal bbox/area "
            "below is for buying/nesting.", 7.3, "Helvetica-Bold")
    cols = [("PANEL", 14, "left"), ("BBOX W mm", 55, "right"), ("BBOX H mm", 92, "right"),
            ("AREA mm2", 130, "right"), ("AREA ft2", 162, "right"), ("FITS 4x8", 196, "right")]
    y = ph - 30
    set_color(c, INK)
    for name, x, anch in cols:
        text_mm(c, x, y, name, 7.5, "Helvetica-Bold", anchor=anch)
    set_color(c, FAINT)
    c.setLineWidth(0.4)
    line_mm(c, 10, y - 1.8, pw - 10, y - 1.8)
    y -= 6
    for i, r in enumerate(tbl["rows"]):
        if i % 2 == 0:
            c.setFillColorRGB(0.94, 0.95, 0.97)
            c.rect(10 * mm, (y - 1.5) * mm, (pw - 20) * mm, 5.0 * mm, stroke=0, fill=1)
        set_color(c, INK)
        vals = [r["id"], f"{r['bbox_w_mm']:.1f}", f"{r['bbox_h_mm']:.1f}",
                f"{r['area_mm2']:.0f}", f"{r['area_ft2']:.2f}", "yes" if r["fits_4x8"] else "NO"]
        for (name, x, anch), v in zip(cols, vals):
            text_mm(c, x, y, v, 7.5, "Helvetica-Bold" if name == "PANEL" else "Helvetica", anchor=anch)
        y -= 5.0
    y -= 3
    set_color(c, FAINT)
    line_mm(c, 10, y + 3, pw - 10, y + 3)
    set_color(c, INK)
    text_mm(c, 14, y - 2, "TOTALS", 9, "Helvetica-Bold")
    text_mm(c, 130, y - 2, f"{tbl['total_area_mm2']:.0f}", 9, "Helvetica-Bold", anchor="right")
    text_mm(c, 162, y - 2, f"{tbl['total_area_ft2']:.2f}", 9, "Helvetica-Bold", anchor="right")
    set_color(c, DIM)
    text_mm(c, 14, y - 8, tbl.get("pocket_note", ""), 7.0)
    c.showPage()


# NOTE: page_wall_cutlist (the retired 32-board mitered 2x6 wall cut list) was
# DELETED — the wall is now a 5-layer segmented Baltic-birch stack (see the wall
# identity plate + the baltic-birch nesting). The data's `wall_cut_list` section is
# still emitted by the extractor (the lint reconciles it), but the book no longer
# renders it.


def page_hardware(c, D, page_no, n_pages):
    """Fastener / hardware BOM, polished: header band, zebra rows, right-aligned qty
    column, item + spec aligned, italic note under each row."""
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    draw_header(c, pw, ph, "FASTENER / HARDWARE BOM", "the assembly bits", page_no, n_pages, section="SHOP")
    set_color(c, DIM)
    text_mm(c, 10, ph - 23, "Every fastener, insert, dowel, latch + consumable the build needs. "
            "Quantities are the model's live counts.", 7.2)
    cols = [("ITEM", 12, "left"), ("QTY", 96, "right"), ("SPEC", 108, "left")]
    x0, x1 = 10, pw - 10
    y = ph - 30
    y = table_header_band(c, x0, x1, y, cols, h=6.8, size=8.0)
    for i, r in enumerate(D.get("hardware", [])):
        note = r.get("note")
        block_h = 5.4 + (5.2 if note else 0)
        # zebra band spans the item row + its note
        if i % 2 == 1:
            c.setFillColorRGB(*ZEBRA)
            c.rect(x0 * mm, (y - block_h + 4.4) * mm, (x1 - x0) * mm, block_h * mm,
                   stroke=0, fill=1)
        set_color(c, INK)
        text_mm(c, 12, y, r["item"][:44], 8.5, "Helvetica-Bold")
        text_mm(c, 96, y, str(r["qty"]), 8.5, "Helvetica-Bold", anchor="right")
        text_mm(c, 108, y, r.get("spec", "")[:52], 7.5)
        y -= 5.2
        if note:
            set_color(c, FAINT)
            text_mm(c, 14, y, note[:118], 6.6, "Helvetica-Oblique")
            y -= 5.4
        y -= 0.6
    c.showPage()


def page_part_ids(c, D, page_no, n_pages):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    draw_header(c, pw, ph, "PART-ID CROSS-REFERENCE", "book + CNC DXF filenames (NOT engraved)",
                page_no, n_pages, section="SHOP")
    set_color(c, DIM)
    text_mm(c, 10, ph - 23, "These IDs label parts in this book + the CNC DXF filenames only (engraving "
            "was declined). They match the CNC manifest.csv.", 7.2)
    y = ph - 32
    for grp in D.get("part_ids", []):
        set_color(c, INK)
        text_mm(c, 12, y, grp["group"], 9, "Helvetica-Bold")
        y -= 5
        set_color(c, ACCENT)
        ids = ", ".join(grp["ids"])
        # wrap ids
        max_chars = 120
        while ids:
            line = ids[:max_chars]
            if len(ids) > max_chars:
                cut = line.rfind(", ")
                if cut > 0:
                    line = ids[:cut + 1]
            text_mm(c, 16, y, line.strip(), 7.5, "Helvetica-Bold")
            ids = ids[len(line):].lstrip()
            y -= 4.4
        set_color(c, DIM)
        text_mm(c, 16, y, grp.get("note", ""), 6.8, "Helvetica-Oblique")
        y -= 7
    c.showPage()


# --------- NESTING pages ---------
def page_nesting(c, D, part_list, sheet_mm, material_label, page_no, n_pages):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    draw_header(c, pw, ph, f"NESTING SUGGESTION - {material_label}",
                f"{sheet_mm[0]:.0f} x {sheet_mm[1]:.0f} mm sheets", page_no, n_pages, section="SHOP")
    set_color(c, ACCENT)
    text_mm(c, 10, ph - 23, "LAYOUT SUGGESTION ONLY - the shop re-nests to its own stock. 90-deg rotation allowed.",
            7.4, "Helvetica-Bold")
    sheets = _greedy_pack(part_list, sheet_mm)
    # draw up to 6 sheet thumbnails in a grid
    cols = 3
    rows = 2
    m = 12
    top = ph - 30
    gh = top - 22
    cw = (pw - 2 * m) / cols
    chh = gh / rows
    for si, placements in enumerate(sheets[:cols * rows]):
        col = si % cols
        row = si // cols
        bx = m + col * cw
        by = top - (row + 1) * chh
        _draw_sheet_thumb(c, placements, sheet_mm, (bx + 3, by + 8, cw - 6, chh - 14),
                          f"sheet {si + 1}/{len(sheets)}")
    if len(sheets) > cols * rows:
        set_color(c, DIM)
        text_mm(c, pw / 2, 16, f"... {len(sheets) - cols*rows} more sheet(s) not shown "
                f"({len(sheets)} total).", 7, anchor="center")
    set_color(c, DIM)
    text_mm(c, pw / 2, 11, f"{len(part_list)} pieces, {len(sheets)} sheet(s) (greedy suggestion).",
            7.0, anchor="center")
    nts_badge(c, pw - 26, 14)
    c.showPage()
    return len(sheets)


def _draw_sheet_thumb(c, placements, sheet_mm, box, label):
    bx, by, bw, bh = box
    sw, sh = sheet_mm
    s = min(bw / sw, bh / sh)
    dw, dh = sw * s, sh * s
    ox = bx + (bw - dw) / 2
    oy = by + (bh - dh) / 2
    set_color(c, INK)
    c.setLineWidth(0.5)
    c.rect(ox * mm, oy * mm, dw * mm, dh * mm, stroke=1, fill=0)
    for (pid, x, y, w, h) in placements:
        c.setFillColorRGB(*POLYFILL)
        c.setStrokeColorRGB(*DIM)
        c.setLineWidth(0.3)
        c.rect((ox + x * s) * mm, (oy + y * s) * mm, w * s * mm, h * s * mm, stroke=1, fill=1)
        set_color(c, INK)
        fs = max(3.5, min(6.0, w * s * 0.5))
        text_mm(c, ox + (x + w / 2) * s, oy + (y + h / 2) * s - fs * 0.18, pid, fs,
                "Helvetica", anchor="center")
    set_color(c, FAINT)
    text_mm(c, ox, oy - 3.2, label, 6.0)


def _greedy_pack(items, sheet_mm, gap=15.0):
    """items: list of (id, w, h). Greedy shelf pack allowing 90-deg rotation.
    Returns list of sheets, each a list of (id, x, y, w, h). (Mirrors the CNC
    exporter's packer so the book nesting agrees with the CNC nesting SVGs.)"""
    sw, sh = sheet_mm
    for (pid, w, h) in items:
        if not ((w <= sw and h <= sh) or (h <= sw and w <= sh)):
            die(f"nesting: part {pid} ({w:.1f}x{h:.1f}) does not fit sheet {sw:.0f}x{sh:.0f}")
    order = sorted(items, key=lambda it: (max(it[1], it[2]), it[1] * it[2]), reverse=True)
    sheets = []

    def new_sheet():
        return {"shelves": [], "placements": []}

    def orient(w, h):
        cand = []
        if w <= sw and h <= sh:
            cand.append((w, h))
        if h <= sw and w <= sh:
            cand.append((h, w))
        return cand

    cur = new_sheet()
    sheets.append(cur)
    for (pid, w, h) in order:
        placed = False
        for target in sheets:
            for (pw, ph) in orient(w, h):
                for shelf in target["shelves"]:
                    if shelf["h"] >= ph - 1e-9 and shelf["x"] + pw <= sw + 1e-9:
                        x, y = shelf["x"], shelf["y"]
                        shelf["x"] += pw + gap
                        target["placements"].append((pid, x, y, pw, ph))
                        placed = True
                        break
                if placed:
                    break
                shelf_y = (target["shelves"][-1]["y"] + target["shelves"][-1]["h"] + gap
                           if target["shelves"] else gap)
                if shelf_y + ph <= sh + 1e-9 and pw <= sw + 1e-9:
                    shelf = {"x": gap, "y": shelf_y, "h": ph}
                    x, y = shelf["x"], shelf["y"]
                    shelf["x"] += pw + gap
                    target["shelves"].append(shelf)
                    target["placements"].append((pid, x, y, pw, ph))
                    placed = True
                    break
            if placed:
                break
        if not placed:
            cur = new_sheet()
            sheets.append(cur)
            for (pw, ph) in orient(w, h):
                shelf = {"x": gap, "y": gap, "h": ph}
                x, y = shelf["x"], shelf["y"]
                shelf["x"] += pw + gap
                cur["shelves"].append(shelf)
                cur["placements"].append((pid, x, y, pw, ph))
                break
    return [s["placements"] for s in sheets]


def _plywood_parts(D):
    """(id, w, h) plywood pieces for nesting from the split-body records."""
    items = []
    bp = D.get("back_panel") or {}
    for side, hv in (bp.get("halves") or {}).items():
        items.append((f"BP_{side}", hv["bbox_w_mm"], hv["bbox_h_mm"]))
    for br in (bp.get("braces") or []):
        items.append((br["id"], br["bbox_w_mm"], br["bbox_h_mm"]))
    pb = D.get("panels_base") or {}
    for side, hv in (pb.get("halves") or {}).items():
        items.append((f"panels_base_{side}", hv["bbox_w_mm"], hv["bbox_h_mm"]))
    for sp in (pb.get("splices") or []):
        items.append((sp["id"], sp["bbox_w_mm"], sp["bbox_h_mm"]))
    td = D.get("top_design") or {}
    for side, hv in (td.get("halves") or {}).items():
        items.append((f"top_design_{side}", hv["bbox_w_mm"], hv["bbox_h_mm"]))
    return items


def _polycarb_parts(D):
    tbl = D["panels"]["table"]
    return [(r["id"], r["bbox_w_mm"], r["bbox_h_mm"]) for r in tbl["rows"]]


# --------- true-scale cut sheets ---------
def page_overview(c, D, segs, page_no, n_pages):
    scale = 16
    pw, ph = LETTER_W_MM, LETTER_H_MM
    gt_w, gt_h = D["gt"]["width_mm"], D["gt"]["height_mm"]
    page_frame(c, pw, ph)
    hdr_y = draw_header(c, pw, ph, "OVERVIEW CUT SHEET - FULL SIGN",
                        scale_note(scale) + "  |  PRINT AT 100%", page_no, n_pages, section="SHOP")
    w_p, h_p = gt_w / scale, gt_h / scale
    org_x = (pw - w_p) / 2 + 6
    org_y = 38.0
    if org_x + w_p > pw - 8 or org_y + h_p > hdr_y - 6:
        die(f"overview 1:{scale} does not fit letter: {w_p:.1f}x{h_p:.1f} mm")
    draw_geometry(c, segs, (0, 0, gt_w, gt_h), scale, org_x, org_y, gt_w, gt_h, labels=False, lw=0.8)
    draw_dim_callouts(c, scale, org_x, org_y, gt_w, gt_h, D["gt"]["width_ftin"], D["gt"]["height_ftin"])
    set_color(c, INK)
    text_mm(c, 12, 22.5, scale_note(scale), 9, "Helvetica-Bold")
    draw_scale_bars(c, 12, 10, scale)
    set_color(c, DIM)
    text_mm(c, pw - 10, 20, "Origin: sign bottom-left extent. Y up.", 7, anchor="right")
    text_mm(c, pw - 10, 16, "Segment IDs: next 2 sheets. Coordinates: cut-list sheet.", 7, anchor="right")
    c.showPage()
    return [round(w_p, 3), round(h_p, 3)]


def page_half(c, D, segs, page_no, n_pages, half):
    scale = 8
    pw, ph = LETTER_H_MM, LETTER_W_MM
    gt_w, gt_h = D["gt"]["width_mm"], D["gt"]["height_mm"]
    page_frame(c, pw, ph)
    if half == "top":
        window = (0.0, gt_h * 0.488, gt_w, gt_h)
        title = f"SEGMENT ID MAP - TOP HALF (Y {gt_h*0.488:.0f} .. {gt_h:.0f} mm)"
    else:
        window = (0.0, 0.0, gt_w, gt_h * 0.512)
        title = f"SEGMENT ID MAP - BOTTOM HALF (Y 0 .. {gt_h*0.512:.0f} mm)"
    hdr_y = draw_header(c, pw, ph, title, scale_note(scale) + "  |  PRINT AT 100%",
                        page_no, n_pages, section="SHOP")
    w_p = (window[2] - window[0]) / scale
    h_p = (window[3] - window[1]) / scale
    org_x = (pw - w_p) / 2
    org_y = 17.0
    if w_p > pw - 12 or org_y + h_p > hdr_y - 2:
        die(f"half sheet 1:{scale} does not fit: {w_p:.1f}x{h_p:.1f} mm")
    draw_geometry(c, segs, window, scale, org_x, org_y, gt_w, gt_h, labels=True, lw=0.7)
    draw_scale_bars(c, 12, 3.5, scale)
    set_color(c, DIM)
    text_mm(c, pw - 10, 6, "Labels at segment midpoints (leaders where moved). IDs match the cut list.",
            6.5, anchor="right")
    c.showPage()
    return [round(w_p, 3), round(h_p, 3)]


def pages_segment_cutlist(c, D, segs, start_no, n_pages):
    per_page = 40
    chunks = [segs[i:i + per_page] for i in range(0, len(segs), per_page)]
    pw, ph = LETTER_W_MM, LETTER_H_MM
    total = D["segment_cut_list"]["total_centerline_mm"]
    cols = [("ID", 14, "left"), ("X1 mm", 40, "right"), ("Y1 mm", 62, "right"),
            ("X2 mm", 84, "right"), ("Y2 mm", 106, "right"), ("LEN mm", 130, "right"),
            ("LEN in", 150, "right"), ("LEN ft-in", 176, "right"), ("ANG", 198, "right")]
    for ci, chunk in enumerate(chunks):
        page_no = start_no + ci
        page_frame(c, pw, ph)
        draw_header(c, pw, ph, f"TOP-DESIGN CENTERLINE CUT LIST - {chunk[0]['id']} .. {chunk[-1]['id']}",
                    "mm, origin bottom-left, Y up", page_no, n_pages, section="SHOP")
        y = ph - 26
        set_color(c, INK)
        for name, x, anch in cols:
            text_mm(c, x, y, name, 7.5, "Helvetica-Bold", anchor=anch)
        set_color(c, FAINT)
        c.setLineWidth(0.4)
        line_mm(c, 10, y - 1.8, pw - 10, y - 1.8)
        y -= 6
        for i, s in enumerate(chunk):
            if i % 2 == 0:
                c.setFillColorRGB(0.94, 0.95, 0.97)
                c.rect(10 * mm, (y - 1.5) * mm, (pw - 20) * mm, 5.0 * mm, stroke=0, fill=1)
            set_color(c, INK)
            ln_in = s["length_in"]
            ft = int(ln_in // 12)
            rem = ln_in - ft * 12
            vals = [s["id"], f"{s['x1']:.2f}", f"{s['y1']:.2f}", f"{s['x2']:.2f}", f"{s['y2']:.2f}",
                    f"{s['length_mm']:.2f}", f"{ln_in:.2f}", f"{ft}'-{rem:.2f}\"", f"{s['angle_deg']:.1f}"]
            for (name, x, anch), v in zip(cols, vals):
                text_mm(c, x, y, v, 7.5, "Helvetica-Bold" if name == "ID" else "Helvetica", anchor=anch)
            y -= 5.0
        if ci == len(chunks) - 1:
            y -= 4
            set_color(c, FAINT)
            line_mm(c, 10, y + 3, pw - 10, y + 3)
            set_color(c, INK)
            text_mm(c, 14, y - 2, "TOTALS", 9, "Helvetica-Bold")
            text_mm(c, 40, y - 2, f"{len(segs)} segments   |   total centerline "
                    f"{total:.2f} mm  =  {total/1000:.2f} m  =  {total/304.8:.1f} ft", 9)
            set_color(c, DIM)
            text_mm(c, 14, y - 8, "Lengths are exact segment centerlines (no kerf/offset). "
                    "Angle vs +X, in [0, 180).", 7)
        c.showPage()
    return len(chunks)


def page_leds(c, D, page_no, n_pages):
    pw, ph = LETTER_W_MM, LETTER_H_MM
    page_frame(c, pw, ph)
    draw_header(c, pw, ph, "LED STRANDS", "pixel wiring", page_no, n_pages, section="SHOP")
    leds = D["leds"]
    y = ph - 30
    set_color(c, INK)
    text_mm(c, 14, y, f"Pixel pitch: {leds['pitch_mm']} mm", 9, "Helvetica-Bold")
    y -= 6
    text_mm(c, 14, y, f"Total pixels: {leds.get('total_pixels', '?')}", 9, "Helvetica-Bold")
    y -= 8
    cols = [("STRAND", 14, "left"), ("STRATEGY", 60, "left"), ("PIXELS", 120, "right"),
            ("LENGTH mm", 160, "right")]
    for name, x, anch in cols:
        text_mm(c, x, y, name, 8, "Helvetica-Bold", anchor=anch)
    y -= 6
    for s in leds.get("strands", []):
        set_color(c, INK)
        text_mm(c, 14, y, str(s.get("name")), 8, "Helvetica-Bold")
        text_mm(c, 60, y, str(s.get("strategy")), 8)
        text_mm(c, 120, y, str(s.get("pixel_count")), 8, anchor="right")
        lm = s.get("length_mm")
        text_mm(c, 160, y, f"{lm:.0f}" if isinstance(lm, (int, float)) else str(lm), 8, anchor="right")
        y -= 5.0
    c.showPage()


# ================================================================ PLAN + DRIVE
def load_data(path):
    if not os.path.isfile(path):
        die(f"data JSON not found: {path}")
    with open(path, "r", encoding="utf-8") as f:
        D = json.load(f)
    if D.get("design") != "te_sign":
        die(f"data JSON design '{D.get('design')}' != te_sign")
    if D.get("schema") != SCHEMA_EXPECTED:
        die(f"data JSON schema '{D.get('schema')}' != {SCHEMA_EXPECTED} (need extractor v5)")
    for key in ("gt", "bom", "segment_cut_list", "footprint", "stack", "wall",
                "wall_cut_list", "panels", "latches", "seam", "wall_groove",
                "panels_base", "back_panel", "top_design", "part_ids", "hardware",
                "layers", "hole_schedule"):
        if key not in D:
            die(f"data JSON missing section '{key}'")
    if not isinstance(D.get("layers"), list) or not D["layers"]:
        die("data JSON 'layers' is empty (need one record per built layer)")
    if "counts" not in D.get("hole_schedule", {}):
        die("data JSON 'hole_schedule' missing 'counts'")
    if not polygon_from_data(D):
        die("data JSON missing outline_polygon_mm")
    return D


def segs_from_data(D):
    rows = D["segment_cut_list"]["rows"]
    if not rows:
        die("segment_cut_list has no rows")
    segs = [{"id": r["id"], "x1": r["x1_mm"], "y1": r["y1_mm"], "x2": r["x2_mm"], "y2": r["y2_mm"],
             "length_mm": r["length_mm"], "length_in": r["length_in"], "angle_deg": r["angle_deg"]}
            for r in rows]
    xs = [s["x1"] for s in segs] + [s["x2"] for s in segs]
    ys = [s["y1"] for s in segs] + [s["y2"] for s in segs]
    ext_w, ext_h = max(xs) - min(xs), max(ys) - min(ys)
    if abs(ext_w - D["gt"]["width_mm"]) > GT_TOL_MM or abs(ext_h - D["gt"]["height_mm"]) > GT_TOL_MM:
        die(f"segment extents {ext_w:.2f}x{ext_h:.2f} != GT {D['gt']['width_mm']}x{D['gt']['height_mm']}")
    return segs


def _build_plan(D, ctx, segs, n_seg_pages, actions, has_leds):
    """Assemble the ordered page plan (CHUNK 3 order): hero -> per-layer pages ->
    existing assembly pages -> SHOP appendix (with the 5-tag hole schedule). Pure —
    returns the plan list; the caller drives it. `ctx` is mutated by the check-
    stashing page closures at draw time."""
    plan = []  # (fn, index_title, index_sub, section)

    # HERO — full assembled render (first, per the design).
    plan.append((lambda c, pn, N: page_hero(c, D, ctx, pn, N),
                 "The assembled sign", "hero", "ASSEMBLY"))

    # WHAT WE CUT — the OPTIMIZED true-shape nesting up front:
    # "these are the cuts we need". One material per page (embedded optimized PNGs).
    for spec in ctx.get("nest_specs", []):
        s = spec
        plan.append((lambda c, pn, N, sp=s: page_nest_image(c, D, ctx, sp, pn, N),
                     f"What we cut: {s['material_label']}", "optimized nest", "WHAT WE CUT"))

    # Per-layer walk-through — one page per built layer (components + purpose).
    for layer_rec in D["layers"]:
        lr = layer_rec
        plan.append((lambda c, pn, N, r=lr: page_layer(c, D, ctx, r, pn, N),
                     f"Layer: {lr.get('title', lr['id'])}", "walk-through", "ASSEMBLY"))

    # Existing assembly pages.
    plan.append((lambda c, pn, N: page_parts_inventory(c, D, ctx, pn, N),
                 "Parts inventory", "part IDs", "ASSEMBLY"))
    plan.append((lambda c, pn, N: page_pocket_map(c, D, pn, N),
                 "Panel pocket map", "numbered", "ASSEMBLY"))
    plan.append((lambda c, pn, N: page_seam_diagram(c, D, pn, N),
                 "The one seam", D["seam_mode"], "ASSEMBLY"))
    # Two side-section sheets: the TOP sandwich, then the WALL + back-panel unit.
    plan.append((lambda c, pn, N: page_groove_section(c, D, pn, N),
                 "Top sandwich - side section", "holder+poly+top", "ASSEMBLY"))
    plan.append((lambda c, pn, N: page_section(c, D, pn, N),
                 "Wall + back panel - side section", "5 stacked layers", "ASSEMBLY"))
    # Wall identity plate — which segment goes where (before the steps reference it).
    plan.append((lambda c, pn, N: page_wall_identity(c, D, ctx, pn, N),
                 "Wall segment identity plate", "L{layer}_G{seg}", "ASSEMBLY"))
    for step_no, action in enumerate(actions, start=1):
        plan.append((lambda c, pn, N, s=step_no, a=action: page_step(c, D, ctx, s, a, pn, N),
                     f"Step {step_no}: {action[1]}", "assembly", "ASSEMBLY"))
    # F1 screw-stack detail (the top-sandwich fastener the steps drive).
    plan.append((lambda c, pn, N: page_f1_detail(c, D, ctx, pn, N),
                 "F1 screw-stack detail", "top sandwich", "ASSEMBLY"))
    plan.append((lambda c, pn, N: page_exploded(c, D, ctx, pn, N),
                 "Exploded overview", "poster", "ASSEMBLY"))

    # SHOP APPENDIX
    plan.append((lambda c, pn, N: page_appendix_divider(c, pn, N),
                 "Shop appendix (divider)", "", "SHOP"))
    plan.append((lambda c, pn, N: page_bom(c, D, pn, N), "Bill of materials", "grouped", "SHOP"))
    plan.append((lambda c, pn, N: page_panel_table(c, D, pn, N), "Polycarb panel table", "4x8", "SHOP"))
    plan.append((lambda c, pn, N: page_hole_schedule(c, D, pn, N),
                 "Hole schedule - 5 tags", "D1/F1/F2/T1/T2", "SHOP"))
    plan.append((lambda c, pn, N: page_hardware(c, D, pn, N), "Fastener / hardware BOM", "assembly", "SHOP"))
    plan.append((lambda c, pn, N: page_part_ids(c, D, pn, N), "Part-ID cross-ref", "book/DXF", "SHOP"))

    def _overview(c, pn, N):
        ctx["checks"]["overview_drawn_mm"] = page_overview(c, D, segs, pn, N)
    plan.append((_overview, "Overview cut sheet - full sign", scale_note(16), "SHOP"))

    def _top(c, pn, N):
        ctx["checks"]["top_drawn_mm"] = page_half(c, D, segs, pn, N, "top")
    plan.append((_top, "Segment ID map - top half", scale_note(8), "SHOP"))

    def _bottom(c, pn, N):
        ctx["checks"]["bottom_drawn_mm"] = page_half(c, D, segs, pn, N, "bottom")
    plan.append((_bottom, "Segment ID map - bottom half", scale_note(8), "SHOP"))

    for i in range(n_seg_pages):
        plan.append(("__SEGLIST__", f"Top-design cut list ({i+1}/{n_seg_pages})"
                     + (" + totals" if i == n_seg_pages - 1 else ""), "table", "SHOP"))
    if has_leds:
        plan.append((lambda c, pn, N: page_leds(c, D, pn, N), "LED strands", "wiring", "SHOP"))
    return plan


def compose(D, out_path, proof_dir, render_dir=None, proof_dpi=120):
    """Compose the build-book PDF from the (already-loaded + validated) data dict D.

    Extracted from main() for offline testability (CHUNK 3 P3): callers pass a
    loaded `/5` data dict; this builds the plan, draws every page, rasterizes proof
    PNGs, and returns the result dict (does NOT print COMPOSE: or sys.exit — main()
    does that). Renders are OPTIONAL — missing PNGs degrade to text placeholders,
    never a crash. Returns the result dict (with "pass"/"errors"/"pages").
    """
    segs = segs_from_data(D)

    def rpath(name):
        if not render_dir:
            return None
        p = os.path.join(render_dir, name)
        return p if os.path.isfile(p) else None

    step_renders = {i: rpath(f"te_sign_v3_step_{i:02d}.png") for i in range(1, 8)}
    exploded_render = rpath("te_sign_v3_step_exploded.png") or rpath("te_sign_v3_pose_exploded.png")
    layer_renders = {L["id"]: rpath(L.get("render", f"te_sign_v3_layer_{L['id']}.png"))
                     for L in D["layers"]}
    layer_renders = {k: v for k, v in layer_renders.items() if v}
    hero_render = rpath("te_sign_v3_build_book_cover.png")

    # WHAT WE CUT — optimized true-shape nesting up front. Embed the pre-rendered
    # *_optimized.png (real outlines + labels + per-sheet utilization). Per-material
    # part counts are DERIVED from 04_cnc (the true part list for this seam/size);
    # they degrade to a blank when 04_cnc can't import offline (page still renders a
    # placeholder — never a crash).
    cnc_parts = cnc_parts_for_data(D)
    mat_count = {}
    for p in cnc_parts:
        mat_count[getattr(p, "material", "")] = mat_count.get(getattr(p, "material", ""), 0) + 1
    nest_renders = {
        "polycarb": rpath("te_sign_v3_nest_polycarb_optimized.png"),
        "plywood": rpath("te_sign_v3_nest_plywood_optimized.png"),
        "baltic_birch": rpath("te_sign_v3_nest_baltic_birch_optimized.png"),
    }
    nest_specs = [
        {"render_key": "polycarb", "material_label": "Polycarb panels",
         "title": "WHAT WE CUT - POLYCARB", "subtitle": "4x8 sheets - optimized true-shape nest",
         "sheet_label": "4x8 polycarb (1219 x 2438 mm)",
         "sheet": tuple(D["panels"]["table"]["sheet_4x8_mm"]),
         "part_count": mat_count.get("polycarb", D["panels"]["count"]),
         "blurb": "The 1/4\" polycarb diffusion panels (P01..P##), nested on 4x8 sheets."},
        {"render_key": "plywood", "material_label": "Plywood parts",
         "title": "WHAT WE CUT - PLYWOOD", "subtitle": "5x10 sheets - optimized nest",
         "sheet_label": "5x10 plywood (1524 x 3048 mm)", "sheet": tuple(D["seam"]["sheet_5x10_mm"]),
         "part_count": mat_count.get("plywood"),
         "blurb": "Back panel + holder + top design halves + braces + splices (3/4\" plywood; top design is 3/4\" birch ply)."},
        {"render_key": "baltic_birch", "material_label": "Baltic-birch wall",
         "title": "WHAT WE CUT - BALTIC-BIRCH WALL", "subtitle": "4x8 sheets - true-shape nest",
         "sheet_label": "4x8 Baltic birch (1219 x 2438 mm)", "sheet": (1219.2, 2438.4),
         "part_count": mat_count.get("baltic_birch"),
         "blurb": "The 5-layer segmented wall stack (L{layer}_G{seg} + seam ribbons), 3/4\" Baltic birch."},
    ]
    for i, sp in enumerate(nest_specs):
        sp["first"] = (i == 0)

    # present layers -> which action steps appear. STEP_ACTIONS may repeat a layer
    # (back_panel drives both the "back" and the "f2" steps), so an action stays as
    # long as its required layer is present.
    present_layers = {b.get("layer") for b in D["bom"]}
    if D.get("latches", {}).get("count"):
        present_layers.add("latch_guides")
    present_layers.add("outer_wall")  # always present in this fixture
    actions = [a for a in STEP_ACTIONS if a[2] in present_layers]
    n_steps = len(actions)

    has_leds = bool(D.get("leds", {}).get("present"))
    n_seg_pages = math.ceil(len(segs) / 40)

    ctx = {"n_steps": n_steps, "step_renders": step_renders,
           "layer_renders": layer_renders, "hero_render": hero_render,
           "exploded_render": exploded_render, "render": hero_render,
           "nest_renders": nest_renders, "nest_specs": nest_specs, "checks": {}}

    plan = _build_plan(D, ctx, segs, n_seg_pages, actions, has_leds)
    n_pages = 1 + len(plan)

    c = rl_canvas.Canvas(out_path, pagesize=(LETTER_W_MM * mm, LETTER_H_MM * mm))
    c.setTitle("TE Sign Build Book - Picture Builder Package (v5 panelized)")
    c.setAuthor("Echoes Driver")
    page_cover(c, D, ctx)
    page_no = 2
    n_written_seg = 0
    i = 0
    while i < len(plan):
        fn = plan[i][0]
        if fn == "__SEGLIST__":
            n_written_seg = pages_segment_cutlist(c, D, segs, page_no, n_pages)
            page_no += n_written_seg
            i += n_seg_pages
            continue
        fn(c, page_no, n_pages)
        page_no += 1
        i += 1
    c.save()

    errors = []
    gt_w, gt_h = D["gt"]["width_mm"], D["gt"]["height_mm"]
    exp_ov = [round(gt_w / 16, 3), round(gt_h / 16, 3)]
    if ctx["checks"].get("overview_drawn_mm") != exp_ov:
        errors.append(f"overview drawn {ctx['checks'].get('overview_drawn_mm')} != {exp_ov}")
    for k in ("top_drawn_mm", "bottom_drawn_mm"):
        v = ctx["checks"].get(k)
        if not v or abs(v[0] - gt_w / 8) > 0.001:
            errors.append(f"{k} width {v} != {gt_w/8:.3f}")
    if n_written_seg != n_seg_pages:
        errors.append(f"wrote {n_written_seg} seg pages, expected {n_seg_pages}")
    if page_no - 1 != n_pages:
        errors.append(f"wrote {page_no-1} pages, expected {n_pages}")

    # Proof rasterization (pypdfium2). OPTIONAL — when pypdfium2 is unavailable
    # (e.g. the offline unit-test env) we skip the proof PNGs + the pixel page-count
    # cross-check; the canvas-side page_no check above already guards the page count.
    # NEVER die on a missing proofer (P3 export hardening).
    proofs = []
    proofs_rendered = False
    try:
        import pypdfium2 as pdfium
    except ImportError:
        pdfium = None
    if pdfium is not None:
        os.makedirs(proof_dir, exist_ok=True)
        pdf = pdfium.PdfDocument(out_path)
        if len(pdf) != n_pages:
            errors.append(f"PDF has {len(pdf)} pages, expected {n_pages}")
        for i in range(len(pdf)):
            page = pdf[i]
            bmp = page.render(scale=proof_dpi / 72)
            p = os.path.join(proof_dir, f"page_{i+1:02d}.png")
            bmp.to_pil().save(p)
            proofs.append(p)
        pdf.close()
        proofs_rendered = True

    return {
        "pass": not errors, "errors": errors, "pages": n_pages,
        "pdf": os.path.abspath(out_path), "proofs": proofs,
        "proofs_rendered": proofs_rendered,
        "schema": D.get("schema"), "seam_mode": D.get("seam_mode"),
        "part_count": D["part_count"], "panels": D["panels"]["count"],
        "segments": D["segment_cut_list"]["count"], "leds": has_leds,
        "steps": n_steps, "layers": len(D["layers"]), "checks": ctx["checks"],
        "step_renders_found": sum(1 for v in step_renders.values() if v),
        "layer_renders_found": len(layer_renders),
        "exploded_render_found": bool(exploded_render),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--proof-dir", required=True)
    ap.add_argument("--render", default=None, help="cover/hero pictorial PNG (dir is scanned)")
    ap.add_argument("--render-dir", default=None, help="dir with te_sign_v3_step_0k.png etc.")
    ap.add_argument("--proof-dpi", type=int, default=120)
    args = ap.parse_args()

    D = load_data(args.data)

    render_dir = args.render_dir
    if not render_dir and args.render:
        render_dir = os.path.dirname(args.render)

    result = compose(D, args.out, args.proof_dir, render_dir=render_dir,
                     proof_dpi=args.proof_dpi)
    print("COMPOSE:" + json.dumps(result))
    sys.exit(0 if result["pass"] else 1)


if __name__ == "__main__":
    main()
