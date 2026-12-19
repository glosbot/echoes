"""
TE Sign v3 — 1/4" DOWEL registration (PURE).

The layered wall + the back panel are pinned with vertical 1/4" dowels so the
stack registers during glue-up:

  * board-to-board / layer-to-layer: a dowel axis on the LIP CENTERLINE (inset
    lip_w/2 from the outer edge) runs UP through the wall layer stack (through-holes
    in every wall layer at that xy) — INCLUDING the top LIP layer, whose narrow
    outer band the old wall_thk/2 (seat) centerline missed. This keeps every flat
    layer, incl. wall_L{n}_A/B, aligned on the same dowels during glue-up.
  * wall-to-back-panel: the SAME axes continue into the back panel as a BLIND
    pocket (a dowel bottoms in the back panel but must NOT break through its rear
    face) — `dowel_pocket_depth_mm()` guards the pocket depth <= back_thk - 6 mm.

Pure Python (no adsk / shapely). Placement rides te_sign_v3_walls.groove_band_
centerline (the wall-ring centerline, single source). z is out of scope here — the
dowel axes are 2D (x, y) + per-layer/back-panel hole DEPTHS; te_sign_v3_stack owns
the z-stack. Deterministic; loud on any breach (P0: no silent fallback).
"""
import math

import te_sign_v3_stack as stack
import te_sign_v3_walls as walls
import te_sign_v3_outline as outline
import te_sign_v3_seams as seams


# 1/4" dowel (design choice). OD drives the fastener keep-out (>= 2*insert_od).
DOWEL_DIAMETER_MM = 6.35                       # 1/4"
DOWEL_RADIUS_MM = DOWEL_DIAMETER_MM / 2.0

# Blind-pocket guard: a dowel bottoming in the back panel must leave >= this much
# solid behind it (so it never breaks the rear face). Plan matrix row 8:
# depth <= back_thk - 6.
DOWEL_BACK_MARGIN_MM = 6.0

# Each physical wall CUT PIECE (cut-group run / default edge / seam half) gets AT
# MOST 3 dowel alignment axes — near-start, middle, near-end along its OWN
# centerline. A dowel sits >= DOWEL_END_MARGIN_MM from a piece
# END (clears the miter corner + the exporter's corner-snap window). There is no
# spacing knob: the 3-per-piece rule is the single count driver.
#
# Silhouette dowels ride the LIP centerline (inset lip_w/2 from the outer edge),
# NOT the seat wall_thk/2 centerline — so one dowel registers EVERY layer including
# the top LIP layer (wall_L{n}_A/B). The narrower groove (20.5 mm) leaves a wider
# lip band (17.6 mm) so a 6.35 mm dowel at the lip centerline sits fully inside both
# the lip band [0, lip_w] and the seat band [0, wall_thk].
DOWEL_END_MARGIN_MM = 40.0

# Smallest lip band that can still host a dowel with a bit of margin either side.
_DOWEL_LIP_MARGIN_MM = 2.0


def dowel_pocket_depth_mm(back_thickness_mm=None, requested_depth_mm=None):
    """Depth (mm) of the BLIND dowel pocket in the back panel. The pocket must
    bottom out with >= DOWEL_BACK_MARGIN_MM of solid behind it, so
    depth <= back_thk - DOWEL_BACK_MARGIN_MM (validation matrix row 8).

    Default (requested None) returns the MAX legal blind depth. A requested depth
    is validated loudly (no silent clamp): must be > 0 and <= the max."""
    back = stack.BACK_PANEL_THICKNESS_MM if back_thickness_mm is None else float(back_thickness_mm)
    max_depth = back - DOWEL_BACK_MARGIN_MM
    if max_depth <= 0.0:
        raise ValueError(
            f"dowel_pocket_depth_mm: back panel {back} mm too thin for a blind "
            f"pocket with a {DOWEL_BACK_MARGIN_MM} mm rear margin")
    if requested_depth_mm is None:
        return max_depth
    d = float(requested_depth_mm)
    if d <= 0.0:
        raise ValueError(f"dowel pocket depth must be > 0, got {d} mm")
    if d > max_depth + 1e-9:
        raise ValueError(
            f"dowel pocket depth {d} mm exceeds max blind depth {max_depth} mm "
            f"(back_thk {back} - {DOWEL_BACK_MARGIN_MM} mm rear margin) — would "
            f"break the rear face")
    return d


def _polyline_arclen(pts):
    return sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
               for i in range(len(pts) - 1))


def _point_at_arclen(pts, target):
    """The point at arc length `target` along an open polyline (clamped)."""
    acc = 0.0
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        if acc + d >= target - 1e-9 or i == len(pts) - 2:
            t = 0.0 if d <= 1e-9 else max(0.0, min(1.0, (target - acc) / d))
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        acc += d
    return pts[-1]


def _dowels_along(pts):
    """AT MOST 3 dowel points along a centerline polyline — near-start, middle,
    near-end (start/end at DOWEL_END_MARGIN_MM from the ends). A short piece drops
    to 2 (both margins) or 1 (midpoint). Loud on a zero-length centerline."""
    L = _polyline_arclen(pts)
    if L <= 1e-6:
        raise ValueError("_dowels_along: zero-length piece centerline")
    m = DOWEL_END_MARGIN_MM
    if L >= 2.0 * m + 100.0:
        targets = [m, L / 2.0, L - m]
    elif L >= 2.0 * m:
        targets = [m, L - m]
    else:
        targets = [L / 2.0]
    return [_point_at_arclen(pts, t) for t in targets]


def _dowel_inset_mm(wall_thk, groove_w):
    """Inset (mm from the outer edge) of the silhouette dowel axis = the LIP
    centerline, lip/2, where lip = wall_thk - groove_w. RAISE loudly if the lip band
    is too narrow to host a dowel with margin (the dowel wouldn't fit the lip)."""
    lip = float(wall_thk) - float(groove_w)
    min_lip = DOWEL_DIAMETER_MM + 2.0 * _DOWEL_LIP_MARGIN_MM
    if lip <= min_lip:
        raise ValueError(
            f"_dowel_inset_mm: lip band = wall_thk({wall_thk}) - groove_w({groove_w}) "
            f"= {lip} mm too narrow for a {DOWEL_DIAMETER_MM} mm dowel with a "
            f"{_DOWEL_LIP_MARGIN_MM} mm margin each side (need > {min_lip} mm)")
    return lip / 2.0


def board_dowel_axes(width_mm, height_mm, seam, wall_thk=None, groove_w=None):
    """Per physical wall CUT PIECE (cut-group run / default edge / seam half): AT
    MOST 3 dowel alignment axes — near-start, middle, near-end along that piece's
    OWN centerline. Silhouette pieces ride the LIP centerline (outline offset inward
    by lip_w/2 over the run) so one dowel registers every layer incl. the top lip
    layer; seam pieces ride the half-ribbon mid-line (seat-only, unchanged).
    Returns [{"piece_id", "half", "axes_mm": [(x,y), ...]}, ...]."""
    wt = stack.OUTER_WALL_THICKNESS_MM if wall_thk is None else float(wall_thk)
    gw = walls.DEFAULT_GROOVE_WIDTH_MM if groove_w is None else float(groove_w)
    inset = _dowel_inset_mm(wt, gw)
    op = outline.outline_polygon_mm(width_mm, height_mm)
    boards, _lc, _g, _s = walls.wall_boards_mm(width_mm, height_mm, seam)
    pieces = walls.board_runs(boards)
    seam_polyline = [tuple(p) for p in seam["polyline_mm"]]
    toward = {
        "A": outline.interior_point_mm(
            [(float(x), float(y)) for x, y in seam["poly_A_mm"]], clearance_mm=wt),
        "B": outline.interior_point_mm(
            [(float(x), float(y)) for x, y in seam["poly_B_mm"]], clearance_mm=wt),
    }
    out = []
    for p in pieces:
        if p["kind"] == "silhouette":
            cl = walls.piece_centerline_at_inset_mm(op, p["edge_indices"], inset)
        else:
            cl = seams.offset_polyline_one_side(
                seam_polyline, walls.SEAM_WALL_THICKNESS_MM / 2.0, toward[p["half"]])
        out.append({"piece_id": p["piece_id"], "half": p["half"],
                    "axes_mm": _dowels_along(cl)})
    return out


def dowel_axes(width_mm, height_mm, seam, wall_thk=None, groove_w=None):
    """The vertical dowel axes (x, y) per half — AT MOST 3 per physical wall CUT
    PIECE (start/mid/end), aggregated per half. Returns
    {"A": [(x,y), ...], "B": [(x,y), ...]}.

    Shared by the wall layer through-holes, the back-panel blind pockets, the CNC
    drill marks, and the fastener keep-outs (one continuous axis per dowel)."""
    per_board = board_dowel_axes(width_mm, height_mm, seam, wall_thk=wall_thk,
                                 groove_w=groove_w)
    out = {"A": [], "B": []}
    for b in per_board:
        out[b["half"]].extend(b["axes_mm"])
    for tag in ("A", "B"):
        if not out[tag]:
            raise ValueError(f"dowel_axes: half {tag} produced no dowel axes")
    return out


def layer_through_holes(width_mm, height_mm, seam, n, wall_thk=None, groove_w=None):
    """Per WALL LAYER (1..n) and half, the list of dowel THROUGH-hole centers +
    radius. Every wall layer gets a through-hole at every dowel axis so the flat
    layers register on the dowels during glue-up.

    Returns a list of dicts:
      {"layer": i, "half": "A"|"B", "holes_mm": [(x,y), ...],
       "radius_mm": DOWEL_RADIUS_MM, "through": True}
    Loud (P0) via stack on n out of range."""
    n = stack._validate_wall_layer_count(n)
    axes = dowel_axes(width_mm, height_mm, seam, wall_thk=wall_thk, groove_w=groove_w)
    out = []
    for h in ("A", "B"):
        for i in range(1, n + 1):
            out.append({
                "layer": i, "half": h,
                "holes_mm": list(axes[h]),
                "radius_mm": DOWEL_RADIUS_MM,
                "through": True,
            })
    return out


def back_panel_pockets(width_mm, height_mm, seam,
                       back_thickness_mm=None, pocket_depth_mm=None,
                       wall_thk=None, groove_w=None):
    """The BLIND dowel pockets in the back panel (one per dowel axis, per half).
    Depth is guarded by dowel_pocket_depth_mm (<= back_thk - 6). Returns
      {"A": {"holes_mm": [...], "radius_mm": r, "depth_mm": d, "blind": True},
       "B": {...}}."""
    depth = dowel_pocket_depth_mm(back_thickness_mm, pocket_depth_mm)
    axes = dowel_axes(width_mm, height_mm, seam, wall_thk=wall_thk, groove_w=groove_w)
    return {h: {"holes_mm": list(axes[h]), "radius_mm": DOWEL_RADIUS_MM,
                "depth_mm": depth, "blind": True}
            for h in ("A", "B")}


def dowel_keepout_radius_mm(insert_od_mm):
    """The min center-distance a FASTENER must keep from any dowel (validation matrix
    row 7): >= 2 * insert_od (the boss/insert must not collide with a dowel)."""
    return 2.0 * float(insert_od_mm)
