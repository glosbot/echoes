"""
TE Sign - outline polygon utilities (phase 2).

Wraps the outline contract module `te_sign_v3_outline_data` (authored separately):

    OUTLINE_POLYGON_SVG  list of (x, y) tuples, SVG units, simple closed
                         polygon, no repeated closing vertex
    OUTLINE_BBOX_SVG     (19.0, 47.0, 757.502, 992.0) - artwork extents
    OUTLINE_SOURCE_NOTE  provenance string

Pure Python (no adsk) so the polygon math is testable outside Fusion.
The import below fails loudly if the contract module is absent - no
fallback outline is invented here (P0: no silent fallbacks). The CCW
normalization in `outline_polygon_mm` is defensive validation of the
contract's orientation clause, not a fallback.
"""
import math

import te_sign_v3_outline_data as outline_data


def svg_to_mm_factory(width_mm, height_mm):
    """Return the standard SVG->mm transform for a sign of the given GT size.

    x_mm = (x_svg - bbox.x0) * sx,  y_mm = (bbox.y1 - y_svg) * sy  (Y flipped up)
    with sx = width_mm / bbox_width, sy = height_mm / bbox_height.
    Same anisotropic transform as the phase-1 trace (te_sign_v3.py).
    """
    x0, y0, x1, y1 = outline_data.OUTLINE_BBOX_SVG
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"Degenerate OUTLINE_BBOX_SVG: {outline_data.OUTLINE_BBOX_SVG}")
    sx = float(width_mm) / (x1 - x0)
    sy = float(height_mm) / (y1 - y0)

    def to_mm(pt):
        return ((pt[0] - x0) * sx, (y1 - pt[1]) * sy)

    return to_mm


def signed_area(polygon):
    """Shoelace signed area. Positive = counter-clockwise."""
    area = 0.0
    n = len(polygon)
    for i in range(n):
        ax, ay = polygon[i]
        bx, by = polygon[(i + 1) % n]
        area += ax * by - bx * ay
    return area / 2.0


def outline_polygon_mm(width_mm, height_mm):
    """The sign silhouette in mm, validated and normalized to CCW.

    Validation (fails loudly): at least 3 vertices, no repeated closing
    vertex, non-degenerate area. Orientation is normalized to CCW by a
    signed-area check (defensive validation of the data contract).
    """
    src = outline_data.OUTLINE_POLYGON_SVG
    if len(src) < 3:
        raise ValueError(f"OUTLINE_POLYGON_SVG has {len(src)} vertices, need >= 3")
    if src[0] == src[-1]:
        raise ValueError("OUTLINE_POLYGON_SVG repeats its closing vertex; contract forbids that")

    to_mm = svg_to_mm_factory(width_mm, height_mm)
    pts = [to_mm(p) for p in src]

    area = signed_area(pts)
    if abs(area) < 1e-6:
        raise ValueError(f"Outline polygon is degenerate (area {area} mm^2)")
    if area < 0.0:
        pts = list(reversed(pts))
    return pts


def polygon_bbox(polygon):
    xs = [p[0] for p in polygon]
    ys = [p[1] for p in polygon]
    return min(xs), min(ys), max(xs), max(ys)


def point_in_polygon(pt, polygon):
    """Ray-casting point-in-polygon (boundary points are not guaranteed)."""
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


def distance_point_to_segment(pt, a, b):
    px, py = pt
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 0.0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / seg_len_sq
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def min_distance_to_boundary(pt, polygon):
    """Minimum distance from a point to the polygon boundary."""
    n = len(polygon)
    return min(
        distance_point_to_segment(pt, polygon[i], polygon[(i + 1) % n])
        for i in range(n)
    )


def interior_point_mm(polygon, clearance_mm=0.0):
    """A point strictly inside the polygon, at least clearance_mm from the
    boundary. Scanline construction: intersect horizontal lines at several
    heights with the polygon edges and take midpoints of the inside spans
    (guaranteed interior); keep the candidate with the largest boundary
    clearance. Raises loudly if no candidate satisfies the clearance."""
    _, ymin, _, ymax = polygon_bbox(polygon)
    n = len(polygon)

    best_pt, best_clear = None, -1.0
    fractions = (0.5, 0.45, 0.55, 0.4, 0.6, 0.35, 0.65, 0.3, 0.7, 0.25, 0.75, 0.2, 0.8)
    for f in fractions:
        y = ymin + (ymax - ymin) * f
        crossings = []
        for i in range(n):
            ax, ay = polygon[i]
            bx, by = polygon[(i + 1) % n]
            if (ay > y) != (by > y):
                crossings.append(ax + (y - ay) * (bx - ax) / (by - ay))
        crossings.sort()
        for k in range(0, len(crossings) - 1, 2):
            mid = ((crossings[k] + crossings[k + 1]) / 2.0, y)
            clear = min_distance_to_boundary(mid, polygon)
            if clear > best_clear:
                best_pt, best_clear = mid, clear

    if best_pt is None or best_clear < clearance_mm:
        raise ValueError(
            f"No interior point with clearance >= {clearance_mm} mm found "
            f"(best clearance {best_clear:.2f} mm)")
    return best_pt
