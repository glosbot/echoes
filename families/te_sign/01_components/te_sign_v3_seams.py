"""
TE Sign - ONE jagged node-path SEAM shared by all split layers (pure Python).

Design decision: the back panel, the panels_base
holder, and the top design are ALL split by ONE seam — a single polyline whose
vertices are WELDED-GRAPH NODE centers (te_sign_v3_trace_graph arrangement), running
from the TOP outline edge to the BOTTOM outline edge. The seam cuts material ONLY
at node discs + the border ring / outline; every inter-node segment crosses OPEN
face area and must NOT intersect any strip (except the endpoint discs). "Jagged
cut is OK." The SAME path (single source, SVG + mm) splits all three layers so the
fixture has ONE seam line.

Fit constraint: vertical-ish so every half of every layer fits a 5x10 sheet
(1524 x 3048 mm). The whole path must stay within x in [552.45, 1524.00] mm ->
both halves <= 1524 wide (sign is 2076.45 wide); heights 2641.6 <= 3048.

NO adsk imports (Fusion's embedded python has no shapely either) — this is plain
geometry: our own segment/polygon intersection (te_sign_v3_strokes) + union-find
connectivity. Deterministic (no random / Date). Consumed by te_sign_v3_panels
(back-panel split), te_sign_v3_panels_base (W3), te_sign_v3_top_design (W4), and later
the CNC exporter — ONE seam source.
"""
import math

import te_sign_v3                          # GT_SEGMENTS_SVG, GT_BBOX_SVG
import te_sign_v3_outline as outline
import te_sign_v3_outline_data as outline_data
import te_sign_v3_trace_graph as trace_graph
import te_sign_v3_strokes as strokes


# --- Fit band (mm). Sign 2076.45 wide; each half must be <= 1524 (5x10 short
#     side). max_x <= 1524 and 2076.45 - min_x <= 1524 -> x in [552.45, 1524]. --
SEAM_X_MIN_MM = 552.45
SEAM_X_MAX_MM = 1524.00

# Default sheet + sign size (used by the module-level convenience defaults). The
# sign GT default is 6'9.75" x 8'8" = 2076.45 x 2641.60 mm.
SHEET_MM = (60 * 25.4, 120 * 25.4)      # 1524.0 x 3048.0 (5x10 plywood)
DEFAULT_SIGN_WH_MM = (2076.45, 2641.60)

# Fabrication safety margin (mm) on the 5x10 fit. A seam whose half is within
# FIT_MARGIN_MM of the sheet short side (1524) is REJECTED — real plywood needs
# room for kerf + squaring, so a 55 mm-margin split (the mathematically-shortest
# but lopsided seam) is not fabricable. With this margin the spec scorer (fewest
# cut nodes -> shortest -> least lateral wander) lands on a BALANCED central seam.
FIT_MARGIN_MM = 150.0

# The seam reasons about the panels_base HOLDER lattice (the load-bearing sparse
# lattice that needs splices at cut nodes). Its strip width is the panels_base
# came strip (1.5" default = 38.1 mm). The seam cuts through holder node discs and
# crosses open holder face between them; the back panel + top design follow the
# same polyline. mm.
HOLDER_STRIP_WIDTH_MM = 1.5 * 25.4      # 38.1


# --------------------------------------------------------------------------- #
#  Small geometry helpers (pure)
# --------------------------------------------------------------------------- #
def _polygon_bbox(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _fits_sheet(w, h, sheet_mm, margin=1e-6):
    sw, sh = sheet_mm
    return ((w <= sw + margin and h <= sh + margin) or
            (w <= sh + margin and h <= sw + margin))


def _signed_area(poly):
    s = 0.0
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        s += ax * by - bx * ay
    return s / 2.0


def _poly_area(poly):
    return abs(_signed_area(poly))


def offset_polyline_one_side(polyline_mm, dist_mm, toward_pt_mm):
    """Offset an OPEN polyline by `dist_mm` to the ONE side that `toward_pt_mm`
    lies on. Pure geometry (no adsk/shapely) — used by te_sign_v3_outer_wall to build
    each seam half's HALF-thickness slab (phase 2). Deterministic.

    Each interior vertex is mitred: its offset point sits exactly `dist_mm` from
    BOTH incident edge lines (the miter apex), so the offset polyline is truly
    parallel at `dist_mm`. Endpoints use their single incident edge's normal.

    `toward_pt_mm` selects the side: the offset goes toward the half of the plane
    that point is in (dot of (toward - first-edge-midpoint) with the first edge's
    left-normal picks the sign). Passing a point on the OTHER half's interior for
    the two calls (A vs B) puts slab_A and slab_B on OPPOSITE sides of the same
    source polyline, so they BUTT along the seam with zero overlap and their
    combined span is 2*dist_mm centered on the seam.

    Raises loudly (P0: no silent fallback) on: < 2 points, non-positive dist, a
    zero-length segment, a `toward_pt` that lies ON the seam line (side ambiguous),
    or a near-180 degree reversal at an interior vertex (miter blow-up — the jagged
    custom seam is validated offline to have none). Returns a list of (x, y) mm.
    """
    pts = [(float(x), float(y)) for (x, y) in polyline_mm]
    if len(pts) < 2:
        raise ValueError(
            f"offset_polyline_one_side: need >= 2 points, got {len(pts)}")
    if dist_mm <= 0.0:
        raise ValueError(
            f"offset_polyline_one_side: dist must be > 0, got {dist_mm} mm")
    n = len(pts)
    # Per-edge unit LEFT-normal (rotate the edge direction +90 deg: (-dy, dx)).
    normals = []
    for i in range(n - 1):
        dx = pts[i + 1][0] - pts[i][0]
        dy = pts[i + 1][1] - pts[i][1]
        L = math.hypot(dx, dy)
        if L <= 1e-9:
            raise ValueError(
                f"offset_polyline_one_side: zero-length segment at index {i}")
        ux, uy = dx / L, dy / L
        normals.append((-uy, ux))
    # Side sign: which way is `toward_pt` relative to the first edge's left-normal.
    mx0 = (pts[0][0] + pts[1][0]) / 2.0
    my0 = (pts[0][1] + pts[1][1]) / 2.0
    nx0, ny0 = normals[0]
    d = (toward_pt_mm[0] - mx0) * nx0 + (toward_pt_mm[1] - my0) * ny0
    if abs(d) < 1e-12:
        raise ValueError(
            "offset_polyline_one_side: toward_pt lies on the seam line "
            "(cannot pick a side)")
    s = 1.0 if d > 0 else -1.0

    out = []
    for i in range(n):
        if i == 0:
            nx, ny = normals[0]
        elif i == n - 1:
            nx, ny = normals[-1]
        else:
            # Miter: bisector of the two adjacent left-normals, scaled by
            # 1/cos(half-angle) so the apex is `dist` from BOTH edge lines.
            n0 = normals[i - 1]
            n1 = normals[i]
            bvx, bvy = n0[0] + n1[0], n0[1] + n1[1]
            blen = math.hypot(bvx, bvy)
            if blen <= 1e-9:
                # 180 deg reversal (spike): the two normals cancel — undefined miter.
                raise ValueError(
                    f"offset_polyline_one_side: 180-degree reversal at vertex {i}; "
                    f"cannot mitre a spike")
            bvx, bvy = bvx / blen, bvy / blen
            cos_half = bvx * n1[0] + bvy * n1[1]
            if cos_half < 1e-3:
                raise ValueError(
                    f"offset_polyline_one_side: miter blow-up at vertex {i} "
                    f"(near-reversal, cos_half={cos_half:.4f})")
            nx, ny = bvx / cos_half, bvy / cos_half
        out.append((pts[i][0] + s * dist_mm * nx, pts[i][1] + s * dist_mm * ny))
    return out


# --------------------------------------------------------------------------- #
#  Union-find for the lattice-connectivity check
# --------------------------------------------------------------------------- #
class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, i):
        r = i
        while self.p[r] != r:
            r = self.p[r]
        while self.p[i] != r:
            self.p[i], i = r, self.p[i]
        return r

    def union(self, i, j):
        ri, rj = self.find(i), self.find(j)
        if ri != rj:
            self.p[ri] = rj


# --------------------------------------------------------------------------- #
#  panel_base id loading (single source: the designer JSON the holder reads)
# --------------------------------------------------------------------------- #
import json as _json
import os as _os
import re as _re

_PB_JSON = _os.path.normpath(_os.path.join(
    _os.path.dirname(_os.path.abspath(__file__)),
    "..", "00_gt", "te_sign_v3_ribs_panels.json"))


def load_panel_base_orig_ids(segment_count=None, path=None):
    """The panel_base segment orig-ids (1-based == 'S##') from the designer JSON —
    the SAME set te_sign_v3_panels_base.load_panel_base_ids consumes (single source).
    Returns a sorted list of 1-based ids. Folds in any 'S##' strings in
    panel_base_drawn (point-pair drawn segments are not part of the arrangement)."""
    if segment_count is None:
        segment_count = len(te_sign_v3.GT_SEGMENTS_SVG)
    p = path or _PB_JSON
    with open(p, "r", encoding="utf-8") as f:
        data = _json.load(f)
    if data.get("design") not in ("te_sign", "te_sign_v3"):
        raise ValueError(f"panel_base JSON {p} is for {data.get('design')!r}, expected 'te_sign'")

    def _id(sid):
        m = _re.fullmatch(r"S(\d{2,})", str(sid))
        if not m:
            raise ValueError(f"panel_base JSON {p}: bad seg id {sid!r}")
        n = int(m.group(1))
        if not (1 <= n <= segment_count):
            raise ValueError(f"panel_base JSON {p}: seg id {sid!r} out of range")
        return n

    ids = data.get("panel_base")
    if not isinstance(ids, list) or not ids:
        raise ValueError(f"panel_base JSON {p}: no non-empty 'panel_base' list")
    out = {_id(s) for s in ids}
    for seg in (data.get("panel_base_drawn") or []):
        if isinstance(seg, str):
            out.add(_id(seg))
    return sorted(out)


def load_custom_seam(path=None):
    """The manually-chosen CUSTOM seam from the designer JSON (single source): the
    ordered node list `seam.nodes_mm` in the panel-designer's mm space.

    The JSON's `nodes_mm` (and every other *_mm array in that file — LED positions,
    panel polygons) are stored in the sign mm space at the JSON's GT size
    (`gt.width_mm` x `gt.height_mm`), origin bottom-left / Y-up — the SAME space
    te_sign_v3_back_panel consumes verbatim (load_led_positions_mm / load_panel_polygons_mm).
    We return the raw JSON nodes plus the JSON GT so the caller can scale them into
    the MODEL's mm space for the requested sign size (identity when the model GT
    equals the JSON GT, which is the default).

    Returns {"nodes_mm": [(x,y), ...], "json_gt_mm": (w, h)}. Raises loudly (P0: no
    silent fallback) if the seam block is missing / malformed / has < 2 nodes."""
    p = path or _PB_JSON
    with open(p, "r", encoding="utf-8") as f:
        data = _json.load(f)
    if data.get("design") not in ("te_sign", "te_sign_v3"):
        raise ValueError(f"seam JSON {p} is for {data.get('design')!r}, expected 'te_sign'")
    seam = data.get("seam")
    if not isinstance(seam, dict):
        raise ValueError(f"seam JSON {p}: no 'seam' block for the custom seam")
    raw = seam.get("nodes_mm")
    if not isinstance(raw, list) or len(raw) < 2:
        raise ValueError(
            f"seam JSON {p}: 'seam.nodes_mm' must be a list of >= 2 [x,y] nodes "
            f"(got {raw!r})")
    nodes = []
    for nd in raw:
        if not (isinstance(nd, (list, tuple)) and len(nd) == 2):
            raise ValueError(f"seam JSON {p}: bad seam node {nd!r} (expected [x, y])")
        nodes.append((float(nd[0]), float(nd[1])))
    gt = data.get("gt") or {}
    try:
        json_gt = (float(gt["width_mm"]), float(gt["height_mm"]))
    except (KeyError, TypeError, ValueError):
        raise ValueError(
            f"seam JSON {p}: 'gt.width_mm'/'gt.height_mm' required to map the custom "
            f"seam nodes into the model mm space (got gt={gt!r})")
    if json_gt[0] <= 0.0 or json_gt[1] <= 0.0:
        raise ValueError(f"seam JSON {p}: degenerate gt {json_gt}")
    return {"nodes_mm": nodes, "json_gt_mm": json_gt}


# --------------------------------------------------------------------------- #
#  Seam finding
# --------------------------------------------------------------------------- #
def _build_context(segments, weld_tol, width_mm, height_mm, strip_width_mm,
                   orig_ids):
    """Stroke the panels_base HOLDER subset lattice and precompute node mm coords
    + subset adjacency. The seam cuts THROUGH holder node discs and crosses open
    holder face between them; the holder is the load-bearing lattice that needs
    splices at the cut nodes (the back panel + top design follow the same seam).

    Returns a context dict. `node_pts_mm` are the SUBSET nodes (candidate seam
    vertices are the deg>=2 ones); `edge_pairs` are the SUBSET's selected edges
    (for the connectivity check).
    """
    stroke = strokes.subset_strokes_mm(
        width_mm, height_mm, strip_width_mm, orig_ids, segments, weld_tol)
    to_mm = stroke["to_mm"]

    selected_edges, selected_nodes = trace_graph.select_arranged_edges(
        segments, orig_ids, weld_tol)

    node_pts_mm = []
    node_key_to_idx = {}
    for nd in selected_nodes:
        k = strokes.node_key(nd["pt"])
        if k in node_key_to_idx:
            continue
        node_key_to_idx[k] = len(node_pts_mm)
        node_pts_mm.append({"svg": tuple(nd["pt"]), "mm": to_mm(nd["pt"]),
                            "degree": nd["degree"], "kind": nd["kind"]})

    adj = [[] for _ in node_pts_mm]
    edge_pairs = []
    for (a, b, _oid) in selected_edges:
        ia = node_key_to_idx.get(strokes.node_key(a))
        ib = node_key_to_idx.get(strokes.node_key(b))
        if ia is None or ib is None or ia == ib:
            continue
        adj[ia].append(ib)
        adj[ib].append(ia)
        edge_pairs.append((ia, ib))

    # Per-node INCIDENT strips: a strip is incident to a node if the node center
    # lies within it or within half-width of it (the strips that MEET at the node
    # disc). A seam segment ending at a node is ALLOWED to graze that node's own
    # incident strips — they are severed AT the cut node and spliced. It must NOT
    # cross an UNRELATED strip mid-span.
    hw = stroke["half_width_mm"]
    incident = [set() for _ in node_pts_mm]
    for i, nd in enumerate(node_pts_mm):
        pt = nd["mm"]
        for k, strip in enumerate(stroke["strips"]):
            if strokes.point_in_polygon(pt, strip):
                incident[i].add(k)
                continue
            near = min(math.hypot(pt[0] - c[0], pt[1] - c[1]) for c in strip)
            if near <= hw + 2.0:
                incident[i].add(k)

    return {
        "edges": selected_edges, "nodes": selected_nodes,
        "to_mm": to_mm, "stroke": stroke,
        "node_pts_mm": node_pts_mm, "node_key_to_idx": node_key_to_idx,
        "adj": adj, "edge_pairs": edge_pairs, "incident": incident,
    }


def _seg_crosses_strips(p_mm, q_mm, stroke, skip_discs, skip_strips=None, eps=1e-6):
    """Does the seam segment p->q ILLEGALLY hit material?

    Illegal = crosses any strip that is NOT one of `skip_strips` (the strips
    incident to the segment's own endpoint nodes — those are severed AT the cut
    node and spliced, so grazing them is allowed), OR passes through any join disc
    that is NOT one of the two endpoint discs (`skip_discs`).

    Returns True if illegal. The seam cuts THROUGH the endpoint node discs and may
    graze their incident strips, but must cross OPEN face — no UNRELATED strip
    mid-span, no OTHER node disc.
    """
    skip_strips = skip_strips or set()
    for k, strip in enumerate(stroke["strips"]):
        if k in skip_strips:
            continue
        if strokes.segment_hits_polygon(p_mm, q_mm, strip, eps):
            return True
    for (cx, cy, r) in stroke["discs"]:
        if (round(cx, 6), round(cy, 6)) in skip_discs:
            continue
        if strokes.segment_hits_disc(p_mm, q_mm, (cx, cy, r), eps):
            return True
    return False


def _disc_key(pt_mm):
    return (round(pt_mm[0], 6), round(pt_mm[1], 6))


def _disc_radius_at(node_idx, ctx):
    """The join-disc radius at a node (0 if the node carries no disc — a degree-1
    free end has no disc, so nothing is legitimately cut there)."""
    pt = ctx["node_pts_mm"][node_idx]["mm"]
    k = _disc_key(pt)
    for (cx, cy, r) in ctx["stroke"]["discs"]:
        if (round(cx, 6), round(cy, 6)) == k:
            return r
    return 0.0


def _trim_to_open(p, q, r_p, r_q):
    """Trim segment p->q by removing the portion within radius r_p of p and r_q of
    q — the parts legitimately inside the endpoint node discs (the seam cuts those).
    Returns (p2, q2) or None if the discs overlap and nothing remains open."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    L = math.hypot(dx, dy)
    if L <= 1e-9:
        return None
    ux, uy = dx / L, dy / L
    t0 = r_p
    t1 = L - r_q
    if t1 - t0 <= 1e-6:
        return None                       # discs cover the whole hop — no open span
    p2 = (p[0] + ux * t0, p[1] + uy * t0)
    q2 = (p[0] + ux * t1, p[1] + uy * t1)
    return p2, q2


def _legal_hop(i, j, ctx):
    """Is the straight seam hop between node i and node j LEGAL?

    The seam cuts THROUGH the endpoint node discs; between them it must cross OPEN
    face — no strip, no OTHER node disc. So we trim off the portion of the segment
    that lies inside each endpoint's own disc radius (that material is meant to be
    cut) and test only the OPEN middle span against all strips + every other disc.
    """
    pi = ctx["node_pts_mm"][i]["mm"]
    pj = ctx["node_pts_mm"][j]["mm"]
    ri = _disc_radius_at(i, ctx)
    rj = _disc_radius_at(j, ctx)
    trimmed = _trim_to_open(pi, pj, ri, rj)
    if trimmed is None:
        return False
    p2, q2 = trimmed
    skip = {_disc_key(pi), _disc_key(pj)}
    skip_strips = ctx["incident"][i] | ctx["incident"][j]
    return not _seg_crosses_strips(p2, q2, ctx["stroke"], skip, skip_strips)


def _outline_y_at_x_mm(x, poly, which):
    """The outline boundary y at horizontal position x. `which`='top' returns the
    MAX y crossing (upper edge), 'bottom' the MIN y crossing. None if x is outside
    the silhouette span at that column."""
    n = len(poly)
    ys = []
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        if (ax > x) != (bx > x):
            t = (x - ax) / (bx - ax)
            ys.append(ay + t * (by - ay))
    if not ys:
        return None
    return max(ys) if which == "top" else min(ys)


def _anchor_ok(node_idx, ctx, poly_mm, which):
    """Can this node anchor the path to the top/bottom outline edge with a legal
    (strip-free, disc-free-except-its-own) vertical-ish segment to the outline?
    Returns the anchor point (x, y) on the outline, or None."""
    p = ctx["node_pts_mm"][node_idx]["mm"]
    y_edge = _outline_y_at_x_mm(p[0], poly_mm, which)
    if y_edge is None:
        return None
    # Extend a hair past the outline so the eventual polygon split crosses it.
    if which == "top":
        if y_edge <= p[1]:
            return None
        target = (p[0], y_edge)
    else:
        if y_edge >= p[1]:
            return None
        target = (p[0], y_edge)
    # Trim off the node's own disc radius (the seam cuts that) and test the open
    # span from the disc edge out to the outline.
    r = _disc_radius_at(node_idx, ctx)
    trimmed = _trim_to_open(p, target, r, 0.0)
    if trimmed is None:
        return target                     # node disc reaches the outline — legal
    p2, q2 = trimmed
    skip = {_disc_key(p)}
    skip_strips = ctx["incident"][node_idx]
    if _seg_crosses_strips(p2, q2, ctx["stroke"], skip, skip_strips):
        return None
    return target


def _lattice_stays_connected(path_node_idxs, ctx):
    """Cutting the holder lattice along the seam must leave BOTH halves a single
    rigid piece.

    The holder is a lattice of came STRIPS unioned with a continuous PERIMETER
    BORDER RING (te_sign_v3_panels_base): the ring wraps the entire silhouette, so
    every strip end that reaches the perimeter is tied to the ring. After the seam
    cut each half owns a continuous ARC of that border ring, and every strip on
    that side is attached to its arc — so each half is inherently ONE connected
    piece as long as:

      (a) the seam actually DIVIDES the holder (both sides non-empty), and
      (b) no interior strip is severed at a NON-node point (already guaranteed by
          the legal-hop rule: inter-node segments only graze strips incident to
          their own cut nodes — a severed strip is severed AT a node and spliced,
          never orphaned mid-span).

    We therefore verify (a) here (both sides receive >= 1 holder node), plus a
    guard that every non-path node is classified to a side (no node lands ON the
    seam). The border ring provides (b)'s connectivity by construction; a false
    "disconnected" from ignoring the ring (the internal strips alone need not form
    one graph component) would wrongly reject every valid seam.
    """
    pts = ctx["node_pts_mm"]
    path_set = set(path_node_idxs)
    seam = [pts[i]["mm"] for i in path_node_idxs]
    if len(seam) < 2:
        return False, "seam has < 2 nodes"

    def side_of(pt):
        """+1 right / -1 left of the seam polyline (by nearest seam segment)."""
        best_d = float("inf")
        best_sign = 0
        for k in range(len(seam) - 1):
            a = seam[k]
            b = seam[k + 1]
            dx, dy = b[0] - a[0], b[1] - a[1]
            L2 = dx * dx + dy * dy
            if L2 <= 0:
                continue
            t = ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / L2
            tc = max(0.0, min(1.0, t))
            fx, fy = a[0] + tc * dx, a[1] + tc * dy
            d = math.hypot(pt[0] - fx, pt[1] - fy)
            if d < best_d:
                best_d = d
                cross = dx * (pt[1] - a[1]) - dy * (pt[0] - a[0])
                best_sign = 1 if cross < 0 else -1  # cross<0 => right of a->b (y-up)
        return best_sign

    n = len(pts)
    left_nodes = []
    right_nodes = []
    for i in range(n):
        if i in path_set:
            continue
        s = side_of(pts[i]["mm"])
        (right_nodes if s >= 0 else left_nodes).append(i)

    if not left_nodes or not right_nodes:
        return False, "seam does not divide the holder (one side empty)"
    return True, "ok"


def _find_paths(ctx, poly_mm, x_min, x_max, max_results=8):
    """Enumerate candidate top->bottom node paths, cheapest first.

    Candidate nodes: welded nodes with mm-x in [x_min, x_max]. Build a directed
    layered search from every top-anchorable node downward via legal hops to a
    bottom-anchorable node. Dijkstra-style with cost = (hop_count, length) so the
    FEWEST cut nodes come first, then shortest. Returns a list of dicts sorted by
    the scorer, each with node index list + anchors.
    """
    pts = ctx["node_pts_mm"]
    x_center = (x_min + x_max) / 2.0  # only for the tie-break score

    # Candidate seam vertices = holder nodes WITH a disc (deg>=2 — a real cut
    # point) whose mm-x is in the fit band.
    cand = [i for i, nd in enumerate(pts)
            if nd["degree"] >= 2
            and x_min - 1e-9 <= nd["mm"][0] <= x_max + 1e-9]
    if not cand:
        return []

    # Precompute anchors.
    top_anchor = {}
    bot_anchor = {}
    for i in cand:
        ta = _anchor_ok(i, ctx, poly_mm, "top")
        if ta is not None:
            top_anchor[i] = ta
        ba = _anchor_ok(i, ctx, poly_mm, "bottom")
        if ba is not None:
            bot_anchor[i] = ba

    # Legal hop graph among candidates. FIX: a hop must be a REAL
    # EDGE of the panel_base arrangement (ctx["adj"]), not just any straight line
    # between two candidate nodes that happens to avoid crossing a DIFFERENT strip.
    # The prior version tested every (a, b) pair in `cand` via `_legal_hop` alone,
    # so a "legal" hop could run through OPEN CELL space with no real strip under
    # it — invisible to anyone standing at the cut (nothing hides the seam there),
    # and it can bisect a panel's interior instead of running along a boundary
    # between two panels (panel boundaries ARE the arrangement's edges). Requiring
    # `b in ctx["adj"][a]` forces every hop to coincide EXACTLY with a real strip's
    # centerline, so the seam always "hides behind" an existing rib/strip and can
    # only ever run along a panel-to-panel boundary, never through a panel's middle.
    # To keep the seam moving DOWNWARD (top y -> bottom y), only allow hops to a
    # strictly-lower node (smaller y), which also guarantees acyclicity + an
    # x-monotone-ish descent. Deterministic ordering.
    cand_sorted = sorted(cand, key=lambda i: (-pts[i]["mm"][1], pts[i]["mm"][0]))
    cand_set = set(cand)
    hop = {i: [] for i in cand}
    for a in cand:
        ya = pts[a]["mm"][1]
        for b in ctx["adj"][a]:            # REAL edge neighbors only (was: all cand)
            if b not in cand_set:
                continue                   # neighbor has no disc (degree-1 in the
                                           # subset) -- not a valid seam waypoint
            if pts[b]["mm"][1] >= ya - 1e-9:      # b must be strictly lower
                continue
            if _legal_hop(a, b, ctx):
                hop[a].append(b)

    # Dijkstra over states = node idx, from any top-anchored node to any
    # bottom-anchored node. Cost tuple (hops, length). We collect several distinct
    # cheapest full paths for the connectivity fallback.
    import heapq
    results = []
    seen_paths = set()

    # Seed the queue with each top-anchored candidate (path of length 1).
    # Entry: (hops, length, tiebreak_seq, node, path_tuple)
    heap = []
    seq = 0
    for i in sorted(top_anchor.keys(),
                    key=lambda i: (-pts[i]["mm"][1], pts[i]["mm"][0])):
        heap.append((1, 0.0, seq, i, (i,)))
        seq += 1
    heapq.heapify(heap)

    # Cap expansions so a pathological graph can't wedge (loud-ish upper bound).
    expansions = 0
    MAX_EXPANSIONS = 200000
    while heap and len(results) < max_results and expansions < MAX_EXPANSIONS:
        hops, length, _s, node, path = heapq.heappop(heap)
        expansions += 1
        # If node is bottom-anchorable AND path has >= 2 nodes, it's a candidate.
        if node in bot_anchor and len(path) >= 2:
            if path not in seen_paths:
                seen_paths.add(path)
                results.append(list(path))
                if len(results) >= max_results:
                    break
        for nb in hop[node]:
            if nb in path:
                continue
            seg = math.hypot(pts[nb]["mm"][0] - pts[node]["mm"][0],
                             pts[nb]["mm"][1] - pts[node]["mm"][1])
            heapq.heappush(heap, (hops + 1, length + seg, seq, nb, path + (nb,)))
            seq += 1

    # Attach anchors + a score to each candidate path.
    scored = []
    for path in results:
        node_xs = [pts[i]["mm"][0] for i in path]
        mean_x = sum(node_xs) / len(node_xs)
        length = 0.0
        for k in range(len(path) - 1):
            length += math.hypot(
                pts[path[k]]["mm"][0] - pts[path[k + 1]]["mm"][0],
                pts[path[k]]["mm"][1] - pts[path[k + 1]]["mm"][1])
        scored.append({
            "path": path,
            "top_anchor": top_anchor[path[0]],
            "bot_anchor": bot_anchor[path[-1]],
            "num_nodes": len(path),
            "length": length,
            "wander": abs(mean_x - x_center),
        })
    # Score: fewest cut nodes, then shortest total length, then least |mean_x-center|.
    scored.sort(key=lambda d: (d["num_nodes"], d["length"], d["wander"]))
    return scored


def find_seam_path(segments=None, weld_tol=trace_graph.WELD_TOL_SVG,
                   sheet_mm=SHEET_MM, bbox_svg=None, sign_wh_mm=DEFAULT_SIGN_WH_MM,
                   strip_width_mm=HOLDER_STRIP_WIDTH_MM, orig_ids=None,
                   x_min_mm=SEAM_X_MIN_MM, x_max_mm=SEAM_X_MAX_MM,
                   fit_margin_mm=FIT_MARGIN_MM):
    """Find the ONE jagged node-path seam. Returns a dict:

      {
        "path_svg":        [ (x,y), ... ]  seam node centers in SVG units,
        "path_mm":         [ (x,y), ... ]  same in mm (origin bottom-left, Y up),
        "cut_node_pts_mm": [ (x,y), ... ]  == path_mm (the discs the seam cuts),
        "entry_exit_mm":   ((tx,ty),(bx,by))  outline crossings (top, bottom),
        "path_full_mm":    [top_anchor, *path_mm, bot_anchor]  the split polyline,
        "score":           (num_nodes, length, wander),
        "num_cut_nodes":   int,
        "half_bbox_mm":    {"L": (w,h), "R": (w,h)},
      }

    Raises loudly (P0: no silent fallback) if no legal seam exists.
    """
    if segments is None:
        segments = te_sign_v3.GT_SEGMENTS_SVG
    if orig_ids is None:
        orig_ids = load_panel_base_orig_ids(len(segments))
    width_mm, height_mm = sign_wh_mm
    ctx = _build_context(segments, weld_tol, width_mm, height_mm, strip_width_mm,
                         orig_ids)
    poly_mm = outline.outline_polygon_mm(width_mm, height_mm)

    candidates = _find_paths(ctx, poly_mm, x_min_mm, x_max_mm)
    if not candidates:
        raise ValueError(
            "te_sign_v3_seams: no legal top->bottom node path found in the fit band "
            f"x in [{x_min_mm}, {x_max_mm}] mm (no strip-free hop chain)")

    pts = ctx["node_pts_mm"]
    for cand in candidates:
        path = cand["path"]
        ok, why = _lattice_stays_connected(path, ctx)
        if not ok:
            continue
        # Build the full split polyline: top anchor -> node centers -> bottom anchor.
        path_mm = [tuple(pts[i]["mm"]) for i in path]
        path_svg = [tuple(pts[i]["svg"]) for i in path]
        top_a = cand["top_anchor"]
        bot_a = cand["bot_anchor"]
        # Extend the anchors a hair beyond the outline so the polygon split
        # cleanly crosses both edges.
        top_ext = (top_a[0], top_a[1] + 1.0)
        bot_ext = (bot_a[0], bot_a[1] - 1.0)
        path_full = [top_ext] + path_mm + [bot_ext]

        # 5x10 fit of BOTH outline halves, with the fabrication safety margin.
        poly_L, poly_R = split_polygon_by_polyline(poly_mm, path_full)
        bxL = _polygon_bbox(poly_L)
        bxR = _polygon_bbox(poly_R)
        wL, hL = bxL[2] - bxL[0], bxL[3] - bxL[1]
        wR, hR = bxR[2] - bxR[0], bxR[3] - bxR[1]
        margined = (sheet_mm[0] - fit_margin_mm, sheet_mm[1] - fit_margin_mm)
        if not (_fits_sheet(wL, hL, margined) and _fits_sheet(wR, hR, margined)):
            continue

        return {
            "path_svg": path_svg,
            "path_mm": path_mm,
            "cut_node_pts_mm": path_mm,
            "entry_exit_mm": (top_a, bot_a),
            "path_full_mm": path_full,
            "score": (cand["num_nodes"], round(cand["length"], 4),
                      round(cand["wander"], 4)),
            "num_cut_nodes": len(path_mm),
            "half_bbox_mm": {"L": (round(wL, 3), round(hL, 3)),
                             "R": (round(wR, 3), round(hR, 3))},
            "half_area_mm2": {"L": round(_poly_area(poly_L), 3),
                              "R": round(_poly_area(poly_R), 3)},
            "half_fit_margin_mm": {
                "L": round(min(sheet_mm[0] - wL, sheet_mm[1] - hL), 3),
                "R": round(min(sheet_mm[0] - wR, sheet_mm[1] - hR), 3)},
            "poly_L_mm": [[round(x, 3), round(y, 3)] for x, y in poly_L],
            "poly_R_mm": [[round(x, 3), round(y, 3)] for x, y in poly_R],
        }

    raise ValueError(
        "te_sign_v3_seams: candidate seam paths exist but none satisfies BOTH the "
        "lattice-connectivity and 5x10-fit constraints")


def _point_outside_outline(pt, poly_mm):
    return not strokes.point_in_polygon(pt, poly_mm)


def _extend_end_outward(near_pt, end_pt, poly_mm, sign_wh_mm):
    """Ensure the seam path clears the outline at one end so the polygon split finds
    a clean boundary crossing on the FIRST/LAST seam segment (split_polygon_by_polyline
    looks at path[0..1] and path[-1..-2]).

    `end_pt` is the terminal seam node; `near_pt` is the neighbour one step in.
    The designer's custom seam already places its start/end anchor nodes slightly
    OUTSIDE the silhouette (JSON `seam.start_anchor_mm`/`end_anchor_mm`), so when
    end_pt is already exterior we use it as-is — the end_pt -> near_pt segment
    already crosses the outline. Only when end_pt is still interior do we march it
    outward along the (near_pt -> end_pt) direction past the silhouette (mirrors the
    jagged path's "extend a hair beyond the outline so the split cleanly crosses").

    Returns the (possibly extended) exterior end point. Raises loudly (P0) on a
    degenerate zero-length end segment or if the extension fails to clear the
    outline. Deterministic."""
    if _point_outside_outline(end_pt, poly_mm):
        return end_pt
    dx, dy = end_pt[0] - near_pt[0], end_pt[1] - near_pt[1]
    L = math.hypot(dx, dy)
    if L <= 1e-9:
        raise ValueError(
            "te_sign_v3_seams: custom seam has a zero-length end segment; cannot "
            "extend it across the outline")
    ux, uy = dx / L, dy / L
    # A step larger than the whole sign diagonal guarantees we clear the silhouette
    # regardless of the end segment's angle.
    reach = math.hypot(sign_wh_mm[0], sign_wh_mm[1]) + 100.0
    ext = (end_pt[0] + ux * reach, end_pt[1] + uy * reach)
    if not _point_outside_outline(ext, poly_mm):
        raise ValueError(
            "te_sign_v3_seams: custom seam end extension did not clear the outline "
            f"(ext={ext}); end segment direction is degenerate for this silhouette")
    return ext


def find_custom_seam_path(sign_wh_mm=DEFAULT_SIGN_WH_MM, path=None):
    """Build the manually-chosen CUSTOM seam (JSON `seam.nodes_mm`) as a full
    top->bottom split polyline in the MODEL's mm space, and split the silhouette.

    Coordinate mapping (THE risk): the JSON nodes are in the sign mm space at the
    JSON's GT size (`gt.width_mm` x `gt.height_mm`). The model silhouette spans
    (0,0)..(width_mm, height_mm) via te_sign_v3_outline (anisotropic sx/sy from the SVG
    bbox). We map each JSON node by the ratio of the two GT sizes:
        x_model = x_json * (width_mm  / json_gt_w)
        y_model = y_json * (height_mm / json_gt_h)
    This is the SAME direct-consumption contract te_sign_v3_back_panel uses for the
    other JSON *_mm arrays (identity when model GT == JSON GT, the default), and it
    keeps the seam on the silhouette if the sign is scaled.

    Then we extend the two END nodes outward past the outline (reusing the jagged
    path's "extend a hair beyond the outline so the split cleanly crosses" idea) and
    reuse split_polygon_by_polyline + its entry/exit crossing logic. Returns the
    same dict shape as find_seam_path. Raises loudly (P0) on missing/short seam or a
    degenerate split."""
    width_mm, height_mm = sign_wh_mm
    loaded = load_custom_seam(path)
    json_nodes = loaded["nodes_mm"]
    jw, jh = loaded["json_gt_mm"]
    sx = float(width_mm) / jw
    sy = float(height_mm) / jh
    nodes_model = [(x * sx, y * sy) for (x, y) in json_nodes]

    poly_mm = outline.outline_polygon_mm(width_mm, height_mm)

    # Ensure both ends clear the silhouette so the polyline fully crosses it
    # (split_polygon_by_polyline reads path[0..1] and path[-1..-2]). The designer's
    # end anchors are already exterior, so extension is usually a no-op; only prepend
    # /append an extra exterior point when the end node is still interior (avoids a
    # zero-length first/last segment from duplicating an already-exterior node).
    start_ext = _extend_end_outward(nodes_model[1], nodes_model[0], poly_mm, sign_wh_mm)
    end_ext = _extend_end_outward(nodes_model[-2], nodes_model[-1], poly_mm, sign_wh_mm)
    path_full = list(nodes_model)
    if start_ext != nodes_model[0]:
        path_full = [start_ext] + path_full
    if end_ext != nodes_model[-1]:
        path_full = path_full + [end_ext]

    poly_L, poly_R = split_polygon_by_polyline(poly_mm, path_full)
    if len(poly_L) < 3 or len(poly_R) < 3:
        raise ValueError(
            "te_sign_v3_seams: custom seam split is degenerate "
            f"(halves have {len(poly_L)} / {len(poly_R)} vertices)")
    aL = _poly_area(poly_L)
    aR = _poly_area(poly_R)
    a_full = _poly_area(poly_mm)
    if aL <= 1e-6 or aR <= 1e-6:
        raise ValueError(
            f"te_sign_v3_seams: custom seam split produced an empty half "
            f"(areas {aL:.3f} / {aR:.3f} mm^2)")
    # The two halves must partition the silhouette: their areas sum to the whole
    # (loud self-check, mirrors the jagged path's implicit fit check).
    if abs((aL + aR) - a_full) > max(1.0, 1e-4 * a_full):
        raise ValueError(
            f"te_sign_v3_seams: custom seam halves do not partition the outline "
            f"(A+B={aL + aR:.3f} vs outline {a_full:.3f} mm^2)")

    # Entry/exit outline crossings: the first-segment and last-segment crossings,
    # exactly as split_polygon_by_polyline finds them (reuse _seg_seg_point).
    def _first_crossing(p, q):
        n = len(poly_mm)
        for i in range(n):
            a = poly_mm[i]
            b = poly_mm[(i + 1) % n]
            hit = _seg_seg_point(p, q, a, b)
            if hit is not None:
                return hit
        return None

    entry = _first_crossing(path_full[0], path_full[1])
    exit_ = _first_crossing(path_full[-1], path_full[-2])
    if entry is None or exit_ is None:
        raise ValueError(
            "te_sign_v3_seams: custom seam does not cross the outline at both ends")

    bxL = _polygon_bbox(poly_L)
    bxR = _polygon_bbox(poly_R)
    wL, hL = bxL[2] - bxL[0], bxL[3] - bxL[1]
    wR, hR = bxR[2] - bxR[0], bxR[3] - bxR[1]
    # The cut nodes the seam passes through == the interior JSON nodes (the discs
    # the physical seam severs). The extended ends are outside the silhouette.
    return {
        "path_svg": None,                 # custom seam has no SVG-space source
        "path_mm": nodes_model,
        "cut_node_pts_mm": nodes_model,
        "entry_exit_mm": (entry, exit_),
        "path_full_mm": path_full,
        "score": None,
        "num_cut_nodes": len(nodes_model),
        "half_bbox_mm": {"L": (round(wL, 3), round(hL, 3)),
                         "R": (round(wR, 3), round(hR, 3))},
        "half_area_mm2": {"L": round(aL, 3), "R": round(aR, 3)},
        "half_fit_margin_mm": {
            "L": round(min(SHEET_MM[0] - wL, SHEET_MM[1] - hL), 3),
            "R": round(min(SHEET_MM[0] - wR, SHEET_MM[1] - hR), 3)},
        "poly_L_mm": [[round(x, 3), round(y, 3)] for x, y in poly_L],
        "poly_R_mm": [[round(x, 3), round(y, 3)] for x, y in poly_R],
    }


# --------------------------------------------------------------------------- #
#  ONE GLOBAL SEAM MODE — the single source every split layer consumes
# --------------------------------------------------------------------------- #
# Rule: the seam is a SINGLE GLOBAL 3-WAY CHOICE that reshapes the whole
# fixture. `get_seam_polyline(mode, ...)` returns ONE mm polyline (+ the two outline
# halves it produces) for the chosen mode, so the back panel, the panels_base holder,
# and the top design all split along the SAME line. Exactly one seam per fixture.
SEAM_MODES = ("custom", "jagged", "vertical", "horizontal")


def get_seam_polyline(mode, sign_wh_mm=DEFAULT_SIGN_WH_MM, bbox_svg=None,
                      segments=None, weld_tol=trace_graph.WELD_TOL_SVG,
                      strip_width_mm=HOLDER_STRIP_WIDTH_MM, orig_ids=None,
                      sheet_mm=SHEET_MM, fit_margin_mm=FIT_MARGIN_MM):
    """The ONE seam polyline for the chosen global `mode` — the single source all
    three split layers (back panel, panels_base holder, top design) consume so the
    fixture always has exactly one seam line.

    `mode` (one of SEAM_MODES):
      - "custom": the manually-chosen seam from the designer JSON (`seam.nodes_mm`),
        mapped into the model mm space and extended past the outline so it fully
        crosses the silhouette (find_custom_seam_path). This is the DEFAULT seam.
      - "horizontal": a 2-point straight line at y = height/2, spanning x from just
        below the outline min-x to just above its max-x (so it fully crosses the
        silhouette top->bottom halves).
      - "vertical": a 2-point straight line at x = width/2, spanning y from just
        below the outline min-y to just above its max-y (left/right halves).
      - "jagged": the auto-solved welded node-path seam (find_seam_path).

    Returns a CONSISTENT dict for every mode:
      {
        "mode":            the mode string,
        "polyline_mm":     [(x,y), ...]  the seam polyline (2 pts for straight
                           modes; the full top-anchor..nodes..bottom-anchor path
                           for jagged) — this is the split input for ALL layers,
        "path_full_mm":    == polyline_mm  (alias the components already read),
        "cut_nodes_mm":    [(x,y), ...]  the holder node discs the seam cuts
                           (jagged only; [] for straight modes — no discs to splice),
        "entry_exit_mm":   ((x0,y0),(x1,y1))  the two outline crossings,
        "poly_A_mm":       [[x,y], ...]  outline half A (contains the lower-left-most
                           silhouette point — deterministic),
        "poly_B_mm":       [[x,y], ...]  outline half B,
        "half_bbox_mm":    {"A": (w,h), "B": (w,h)},
        "half_area_mm2":   {"A": area, "B": area},
        "half_fit_margin_mm": {"A": mm, "B": mm}  min(sheet-w-side) slack per half,
        "halves_fit_5x10": bool  BOTH halves fit the 5x10 sheet (no fab margin —
                           raw geometric fit; the jagged scorer already enforces
                           the 150 mm fab margin internally),
        "num_cut_nodes":   int,
      }

    Deterministic (no random/Date). Pure geometry (no adsk/shapely). Raises loudly
    on an unknown mode or a degenerate split (P0: no silent fallback).
    """
    if mode not in SEAM_MODES:
        raise ValueError(
            f"te_sign_v3_seams.get_seam_polyline: unknown mode {mode!r}; "
            f"expected one of {SEAM_MODES}")
    width_mm, height_mm = sign_wh_mm

    if mode in ("jagged", "custom"):
        if mode == "jagged":
            res = find_seam_path(
                segments=segments, weld_tol=weld_tol, sheet_mm=sheet_mm,
                bbox_svg=bbox_svg, sign_wh_mm=sign_wh_mm,
                strip_width_mm=strip_width_mm, orig_ids=orig_ids,
                fit_margin_mm=fit_margin_mm)
        else:  # custom
            res = find_custom_seam_path(sign_wh_mm=sign_wh_mm)
        polyline = [tuple(p) for p in res["path_full_mm"]]
        cut_nodes = [tuple(p) for p in res["cut_node_pts_mm"]]
        entry_exit = res["entry_exit_mm"]
        poly1 = [(float(x), float(y)) for x, y in res["poly_L_mm"]]
        poly2 = [(float(x), float(y)) for x, y in res["poly_R_mm"]]
    else:
        # Straight seam: a 2-point line fully crossing the silhouette. Build it from
        # the outline bbox so it derives from the SAME GT size every layer uses.
        poly_mm = outline.outline_polygon_mm(width_mm, height_mm)
        x0, y0, x1, y1 = _polygon_bbox(poly_mm)
        if mode == "horizontal":
            yc = (y0 + y1) / 2.0
            # Span x from below min to above max so the line crosses both side edges.
            polyline = [(x0 - 10.0, yc), (x1 + 10.0, yc)]
        else:  # vertical
            xc = (x0 + x1) / 2.0
            polyline = [(xc, y1 + 10.0), (xc, y0 - 10.0)]
        cut_nodes = []
        poly1, poly2 = _split_polygon_by_straight_line(poly_mm, polyline)
        entry_exit = _straight_entry_exit(poly_mm, polyline)

    # Deterministic A/B assignment: A = the half containing the lower-left-most
    # silhouette point (smallest (x, then y)); B = the other. Independent of mode /
    # of split_polygon_by_polyline's internal L/R-by-mean-x (which is degenerate for
    # a horizontal seam where both halves share the same mean x).
    def _lower_left_key(poly):
        return min((round(px, 6), round(py, 6)) for px, py in poly)

    if _lower_left_key(poly1) <= _lower_left_key(poly2):
        poly_A, poly_B = poly1, poly2
    else:
        poly_A, poly_B = poly2, poly1

    bxA = _polygon_bbox(poly_A)
    bxB = _polygon_bbox(poly_B)
    wA, hA = bxA[2] - bxA[0], bxA[3] - bxA[1]
    wB, hB = bxB[2] - bxB[0], bxB[3] - bxB[1]
    fit_A = _fits_sheet(wA, hA, sheet_mm)
    fit_B = _fits_sheet(wB, hB, sheet_mm)

    return {
        "mode": mode,
        "polyline_mm": polyline,
        "path_full_mm": polyline,
        "cut_nodes_mm": cut_nodes,
        "cut_node_pts_mm": cut_nodes,           # alias (components read this key)
        "entry_exit_mm": entry_exit,
        "poly_A_mm": [[round(x, 3), round(y, 3)] for x, y in poly_A],
        "poly_B_mm": [[round(x, 3), round(y, 3)] for x, y in poly_B],
        "half_bbox_mm": {"A": (round(wA, 3), round(hA, 3)),
                         "B": (round(wB, 3), round(hB, 3))},
        "half_area_mm2": {"A": round(_poly_area(poly_A), 3),
                          "B": round(_poly_area(poly_B), 3)},
        "half_fit_margin_mm": {
            "A": round(min(sheet_mm[0] - wA, sheet_mm[1] - hA), 3),
            "B": round(min(sheet_mm[0] - wB, sheet_mm[1] - hB), 3)},
        "halves_fit_5x10": bool(fit_A and fit_B),
        "num_cut_nodes": len(cut_nodes),
    }


def _straight_entry_exit(poly_mm, polyline):
    """The two outline crossings of a straight 2-point seam line, ordered
    (first-segment crossing, last-segment crossing) — matches how the jagged path
    reports entry_exit_mm. Raises if the line does not cross the outline twice."""
    p0, p1 = polyline[0], polyline[1]
    hits = []
    n = len(poly_mm)
    for i in range(n):
        a = poly_mm[i]
        b = poly_mm[(i + 1) % n]
        pt = _seg_seg_point(p0, p1, a, b)
        if pt is not None:
            hits.append(pt)
    # Deduplicate near-identical crossings (a line grazing a shared vertex).
    uniq = []
    for pt in hits:
        if not any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < 1e-6 for q in uniq):
            uniq.append(pt)
    if len(uniq) < 2:
        raise ValueError(
            f"te_sign_v3_seams: straight seam does not cross the outline twice "
            f"(found {len(uniq)} crossing(s))")
    # Order the two extreme crossings along the seam direction (parametric t).
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    L2 = dx * dx + dy * dy or 1.0
    uniq.sort(key=lambda pt: ((pt[0] - p0[0]) * dx + (pt[1] - p0[1]) * dy) / L2)
    return (uniq[0], uniq[-1])


def _split_polygon_by_straight_line(outline_poly_mm, polyline):
    """Split a simple polygon by an infinite-ish STRAIGHT seam line (2-point
    polyline, endpoints outside the polygon) that crosses the boundary EXACTLY
    twice. Robust for the horizontal/vertical center seams (verified: the TE
    silhouette is crossed exactly twice by either center line).

    Walk the boundary; insert the two crossing points as new vertices on the edges
    they hit; the boundary is then partitioned into two arcs between the crossings,
    and each half = one arc + the straight seam chord between the crossings. Returns
    (poly1, poly2). Raises loudly if the line does not cross exactly twice (P0: no
    silent fallback — a >2-crossing case needs the general polyline split, not this).
    """
    poly = [tuple(p) for p in outline_poly_mm]
    n = len(poly)
    p0, p1 = tuple(polyline[0]), tuple(polyline[-1])

    # Find each edge's crossing (at most one per edge for a straight line through a
    # simple polygon): record (edge_index, along-edge t, point).
    crossings = []
    for i in range(n):
        a = poly[i]
        b = poly[(i + 1) % n]
        pt = _seg_seg_point(p0, p1, a, b)
        if pt is None:
            continue
        seg_dx, seg_dy = b[0] - a[0], b[1] - a[1]
        L2 = seg_dx * seg_dx + seg_dy * seg_dy or 1.0
        t = ((pt[0] - a[0]) * seg_dx + (pt[1] - a[1]) * seg_dy) / L2
        crossings.append((i, max(0.0, min(1.0, t)), pt))

    # Deduplicate crossings that coincide (a line grazing a shared vertex).
    uniq = []
    for c in crossings:
        if not any(math.hypot(c[2][0] - u[2][0], c[2][1] - u[2][1]) < 1e-6
                   for u in uniq):
            uniq.append(c)
    if len(uniq) != 2:
        raise ValueError(
            f"te_sign_v3_seams: straight seam crosses the outline {len(uniq)} time(s), "
            f"expected exactly 2 (use the jagged polyline split for a >2-crossing "
            f"silhouette)")

    (e0, t0, pt0), (e1, t1, pt1) = uniq
    # Order so (e0,t0) precedes (e1,t1) in boundary order.
    if (e0, t0) > (e1, t1):
        (e0, t0, pt0), (e1, t1, pt1) = (e1, t1, pt1), (e0, t0, pt0)

    # Build the augmented boundary: original vertices with pt0 inserted right after
    # vertex e0 and pt1 right after vertex e1. Then the two halves are the boundary
    # arc pt0..pt1 (through the vertices between e0 and e1) and the arc pt1..pt0.
    #
    # Arc A (pt0 -> pt1, forward): vertices with index in (e0, e1].
    arcA = [pt0]
    j = (e0 + 1) % n
    while True:
        arcA.append(poly[j])
        if j == e1:
            break
        j = (j + 1) % n
    arcA.append(pt1)

    # Arc B (pt1 -> pt0, forward, wrapping): vertices with index in (e1, e0].
    arcB = [pt1]
    j = (e1 + 1) % n
    while True:
        arcB.append(poly[j])
        if j == e0:
            break
        j = (j + 1) % n
    arcB.append(pt0)

    poly1 = _dedupe_polygon(arcA)
    poly2 = _dedupe_polygon(arcB)
    return poly1, poly2


# --------------------------------------------------------------------------- #
#  Polygon split by a top->bottom polyline
# --------------------------------------------------------------------------- #
def split_polygon_by_polyline(outline_poly_mm, path_mm):
    """Split a simple polygon by a polyline that enters through the TOP edge and
    exits through the BOTTOM edge (endpoints strictly outside / on the boundary).

    The seam is x-monotone-ish top->bottom, so we exploit that: walk the outline
    boundary, and at the two edges the polyline crosses, stitch in the polyline
    (forward for one half, reversed for the other). Returns (poly_L, poly_R) with
    poly_L the LEFT (smaller-x) piece and poly_R the RIGHT piece.

    Robust generic implementation: find where the polyline's first and last
    segments cross the outline boundary, cut the outline at those two points, and
    form the two halves by joining each outline arc with the interior polyline.
    """
    poly = [tuple(p) for p in outline_poly_mm]
    n = len(poly)
    path = [tuple(p) for p in path_mm]

    # Find the outline edge crossed by the FIRST path segment (entry) and by the
    # LAST path segment (exit). Record (edge_index, crossing_point, path_end).
    def edge_crossing(p, q):
        for i in range(n):
            a = poly[i]
            b = poly[(i + 1) % n]
            hit = _seg_seg_point(p, q, a, b)
            if hit is not None:
                return i, hit
        return None

    entry = edge_crossing(path[0], path[1])
    exit_ = edge_crossing(path[-1], path[-2])
    if entry is None or exit_ is None:
        raise ValueError("split_polygon_by_polyline: path does not cross the outline "
                         "at both ends")
    e_idx, e_pt = entry
    x_idx, x_pt = exit_

    # Interior polyline points = crossing_in -> (node centers strictly inside) ->
    # crossing_out. Keep only path vertices strictly inside the polygon.
    interior = [p for p in path if strokes.point_in_polygon(p, poly)]
    chain = [e_pt] + interior + [x_pt]

    # Walk the outline from just AFTER the entry edge's crossing, around to the
    # exit edge's crossing -> arc A; the complement -> arc B.
    def outline_arc(start_edge, start_pt, end_edge, end_pt):
        """Vertices of poly from crossing on start_edge, along increasing index,
        to crossing on end_edge (inclusive of the two crossing points)."""
        arc = [start_pt]
        i = start_edge
        guard = 0
        while guard <= n + 1:
            guard += 1
            nxt_vertex = poly[(i + 1) % n]
            if i == end_edge:
                arc.append(end_pt)
                break
            arc.append(nxt_vertex)
            i = (i + 1) % n
        return arc

    arcA = outline_arc(e_idx, e_pt, x_idx, x_pt)      # entry -> ... -> exit (fwd)
    arcB = outline_arc(x_idx, x_pt, e_idx, e_pt)      # exit -> ... -> entry (fwd)

    # Half 1 = arcA + reversed(chain interior) ; Half 2 = arcB + chain interior.
    # chain goes entry->exit; arcA ends at exit, so append reversed(chain) minus
    # duplicated endpoints.
    chain_mid = chain[1:-1]                            # strictly-interior points
    half1 = arcA + list(reversed(chain_mid))
    half2 = arcB + list(chain_mid)

    half1 = _dedupe_polygon(half1)
    half2 = _dedupe_polygon(half2)

    # Assign L/R by mean x.
    mx1 = sum(p[0] for p in half1) / len(half1)
    mx2 = sum(p[0] for p in half2) / len(half2)
    if mx1 <= mx2:
        return half1, half2
    return half2, half1


def _seg_seg_point(p1, p2, p3, p4, eps=1e-9):
    """Intersection point of segments p1-p2 and p3-p4, or None."""
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-15:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = ((x1 - x3) * (y1 - y2) - (y1 - y3) * (x1 - x2)) / den
    if -eps <= t <= 1.0 + eps and -eps <= u <= 1.0 + eps:
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    return None


def _dedupe_polygon(poly, eps=1e-6):
    """Drop consecutive duplicate vertices (and a duplicated closing vertex)."""
    out = []
    for p in poly:
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > eps:
            out.append(p)
    if len(out) >= 2 and math.hypot(
            out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= eps:
        out.pop()
    return out
