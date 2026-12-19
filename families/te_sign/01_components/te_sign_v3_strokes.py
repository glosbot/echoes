"""
TE Sign - shared STROKE PRIMITIVES (pure Python, no adsk).

Single source of truth for the STROKED trace geometry every layer derives from:
the welded planar arrangement (te_sign_v3_trace_graph) turned into

  - STRIP QUADS: a rectangle per welded sub-edge, centered on the edge, of a
    given full width, with a per-end square-cap extension (half_width toward a
    shared/welded node so adjacent strips overlap; flush ε at a free end).
  - JOIN DISCS: a true circle at every welded node of degree >= 2 (and every
    T-junction), so the mitered strip corners are filled — the round-join fix
    top_design uses.

The Fusion components (te_sign_v3_top_design, te_sign_v3_panels_base) build the SAME
primitives directly in the sketcher; this module reproduces their FOOTPRINT in
2D (mm) so the seam engine (te_sign_v3_seams) and — later — the CNC exporter can
reason about where material lands WITHOUT importing adsk. Keeping the derivation
here (consumed by seams + both components + the exporter) is the P0 single-source
rule: the seam path is tested against the exact same strip/disc footprints the
holder + top actually cut.

Coordinates: SVG units in, mm out via the shared GT bbox transform (origin
bottom-left, Y up) — identical to every other TE Sign layer.

NO baked coordinates; everything derives from te_sign_v3.GT_SEGMENTS_SVG +
te_sign_v3.GT_BBOX_SVG and the sign size passed in.
"""
import math

import te_sign_v3                      # GT_SEGMENTS_SVG, GT_BBOX_SVG
import te_sign_v3_trace_graph as trace_graph


MM_PER_IN = 25.4

# ε butt-cap overlap (mm) at a welded / non-free strip end, mirroring
# te_sign_v3_top_design.EPS_CAP_MM: the round-join disc guarantees the union there,
# so the strip only needs a tiny overlap, not a full half-width square cap.
EPS_CAP_MM = 1.0


def svg_to_mm_factory(width_mm, height_mm):
    """The standard TE Sign SVG->mm transform (shared GT bbox, Y flipped up).

    Matches te_sign_v3_top_design / te_sign_v3_panels_base exactly (they use
    te_sign_v3.GT_BBOX_SVG, not the outline bbox — the two are identical, but we key
    off the SAME source the stroking components use)."""
    x0, y0, x1, y1 = te_sign_v3.GT_BBOX_SVG
    sx = float(width_mm) / (x1 - x0)
    sy = float(height_mm) / (y1 - y0)

    def to_mm(pt):
        return ((pt[0] - x0) * sx, (y1 - pt[1]) * sy)

    return to_mm


def node_key(pt):
    """Node key rounding — matches te_sign_v3_top_design.node_key (round to 9)."""
    return (round(pt[0], 9), round(pt[1], 9))


def strip_corners_mm(a_mm, b_mm, half_width_mm, ext_a, ext_b):
    """Strip rectangle (4 corners, mm) centered on a->b, per-end cap extension.

    Byte-for-byte the same math as te_sign_v3_top_design._strip_corners_mm /
    te_sign_v3_panels_base._strip_corners_mm (the extension is applied along the
    segment axis, the width along the normal). Returns None for a zero-length
    segment.
    """
    ax, ay = a_mm
    bx, by = b_mm
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length <= 1e-9:
        return None
    ux, uy = dx / length, dy / length          # along-segment unit
    nx, ny = -uy, ux                            # normal unit
    hw = half_width_mm
    ea = float(ext_a)
    eb = float(ext_b)
    eax, eay = ux * ea, uy * ea
    ebx, eby = ux * eb, uy * eb
    return [
        (ax - eax + nx * hw, ay - eay + ny * hw),
        (bx + ebx + nx * hw, by + eby + ny * hw),
        (bx + ebx - nx * hw, by + eby - ny * hw),
        (ax - eax - nx * hw, ay - eay - ny * hw),
    ]


def top_design_strokes_mm(width_mm, height_mm, strip_width_mm,
                          segments=None, weld_tol=trace_graph.WELD_TOL_SVG):
    """The top-design layer's stroked FOOTPRINT in mm — the widest, outermost
    lattice, and the reference set the seam must not cross between nodes.

    Reproduces te_sign_v3_top_design.build()'s geometry:
      - weld the full trace (weld_trace_graph),
      - one strip quad per welded sub-edge (full width `strip_width_mm`), ε cap
        at welded/T ends, full half-width cap at degree-1 free ends,
      - one join disc (radius hypot(half_width, ε)) at every node deg>=2 / T.

    Returns a dict:
      {
        "to_mm": transform,
        "half_width_mm": float,
        "disc_r_mm": float,
        "strips": [ [ (x,y)x4 ], ... ],        # strip quads (mm)
        "discs": [ (cx, cy, r), ... ],         # join discs (mm)
        "nodes": [ {"pt_svg", "pt_mm", "degree", "kind"} ],
      }
    All coordinates mm (origin bottom-left, Y up).
    """
    if segments is None:
        segments = te_sign_v3.GT_SEGMENTS_SVG
    if strip_width_mm <= 0.0:
        raise ValueError(f"strip_width_mm must be positive, got {strip_width_mm}")
    to_mm = svg_to_mm_factory(width_mm, height_mm)
    half_width_mm = strip_width_mm / 2.0

    welded_segments, welded_nodes = trace_graph.weld_trace_graph(segments, weld_tol)
    node_degree = {node_key(nd["pt"]): nd["degree"] for nd in welded_nodes}

    def end_ext_mm(pt_svg):
        deg = node_degree.get(node_key(pt_svg), 1)
        return EPS_CAP_MM if deg >= 2 else half_width_mm

    strips = []
    for (a_svg, b_svg) in welded_segments:
        corners = strip_corners_mm(
            to_mm(a_svg), to_mm(b_svg), half_width_mm,
            end_ext_mm(a_svg), end_ext_mm(b_svg))
        if corners is not None:
            strips.append(corners)

    disc_r_mm = math.hypot(half_width_mm, EPS_CAP_MM)
    discs = []
    node_records = []
    for nd in welded_nodes:
        pt_mm = to_mm(nd["pt"])
        rec = {"pt_svg": tuple(nd["pt"]), "pt_mm": pt_mm,
               "degree": nd["degree"], "kind": nd["kind"]}
        node_records.append(rec)
        if nd["kind"] == "t_junction" or nd["degree"] >= 2:
            discs.append((pt_mm[0], pt_mm[1], disc_r_mm))

    return {
        "to_mm": to_mm,
        "half_width_mm": half_width_mm,
        "disc_r_mm": disc_r_mm,
        "strips": strips,
        "discs": discs,
        "nodes": node_records,
    }


def subset_strokes_mm(width_mm, height_mm, strip_width_mm, orig_ids,
                      segments=None, weld_tol=trace_graph.WELD_TOL_SVG):
    """The stroked FOOTPRINT (mm) of a SUBSET of the trace — the panels_base
    holder lattice (its selected panel_base segment ids). Reproduces
    te_sign_v3_panels_base.build()'s strip/disc geometry:

      - select the arranged sub-edges whose orig_id is in `orig_ids`,
      - one strip quad per selected sub-edge (full width `strip_width_mm`), with a
        square cap extended toward a shared (deg>=2 among the SELECTED subset) node
        and flush at a free end (matching the holder's node-gated caps),
      - one join disc (half-width radius) at every node shared by >= 2 selected
        sub-edges.

    Same return shape as top_design_strokes_mm. This is the SPARSE lattice the
    seam engine reasons about (the holder is the load-bearing layer that needs
    splices at cut nodes; the top design + back panel follow the same seam).
    """
    if segments is None:
        segments = te_sign_v3.GT_SEGMENTS_SVG
    if strip_width_mm <= 0.0:
        raise ValueError(f"strip_width_mm must be positive, got {strip_width_mm}")
    to_mm = svg_to_mm_factory(width_mm, height_mm)
    half_width_mm = strip_width_mm / 2.0

    selected_edges, selected_nodes = trace_graph.select_arranged_edges(
        segments, orig_ids, weld_tol)
    deg = {node_key(nd["pt"]): nd["degree"] for nd in selected_nodes}

    def end_ext(pt_svg):
        # Extend the cap (half-width overlap) toward a shared holder node; flush at
        # a free end (mirrors te_sign_v3_panels_base._strip_corners_mm node gating).
        return half_width_mm if deg.get(node_key(pt_svg), 1) >= 2 else 0.0

    strips = []
    for (a_svg, b_svg, _oid) in selected_edges:
        corners = strip_corners_mm(
            to_mm(a_svg), to_mm(b_svg), half_width_mm,
            end_ext(a_svg), end_ext(b_svg))
        if corners is not None:
            strips.append(corners)

    discs = []
    node_records = []
    for nd in selected_nodes:
        pt_mm = to_mm(nd["pt"])
        node_records.append({"pt_svg": tuple(nd["pt"]), "pt_mm": pt_mm,
                             "degree": nd["degree"], "kind": nd["kind"]})
        if nd["degree"] >= 2:
            discs.append((pt_mm[0], pt_mm[1], half_width_mm))

    return {
        "to_mm": to_mm,
        "half_width_mm": half_width_mm,
        "disc_r_mm": half_width_mm,
        "strips": strips,
        "discs": discs,
        "nodes": node_records,
    }


# --------------------------------------------------------------------------- #
#  Pure-python 2D geometry: segment/quad intersection + point-in-polygon
# --------------------------------------------------------------------------- #
def _orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_seg(a, b, c, eps=1e-9):
    """Is c on segment a-b (assuming collinear)?"""
    return (min(a[0], b[0]) - eps <= c[0] <= max(a[0], b[0]) + eps and
            min(a[1], b[1]) - eps <= c[1] <= max(a[1], b[1]) + eps)


def segments_intersect(p1, p2, p3, p4, eps=1e-9):
    """Proper OR improper (touching) intersection of segments p1-p2 and p3-p4."""
    d1 = _orient(p3, p4, p1)
    d2 = _orient(p3, p4, p2)
    d3 = _orient(p1, p2, p3)
    d4 = _orient(p1, p2, p4)
    if ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and \
       ((d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)):
        return True
    if abs(d1) <= eps and _on_seg(p3, p4, p1, eps):
        return True
    if abs(d2) <= eps and _on_seg(p3, p4, p2, eps):
        return True
    if abs(d3) <= eps and _on_seg(p1, p2, p3, eps):
        return True
    if abs(d4) <= eps and _on_seg(p1, p2, p4, eps):
        return True
    return False


def point_in_polygon(pt, polygon):
    """Ray-cast point-in-polygon (boundary result not guaranteed)."""
    x, y = pt
    inside = False
    n = len(polygon)
    for i in range(n):
        ax, ay = polygon[i]
        bx, by = polygon[(i + 1) % n]
        if (ay > y) != (by > y):
            x_cross = ax + (y - ay) * (bx - ax) / (by - ay)
            if x_cross > x:
                inside = not inside
    return inside


def segment_hits_polygon(p, q, polygon, eps=1e-9):
    """Does open segment p-q touch/cross a (convex or simple) polygon? True if it
    crosses any edge OR an endpoint lies inside."""
    n = len(polygon)
    for i in range(n):
        a = polygon[i]
        b = polygon[(i + 1) % n]
        if segments_intersect(p, q, a, b, eps):
            return True
    if point_in_polygon(p, polygon) or point_in_polygon(q, polygon):
        return True
    return False


def point_in_disc(pt, disc, eps=1e-9):
    cx, cy, r = disc
    return math.hypot(pt[0] - cx, pt[1] - cy) <= r + eps


def segment_hits_disc(p, q, disc, eps=1e-9):
    """Does segment p-q come within radius r of the disc center (i.e. touch/cross
    the disc)?"""
    cx, cy, r = disc
    ax, ay = p
    bx, by = q
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 <= 0.0:
        return math.hypot(ax - cx, ay - cy) <= r + eps
    t = ((cx - ax) * dx + (cy - ay) * dy) / L2
    t = max(0.0, min(1.0, t))
    fx, fy = ax + t * dx, ay + t * dy
    return math.hypot(fx - cx, fy - cy) <= r + eps
