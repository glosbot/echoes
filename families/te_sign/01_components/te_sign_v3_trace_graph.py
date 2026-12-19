"""TE Sign - pure-Python canonical trace ARRANGEMENT (single source of truth).

The 73 GT centerline segments (`te_sign_v3.GT_SEGMENTS_SVG`) were drawn as
overlapping SVG paths: endpoints that should COINCIDE differ by ~0.5-2.2 SVG
units (~1.5-6 mm at the sign scale, outliers to ~8 units), some endpoints land
in the MIDDLE of another segment (T-junctions), and a few segments CROSS in
their interiors (X-crossings) with no shared vertex. Stroking each raw segment
independently then leaves miter notches, pinholes, and crossing nicks.

This module builds ONE canonical PLANAR ARRANGEMENT so every layer (top_design
strokes, panels_base/ribs strips, panel faces) derives from the same welded
graph:

  1. WELD endpoints: union-find cluster all endpoints within `weld_tol`, snap
     each cluster to its centroid (kills near-miss corner gaps).
  2. T-SNAP: project each welded endpoint onto other segments' INTERIORS within
     `weld_tol`; snap it exactly onto that segment (so the endpoint truly lies on
     the through-segment).
  3. ARRANGE: compute every pairwise intersection (proper X-crossings AND
     endpoint-on-interior T-points), cluster all candidate vertices (endpoints +
     intersections) within `weld_tol` to canonical NODES, and SPLIT every segment
     at the nodes lying on it. The result is a set of EDGES between canonical
     nodes, each tagged with the ORIGINAL segment id (1-based, == S## order) so a
     layer can select the sub-edges of a given original trace segment.

`arrange()` returns (edges, nodes). `weld_trace_graph()` is the back-compat
wrapper the top_design layer already uses: it returns (welded_segments, nodes)
where welded_segments == [(a, b) for (a, b, orig_id) in edges]. Because crossings
and T-points are now real nodes, stroking those segments + a round-join disc at
every node (degree >= 2) yields clean junctions with NO notches/pinholes.

NO `adsk` imports: offline-unit-testable, side-effect free. All coords are SVG
units (the caller maps to mm via the shared GT bbox transform AFTER arranging).

WELD_TOL_SVG = 3.5 SVG units (~10 mm) matches the panels layer's tolerance
(te_sign_v3_panels._split_planar uses 1.75 * snap_tol = 3.5). The pair
(534.96, 188.253) / (526.715, 189.0) sits ~8.3 units apart -- ABOVE tol on
purpose, left as two distinct nodes (they are on distinct paths; the graph stays
connected through the rest of the network). Do NOT raise the global tol to
swallow it.
"""
import math


WELD_TOL_SVG = 3.5


def _dpt(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _foot(p, a, b):
    """Foot of perpendicular from p onto segment a-b.

    Returns (foot_pt, dist, t) with `t` the UNCLAMPED parameter along a->b (t in
    [0,1] means the foot is on the segment); the returned foot IS clamped.
    Ported from te_sign_v3_panels._foot so both layers weld identically.
    """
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


def _seg_intersect(p1, p2, p3, p4):
    """Interior/endpoint intersection of segments p1-p2 and p3-p4.

    Returns (point, t, u) with t,u the parameters on each segment, or None for
    parallel/collinear (handled by the endpoint weld + T-snap instead). t,u are
    returned clamped-tested to [0,1] with a tiny epsilon so shared endpoints and
    endpoint-on-interior (T) intersections are both reported.
    """
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-12:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = ((x1 - x3) * (y1 - y2) - (y1 - y3) * (x1 - x2)) / den
    e = 1e-9
    if -e <= t <= 1.0 + e and -e <= u <= 1.0 + e:
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1)), t, u
    return None


class _UnionFind:
    def __init__(self, n):
        self.parent = list(range(n))

    def find(self, i):
        root = i
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[i] != root:
            self.parent[i], i = root, self.parent[i]
        return root

    def union(self, i, j):
        ri, rj = self.find(i), self.find(j)
        if ri != rj:
            self.parent[ri] = rj


def _cluster_points(points, tol):
    """Union-find cluster `points` within `tol`; return a function snap(pt)->
    canonical centroid for any point within tol of a cluster (else pt itself),
    plus the list of cluster centroids. O(n^2) brute force (n is small)."""
    n = len(points)
    uf = _UnionFind(n)
    for i in range(n):
        for j in range(i + 1, n):
            if _dpt(points[i], points[j]) <= tol:
                uf.union(i, j)
    groups = {}
    for i in range(n):
        groups.setdefault(uf.find(i), []).append(i)
    centroids = []
    for members in groups.values():
        cx = sum(points[m][0] for m in members) / len(members)
        cy = sum(points[m][1] for m in members) / len(members)
        centroids.append((cx, cy))

    def snap(pt):
        best = None
        bestd = tol
        for c in centroids:
            d = _dpt(pt, c)
            if d <= bestd:
                bestd = d
                best = c
        return best if best is not None else pt

    return snap, centroids


def arrange(segments, weld_tol=WELD_TOL_SVG):
    """Build the canonical planar arrangement.

    Returns (edges, nodes):
      edges: list of (a, b, orig_id) between canonical nodes; orig_id is the
             1-based index of the source segment in `segments` (== S## order).
      nodes: list of {"pt": (x, y), "degree": int, "kind": "cluster"|"t_junction"|"crossing"}
    Pure / side-effect free. `weld_tol` in SVG units.
    """
    if weld_tol <= 0.0:
        raise ValueError(f"weld_tol must be positive, got {weld_tol}")
    ZERO = weld_tol * 1e-3

    # --- 1) weld endpoints: cluster + snap to centroid -----------------------
    endpoints = []
    for (a, b) in segments:
        endpoints.append((float(a[0]), float(a[1])))
        endpoints.append((float(b[0]), float(b[1])))
    snap_ep, _ = _cluster_points(endpoints, weld_tol)
    segs = []
    for (a, b) in segments:
        segs.append((snap_ep((float(a[0]), float(a[1]))),
                     snap_ep((float(b[0]), float(b[1])))))

    # --- 2) T-snap: pull each endpoint that is near another seg's INTERIOR onto
    #        that segment (so the T is an exact on-segment point) --------------
    t_points = []
    for i, (a, b) in enumerate(segs):
        for end_is_b in (False, True):
            p = b if end_is_b else a
            best = None
            bestd = weld_tol
            for j, (c, d) in enumerate(segs):
                if j == i:
                    continue
                f, dist, t = _foot(p, c, d)
                if 0.0 <= t <= 1.0 and 1e-9 < dist < bestd \
                        and _dpt(f, c) > weld_tol and _dpt(f, d) > weld_tol:
                    bestd = dist
                    best = f
            if best is not None:
                if end_is_b:
                    segs[i] = (segs[i][0], best)
                else:
                    segs[i] = (best, segs[i][1])
                t_points.append(best)

    # --- 3) arrange: all pairwise intersections -> canonical nodes -> split ----
    n = len(segs)
    # per-segment split parameters (0 and 1 always present)
    split_t = [[0.0, 1.0] for _ in range(n)]
    inter_pts = []
    crossing_pts = []
    for i in range(n):
        for j in range(i + 1, n):
            r = _seg_intersect(segs[i][0], segs[i][1], segs[j][0], segs[j][1])
            if r is None:
                continue
            pt, t, u = r
            ti = min(1.0, max(0.0, t))
            uj = min(1.0, max(0.0, u))
            split_t[i].append(ti)
            split_t[j].append(uj)
            inter_pts.append(pt)
            # a genuine X-crossing: interior of BOTH segments
            if 1e-6 < t < 1.0 - 1e-6 and 1e-6 < u < 1.0 - 1e-6:
                crossing_pts.append(pt)

    # canonical node set = welded endpoints + T-points + intersections, clustered
    node_seed = []
    for (a, b) in segs:
        node_seed.append(a)
        node_seed.append(b)
    node_seed.extend(t_points)
    node_seed.extend(inter_pts)
    snap_node, node_centroids = _cluster_points(node_seed, weld_tol)

    def point_at(seg, t):
        (ax, ay), (bx, by) = seg
        return (ax + t * (bx - ax), ay + t * (by - ay))

    # --- 4) build edges: split each segment at its params, snap to nodes ------
    edges = []
    for i in range(n):
        ts = sorted(set(round(t, 9) for t in split_t[i]))
        pts = [snap_node(point_at(segs[i], t)) for t in ts]
        for k in range(len(pts) - 1):
            a, b = pts[k], pts[k + 1]
            if _dpt(a, b) > ZERO:
                edges.append((a, b, i + 1))

    # --- 5) nodes + degree ----------------------------------------------------
    def key_of(pt):
        return (round(pt[0], 6), round(pt[1], 6))

    cross_keys = {key_of(snap_node(p)) for p in crossing_pts}
    t_keys = {key_of(snap_node(p)) for p in t_points}
    node_map = {}
    for (a, b, _id) in edges:
        for pt in (a, b):
            k = key_of(pt)
            rec = node_map.get(k)
            if rec is None:
                rec = {"pt": pt, "degree": 0}
                node_map[k] = rec
            rec["degree"] += 1

    nodes = []
    for k, rec in node_map.items():
        kind = "cluster"
        if k in cross_keys:
            kind = "crossing"
        elif k in t_keys:
            kind = "t_junction"
        nodes.append({"pt": rec["pt"], "degree": rec["degree"], "kind": kind})

    return edges, nodes


def weld_trace_graph(segments, weld_tol=WELD_TOL_SVG):
    """Back-compat wrapper (top_design uses this): returns (welded_segments,
    nodes) where welded_segments == [(a, b) for (a, b, orig_id) in arrange(...)].
    Every crossing / T-point is a real node now, so stroking these segments and
    dropping a round-join disc at each node (degree >= 2) gives clean junctions.
    """
    edges, nodes = arrange(segments, weld_tol)
    welded_segments = [(a, b) for (a, b, _id) in edges]
    return welded_segments, nodes


def select_arranged_edges(segments, orig_ids, weld_tol=WELD_TOL_SVG):
    """Select the sub-edges of a SUBSET of the source segments from the canonical
    arrangement, with junction nodes recomputed among ONLY the selected edges.

    This is the shared trace-propagation primitive: every layer that strokes a
    subset of the trace (panels_base holder strips, ribs sticks) derives its
    centerlines from the SAME welded arrangement as top_design, so all layers
    align exactly and share the SAME welded node coordinates.

    `orig_ids`: an iterable of 1-based source-segment ids (== S## order; "S02" ->
    2). The full arrangement is built from ALL `segments` (so crossings/T-snaps
    against non-selected segments still weld the selected edges correctly), then
    only edges whose `orig_id` is in `orig_ids` are kept. A source segment split
    at a crossing/T yields MULTIPLE sub-edges with the same orig_id — filtering by
    id keeps all of them (covers the full original trace, now welded).

    Node degree is recomputed as the incidence among the SELECTED edges only: a
    holder/rib node is a junction of THIS layer's strips, not of the whole trace.
    So a point where two selected strips meet is a shared node (round join there),
    while a point where a selected strip merely crosses a NON-selected segment is
    degree 1 in this subset (a free end for this layer) — exactly what a
    per-layer round-join wants.

    Returns (selected_edges, selected_nodes):
      selected_edges: list of (a, b, orig_id) — same shape/coords as arrange().
      selected_nodes: list of {"pt": (x, y), "degree": int, "kind": ...} where
                      `degree` counts only the selected edges incident on the
                      node and `kind` is carried over from the full arrangement
                      ("crossing"/"t_junction"/"cluster"). Only nodes touched by
                      >= 1 selected edge appear.
    Pure / side-effect free; coords in SVG units (map to mm AFTER selecting).
    """
    want = set(int(i) for i in orig_ids)
    edges, nodes = arrange(segments, weld_tol)
    selected_edges = [(a, b, oid) for (a, b, oid) in edges if oid in want]

    def key_of(pt):
        return (round(pt[0], 6), round(pt[1], 6))

    # kind lookup from the full arrangement (crossing/t_junction/cluster).
    kind_by_key = {key_of(nd["pt"]): nd["kind"] for nd in nodes}

    # Degree = incidence among the SELECTED edges only.
    local = {}
    for (a, b, _oid) in selected_edges:
        for pt in (a, b):
            k = key_of(pt)
            rec = local.get(k)
            if rec is None:
                rec = {"pt": pt, "degree": 0}
                local[k] = rec
            rec["degree"] += 1

    selected_nodes = []
    for k, rec in local.items():
        selected_nodes.append({
            "pt": rec["pt"],
            "degree": rec["degree"],
            "kind": kind_by_key.get(k, "cluster"),
        })
    return selected_edges, selected_nodes
