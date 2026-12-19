"""
TE Sign outer silhouette polygon — derived data module (no adsk imports).

Contract (consumed by the 00_outline layer / back-panel code):
  - OUTLINE_POLYGON_SVG: list of (x, y) tuples in SVG units (te_logo.svg
    frame, viewBox 0 0 762 999, Y DOWN). Simple closed polygon; the
    closing point is NOT repeated. Ordered so that after the standard
    TE Sign transform to Fusion mm space —
        x_mm = (x - 19.0) * sx,  y_mm = (992.0 - y) * sy   (Y flipped)
    — the polygon is COUNTERCLOCKWISE (positive signed area).
  - OUTLINE_BBOX_SVG: (min_x, min_y, max_x, max_y) of the polygon; equals
    the 73-segment network bbox exactly.
  - OUTLINE_SOURCE_NOTE: provenance string.

Derivation (a one-off script, not shipped): it parses GT_SEGMENTS_SVG out of
te_sign_v3.py (ast, offline), snaps endpoints at 2.0 SVG units, splits
segments at mid-span intersections, traces the outer face of the planar
graph with the angular-sweep half-edge rule, prunes dead-end spurs, and
verifies simplicity, exact bbox match, and containment of all segment
endpoints before regenerating this file. Do not edit by hand — rerun the
derivation script instead.
"""

OUTLINE_POLYGON_SVG = [
    (19.0, 330.5),
    (132.0, 453.5),
    (133.0, 455.5),
    (156.498, 580.0),
    (242.398, 622.0),
    (253.998, 738.0),
    (305.498, 812.5),
    (368.998, 992.0),
    (459.998, 831.5),
    (512.998, 705.0),
    (596.998, 622.0),
    (652.498, 580.0),
    (652.498, 513.0),
    (757.502, 330.5),
    (634.998, 277.0),
    (607.498, 215.0),
    (550.73, 225.983),
    (534.96, 188.253),
    (495.429, 145.751),
    (445.855, 168.876),
    (390.766, 145.751),
    (376.48, 157.136),
    (356.998, 91.0),
    (329.998, 65.0),
    (310.998, 47.0),
    (275.5, 110.0),
    (242.398, 171.846),
    (209.159, 197.871),
    (166.5, 228.5),
    (153.498, 237.0),
    (91.5, 277.0),
    (87.5, 281.0),
]

OUTLINE_BBOX_SVG = (19.0, 47.0, 757.502, 992.0)

OUTLINE_SOURCE_NOTE = 'Derived 2026-07-01 by the derivation script from the 73 GT_SEGMENTS_SVG centerlines in te_sign_v3.py: endpoint snap tol 2.0 SVG units, 2 mid-span crossing(s) + 9 T-junction(s) split, outer face traced by angular sweep, 0 dead-end spur vertices pruned. 32 vertices.'
