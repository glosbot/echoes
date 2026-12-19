"""
TE Sign v3 — LAYERED WALL 2D params + board cut math (PURE, CNC-side).

Single source of truth for the geometry of the v3 layered outer wall:

  * `layer_specs(n, ...)` — the per-layer params (kind seat/lip, band width, whether
    a seam ribbon is present). Layers 1..n-1 are SEAT layers (a full-thickness wall
    RING plus the one-sided seam RIBBON); layer n is the OUTER LIP ring only (no
    ribbon) so the panels_base drops flush onto layer n-1's top (the emergent
    groove — see te_sign_v3_stack). The Fusion-native outer_wall component builds
    the actual footprints from these specs + the pure offset helpers below.
  * `offset_polygon_inward(polygon, dist)` — pure mitred inward polygon offset
    (the ring inner loop / centerline loop / cavity inset).
  * `seam_ribbon_polygon_mm(seam, toward)` — the one-sided half-thickness seam
    ribbon as a closed vertex list (outer_wall extrudes it).
  * `layer_boards(footprint, breaks)` — the per-board mitred cut list for a ring
    footprint (MOVED here from te_sign_v3_build_book.wall_board_cut_list, which is
    now the single source; the build book imports this). Sliver guard via
    `min_board_length_mm`.
  * `groove_band_centerline(...)` — the per-half wall-ring CENTERLINE polyline
    (mid-thickness), which T3 fastener placement rides along.

PURE Python — NO external geometry libraries, so this module imports inside Fusion's
embedded interpreter (which ships no such libs). All 2D offset / split / classify
math is done here + in te_sign_v3_seams / te_sign_v3_outline (one shared seam +
outline source). Deterministic; loud on any degenerate result (P0: no silent
fallback). z is out of scope here — this is 2D only; te_sign_v3_stack owns the
z-stack.
"""
import math

import te_sign_v3_outline as outline
import te_sign_v3_seams as seams
import te_sign_v3_stack as stack


# Sliver guard: a physical wall board shorter than this (mm) is a fabrication
# hazard (can't be safely held / clamped on the saw). Loud reject.
MIN_BOARD_LENGTH_MM = 60.0

# The seam wall (one half's ribbon) thickness — half of the 2x6, single source.
SEAM_WALL_THICKNESS_MM = stack.SEAM_WALL_THICKNESS_MM      # 19.05

# Emergent-groove width (in-plane) of the layered wall (single source).
# groove = pb_border 20.0 + pb_fit 0.5. The LIP band = wall_thk - groove_w = 17.6 mm.
DEFAULT_GROOVE_WIDTH_MM = 20.5


# --------------------------------------------------------------------------- #
#  Pure polygon helpers
# --------------------------------------------------------------------------- #
def _signed_area(poly):
    """Shoelace signed area (positive == CCW)."""
    s = 0.0
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        s += ax * by - bx * ay
    return s / 2.0


def _seg_seg_point(p1, p2, p3, p4, eps=1e-9):
    """Intersection point of segments p1-p2 and p3-p4, or None (parallel / no
    overlap). Same math as te_sign_v3_seams._seg_seg_point (kept local so this
    module is self-contained pure geometry)."""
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


def offset_polygon_inward(polygon_mm, dist_mm):
    """Closed-loop MITRED inward offset of a simple polygon.

    Every vertex is offset toward the polygon interior by `dist_mm` measured
    PERPENDICULAR to BOTH incident edges (the miter apex), wrapping around so the
    loop closes. Same miter math as te_sign_v3_seams.offset_polyline_one_side, but
    closed (every vertex has a previous AND next edge — no free endpoints).

    The interior side is picked from the polygon's own orientation: for a CCW
    polygon (outline_polygon_mm normalizes to CCW) the interior lies to the LEFT of
    each directed edge, so the inward normal is the edge's left-normal (-dy, dx)/L.

    Raises loudly (P0: no silent fallback) on: < 3 points, non-positive dist, a
    zero-length edge, a miter blow-up (near-180 reversal), or a result that did not
    shrink (non-positive / non-decreasing area — the offset consumed / everted the
    silhouette). Returns a list of (x, y) mm (de-closed, same winding as input).
    """
    pts = [(float(x), float(y)) for (x, y) in polygon_mm]
    if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0],
                                    pts[0][1] - pts[-1][1]) <= 1e-9:
        pts = pts[:-1]                      # de-close if the caller closed the loop
    n = len(pts)
    if n < 3:
        raise ValueError(
            f"offset_polygon_inward: need >= 3 points, got {n}")
    if dist_mm <= 0.0:
        raise ValueError(
            f"offset_polygon_inward: dist must be > 0, got {dist_mm} mm")

    area = _signed_area(pts)
    if abs(area) < 1e-9:
        raise ValueError("offset_polygon_inward: degenerate (zero-area) polygon")
    # inward = left-normal for CCW (area>0), right-normal for CW (area<0).
    side = 1.0 if area > 0.0 else -1.0

    # Per-edge unit LEFT-normal (rotate edge direction +90 deg: (-dy, dx)).
    normals = []
    for i in range(n):
        dx = pts[(i + 1) % n][0] - pts[i][0]
        dy = pts[(i + 1) % n][1] - pts[i][1]
        L = math.hypot(dx, dy)
        if L <= 1e-9:
            raise ValueError(
                f"offset_polygon_inward: zero-length edge at index {i}")
        normals.append((-dy / L, dx / L))

    out = []
    for i in range(n):
        n_prev = normals[(i - 1) % n]       # edge into vertex i
        n_next = normals[i]                 # edge out of vertex i
        bvx, bvy = n_prev[0] + n_next[0], n_prev[1] + n_next[1]
        blen = math.hypot(bvx, bvy)
        if blen <= 1e-9:
            raise ValueError(
                f"offset_polygon_inward: 180-degree reversal at vertex {i}; "
                f"cannot mitre a spike")
        bvx, bvy = bvx / blen, bvy / blen
        cos_half = bvx * n_next[0] + bvy * n_next[1]
        if cos_half < 1e-3:
            raise ValueError(
                f"offset_polygon_inward: miter blow-up at vertex {i} "
                f"(near-reversal, cos_half={cos_half:.4f})")
        nx, ny = bvx / cos_half, bvy / cos_half
        out.append((pts[i][0] + side * dist_mm * nx,
                    pts[i][1] + side * dist_mm * ny))

    # An inward offset must PRESERVE each edge's direction — if any offset edge
    # runs opposite its source edge, the offset over-shot the local inradius and
    # everted that corner (a shoelace-sign check alone MISSES this: an everted
    # convex ring keeps a positive signed area). Loud (P0: no silent fallback).
    for i in range(n):
        ox = out[(i + 1) % n][0] - out[i][0]
        oy = out[(i + 1) % n][1] - out[i][1]
        sx = pts[(i + 1) % n][0] - pts[i][0]
        sy = pts[(i + 1) % n][1] - pts[i][1]
        if ox * sx + oy * sy <= 0.0:
            raise ValueError(
                f"offset_polygon_inward: inward offset {dist_mm} mm everted edge "
                f"{i} (offset exceeds the local inradius); offset too large")

    new_area = _signed_area(out)
    # An inward offset must SHRINK the polygon (same sign, smaller magnitude).
    if new_area * area <= 0.0:
        raise ValueError(
            f"offset_polygon_inward: inward offset {dist_mm} mm everted the "
            f"silhouette (area {area:.3f} -> {new_area:.3f} mm^2); offset too large")
    if abs(new_area) >= abs(area):
        raise ValueError(
            f"offset_polygon_inward: inward offset {dist_mm} mm did not shrink the "
            f"silhouette (area |{area:.3f}| -> |{new_area:.3f}| mm^2)")
    return out


def _contiguous_edge_runs(sorted_ks, n):
    """Group sorted outline-edge indices [0..n-1] into CONTIGUOUS runs around the
    loop (mod n). Returns a list of runs, each an ordered list of consecutive edge
    indices; a run may wrap the origin (e.g. [.., n-1, 0, 1]). A single run covering
    the whole loop stays one run."""
    if not sorted_ks:
        return []
    ks = sorted(set(sorted_ks))
    runs = []
    cur = [ks[0]]
    for k in ks[1:]:
        if k == cur[-1] + 1:
            cur.append(k)
        else:
            runs.append(cur)
            cur = [k]
    runs.append(cur)
    # wrap-merge: last run ends at n-1 AND first starts at 0 -> they are one run
    # across the origin (unless it's already the whole loop as a single run).
    if len(runs) >= 2 and runs[-1][-1] == n - 1 and runs[0][0] == 0:
        runs = [runs[-1] + runs[0]] + runs[1:-1]
    return runs


def _dclose(poly):
    """De-closed float vertex list of a polygon (drop a duplicated closing point)."""
    V = [(float(x), float(y)) for (x, y) in poly]
    if len(V) >= 2 and math.hypot(V[0][0] - V[-1][0], V[0][1] - V[-1][1]) <= 1e-9:
        V = V[:-1]
    return V


def _match_edge_index(V, e0, e1, tol_mm):
    """The outline EDGE index k (edge k = V[k]->V[k+1]) whose two endpoints equal
    {e0, e1} (order-independent). Loud (P0) if either endpoint is not an outline
    vertex or the two are not adjacent."""
    n = len(V)

    def vidx(pt):
        best, bd = None, float("inf")
        for i, v in enumerate(V):
            d = math.hypot(pt[0] - v[0], pt[1] - v[1])
            if d < bd:
                bd, best = d, i
        if bd > tol_mm:
            raise ValueError(
                f"wall board endpoint {pt} is {bd:.3f} mm from any outline vertex "
                f"(> {tol_mm} mm) — not on the outline")
        return best

    i0, i1 = vidx(e0), vidx(e1)
    if (i1 - i0) % n == 1:
        return i0
    if (i0 - i1) % n == 1:
        return i1
    raise ValueError(
        f"wall board endpoints map to non-adjacent outline vertices {i0},{i1}")


def piece_strip_polygon_mm(outline_poly, edge_indices, band_width_mm):
    """The closed 2D strip FOOTPRINT of ONE contiguous run of outline edges.

    `edge_indices` are consecutive outline-edge indices (edge k = V[k]->V[k+1]),
    possibly wrapping the origin. With `off = offset_polygon_inward(outline, band)`,
    the strip is ``V[i..j+1] + reversed(off[i..j+1])``. Because adjacent runs share
    the SAME `off` vertices at their boundary, all runs at one band width tile the
    ring exactly (no overlap, no gap, no booleans)."""
    V = _dclose(outline_poly)
    n = len(V)
    run = list(edge_indices)
    if not run:
        raise ValueError("piece_strip_polygon_mm: empty edge_indices")
    for a, b in zip(run, run[1:]):
        if (b - a) % n != 1:
            raise ValueError(
                f"piece_strip_polygon_mm: edge_indices not a single consecutive "
                f"run (mod {n}): {run}")
    off = offset_polygon_inward(V, band_width_mm)
    vspan = [(run[0] + t) % n for t in range(len(run) + 1)]
    outer = [V[i] for i in vspan]
    inner = [off[i] for i in vspan]
    return outer + inner[::-1]


def piece_centerline_mm(outline_poly, edge_indices, wall_thk_mm):
    """The mid-thickness CENTERLINE polyline (open, not closed) of a silhouette
    piece — the run's outline vertices offset inward by wall_thk/2. W3 dowel
    placement and boss/fastener classification ride this line."""
    V = _dclose(outline_poly)
    n = len(V)
    run = list(edge_indices)
    off = offset_polygon_inward(V, wall_thk_mm / 2.0)
    vspan = [(run[0] + t) % n for t in range(len(run) + 1)]
    return [off[i] for i in vspan]


def piece_centerline_at_inset_mm(outline_poly, edge_indices, inset_mm):
    """The dowel rides this line — an explicit inset from the outer edge so it lands
    inside the LIP band and passes through every layer.

    Identical to `piece_centerline_mm` but offsets the run's outline vertices inward
    by `inset_mm` DIRECTLY (not `/2`). The dowel axis sits at the LIP centerline
    (inset = lip_w/2) so a single dowel registers all wall layers incl. the top lip
    layer (which lacks the groove region the wall_thk/2 centerline would land in)."""
    V = _dclose(outline_poly)
    n = len(V)
    run = list(edge_indices)
    off = offset_polygon_inward(V, float(inset_mm))
    vspan = [(run[0] + t) % n for t in range(len(run) + 1)]
    return [off[i] for i in vspan]


def point_in_piece(pt, strip_polygon_mm):
    """True if `pt` lies inside a piece's strip footprint (classify fastener / boss
    axes to pieces). Thin wrapper over te_sign_v3_outline.point_in_polygon."""
    return outline.point_in_polygon(pt, strip_polygon_mm)


def _load_walls_block():
    """The GT v5 `walls` block (dict) or None (v4 GT / no walls). Reads the SAME GT
    file the seam/LED loaders read (seams._PB_JSON)."""
    import json
    with open(seams._PB_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("walls")


def wall_boards_mm(width_mm, height_mm, seam, block=None):
    """PURE enumeration of the wall EDGE boards for this build size — the Fusion-
    side twin of the exporter's `_enumerate_wall_boards` (which is shapely). Returns
    `(boards, layer_count, groups, source)`.

    Each board: `{id, half, kind, group, endpoints_mm, edge_index?}` (edge_index on
    silhouette boards only). When `block is None` the GT v5 `walls` block is read and
    its endpoints are SCALED from the GT/json size to (width, height) via json_gt_mm
    — exactly like the panel/LED loaders. Fallback (no block): one board per outline
    edge, half by midpoint side vs the seam halves, all group "default", plus one
    seam board per half; layer_count = stack default.

    Loud (P0) on: an endpoint off the outline, a doubly-claimed or unclaimed outline
    edge, or an undeclared group."""
    V = _dclose(outline.outline_polygon_mm(width_mm, height_mm))
    n = len(V)
    if block is None:
        block = _load_walls_block()

    boards = []
    if block and block.get("boards"):
        jw, jh = seams.load_custom_seam()["json_gt_mm"]
        sx, sy = width_mm / float(jw), height_mm / float(jh)
        claimed = {}
        for b in block["boards"]:
            ep = b["endpoints_mm"]
            e0 = (float(ep[0][0]) * sx, float(ep[0][1]) * sy)
            e1 = (float(ep[1][0]) * sx, float(ep[1][1]) * sy)
            kind = str(b.get("kind", "silhouette"))
            rec = {"id": str(b["id"]), "half": str(b["half"]), "kind": kind,
                   "group": str(b.get("group", "default")) or "default",
                   "endpoints_mm": [e0, e1]}
            if kind == "silhouette":
                k = _match_edge_index(V, e0, e1, 2.0)
                if k in claimed:
                    raise ValueError(
                        f"wall_boards_mm: outline edge {k} claimed by both "
                        f"{claimed[k]!r} and {rec['id']!r}")
                claimed[k] = rec["id"]
                rec["edge_index"] = k
            boards.append(rec)
        unclaimed = [k for k in range(n) if k not in claimed]
        if unclaimed:
            raise ValueError(
                f"wall_boards_mm: outline edges {unclaimed} not covered by any "
                f"silhouette board (the walls block is incomplete)")
        layer_count = int(block.get("layer_count", stack.WALL_LAYER_COUNT_DEFAULT))
        groups = {g["id"]: g.get("label", g["id"]) for g in block.get("groups", [])}
        declared = set(groups) | {"default"}
        used = {b["group"] for b in boards}
        if used - declared:
            raise ValueError(
                f"wall_boards_mm: boards reference undeclared groups {used - declared}")
        source = "walls_block"
    else:
        poly_A = [(float(x), float(y)) for x, y in seam["poly_A_mm"]]
        poly_B = [(float(x), float(y)) for x, y in seam["poly_B_mm"]]
        for k in range(n):
            a = V[k]
            b = V[(k + 1) % n]
            mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            half = "A" if outline.point_in_polygon(mid, poly_A) else (
                "B" if outline.point_in_polygon(mid, poly_B) else
                ("A" if _dist_point_poly(mid, poly_A) <= _dist_point_poly(mid, poly_B) else "B"))
            boards.append({"id": f"W{half}{k}", "half": half, "kind": "silhouette",
                           "group": "default", "endpoints_mm": [a, b], "edge_index": k})
        s = [tuple(p) for p in seam["polyline_mm"]]
        s0, s1 = (float(s[0][0]), float(s[0][1])), (float(s[-1][0]), float(s[-1][1]))
        for h in ("A", "B"):
            boards.append({"id": f"Wseam{h}", "half": h, "kind": "seam",
                           "group": "default", "endpoints_mm": [s0, s1]})
        layer_count = stack.WALL_LAYER_COUNT_DEFAULT
        groups = {}
        source = "derived"
    return boards, layer_count, groups, source


def _dist_point_poly(pt, poly):
    return min(math.hypot(pt[0] - x, pt[1] - y) for (x, y) in poly)


def board_runs(boards):
    """Group the edge boards into physical PIECES. A silhouette piece is a maximal
    run of consecutive outline edges (by edge_index, wrapping) sharing the same
    group; a named group with >1 run yields pieces `{gid}_p1..` + a LOUD warning
    (all kept — never drop metal). Default silhouette edges are one piece each. Seam
    boards are one piece per half. Returns a list of
    `{piece_id, group, half, kind, edge_indices}` (edge_indices absent for seam)."""
    sil = [b for b in boards if b["kind"] == "silhouette"]
    seam = [b for b in boards if b["kind"] == "seam"]
    if not sil:
        raise ValueError("board_runs: no silhouette boards")
    n_edges = max(b["edge_index"] for b in sil) + 1
    by_idx = {b["edge_index"]: b for b in sil}

    # ordered edge indices around the loop
    order = sorted(by_idx)
    # split into maximal same-group consecutive runs (wrap-merge at the origin)
    runs = []
    cur = [order[0]]
    for k in order[1:]:
        prev = cur[-1]
        if k == prev + 1 and by_idx[k]["group"] == by_idx[prev]["group"]:
            cur.append(k)
        else:
            runs.append(cur)
            cur = [k]
    runs.append(cur)
    if (len(runs) >= 2 and runs[-1][-1] == n_edges - 1 and runs[0][0] == 0
            and by_idx[runs[-1][-1]]["group"] == by_idx[runs[0][0]]["group"]):
        runs = [runs[-1] + runs[0]] + runs[1:-1]

    # tally runs per named group to decide _p{k} suffixes
    from collections import defaultdict
    group_runs = defaultdict(list)
    for run in runs:
        group_runs[by_idx[run[0]]["group"]].append(run)

    pieces = []
    default_idx = {"A": 0, "B": 0}
    for run in runs:
        g = by_idx[run[0]]["group"]
        half = by_idx[run[0]]["half"]
        if any(by_idx[k]["half"] != half for k in run):
            raise ValueError(
                f"board_runs: group {g!r} run {run} spans both halves — halves are "
                f"physically separate fixtures")
        if g == "default":
            default_idx[half] += 1
            pid = f"{half}_{default_idx[half]:02d}"
        else:
            rs = group_runs[g]
            if len(rs) == 1:
                pid = g
            else:
                k = rs.index(run) + 1
                pid = f"{g}_p{k}"
        pieces.append({"piece_id": pid, "group": g, "half": half,
                       "kind": "silhouette", "edge_indices": run})

    for g, rs in group_runs.items():
        if g != "default" and len(rs) > 1:
            print(f"  WALL_WARN: cut-group {g!r} is NON-CONTIGUOUS -- {len(rs)} "
                  f"separate runs; built as {g}_p1..{g}_p{len(rs)} (regroup into a "
                  f"contiguous run to make it one board).")

    if len({b["edge_index"] for b in sil}) == n_edges and len(group_runs) == 1 \
            and "default" not in group_runs:
        raise ValueError(
            "board_runs: a single named group covers the ENTIRE ring — a wall ring "
            "cannot be one board; split into >= 2 groups")

    for b in seam:
        pieces.append({"piece_id": f"seam_{b['half']}", "group": b["group"],
                       "half": b["half"], "kind": "seam"})
    return pieces


def wall_group_strip_polygons_mm(outline_poly, group_edges_mm, band_width_mm,
                                 match_tol_mm=1.5):
    """The strip FOOTPRINT polygon(s) of a wall cut-group — the miter-exact
    partition piece(s).

    `group_edges_mm` is the group's silhouette edges (each ``[[x1,y1],[x2,y2]]``,
    endpoints lying on `outline_poly` vertices). For a CONTIGUOUS run of outline
    edges e_i..e_j (edge k = V[k]->V[k+1]) the strip is
    ``V[i..j+1] + reversed(off[i..j+1])`` where ``off = offset_polygon_inward(
    outline, band)``. Because BOTH loops come from the SAME inward offset, adjacent
    groups share the exact miter segment ``V[k] -> off[k]`` — so the union of all
    group strips at one band width tiles the ring with NO overlap and NO gap, and NO
    booleans are needed (this is why per-edge-rectangle unions fail at miters).

    Returns a list of closed vertex lists — ONE polygon per contiguous run. A
    contiguous group yields exactly one; a non-contiguous group yields several (the
    caller decides whether that is an error). Loud (P0) on an endpoint that is not an
    outline vertex or on non-adjacent edge endpoints.
    """
    V = [(float(x), float(y)) for (x, y) in outline_poly]
    if len(V) >= 2 and math.hypot(V[0][0] - V[-1][0], V[0][1] - V[-1][1]) <= 1e-9:
        V = V[:-1]                              # de-close
    n = len(V)
    off = offset_polygon_inward(V, band_width_mm)   # index-aligned, length n

    def _vidx(pt):
        best, bd = None, float("inf")
        for i, v in enumerate(V):
            d = math.hypot(pt[0] - v[0], pt[1] - v[1])
            if d < bd:
                bd, best = d, i
        if bd > match_tol_mm:
            raise ValueError(
                f"wall_group_strip: endpoint {pt} is {bd:.3f} mm from any outline "
                f"vertex (> {match_tol_mm} mm) — edge is not on the outline")
        return best

    ks = set()
    for e in group_edges_mm:
        i0 = _vidx(e[0])
        i1 = _vidx(e[1])
        if (i1 - i0) % n == 1:
            ks.add(i0)
        elif (i0 - i1) % n == 1:
            ks.add(i1)
        else:
            raise ValueError(
                f"wall_group_strip: edge endpoints map to non-adjacent outline "
                f"vertices {i0},{i1} — not a real outline edge")

    strips = []
    for run in _contiguous_edge_runs(sorted(ks), n):
        vspan = [(run[0] + t) % n for t in range(len(run) + 1)]
        outer = [V[i] for i in vspan]
        inner = [off[i] for i in vspan]
        strips.append(outer + inner[::-1])
    return strips


def seam_ribbon_polygon_mm(seam, toward_pt_mm):
    """The one-sided HALF-thickness seam ribbon as a CLOSED polygon vertex list
    (mm): the seam polyline plus the REVERSED offset of that polyline by
    SEAM_WALL_THICKNESS_MM toward `toward_pt_mm` (that half's interior). Uses
    te_sign_v3_seams.offset_polyline_one_side (single source of the offset math).

    This is the old one-sided-ribbon polygon builder, now pure — te_sign_v3_outer_wall
    (the Fusion-native follow-up) extrudes this closed loop. Returns a list of
    (x, y) mm (open ring — first vertex not repeated). Raises loudly via
    offset_polyline_one_side on a degenerate seam / ambiguous side.
    """
    seam_line = [tuple(p) for p in seam["polyline_mm"]]
    offset_line = seams.offset_polyline_one_side(
        seam_line, SEAM_WALL_THICKNESS_MM, toward_pt_mm)
    ribbon = list(seam_line) + list(reversed(offset_line))
    if len(ribbon) < 3:
        raise ValueError(
            f"seam_ribbon_polygon_mm: ribbon has {len(ribbon)} vertices, need >= 3")
    return ribbon


# --------------------------------------------------------------------------- #
#  Per-half interior reference (for the one-sided ribbon offset side pick)
# --------------------------------------------------------------------------- #
def _half_interior_pt(poly_half_mm):
    """A point well inside a half silhouette, used to select the ribbon's side.
    Reuses te_sign_v3_outline.interior_point_mm (loud if none)."""
    return outline.interior_point_mm(
        [(float(x), float(y)) for x, y in poly_half_mm],
        clearance_mm=stack.OUTER_WALL_THICKNESS_MM)


# --------------------------------------------------------------------------- #
#  LAYER SPECS  (the T2 core — pure per-layer params; the outer_wall agent
#  builds the actual footprints natively from these + the pure helpers above)
# --------------------------------------------------------------------------- #
def layer_specs(n, wall_thk=None, groove_w=None):
    """Per-layer params for the layered outer wall (pure — no geometry booleans).

    Layers 1..n-1 are SEAT layers: a full-thickness wall RING (band width
      `wall_thk`) unioned with the one-sided seam RIBBON — so `has_ribbon` True.
    Layer n is the LIP layer: the OUTER LIP ring only (band width
      `wall_thk - groove_w`), NO seam ribbon — so the panels_base seats flush on
      layer n-1's top and the lip conceals the panels_base border from outside.

    Args:
      n:        wall_layer_count (validated by stack; needs n>=2 for a lip layer).
      wall_thk: full wall thickness (default OUTER_WALL_THICKNESS_MM = 38.1).
      groove_w: emergent-groove width (default DEFAULT_GROOVE_WIDTH_MM = 20.5;
                the lip width = wall_thk - groove_w must stay > 0).

    Returns a list of dicts, one per layer (1..n):
      {"layer": i, "kind": "seat"|"lip", "band_width_mm": float,
       "has_ribbon": bool}

    Loud (P0) on: n<2, non-positive lip width.
    """
    n = stack._validate_wall_layer_count(n)
    if n < 2:
        raise ValueError(
            f"layer_specs needs n>=2 (n={n} has no lip layer); the layered wall's "
            f"groove is emergent from >=2 layers")
    wall_thk = stack.OUTER_WALL_THICKNESS_MM if wall_thk is None else float(wall_thk)
    groove_w = DEFAULT_GROOVE_WIDTH_MM if groove_w is None else float(groove_w)
    lip_w = wall_thk - groove_w
    if lip_w <= 0.0:
        raise ValueError(
            f"layer_specs: lip width = wall_thk({wall_thk}) - "
            f"groove_w({groove_w}) = {lip_w} mm must be > 0 (an outer lip must "
            f"remain to conceal the panels_base border)")

    specs = []
    for i in range(1, n):
        specs.append({
            "layer": i, "kind": "seat",
            "band_width_mm": round(wall_thk, 6), "has_ribbon": True,
        })
    specs.append({
        "layer": n, "kind": "lip",
        "band_width_mm": round(lip_w, 6), "has_ribbon": False,
    })
    return specs


# --------------------------------------------------------------------------- #
#  BOARD CUT LIST (MOVED from te_sign_v3_build_book.wall_board_cut_list — this is
#  now the SINGLE SOURCE; the build book imports layer_boards).
# --------------------------------------------------------------------------- #
def _corner(prev, cur, nxt):
    """Included joint angle (deg) at `cur` and whether it is a convex peak."""
    v1 = (prev[0] - cur[0], prev[1] - cur[1])
    v2 = (nxt[0] - cur[0], nxt[1] - cur[1])
    d1 = math.hypot(*v1) or 1.0
    d2 = math.hypot(*v2) or 1.0
    cosv = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (d1 * d2)))
    ang = math.degrees(math.acos(cosv))
    ax, ay = cur[0] - prev[0], cur[1] - prev[1]
    bx, by = nxt[0] - cur[0], nxt[1] - cur[1]
    return ang, (ax * by - ay * bx) > 0.0


def layer_boards(footprint, breaks=None, min_board_length_mm=MIN_BOARD_LENGTH_MM,
                 strict_breaks=True):
    """Per-board mitred wall cut list for a RING footprint (the SAME math the wall
    layer builds from — single source, moved out of te_sign_v3_build_book).

    `footprint` is a closed mm polygon (a ring's OUTER loop; one board per edge).
    Each row carries the board's cut length + the included joint angle to each
    neighbour; each end is mitred to HALF that joint angle. `*_convex` flags a peak
    (miter cut outside) vs a notch (inside). Pure math on the polygon.

    `breaks`: optional list of mm points ON the polygon boundary where the ring is
    physically severed (e.g. the two seam crossings that split a ring into a half).
    A break lands mid-edge and splits that board into two shorter boards, each
    getting a square (0-miter) cut at the break end. Deterministic.

    Sliver guard (`min_board_length_mm`): every row carries `is_sliver` (length <
    min). Short SILHOUETTE edges are inherent to the traced outline (a sharp notch
    is two short edges cut from one board) — those are FLAGGED, not fatal. A
    break-INDUCED sliver, however, is a fabrication defect the seam must avoid, so
    with `strict_breaks=True` (default) a sub-min segment created BY a break RAISES
    loudly (P0: no silent fallback). Returns (rows, total_perimeter_mm).
    """
    polygon = [(float(x), float(y)) for x, y in footprint]
    n = len(polygon)
    if n < 3:
        raise ValueError(f"layer_boards: footprint has {n} vertices, need >= 3")

    breaks = list(breaks or [])
    rows = []
    total = 0.0
    for i in range(n):
        a = polygon[i]
        b = polygon[(i + 1) % n]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        total += L
        a_ang, a_convex = _corner(polygon[(i - 1) % n], a, b)
        b_ang, b_convex = _corner(a, b, polygon[(i + 2) % n])

        # Split this edge at any break that lies STRICTLY INSIDE it (parametric t
        # in (0,1)). A break within `min_board_length_mm` of either endpoint vertex
        # is SNAPPED to that corner (no split): the leftover end-piece would be a
        # sub-min sliver, and physically the A/B half boundary is simply taken at
        # the corner (a butt joint at the corner, not a tiny separate board). The
        # custom seam's outline crossings land within a few mm of silhouette nodes,
        # so this snap is what keeps the halves board-clean. A break that is a
        # GENUINE mid-edge split far from both corners still splits + is guarded.
        edge_breaks = []
        ex, ey = b[0] - a[0], b[1] - a[1]
        elen2 = ex * ex + ey * ey or 1.0
        for bp in breaks:
            t = ((bp[0] - a[0]) * ex + (bp[1] - a[1]) * ey) / elen2
            # perpendicular distance to the edge line
            fx, fy = a[0] + t * ex, a[1] + t * ey
            if not (0.0 < t < 1.0):
                continue
            if math.hypot(bp[0] - fx, bp[1] - fy) >= 1e-3:
                continue                     # break not on this edge
            # snap a near-corner break to the corner (leftover would be a sliver)
            if (math.hypot(bp[0] - a[0], bp[1] - a[1]) < min_board_length_mm or
                    math.hypot(bp[0] - b[0], bp[1] - b[1]) < min_board_length_mm):
                continue
            edge_breaks.append(t)
        edge_breaks.sort()

        # Board segments along this edge: [0, t1, t2, ..., 1]. Ends at real
        # corners keep the mitred joint; ends at a break are square (0 miter).
        stops = [0.0] + edge_breaks + [1.0]
        edge_has_break = bool(edge_breaks)
        for k in range(len(stops) - 1):
            t0, t1 = stops[k], stops[k + 1]
            seg_len = L * (t1 - t0)
            start_is_corner = (k == 0)
            end_is_corner = (k == len(stops) - 2)
            is_sliver = seg_len < min_board_length_mm
            # A break created this short board -> fabrication defect (loud).
            if is_sliver and edge_has_break and strict_breaks:
                raise ValueError(
                    f"layer_boards: break on edge {i} created a "
                    f"{seg_len:.1f} mm board < min {min_board_length_mm} mm "
                    f"(sliver) — move the seam crossing off this board")
            rows.append({
                "id": f"W{i + 1:02d}" + ("" if len(stops) == 2 else f"_{k + 1}"),
                "length_mm": round(seg_len, 1),
                "length_in": round(seg_len / stack.MM_PER_IN, 2),
                "is_sliver": bool(is_sliver),
                "start_joint_deg": round(a_ang, 1) if start_is_corner else 180.0,
                "start_miter_deg": round(a_ang / 2.0, 1) if start_is_corner else 0.0,
                "start_convex": bool(a_convex) if start_is_corner else False,
                "start_break": not start_is_corner,
                "end_joint_deg": round(b_ang, 1) if end_is_corner else 180.0,
                "end_miter_deg": round(b_ang / 2.0, 1) if end_is_corner else 0.0,
                "end_convex": bool(b_convex) if end_is_corner else False,
                "end_break": not end_is_corner,
            })
    return rows, round(total, 1)


# --------------------------------------------------------------------------- #
#  GROOVE-BAND CENTERLINE  (T3 fastener placement rides this)
# --------------------------------------------------------------------------- #
def _split_loop_at_seam(loop_mm, seam_polyline_mm):
    """Split the closed centerline `loop_mm` into open sub-polylines at every point
    where a loop edge crosses a seam-polyline segment. Returns the ORDERED list of
    sub-polylines walking the loop once (each is [(x,y), ...]); consecutive
    sub-polylines share their split vertex. Pure segment-segment intersection.
    """
    seam = [tuple(p) for p in seam_polyline_mm]
    n = len(loop_mm)
    # Vertices of the walk, with a flag marking which are seam crossings (breaks).
    walk = []                               # list of (pt, is_break)
    for i in range(n):
        a = loop_mm[i]
        b = loop_mm[(i + 1) % n]
        walk.append((a, False))
        # every seam segment this loop edge crosses, ordered along a->b
        hits = []
        for k in range(len(seam) - 1):
            pt = _seg_seg_point(a, b, seam[k], seam[k + 1])
            if pt is None:
                continue
            t = ((pt[0] - a[0]) * (b[0] - a[0]) +
                 (pt[1] - a[1]) * (b[1] - a[1]))
            hits.append((t, pt))
        hits.sort(key=lambda h: h[0])
        for _t, pt in hits:
            # skip a crossing that coincides with the edge's start vertex
            if math.hypot(pt[0] - a[0], pt[1] - a[1]) <= 1e-6:
                continue
            if math.hypot(pt[0] - b[0], pt[1] - b[1]) <= 1e-6:
                continue
            walk.append((pt, True))
    # Chain the walk into sub-polylines, breaking at every crossing vertex. The
    # loop is closed, so a piece may wrap past the walk's start — rotate the walk
    # to begin at the first break so pieces don't straddle the wrap seam.
    break_idxs = [i for i, (_p, brk) in enumerate(walk) if brk]
    if len(break_idxs) < 2:
        raise ValueError(
            "groove_band_centerline: centerline loop is crossed by the seam "
            f"< 2 times ({len(break_idxs)}); cannot split into halves")
    start = break_idxs[0]
    m = len(walk)
    rotated = [walk[(start + j) % m] for j in range(m)]
    pieces = []
    cur = [rotated[0][0]]                    # starts at a break vertex
    for j in range(1, m):
        pt, brk = rotated[j]
        cur.append(pt)
        if brk:
            pieces.append(cur)
            cur = [pt]
    # close the loop: the final open `cur` wraps back to the very first break vertex
    cur.append(rotated[0][0])
    if len(cur) >= 2:
        pieces.append(cur)
    return [p for p in pieces if len(p) >= 2]


def groove_band_centerline(width_mm, height_mm, seam, wall_thk=None, inset_mm=None):
    """The per-half wall-ring CENTERLINE (mid-thickness) polyline(s), clipped to
    each half — the line T3 places fasteners along.

    The centerline is the outline offset inward by `inset_mm` (default wall_thk/2,
    the mid of the ring band; pure mitred offset — offset_polygon_inward), then
    clipped to each half PURELY: split the closed centerline loop's segments at
    their crossings with the seam polyline (seam["polyline_mm"]), classify each
    piece's midpoint with point_in_polygon against seam["poly_A_mm"]/["poly_B_mm"],
    and chain the pieces per half into open polylines. Returns
    {"A": [[(x,y), ...], ...], "B": [...]} — a list of open polylines per half.
    Loud (P0) if a half is empty.

    The two-tier BASE fastener ring rides an INSET DIFFERENT from wall_thk/2 (the
    base axis inset, deeper into the ring), so `inset_mm` generalizes this same
    per-half split path; ring_centerline_at_inset_mm() is the named entry point.
    """
    wall_thk = stack.OUTER_WALL_THICKNESS_MM if wall_thk is None else float(wall_thk)
    inset = wall_thk / 2.0 if inset_mm is None else float(inset_mm)
    if inset <= 0.0:
        raise ValueError(
            f"groove_band_centerline: inset_mm must be > 0, got {inset}")
    loop = offset_polygon_inward(
        outline.outline_polygon_mm(width_mm, height_mm), inset)

    poly_A = [(float(x), float(y)) for x, y in seam["poly_A_mm"]]
    poly_B = [(float(x), float(y)) for x, y in seam["poly_B_mm"]]

    pieces = _split_loop_at_seam(loop, seam["polyline_mm"])
    out = {"A": [], "B": []}
    for piece in pieces:
        # classify by the piece's arc midpoint (a point strictly on the centerline,
        # away from the split vertices) against each outline half.
        mid = _polyline_midpoint(piece)
        in_A = outline.point_in_polygon(mid, poly_A)
        in_B = outline.point_in_polygon(mid, poly_B)
        if in_A and not in_B:
            out["A"].append([(float(x), float(y)) for x, y in piece])
        elif in_B and not in_A:
            out["B"].append([(float(x), float(y)) for x, y in piece])
        elif in_A and in_B:
            # ambiguous (mid on the shared boundary) — assign to the nearer half
            # by boundary distance so no piece is silently dropped.
            dA = outline.min_distance_to_boundary(mid, poly_A)
            dB = outline.min_distance_to_boundary(mid, poly_B)
            out["A" if dA >= dB else "B"].append(
                [(float(x), float(y)) for x, y in piece])
        # a piece midpoint inside NEITHER half is outside the silhouette entirely
        # (a stub between two nearly-coincident crossings) — drop it.
    for tag in ("A", "B"):
        if not out[tag]:
            raise ValueError(
                f"groove_band_centerline: half {tag} centerline empty after clip")
    return out


def ring_centerline_at_inset_mm(width_mm, height_mm, seam, inset_mm):
    """The per-half wall-ring centerline at an EXPLICIT inset (mm) from the outline
    — the base (Tier-2) fastener ring rides this deeper inset instead of the
    mid-thickness wall_thk/2 the Tier-1 groove-band centerline uses. Thin named
    wrapper over groove_band_centerline's SAME offset_polygon_inward + per-half
    split path (one source, two consumers). Returns {"A": [...lines...], "B": [...]}.
    Loud (P0) on a non-positive inset (delegated) or an empty half."""
    return groove_band_centerline(width_mm, height_mm, seam, inset_mm=inset_mm)


def _polyline_midpoint(pts):
    """The point at half the arc length along an open polyline (used to classify a
    centerline piece to a half without touching its split-vertex endpoints)."""
    seglens = [math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
               for i in range(len(pts) - 1)]
    total = sum(seglens)
    if total <= 1e-9:
        return (pts[0][0], pts[0][1])
    target = total / 2.0
    acc = 0.0
    for i, s in enumerate(seglens):
        if acc + s >= target or i == len(seglens) - 1:
            t = (target - acc) / s if s > 1e-12 else 0.0
            t = max(0.0, min(1.0, t))
            a, b = pts[i], pts[i + 1]
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        acc += s
    return (pts[-1][0], pts[-1][1])
