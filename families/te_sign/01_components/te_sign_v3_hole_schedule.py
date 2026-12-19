"""
TE Sign v3 — HOLE SCHEDULE (PURE, single source for etched type-tag labels).

Tags every hole with a short label naming its TYPE, so the CNC-cut labels etched
beside each hole tell the shop what the hole is FOR during glue-up. CHUNK 2 FIVE fixed type-tags, each etched on the CORRECT face of the
CORRECT piece — a repeated per-family tag (NOT a unique per-hole number):

  tag  family            single source (placement)                 piece      etch FACE (z)
  ---  ----------------  -----------------------------------------  ---------  -------------------------------
  D1   dowel             dowels.dowel_axes(...,groove_w=...)        BP_A/BP_B  back-panel LED-mount top (Z1)
  F1   tier1_clearance   fasteners.place_fasteners(...)             PB_A/PB_B  panels_base BOTTOM (groove z0)
  F2   tier2_clearance   fasteners.place_base_fasteners(...)        BP_A/BP_B  back-panel LED-mount top (Z1)
  T1   insert_top        SAME xy as F1                              TD_A/TD_B  top-design BOTTOM (v3 z0)
  T2   insert_base       SAME xy as F2                              PB_A/PB_B  panels_base BOTTOM (groove z0)

F1↔T1 and F2↔T2 SHARE the screw axis (the clearance tag rides the ENTRY piece, the
insert tag the RECEIVING piece):
  * F1 (clearance in the panels_base entry face) ↔ T1 (insert bore in the top design
    it threads into) — SAME xy (`tier1` placement) — assert coaxial in tests.
  * F2 (clearance in the back panel entry face) ↔ T2 (insert bore in the panels_base
    it threads into) — SAME xy (`tier2` placement) — assert coaxial in tests.

The hole positions come from the SAME single sources every other consumer cuts:
  * dowels  = te_sign_v3_dowels.dowel_axes(...)          (per-half "A"/"B" keys)
  * tier1   = te_sign_v3_fasteners.place_fasteners(...)
  * tier2   = te_sign_v3_fasteners.place_base_fasteners(..., tier1_placement=...)
so the labels always point at the REAL holes. The `groove_w` passed to
dowel_axes MUST be the reconciled `pb_border + pb_fit` the back panel uses, else
the D labels drift off the pockets.

The label OFFSET (`_label_xy`) stays inside the owning SEAM HALF polygon (poly_A /
poly_B). Every layer (back panel, panels_base, top design) splits on the ONE global
seam, so a label offset that clears the seam-half boundary is valid for the SAME
half of ALL THREE pieces — one offset serves BP_x, PB_x, and TD_x alike.

Pure Python (no adsk / shapely / numpy). Reuses outline.point_in_polygon /
outline.min_distance_to_boundary / outline.outline_polygon_mm and the seam's own
per-half polygons for the label-offset direction. Deterministic; loud on breach
(P0: no silent fallback). R4 / the build book will reuse this module — keep it
pure.
"""
import math

import te_sign_v3_dowels as dowels
import te_sign_v3_fasteners as fasteners
import te_sign_v3_outline as outline
import te_sign_v3_stack as stack


# Radial clear (mm) added beyond the insert radius when placing a label so a
# ~10 mm glyph never runs off the piece edge nor overlaps the hole it names.
LABEL_CLEAR_MM = 4.0


def _distance_point_to_segment_foot(pt, a, b):
    """The closest point (foot) on segment a-b to `pt`, and the distance to it."""
    px, py = pt
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 0.0:
        return (ax, ay), math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / seg_len_sq
    t = max(0.0, min(1.0, t))
    fx, fy = ax + t * dx, ay + t * dy
    return (fx, fy), math.hypot(px - fx, py - fy)


def _boundary_foot(pt, polygon):
    """The closest point ON the polygon boundary to `pt` (the foot of the
    perpendicular to the nearest edge). Pure; loud on a degenerate polygon."""
    n = len(polygon)
    if n < 3:
        raise ValueError(f"_boundary_foot: polygon needs >= 3 vertices, got {n}")
    best_foot, best_d = None, float("inf")
    for i in range(n):
        foot, d = _distance_point_to_segment_foot(pt, polygon[i], polygon[(i + 1) % n])
        if d < best_d:
            best_foot, best_d = foot, d
    return best_foot


def _label_xy(pt, polygon, offset_mm):
    """Offset `pt` radially INWARD (away from the nearest boundary) by
    offset_mm. The inward direction is (pt - nearest boundary foot), normalized.
    Loud if the point sits ON the boundary (no well-defined inward direction)."""
    fx, fy = _boundary_foot(pt, polygon)
    vx, vy = pt[0] - fx, pt[1] - fy
    mag = math.hypot(vx, vy)
    if mag <= 1e-9:
        raise ValueError(
            f"_label_xy: hole {pt} sits on the piece boundary; no inward "
            f"direction for its label")
    ux, uy = vx / mag, vy / mag
    return (pt[0] + ux * offset_mm, pt[1] + uy * offset_mm)


# The five fixed type-tags, in FAMILY-MAJOR order. Each entry:
#   (tag, family, piece_prefix, face_key)
# `face_key` names how to resolve the etch face z per n (resolved by _face_z).
#   "back_panel_z1" -> back-panel LED-mount top (BACK_PANEL_Z1_MM)
#   "panels_base_z0" -> panels_base bottom (wall_groove_z0_mm(n))
#   "top_design_z0"  -> top-design bottom (top_design_v3_z0_mm(n))
_FAMILIES = [
    ("D1", "dowel",           "BP", "back_panel_z1"),
    ("F1", "tier1_clearance", "PB", "panels_base_z0"),
    ("F2", "tier2_clearance", "BP", "back_panel_z1"),
    ("T1", "insert_top",      "TD", "top_design_z0"),
    ("T2", "insert_base",     "PB", "panels_base_z0"),
]


def _face_z(face_key, n):
    """The model-space z (mm) of the etch face for a family, resolved per n. Loud
    on an unknown key (P0). Faces:
      back_panel_z1  = BACK_PANEL_Z1_MM        (back-panel LED-mount top)
      panels_base_z0 = wall_groove_z0_mm(n)    (panels_base bottom = the groove floor)
      top_design_z0  = top_design_v3_z0_mm(n)  (top-design bottom = the flush plane)
    """
    if face_key == "back_panel_z1":
        return stack.BACK_PANEL_Z1_MM
    if face_key == "panels_base_z0":
        return stack.wall_groove_z0_mm(n)
    if face_key == "top_design_z0":
        return stack.top_design_v3_z0_mm(n)
    raise ValueError(f"hole_schedule: unknown face key {face_key!r}")


def hole_schedule(width_mm, height_mm, seam, n, cfg=None, groove_w=None):
    """The etched hole schedule for the FIVE type-tag families (CHUNK 2).

    Returns:
      {"rows": [{"id": "D1"|"F1"|"F2"|"T1"|"T2",
                 "family": "dowel"|"tier1_clearance"|"tier2_clearance"
                            |"insert_top"|"insert_base",
                 "half": "A"|"B",
                 "xy_mm": (x, y),            # the REAL hole center
                 "label_xy_mm": (x, y),      # glyph anchor, offset inward
                 "piece": "BP_A"|"BP_B"|"PB_A"|"PB_B"|"TD_A"|"TD_B",
                 "face": <z_mm>}, ...],      # the etch face z (per family)
       "counts": {"D1": int, "F1": int, "F2": int, "T1": int, "T2": int}}

    Rows are FAMILY-MAJOR (all D1, then F1, F2, T1, T2), half A before half B,
    within a half in the natural emission order (dowels in dowel_axes order;
    fasteners in placement-list order). Each row carries the fixed family tag as
    its "id" (repeated on every hole of that family), the owning piece, and the
    etch FACE z. F1 and T1 iterate the SAME `tier1` placement list (coaxial);
    F2 and T2 the SAME `tier2` list — so a screw's clearance tag (entry piece) and
    insert tag (receiving piece) sit on the same axis.

    `cfg` is the SAME fastener cfg the consumers assemble (drives insert_od,
    counts, keep-outs). `groove_w` MUST be the reconciled `pb_border + pb_fit`
    the back panel uses for its dowel pockets. Pure + deterministic; loud on any
    breach (P0)."""
    c = fasteners._cfg(cfg)
    insert_od = float(c["insert_od_mm"])
    offset = insert_od / 2.0 + LABEL_CLEAR_MM

    # The two seam-half polygons — every split layer (back panel / panels_base /
    # top design) splits on the ONE global seam, so a label offset that stays
    # inside seam-half "A"/"B" is valid for the SAME half of ALL THREE pieces.
    poly = {
        "A": [(float(x), float(y)) for x, y in seam["poly_A_mm"]],
        "B": [(float(x), float(y)) for x, y in seam["poly_B_mm"]],
    }

    # --- the placement single sources, per half, in emission order ------------
    axes = dowels.dowel_axes(width_mm, height_mm, seam, groove_w=groove_w)
    dowel_pts = {h: [tuple(p) for p in axes[h]] for h in ("A", "B")}

    tier1 = fasteners.place_fasteners(width_mm, height_mm, seam, n, cfg=c)
    tier1_pts = {h: [tuple(f["xy_mm"]) for f in tier1.get(h, [])] for h in ("A", "B")}

    tier2 = fasteners.place_base_fasteners(
        width_mm, height_mm, seam, n, cfg=c, tier1_placement=tier1)
    tier2_pts = {h: [tuple(f["xy_mm"]) for f in tier2.get(h, [])] for h in ("A", "B")}

    # F1↔T1 share the tier1 list; F2↔T2 share the tier2 list (coaxial by
    # construction — a screw's clearance + insert tags ride one axis).
    pts_by_family = {
        "dowel": dowel_pts,
        "tier1_clearance": tier1_pts,
        "insert_top": tier1_pts,
        "tier2_clearance": tier2_pts,
        "insert_base": tier2_pts,
    }

    rows = []
    counts = {tag: 0 for (tag, _f, _p, _fk) in _FAMILIES}
    for tag, family, piece_prefix, face_key in _FAMILIES:
        by_half = pts_by_family[family]
        face_z = _face_z(face_key, n)
        cnt = 0
        for half in ("A", "B"):            # family-major: all A, then all B
            piece = f"{piece_prefix}_{half}"
            piece_poly = poly[half]
            for pt in by_half[half]:
                cnt += 1
                rows.append({
                    "id": tag,             # fixed family tag (repeated), not unique
                    "family": family,
                    "half": half,
                    "xy_mm": (round(pt[0], 3), round(pt[1], 3)),
                    "label_xy_mm": tuple(round(v, 3)
                                         for v in _label_xy(pt, piece_poly, offset)),
                    "piece": piece,
                    "face": round(face_z, 3),
                })
        counts[tag] = cnt

    return {"rows": rows, "counts": counts}
