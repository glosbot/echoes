"""
TE Sign v3 — polycarb PANEL derivation (pure geometry, no adsk).

"The rib is making panels": the polycarb is no longer one solid sheet — it is
CUT ON THE RIB TRACE into panels. This module derives those panel faces as the
bounded regions of the planar graph formed by

    the outer silhouette  +  the selected rib centerlines

using the SAME planar split (snap tol 2.0 SVG units) + half-edge face tracing the
HTML designer uses (the generator of 03_tools/te_sign_v3_panel_designer.html), so the Fusion panels match
what the designer tool shows. Faces are traced in SVG space then transformed to mm via
the standard anisotropic transform (origin bottom-left, Y up) — identical to every
other TE Sign layer.

Single source of truth: rib segments come from `te_sign_v3.GT_SEGMENTS_SVG`, the
silhouette from `te_sign_v3_outline_data.OUTLINE_POLYGON_SVG`, the transform from the
shared GT bbox. NO baked coordinates (avoids staleness); everything derives from
the GT size passed in. Pure Python so panel math is testable outside Fusion.

Used by: te_sign_v3_front_panel (panelized polycarb), the holder coverage checks, the
build-book panel table, and the design-intent panel-size table.
"""
import json
import math
import os
import re

import te_sign_v3                    # GT_SEGMENTS_SVG, GT_BBOX_SVG
import te_sign_v3_outline as outline
import te_sign_v3_outline_data as outline_data


# The designer-tool JSON (ribs + panel_base + walls + seam) — the SAME single
# source the panels_base component + the seam/LED loaders read. Path relative to
# this file: 01_components -> ../00_gt/te_sign_v3_ribs_panels.json.
_PB_JSON_RELPATH = os.path.join("..", "00_gt", "te_sign_v3_ribs_panels.json")


def _pb_json_path():
    return os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), _PB_JSON_RELPATH))


def _seg_id_to_index(sid, segment_count, path):
    """'S##' string -> 0-based index, validated. Raises on bad/out-of-range
    (P0: no silent skip). Lifted verbatim from te_sign_v3_panels_base."""
    m = re.fullmatch(r"S(\d{2,})", str(sid))
    if not m:
        raise ValueError(
            f"panels JSON {path}: bad segment id {sid!r} (expected 'S##')")
    n = int(m.group(1))
    if not (1 <= n <= segment_count):
        raise ValueError(
            f"panels JSON {path}: segment id {sid!r} out of range 1..{segment_count}")
    return n - 1


def load_panel_base_ids(segment_count, path=None):
    """Load + validate the `panel_base` segment ids from the designer JSON.

    ONE parse source for the holder-strip trace (te_sign_v3_panels_base delegates
    here). `panel_base_drawn` (optional) supports TWO documented shapes per entry
    and raises on anything else (no silent skip):
      - a segment id STRING ('S##') — folded into the seg-id set;
      - a free-drawn segment as [[x0,y0],[x1,y1]] SVG point pair.
    Returns (seg_indices, drawn_segments_svg)."""
    path = _pb_json_path() if path is None else path
    if not os.path.isfile(path):
        raise ValueError(
            f"panels JSON not found: {path} — export it from the designer tool")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        raise ValueError(f"panels JSON unparseable: {path}: {e}")
    if data.get("design") not in ("te_sign", "te_sign_v3"):
        raise ValueError(
            f"panels JSON {path} is for design {data.get('design')!r}, "
            f"expected 'te_sign'")
    ids = data.get("panel_base")
    if not isinstance(ids, list) or not ids:
        raise ValueError(f"panels JSON {path} has no non-empty 'panel_base' list")
    indices = [_seg_id_to_index(sid, segment_count, path) for sid in ids]
    if len(set(indices)) != len(indices):
        raise ValueError(f"panels JSON {path}: duplicate segment ids")
    index_set = set(indices)
    drawn = data.get("panel_base_drawn", []) or []
    drawn_segs = []
    for k, seg in enumerate(drawn):
        if isinstance(seg, str):
            index_set.add(_seg_id_to_index(seg, segment_count, path))
            continue
        try:
            (ax, ay), (bx, by) = seg
            drawn_segs.append(((float(ax), float(ay)), (float(bx), float(by))))
        except Exception:
            raise ValueError(
                f"panels JSON {path}: panel_base_drawn[{k}] is neither an "
                f"'S##' id nor an [[x0,y0],[x1,y1]] point pair")
    indices = sorted(index_set)
    return sorted(set(indices)), drawn_segs


def panel_base_segments_mm(width_mm, height_mm):
    """The panels_base came-STRIP CENTERLINES (mm) for this build size — the SAME
    strip-centerline derivation panels_base.build performs (single source): the
    canonical welded arrangement of the panel_base trace + any free-drawn segments,
    mapped SVG->mm via the shared GT bbox.

    Returns a list of `((ax, ay), (bx, by))` mm point-pairs — one per came-strip
    centerline. Pure: reuses te_sign_v3_trace_graph.select_arranged_edges (the same
    welded arrangement the top design uses) so the strips align exactly with the
    holder the Fusion component builds. Tier-2 base fastening snaps onto where these
    strips meet the base ring (te_sign_v3_fasteners.base_node_axes)."""
    import te_sign_v3_trace_graph as trace_graph
    seg_indices, drawn_svg = load_panel_base_ids(len(te_sign_v3.GT_SEGMENTS_SVG))
    panel_base_orig_ids = [i + 1 for i in seg_indices]     # 0-based idx -> 1-based S##
    selected_edges, _selected_nodes = trace_graph.select_arranged_edges(
        te_sign_v3.GT_SEGMENTS_SVG, panel_base_orig_ids, trace_graph.WELD_TOL_SVG)

    to_mm = _svg_to_mm_factory(width_mm, height_mm)
    segs_mm = []
    for (a_svg, b_svg, _oid) in selected_edges:
        segs_mm.append((to_mm(a_svg), to_mm(b_svg)))
    for a_svg, b_svg in drawn_svg:
        segs_mm.append((to_mm(a_svg), to_mm(b_svg)))
    return segs_mm


# Stock sheet sizes. Polycarb PANELS cut from 4x8; all PLYWOOD
# pieces (back panel halves, panels_base, top design) from 5x10.
POLYCARB_SHEET_MM = (48 * 25.4, 96 * 25.4)   # 1219.2 x 2438.4 mm  (4x8, polycarb panels)
PLYWOOD_SHEET_MM = (60 * 25.4, 120 * 25.4)   # 1524.0 x 3048.0 mm  (5x10, plywood pieces)
PANEL_5x10_MM = PLYWOOD_SHEET_MM             # back-compat alias
SNAP_TOL_SVG = 2.0                           # same tol approved for the outline


# --------------------------------------------------------------------------- #
#  SVG <-> mm transform (shared GT bbox — same as te_sign_v3 / te_sign_v3_outline)
# --------------------------------------------------------------------------- #
def _svg_to_mm_factory(width_mm, height_mm):
    x0, y0, x1, y1 = te_sign_v3.GT_BBOX_SVG
    sx = float(width_mm) / (x1 - x0)
    sy = float(height_mm) / (y1 - y0)

    def to_mm(pt):
        return ((pt[0] - x0) * sx, (y1 - pt[1]) * sy)

    return to_mm


def rib_indices_from_ids(rib_ids, segment_count):
    """['S02','S31',...] -> sorted 0-based indices into GT_SEGMENTS_SVG. Loud on
    bad ids (no silent skip)."""
    import re
    out = []
    for rid in rib_ids:
        m = re.fullmatch(r"S(\d{2,})", str(rid))
        if not m:
            raise ValueError(f"panels: bad rib id {rid!r} (expected 'S##')")
        n = int(m.group(1))
        if not (1 <= n <= segment_count):
            raise ValueError(f"panels: rib id {rid!r} out of range 1..{segment_count}")
        out.append(n - 1)
    return sorted(set(out))


# --------------------------------------------------------------------------- #
#  Planar split + half-edge face tracing (ported from generate_panel_designer)
# --------------------------------------------------------------------------- #
def _dpt(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _foot(p, a, b):
    """Foot of perpendicular from p to segment a-b: (foot_pt, dist, t-along)."""
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 <= 0.0:
        return (ax, ay), math.hypot(p[0] - ax, p[1] - ay), 0.0
    t = ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2
    tc = max(0.0, min(1.0, t))
    fx, fy = ax + tc * dx, ay + tc * dy
    return (fx, fy), math.hypot(p[0] - fx, p[1] - fy), t


def _split_planar(segs, tol, weld_tol=None):
    """Split raw segments at mid-span crossings + T-junctions into a planar graph.

    CRITICAL (fixes 'panel leak'): the artwork lines don't meet exactly — a segment
    endpoint can hover a fraction of a mm off the line it's meant to join. A pure
    crossing split misses that, leaving a pinhole the face flood leaks through
    (many triangles read as one big selectable region). So first WELD every
    endpoint that lies within `weld_tol` of another segment ONTO that segment, then
    split. weld_tol defaults to 1.75*tol (~3.5 SVG units ≈ 10 mm), enough to close
    the observed 0.2–8.7 mm near-miss gaps without merging genuinely separate lines.
    """
    weld_tol = tol * 1.75 if weld_tol is None else weld_tol
    S = [[list(a), list(b)] for a, b in segs]

    # 1) WELD: snap each endpoint onto the nearest other segment within weld_tol
    #    (interior of that segment, not its own endpoints).
    for i in range(len(S)):
        for ep in S[i]:
            best, bd = None, weld_tol
            for j in range(len(S)):
                if j == i:
                    continue
                a, b = S[j]
                f, d, t = _foot(ep, a, b)
                if 0.0 <= t <= 1.0 and 1e-9 < d < bd \
                        and _dpt(f, a) > tol and _dpt(f, b) > tol:
                    bd, best = d, f
            if best is not None:
                ep[0], ep[1] = best[0], best[1]

    segs = [(tuple(a), tuple(b)) for a, b in S]
    splits = [[] for _ in segs]

    def add_split(i, pt):
        a, b = segs[i]
        if _dpt(pt, a) <= tol or _dpt(pt, b) <= tol:
            return
        for _, p0 in splits[i]:
            if _dpt(pt, p0) <= tol:
                return
        ax, ay = a
        bx, by = b
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = (((pt[0] - ax) * dx + (pt[1] - ay) * dy) / L2) if L2 else 0.0
        splits[i].append((max(0.0, min(1.0, t)), pt))

    n = len(segs)
    # 1b) T-junction splits: a (now-welded) endpoint lying ON another segment
    #     splits that segment there, so the two share a graph vertex.
    for i in range(n):
        for ep in segs[i]:
            for j in range(n):
                if j == i:
                    continue
                a, b = segs[j]
                f, d, t = _foot(ep, a, b)
                if 0.0 <= t <= 1.0 and d <= tol:
                    add_split(j, ep)
    for i in range(n):
        a1, a2 = segs[i]
        for j in range(i + 1, n):
            b1, b2 = segs[j]
            d1x, d1y = a2[0] - a1[0], a2[1] - a1[1]
            d2x, d2y = b2[0] - b1[0], b2[1] - b1[1]
            den = d1x * d2y - d1y * d2x
            li = math.hypot(d1x, d1y)
            lj = math.hypot(d2x, d2y)
            if abs(den) <= 1e-9 * li * lj:
                continue
            t = ((b1[0] - a1[0]) * d2y - (b1[1] - a1[1]) * d2x) / den
            u = ((b1[0] - a1[0]) * d1y - (b1[1] - a1[1]) * d1x) / den
            et = tol / li if li else 0.0
            eu = tol / lj if lj else 0.0
            if -et <= t <= 1 + et and -eu <= u <= 1 + eu:
                pt = (a1[0] + t * d1x, a1[1] + t * d1y)
                if _dpt(pt, a1) > tol and _dpt(pt, a2) > tol:
                    add_split(i, pt)
                if _dpt(pt, b1) > tol and _dpt(pt, b2) > tol:
                    add_split(j, pt)

    subs = []
    for i, (a, b) in enumerate(segs):
        if not splits[i]:
            subs.append((a, b))
            continue
        chain = [a] + [p for _, p in sorted(splits[i])] + [b]
        for k in range(len(chain) - 1):
            if _dpt(chain[k], chain[k + 1]) > tol:
                subs.append((chain[k], chain[k + 1]))
    return subs


def _trace_faces(subsegs, snap):
    """Half-edge face tracing. Returns list of face vertex-loops (each a list of
    (x,y)), with the outer (largest |area|) face removed."""
    verts = []
    vmap = {}

    def add_v(x, y):
        k = (round(x / snap), round(y / snap))
        if k in vmap:
            return vmap[k]
        vmap[k] = len(verts)
        verts.append((x, y))
        return vmap[k]

    edges = []
    for (a, b) in subsegs:
        ia, ib = add_v(*a), add_v(*b)
        if ia != ib:
            edges.append((ia, ib))
    adj = [[] for _ in verts]
    for (a, b) in edges:
        adj[a].append(b)
        adj[b].append(a)

    def ang(f, t):
        return math.atan2(verts[t][1] - verts[f][1], verts[t][0] - verts[f][0])

    def next_half(u, v):
        back = ang(v, u)
        best, bd = None, float("inf")
        for to in adj[v]:
            d = (back - ang(v, to)) % (2 * math.pi)
            if d < 1e-9:
                d = 2 * math.pi
            if d < bd:
                bd, best = d, to
        return best

    def poly_area(loop):
        s = 0.0
        n = len(loop)
        for i in range(n):
            ax, ay = verts[loop[i]]
            bx, by = verts[loop[(i + 1) % n]]
            s += ax * by - bx * ay
        return s / 2.0

    seen = set()
    faces = []
    for (a, b) in edges:
        for (u, v) in ((a, b), (b, a)):
            if (u, v) in seen:
                continue
            loop = [u]
            cu, cv, g = u, v, 0
            while g < 100000:
                g += 1
                seen.add((cu, cv))
                loop.append(cv)
                nx = next_half(cu, cv)
                if nx is None:
                    break
                cu, cv = cv, nx
                if cu == u and cv == v:
                    break
            loop.pop()
            if len(loop) >= 3:
                faces.append([verts[i] for i in loop])
    if not faces:
        return []
    outer = max(range(len(faces)), key=lambda i: abs(_poly_area_xy(faces[i])))
    return [f for i, f in enumerate(faces) if i != outer and abs(_poly_area_xy(f)) > 1e-6]


def _poly_area_xy(loop):
    s = 0.0
    n = len(loop)
    for i in range(n):
        ax, ay = loop[i]
        bx, by = loop[(i + 1) % n]
        s += ax * by - bx * ay
    return s / 2.0


# --------------------------------------------------------------------------- #
#  Public: panel faces (mm) from outline + selected ribs
# --------------------------------------------------------------------------- #
def panel_faces_mm(width_mm, height_mm, rib_ids, snap_tol_svg=SNAP_TOL_SVG):
    """The polycarb panel polygons (mm, CCW, origin bottom-left, Y up) = bounded
    faces of (outer silhouette + selected rib centerlines). Loud if no panels.

    Returns a list of dicts: {id, polygon_mm, area_mm2, bbox(w,h,x0,y0), centroid}.
    """
    segs_svg = list(te_sign_v3.GT_SEGMENTS_SVG)
    idx = rib_indices_from_ids(rib_ids, len(segs_svg))
    rib_svg = [tuple(map(tuple, segs_svg[i])) for i in idx]

    poly_svg = outline_data.OUTLINE_POLYGON_SVG
    n = len(poly_svg)
    outline_edges = [(tuple(poly_svg[i]), tuple(poly_svg[(i + 1) % n]))
                     for i in range(n)]

    all_segs = outline_edges + rib_svg
    subs = _split_planar(all_segs, snap_tol_svg)
    face_loops_svg = _trace_faces(subs, snap_tol_svg)
    if not face_loops_svg:
        raise ValueError("panels: no bounded faces from outline + ribs")

    to_mm = _svg_to_mm_factory(width_mm, height_mm)
    faces = []
    for k, loop_svg in enumerate(sorted(
            face_loops_svg, key=lambda f: -abs(_poly_area_xy(f)))):
        loop = [to_mm(p) for p in loop_svg]
        if outline.signed_area(loop) < 0.0:
            loop = list(reversed(loop))
        x0, y0, x1, y1 = outline.polygon_bbox(loop)
        cx = sum(p[0] for p in loop) / len(loop)
        cy = sum(p[1] for p in loop) / len(loop)
        faces.append({
            "id": f"P{k + 1:02d}",
            "polygon_mm": [[round(x, 2), round(y, 2)] for x, y in loop],
            "area_mm2": round(abs(outline.signed_area(loop)), 1),
            "bbox": {"w_mm": round(x1 - x0, 2), "h_mm": round(y1 - y0, 2),
                     "x0_mm": round(x0, 2), "y0_mm": round(y0, 2)},
            "centroid_mm": [round(cx, 2), round(cy, 2)],
        })
    return faces


def fits_sheet(bbox_w_mm, bbox_h_mm, sheet_mm=PANEL_5x10_MM, margin_mm=0.0):
    """Does a bbox fit the sheet in EITHER orientation (with optional margin)?"""
    sw, sh = sheet_mm[0] - 2 * margin_mm, sheet_mm[1] - 2 * margin_mm
    return ((bbox_w_mm <= sw and bbox_h_mm <= sh) or
            (bbox_w_mm <= sh and bbox_h_mm <= sw))


def back_panel_pieces_mm(width_mm, height_mm, seam_mode="jagged"):
    """Back panel split into 2 pieces `BP_A` / `BP_B`, driven by the ONE GLOBAL
    seam mode. All three split layers (back panel, panels_base
    holder, top design) consume the SAME polyline from
    `te_sign_v3_seams.get_seam_polyline(seam_mode)`, so the fixture always has exactly
    one seam line.

    `seam_mode` (one of te_sign_v3_seams.SEAM_MODES):
      - "jagged": the welded node-path seam through holder node centers, top outline
        edge -> bottom outline edge, staying within x in [552.45, 1524] so both
        halves fit a 5x10 sheet.
      - "vertical": a straight vertical center line (x = width/2) -> left/right.
      - "horizontal": a straight horizontal center line (y = height/2) -> top/bottom.

    Piece ids are ALWAYS `BP_A` / `BP_B` in every mode for uniform verification —
    A = the half containing the lower-left-most silhouette point (deterministic),
    B = the other (te_sign_v3_seams assigns A/B; a 2-point polyline is a valid input to
    split_polygon_by_polyline, so all three modes route through the ONE seam source).

    Returns each piece's clipped polygon (mm) + bbox. Splice plates on the REAR
    face (added by the back-panel component) straddle the seam.
    """
    import te_sign_v3_seams as seams
    res = seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
    pieces = []
    for side, key in (("A", "poly_A_mm"), ("B", "poly_B_mm")):
        poly_half = [(float(x), float(y)) for x, y in res[key]]
        if len(poly_half) < 3:
            raise ValueError(f"back panel {seam_mode} {side} piece degenerate")
        bx0, by0, bx1, by1 = outline.polygon_bbox(poly_half)
        pieces.append({
            "id": f"BP_{side}",
            "polygon_mm": [[round(x, 2), round(y, 2)] for x, y in poly_half],
            "bbox": {"w_mm": round(bx1 - bx0, 2), "h_mm": round(by1 - by0, 2)},
        })
    return pieces


def _clip_polygon_halfplane_x(poly, x_lo, x_hi):
    """Sutherland-Hodgman clip of a polygon to the vertical band x_lo <= x <= x_hi.
    `sign=+1` keeps x >= C (left edge at x_lo), `sign=-1` keeps x <= C (right edge
    at x_hi); the crossing x is exactly the plane constant C."""
    def clip(pts, C, sign):
        inside = lambda p: (p[0] - C) * sign >= 0.0
        out = []
        n = len(pts)
        for i in range(n):
            cur, prv = pts[i], pts[i - 1]
            cin, pin = inside(cur), inside(prv)
            if pin != cin:
                ax, ay = prv
                bx, by = cur
                if abs(bx - ax) < 1e-12:
                    out.append((C, ay))
                else:
                    t = (C - ax) / (bx - ax)
                    out.append((C, ay + t * (by - ay)))
            if cin:
                out.append(cur)
        return out

    band = clip(poly, x_lo, +1.0)
    if len(band) >= 3:
        band = clip(band, x_hi, -1.0)
    return band


def _clip_polygon_halfplane_y(poly, y_lo, y_hi):
    """Sutherland-Hodgman clip of a polygon to the horizontal band
    y_lo <= y <= y_hi (mirror of the _x version on the Y axis)."""
    def clip(pts, C, sign):
        inside = lambda p: (p[1] - C) * sign >= 0.0
        out = []
        n = len(pts)
        for i in range(n):
            cur, prv = pts[i], pts[i - 1]
            cin, pin = inside(cur), inside(prv)
            if pin != cin:
                ax, ay = prv
                bx, by = cur
                if abs(by - ay) < 1e-12:
                    out.append((ax, C))
                else:
                    t = (C - ay) / (by - ay)
                    out.append((ax + t * (bx - ax), C))
            if cin:
                out.append(cur)
        return out

    band = clip(poly, y_lo, +1.0)
    if len(band) >= 3:
        band = clip(band, y_hi, -1.0)
    return band
