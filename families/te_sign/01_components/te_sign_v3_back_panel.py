"""
TE Sign - card 00: Outline / Back Panel (phase 2 + v3 split).

Draws the sign silhouette as sketch "00_outline" (the layer-stack naming
convention from the design intent) and extrudes it into the 3/4" (19.05 mm)
plywood back panel, z 0 -> 19.05. The back panel is the LED mounting surface.

v3 SPLIT: the original sign (81.75" wide) is too wide for a
5x10 sheet, so the back panel is CUT IN 2 PIECES. The two halves are joined by
SPLICE PLATES on the REAR face (z below 0, outside the light path) that straddle
the seam. Piece polygons come from te_sign_v3_panels.back_panel_pieces_mm (same
offline geometry the panel/fit checks use — single source of truth).

v3.3 GLOBAL SEAM MODE: the back panel splits on the ONE GLOBAL
seam chosen by `seam_mode` (a single global param — jagged / vertical / horizontal)
that reshapes the WHOLE fixture. The SAME polyline (te_sign_v3_seams.get_seam_polyline)
splits the panels_base holder + top design, so the fixture always has exactly one
seam line. Pieces are `BP_A` / `BP_B` in ALL modes (A = the half with the lower-
left-most silhouette point — deterministic). Rear splice plates cross the seam
roughly PERPENDICULAR per mode (horizontal plates for a ~vertical seam; vertical
plates for a horizontal seam), silhouette-clipped, on the rear face (hidden).

`back_panel_split` (default True) builds 2 bodies + splice plates; False builds
the single body (v2 behavior). Geometry sources: te_sign_v3_outline (silhouette) +
te_sign_v3_panels (seam split) + te_sign_v3_seams (global seam); z-spans from
te_sign_v3_stack.

LED PLACEMENT DIPS: `enable_led_dips` (default True) cuts a
small shallow witness pocket into the back panel's TOP face (z = BACK_PANEL_Z1_MM,
the LED-mounting/inward-facing surface) at every LED position from the panel
designer's saved state (00_gt/te_sign_v3_ribs_panels.json `leds.per_panel`, mm space
shared with the rest of the design — origin bottom-left, Y up). This is placement
ONLY, not a functional mount: the LED itself is expected to be tacked on
afterward (glue/staple/etc); the dip's only job is to let the CNC put every LED
at an ACCURATE position instead of hand-marking 200+ points. Each dip is a simple
cylindrical pocket (`led_dip_diameter_mm` / `led_dip_depth_mm`), cut shallow
enough to leave the panel's structural thickness intact. When the panel is
split (BP_A/BP_B), each LED position is routed to whichever piece's silhouette
polygon actually contains it (point-in-polygon against panels.back_panel_pieces_mm
— NOT the JSON's own per-panel seam_side tag, which is a display aid computed by
a slightly different centroid-vs-seam-line test and isn't the source of truth
for which physical body a point falls in).
"""
import json
import math
import os

import adsk.core
import adsk.fusion

import design_ops
import te_sign_v3_stack as stack
import te_sign_v3_outline as outline
import te_sign_v3_layers_common as common
import te_sign_v3_panels as panels
import te_sign_v3_strokes as strokes
import te_sign_v3_dowels as dowels        # 1/4" dowel geometry + blind-pocket guard
import te_sign_v3_fasteners as fasteners  # invisible back-screw placement + geometry
import te_sign_v3_hole_schedule as hole_schedule  # etched D1/F2 type-tag labels (single source)

_LED_JSON = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..", "00_gt", "te_sign_v3_ribs_panels.json"))


def _load_json(path=None):
    p = path or _LED_JSON
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    if data.get("design") not in ("te_sign", "te_sign_v3"):
        raise ValueError(f"{p} is for {data.get('design')!r}, expected 'te_sign'")
    return data


def load_led_positions_mm(path=None):
    """Every LED position (x_mm, y_mm) from the panel designer's saved state,
    flattened across all panels, in the same sign mm space (origin bottom-left,
    Y up) used everywhere else in the design. Prefers `leds.per_panel` (v3.2+
    ordered strands); falls back to the flat legacy `leds.pucks` list if a saved
    file predates per_panel. Raises loudly if the file is missing or has no LED
    data at all (P0: no silent fallback — an empty dip set would silently ship
    a back panel with zero placement guides)."""
    data = _load_json(path)
    leds = data.get("leds") or {}
    out = []
    for panel_entry in leds.get("per_panel") or []:
        for led in panel_entry.get("leds") or []:
            out.append((float(led["x_mm"]), float(led["y_mm"])))
    if not out:
        for puck in leds.get("pucks") or []:
            out.append((float(puck["x_mm"]), float(puck["y_mm"])))
    if not out:
        raise ValueError(f"LED positions JSON: no LEDs found in leds.per_panel or leds.pucks")
    return out


def load_led_strands_mm(path=None):
    """Every panel's ORDERED LED strand (start -> ... -> end), for engraving the
    lay-out path + direction. Returns [{"panel": "P1", "points": [(x,y), ...]}, ...],
    points in the same sign mm space as everything else. Only `leds.per_panel`
    carries ordering (the legacy flat `pucks` list has none), so a saved file
    without per_panel simply has no strands to draw (an older save predating the
    ordered-strand feature) -- not an error, just nothing to engrave."""
    data = _load_json(path)
    leds = data.get("leds") or {}
    out = []
    for panel_entry in leds.get("per_panel") or []:
        ordered = sorted(panel_entry.get("leds") or [], key=lambda l: l.get("i", 0))
        pts = [(float(l["x_mm"]), float(l["y_mm"])) for l in ordered]
        if len(pts) >= 2:
            out.append({"panel": panel_entry.get("panel", "?"), "points": pts})
    return out


def load_panel_polygons_mm(path=None):
    """Every panel's stitched boundary polygon (mm), for engraving the panel
    borders. Returns [{"id": "P1", "polygon_mm": [(x,y), ...]}, ...]. Skips
    panels with no stitched polygon (< 3 points) -- nothing to engrave for those."""
    data = _load_json(path)
    out = []
    for p in data.get("panels") or []:
        poly = [(float(x), float(y)) for x, y in (p.get("polygon_mm") or [])]
        if len(poly) >= 3:
            out.append({"id": p.get("id", "?"), "polygon_mm": poly})
    return out


def _arrow_triangle_mm(tip_mm, dir_unit, length_mm, width_mm):
    """A small filled isoceles triangle (mm) pointing along `dir_unit`, apex at
    `tip_mm`, base centered `length_mm` behind the apex, `width_mm` wide."""
    ux, uy = dir_unit
    nx, ny = -uy, ux
    tx, ty = tip_mm
    bx, by = tx - ux * length_mm, ty - uy * length_mm
    hw = width_mm / 2.0
    return [(tx, ty), (bx + nx * hw, by + ny * hw), (bx - nx * hw, by - ny * hw)]


class TeSignV3BackPanel:
    def __init__(self, component: adsk.fusion.Component):
        self.component = component
        self.design_ops = design_ops.DesignOps(component)

    @staticmethod
    def get_schema():
        # NOTE: the seam MODE is a SINGLE GLOBAL choice (`seam_mode`) on the
        # Generation card's GLOBAL section — it reshapes the WHOLE fixture (back
        # panel + holder + top together). It is NOT a per-layer param here; the
        # model reads it and passes it into build(). `back_panel_split` still gates
        # whether THIS layer splits at all.
        return [
            {"label": "3/4\" plywood (19.05 mm), CNC cut from the 00_outline silhouette", "type": "header"},
            {"label": "Split into 2 pieces (BP_A/BP_B) on the GLOBAL seam + rear splice plates", "type": "header"},
            {"label": "Split back panel (5x10 fit)", "key": "back_panel_split", "type": "bool", "default": True},
            {"label": "Splice plate count (along the seam)", "key": "back_brace_count", "type": "int", "default": 4, "min": 1, "max": 8, "step": 1},
            {"label": "Splice plate width (mm, along seam / in y)", "key": "back_brace_width_mm", "type": "float",
             "default": 160.0, "min": 30.0, "max": 400.0, "step": 10.0},
            {"label": "Splice plate thickness (mm, into rear)", "key": "back_brace_thickness_mm", "type": "float",
             "default": 19.05, "min": 6.0, "max": 40.0, "step": 1.0},
            {"label": "Splice plate span (mm, across seam / in x)", "key": "back_brace_span_mm", "type": "float",
             "default": 400.0, "min": 60.0, "max": 2500.0, "step": 50.0},
            {"label": "Splice plate inset from silhouette edge (mm)", "key": "back_brace_inset_mm", "type": "float",
             "default": 40.0, "min": 0.0, "max": 150.0, "step": 5.0},
            {"label": "LED placement dips - small witness pockets on the LED-mount face, CNC-accurate positions (placement only, not a mount)", "type": "header"},
            {"label": "Enable LED placement dips", "key": "enable_led_dips", "type": "bool", "default": True},
            {"label": "LED dip diameter (mm)", "key": "led_dip_diameter_mm", "type": "float",
             "default": 6.35, "min": 2.0, "max": 12.0, "step": 0.5},
            {"label": "LED dip depth (mm)", "key": "led_dip_depth_mm", "type": "float",
             "default": 1.5, "min": 0.5, "max": 10.0, "step": 0.5},
            {"label": "1/4\" dowel BLIND registration pockets (top face, guarded < back thickness) + invisible base-screw (F2) through-holes with rear head counterbores", "type": "header"},
            {"label": "Enable dowel registration pockets (blind, from the top face; <=3 per cut piece: start/mid/end)", "key": "enable_dowel_pockets", "type": "bool", "default": True},
            {"label": "Enable base-screw (F2) through-holes + rear head counterbores", "key": "enable_screw_holes", "type": "bool", "default": True},
            {"label": "Base-screw (F2) head counterbore diameter (mm, rear face)", "key": "screw_head_cb_dia_mm", "type": "float",
             "default": 14.0, "min": 8.0, "max": 24.0, "step": 0.5},
            {"label": "Panel borders + LED path engrave - very thin visual guide (assembly aid, not structural)", "type": "header"},
            {"label": "Enable panel border + LED path engrave", "key": "enable_panel_led_engrave", "type": "bool", "default": True},
            {"label": "Engrave line width (mm) - kept very thin", "key": "engrave_width_mm", "type": "float",
             "default": 0.6, "min": 0.3, "max": 2.0, "step": 0.1},
            {"label": "Engrave depth (mm) - shallow, thinner than the LED dips", "key": "engrave_depth_mm", "type": "float",
             "default": 0.3, "min": 0.1, "max": 2.0, "step": 0.1},
            {"label": "Etched hole labels - a short unique id (D#/F#/B#) etched beside every dowel + fastener hole on the LED-mount face (glue-up aid)", "type": "header"},
            {"label": "Enable etched hole labels (D# dowels / F# top screws / B# base screws)", "key": "enable_hole_labels", "type": "bool", "default": True},
            {"label": "Hole label glyph height (mm)", "key": "hole_label_char_mm", "type": "float",
             "default": 10.0, "min": 4.0, "max": 20.0, "step": 1.0},
            {"label": "Hole label etch depth (mm)", "key": "hole_label_depth_mm", "type": "float",
             "default": 0.3, "min": 0.1, "max": 2.0, "step": 0.1},
        ]

    @staticmethod
    def get_param_keys():
        return [p["key"] for p in TeSignV3BackPanel.get_schema() if "key" in p]

    @classmethod
    def get_defaults(cls):
        return {p["key"]: p["default"] for p in cls.get_schema() if "key" in p}

    def _build_piece(self, polygon_mm, name):
        sketch = common.create_sketch_at_z(self.component, f"00_{name}", stack.BACK_PANEL_Z0_MM)
        sketch.isComputeDeferred = True
        common.draw_polygon_mm(sketch, polygon_mm, stack.BACK_PANEL_Z0_MM)
        sketch.isComputeDeferred = False
        profile = common.single_profile(sketch, f" (back panel {name})")
        feat = self.design_ops.extrude_mm(
            profile, stack.BACK_PANEL_THICKNESS_MM, name=f"00_{name}_extrude")
        return common.body_of(feat, name), sketch

    def _cut_led_dips(self, body, polygon_mm, positions_mm, diameter_mm, depth_mm, tag):
        """Cut a field of small witness-pocket dips into `body`'s TOP face
        (z = BACK_PANEL_Z1_MM, the LED-mount surface) at every position in
        `positions_mm` that falls inside `polygon_mm`. ONE sketch + ONE cut
        feature for the whole field, not one feature per dip (see
        common.draw_circle_mm / common.all_profiles). Returns the count cut."""
        inside = [p for p in positions_mm if outline.point_in_polygon(p, polygon_mm)]
        if not inside:
            return 0
        r_mm = diameter_mm / 2.0
        sketch = common.create_sketch_at_z(
            self.component, f"00_{tag}_led_dips", stack.BACK_PANEL_Z1_MM)
        sketch.isComputeDeferred = True
        for x_mm, y_mm in inside:
            common.draw_circle_mm(sketch, x_mm, y_mm, stack.BACK_PANEL_Z1_MM, r_mm)
        sketch.isComputeDeferred = False
        profs = common.all_profiles(sketch, f" ({tag} LED dips)")
        self.design_ops.extrude_mm(
            profs, -depth_mm, name=f"00_{tag}_led_dips_cut",
            operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
            participant_bodies=body)
        return len(inside)

    def _cut_dowel_pockets(self, body, polygon_mm, positions_mm, diameter_mm,
                           depth_mm, tag):
        """Cut a field of 1/4" dowel BLIND registration pockets into `body`'s TOP
        face (z = BACK_PANEL_Z1_MM, the LED-mount / wall-facing surface) at every
        position in `positions_mm` inside `polygon_mm`. CLONED from _cut_led_dips
        (ONE sketch + ONE cut for the whole field, participantBodies scoped to just
        `body`), but for the wall-registration dowels: the layered wall drops onto
        these dowels, and the SAME axis continues as a through-hole in every wall
        layer (te_sign_v3_dowels — single source).

        BLIND guard (validation matrix row 8): the pocket is cut DOWN from the top face
        (-depth_mm) and MUST bottom out above the rear face — z_floor = z_top -
        depth > 0 — so it never breaks through the back. Loud otherwise (P0: no
        silent fallback — a through-dowel would punch the LED-mount face's rear).
        Returns the count cut."""
        inside = [p for p in positions_mm if outline.point_in_polygon(p, polygon_mm)]
        if not inside:
            return 0
        # Blind-floor assertion: the pocket floor must stay strictly above z=0.
        z_floor_mm = stack.BACK_PANEL_Z1_MM - depth_mm
        if z_floor_mm <= 0.0:
            raise ValueError(
                f"dowel pocket depth {depth_mm} mm would break the back panel rear "
                f"face (floor z {z_floor_mm} <= 0); back panel is "
                f"{stack.BACK_PANEL_THICKNESS_MM} mm — pocket must be blind")
        r_mm = diameter_mm / 2.0
        sketch = common.create_sketch_at_z(
            self.component, f"00_{tag}_dowel_pockets", stack.BACK_PANEL_Z1_MM)
        sketch.isComputeDeferred = True
        for x_mm, y_mm in inside:
            common.draw_circle_mm(sketch, x_mm, y_mm, stack.BACK_PANEL_Z1_MM, r_mm)
        sketch.isComputeDeferred = False
        profs = common.all_profiles(sketch, f" ({tag} dowel pockets)")
        self.design_ops.extrude_mm(
            profs, -depth_mm, name=f"00_{tag}_dowel_pockets_cut",
            operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
            participant_bodies=[body])
        return len(inside)

    def _cut_screw_holes(self, body, polygon_mm, axes_mm, clearance_dia_mm,
                         cb_dia_mm, cb_depth_mm, tag):
        """Cut the invisible back-screw features into `body` at every screw axis in
        `axes_mm` inside `polygon_mm` (routed by the SAME point-in-polygon the LED
        dips use). Two cuts, each ONE sketch + ONE cut, participantBodies scoped to
        just `body` (plain list):

          1. a THROUGH clearance hole (Ø clearance_dia_mm) for the screw shank — cut
             straight down through the full back-panel thickness (z_top -> below the
             rear face) so the screw passes cleanly;
          2. a rear-FACE head COUNTERBORE (Ø cb_dia_mm, depth cb_depth_mm) cut UP
             INTO the panel from the BACK face (z = BACK_PANEL_Z0_MM = 0) so the
             screw head recesses flush/below the rear face (nothing protrudes).

        Returns the count of screw axes cut (0 if none fall inside)."""
        inside = [p for p in axes_mm if outline.point_in_polygon(p, polygon_mm)]
        if not inside:
            return 0
        # 1) THROUGH clearance hole (top face down through the full thickness + a
        #    hair past the rear so it is a clean through-cut).
        r_clear_mm = clearance_dia_mm / 2.0
        through_mm = stack.BACK_PANEL_THICKNESS_MM + 1.0
        sk_c = common.create_sketch_at_z(
            self.component, f"00_{tag}_screw_holes", stack.BACK_PANEL_Z1_MM)
        sk_c.isComputeDeferred = True
        for x_mm, y_mm in inside:
            common.draw_circle_mm(sk_c, x_mm, y_mm, stack.BACK_PANEL_Z1_MM, r_clear_mm)
        sk_c.isComputeDeferred = False
        profs_c = common.all_profiles(sk_c, f" ({tag} screw clearance holes)")
        self.design_ops.extrude_mm(
            profs_c, -through_mm, name=f"00_{tag}_screw_holes_cut",
            operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
            participant_bodies=[body])
        # 2) Rear-FACE head counterbore (from z=0 UP into the panel by cb_depth_mm).
        #    Guard: the counterbore must stay blind (not reach the top face).
        if cb_depth_mm >= stack.BACK_PANEL_THICKNESS_MM:
            raise ValueError(
                f"screw head counterbore depth {cb_depth_mm} mm >= back panel "
                f"thickness {stack.BACK_PANEL_THICKNESS_MM} mm — would break through "
                f"the LED-mount face")
        r_cb_mm = cb_dia_mm / 2.0
        sk_cb = common.create_sketch_at_z(
            self.component, f"00_{tag}_screw_counterbore", stack.BACK_PANEL_Z0_MM)
        sk_cb.isComputeDeferred = True
        for x_mm, y_mm in inside:
            common.draw_circle_mm(sk_cb, x_mm, y_mm, stack.BACK_PANEL_Z0_MM, r_cb_mm)
        sk_cb.isComputeDeferred = False
        profs_cb = common.all_profiles(sk_cb, f" ({tag} screw counterbores)")
        self.design_ops.extrude_mm(
            profs_cb, cb_depth_mm, name=f"00_{tag}_screw_counterbore_cut",
            operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
            participant_bodies=[body])
        return len(inside)

    def _etch_hole_labels(self, piece_bodies, piece_polys, rows, char_mm, depth_mm):
        """Etch each hole's short id (D#/F#/B#) beside its hole on the LED-mount
        face. Per piece: ONE sketch `00_<name>_hole_labels` at BACK_PANEL_Z1_MM
        (same face as the LED dips / engrave), a SketchText per row routed to that
        piece by point-in-polygon on the row's HOLE center (row["xy_mm"]), then ONE
        shallow cut of depth_mm collecting those SketchTexts.

        `piece_bodies` = {name: body}, `piece_polys` = {name: polygon_mm}; `rows` is
        te_sign_v3_hole_schedule.hole_schedule(...)["rows"]. Text is NOT a
        sketch.profile — the SketchTexts are fed to the extrude input directly (a
        plain ObjectCollection); do NOT use all_profiles here. Returns
        {name: count} per piece.

        Guard: `depth_mm` must stay blind (< the back-panel thickness). The glyph
        box is char_mm tall and generously wide (len(id)+1 chars) so a multi-digit
        id never clips."""
        if depth_mm >= stack.BACK_PANEL_THICKNESS_MM:
            raise ValueError(
                f"hole label etch depth {depth_mm} mm >= back panel thickness "
                f"{stack.BACK_PANEL_THICKNESS_MM} mm — would break through")
        z1 = stack.BACK_PANEL_Z1_MM
        counts = {}
        for name, body in piece_bodies.items():
            poly_mm = piece_polys[name]
            here = [r for r in rows
                    if outline.point_in_polygon(r["xy_mm"], poly_mm)]
            if not here:
                counts[name] = 0
                continue
            sketch = common.create_sketch_at_z(
                self.component, f"00_{name}_hole_labels", z1)
            sketch.isComputeDeferred = True
            coll = adsk.core.ObjectCollection.create()
            for r in here:
                lx, ly = r["label_xy_mm"]
                # A left/middle-anchored box: char_mm tall, wide enough for the id.
                box_w = char_mm * (len(r["id"]) + 1) * 0.75
                st = common.draw_text_mm(
                    sketch, r["id"], lx, ly - char_mm / 2.0, z1,
                    char_mm, box_w, char_mm)
                coll.add(st)
            sketch.isComputeDeferred = False
            self.design_ops.extrude_mm(
                coll, -depth_mm, name=f"00_{name}_hole_labels_cut",
                operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
                participant_bodies=[body])
            counts[name] = len(here)
        return counts

    @staticmethod
    def _segment_membership(a_mm, b_mm, piece_polys):
        """Which piece(s) a segment a->b actually lies in, sampled at t=0.25/0.5/
        0.75 (not the endpoints, which can sit exactly ON a shared boundary --
        e.g. the outline -- and read as neither/both under ray-casting). A
        panel or LED path CAN genuinely straddle the current back-panel seam
        (verified this differs from the seam approved in the designer tool -- see the
        design intent); a straddling segment is drawn into BOTH pieces so the
        engraved line reads continuously on whichever physical board you're
        holding. Returns a (possibly empty) set of piece names."""
        hits = set()
        for t in (0.25, 0.5, 0.75):
            p = (a_mm[0] + (b_mm[0] - a_mm[0]) * t, a_mm[1] + (b_mm[1] - a_mm[1]) * t)
            for name, poly in piece_polys.items():
                if outline.point_in_polygon(p, poly):
                    hits.add(name)
        return hits

    def _cut_panel_led_engrave(self, piece_bodies, piece_polys, width_mm, height_mm,
                               engrave_width_mm, engrave_depth_mm):
        """Very thin, shallow engrave on the back panel's TOP face (same LED-mount
        surface as the placement dips): every panel's stitched border outline +
        every panel's ordered LED path (with a start ring, an end square, and one
        direction arrow), so LEDs can be laid per panel with much less chance of
        a wiring mistake. Assembly aid only -- not structural, not a functional
        mount (see the LED dips for that).

        Routes every individual border edge / path segment to whichever piece(s)
        its geometry actually falls in (`_segment_membership`), NOT by assuming a
        whole panel/path belongs to one piece -- some panels genuinely straddle
        the CURRENT algorithmic seam (different from the seam approved in the designer tool;
        see the design intent doc). ONE sketch + ONE cut feature per piece for
        everything (borders + paths + markers + arrows together), matching the
        LED-dip pattern. Returns {piece_name: shape_count}.
        """
        hw = engrave_width_mm / 2.0
        marker_r_mm = 5.0          # start-ring / end-square half-size
        arrow_len_mm, arrow_w_mm = 10.0, 6.0
        # A TINY join extension (scaled to this stroke's own half-width, NOT the
        # fixed EPS_CAP_MM=1.0mm used by top_design/panels_base -- that constant
        # was sized for their much wider strips, e.g. 19mm half-width; reused
        # as-is here it would extend PAST the thin 0.3mm-wide stroke by 3x+ its
        # own width, producing long overlapping slivers between consecutive
        # quads that made Fusion's boolean cut fail (ASM_INCONS_REL) on the
        # first attempt. Keep the quad-to-quad overlap minimal; the join DISC
        # (radius hypot(hw, eps), same formula as top_design_strokes_mm) is
        # what actually guarantees a gap-free corner.
        eps_mm = max(0.05, hw * 0.25)
        disc_r_mm = math.hypot(hw, eps_mm)

        # Per-piece accumulators: quads (rects/arrows/end-square frames as closed
        # point lists) + circle specs (cx, cy, r) for joints/discs/start-ring.
        quads = {name: [] for name in piece_polys}
        circles = {name: [] for name in piece_polys}
        skipped = 0

        def add_stroke_edges(pts_mm, closed):
            """Quad per segment (TINY eps extension at interior joints, FLUSH --
            0 extension -- at open-path free ends, which get their own start/end
            marker anyway) + a join disc per interior joint, routed per-segment."""
            n = len(pts_mm)
            edges = ([(pts_mm[i], pts_mm[(i + 1) % n]) for i in range(n)] if closed
                      else list(zip(pts_mm, pts_mm[1:])))

            def end_ext(i):
                # Interior joint (closed: every vertex; open: index 1..n-2) -> tiny
                # eps. Open-path free end (index 0 or n-1) -> flush (0).
                if closed:
                    return eps_mm
                return eps_mm if 0 < i < n - 1 else 0.0

            edge_hits = []
            for k, (a, b) in enumerate(edges):
                hits = self._segment_membership(a, b, piece_polys)
                edge_hits.append(hits)
                if not hits:
                    nonlocal_skipped(a, b)
                    continue
                i_a, i_b = k, (k + 1) % n
                corners = strokes.strip_corners_mm(a, b, hw, end_ext(i_a), end_ext(i_b))
                if corners is None:
                    continue
                for name in hits:
                    quads[name].append(corners)
            # Joint discs: every INTERIOR vertex (closed: all n; open: 1..n-2)
            # shared by two edges gets a disc in the UNION of its two adjacent
            # edges' pieces, so the joint is never orphaned. Open-path free ends
            # get no plain joint disc (their own start/end marker covers them).
            joint_range = range(n) if closed else range(1, n - 1)
            for i in joint_range:
                prev_i = (i - 1) % n
                joint_pieces = edge_hits[prev_i] | edge_hits[i % len(edge_hits)]
                for name in joint_pieces:
                    circles[name].append((pts_mm[i][0], pts_mm[i][1], disc_r_mm))

        def nonlocal_skipped(a, b):
            nonlocal skipped
            skipped += 1
            print(f"[te_sign_v3_back_panel] engrave: segment {a}->{b} matched no "
                  f"back-panel piece -- skipped (cosmetic only)")

        for pdata in load_panel_polygons_mm():
            add_stroke_edges(pdata["polygon_mm"], closed=True)

        for strand in load_led_strands_mm():
            pts = strand["points"]
            add_stroke_edges(pts, closed=False)

            # Start marker: thin RING around the first LED (two concentric
            # circles in the shared sketch -> Fusion resolves the annulus as
            # one profile automatically).
            start = pts[0]
            start_pieces = self._segment_membership(start, start, piece_polys)
            for name in start_pieces:
                circles[name].append(("ring", start[0], start[1], marker_r_mm, hw))

            # End marker: thin SQUARE FRAME around the last LED (two concentric
            # squares -> Fusion resolves the frame as one profile).
            end = pts[-1]
            end_pieces = self._segment_membership(end, end, piece_polys)
            for name in end_pieces:
                outer = marker_r_mm
                inner = marker_r_mm - hw
                ex, ey = end
                quads[name].append([  # outer square
                    (ex - outer, ey - outer), (ex + outer, ey - outer),
                    (ex + outer, ey + outer), (ex - outer, ey + outer)])
                quads[name].append([  # inner square (Fusion nests it as a hole)
                    (ex - inner, ey - inner), (ex + inner, ey - inner),
                    (ex + inner, ey + inner), (ex - inner, ey + inner)])

            # Direction arrow: one, at the path's cumulative-length midpoint,
            # pointing from start toward end.
            seg_lens = [math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
                        for i in range(len(pts) - 1)]
            total = sum(seg_lens)
            if total > 1e-6:
                half = total / 2.0
                acc = 0.0
                for i, L in enumerate(seg_lens):
                    if acc + L >= half or i == len(seg_lens) - 1:
                        t = 0.5 if L <= 1e-9 else (half - acc) / L
                        a, b = pts[i], pts[i + 1]
                        mx = a[0] + (b[0] - a[0]) * t
                        my = a[1] + (b[1] - a[1]) * t
                        ux, uy = (b[0] - a[0]) / (L or 1.0), (b[1] - a[1]) / (L or 1.0)
                        tip = (mx + ux * arrow_len_mm / 2.0, my + uy * arrow_len_mm / 2.0)
                        tri = _arrow_triangle_mm(tip, (ux, uy), arrow_len_mm, arrow_w_mm)
                        arrow_pieces = self._segment_membership(a, b, piece_polys)
                        for name in arrow_pieces:
                            quads[name].append(tri)
                        break

        counts = {}
        for name, body in piece_bodies.items():
            shapes = quads[name] + [c for c in circles[name] if not isinstance(c[0], str)]
            rings = [c for c in circles[name] if isinstance(c[0], str)]
            if not shapes and not rings:
                counts[name] = 0
                continue
            sketch = common.create_sketch_at_z(
                self.component, f"00_{name}_led_engrave", stack.BACK_PANEL_Z1_MM)
            sketch.isComputeDeferred = True
            n_shapes = 0
            for corners in quads[name]:
                common.draw_polygon_mm(sketch, corners, stack.BACK_PANEL_Z1_MM)
                n_shapes += 1
            for c in circles[name]:
                if isinstance(c[0], str):  # ("ring", cx, cy, outer_r, half_w)
                    _, cx, cy, outer_r, half_w = c
                    common.draw_circle_mm(sketch, cx, cy, stack.BACK_PANEL_Z1_MM, outer_r)
                    common.draw_circle_mm(sketch, cx, cy, stack.BACK_PANEL_Z1_MM, outer_r - half_w)
                    n_shapes += 1
                else:
                    cx, cy, r = c
                    common.draw_circle_mm(sketch, cx, cy, stack.BACK_PANEL_Z1_MM, r)
                    n_shapes += 1
            sketch.isComputeDeferred = False
            # small_profiles(), NOT all_profiles(): the border stroke traces a
            # CLOSED LOOP around each panel (many overlapping quads/discs), so
            # Fusion's profile finder ALSO reports the entire area enclosed by
            # that loop as its own giant profile, alongside the small ring
            # fragments. all_profiles() would grab that giant profile too and
            # shave a shallow layer across nearly the whole panel instead of
            # just the thin traced line (caught via Fusion pointContainment
            # probes reading void across the WHOLE top face, not just at
            # engraved positions -- see the 2026-07-04 verification note).
            # 5000 mm^2 is comfortably above the largest legitimate shape here
            # (a single stroke quad, sign-length-scale x 0.6mm wide is well
            # under 2000 mm^2) and comfortably below the smallest panel's area
            # (~116000 mm^2), so it cleanly separates "a stroke/marker/arrow
            # fragment" from "the whole enclosed interior."
            profs = common.small_profiles(sketch, 5000.0, f" ({name} LED engrave)")
            self.design_ops.extrude_mm(
                profs, -engrave_depth_mm, name=f"00_{name}_led_engrave_cut",
                operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
                participant_bodies=body)
            counts[name] = n_shapes
        if skipped:
            print(f"[te_sign_v3_back_panel] engrave: {skipped} segment(s) skipped "
                  f"(matched no piece) -- cosmetic gaps only")
        return counts

    def _combine(self, target_body, tool_bodies, operation, keep_tools):
        combines = self.component.features.combineFeatures
        tools = adsk.core.ObjectCollection.create()
        for b in tool_bodies:
            tools.add(b)
        cin = combines.createInput(target_body, tools)
        cin.operation = operation
        cin.isKeepToolBodies = keep_tools
        cin.isNewComponent = False
        return combines.add(cin)

    def _silhouette_prism(self, polygon, interior, plane, z_mm, thickness_mm, inset_mm, tag):
        """A solid prism over the silhouette inset inward by `inset_mm` — used to
        combine-INTERSECT the tall braces so they follow the iceberg outline and
        never poke past the edge. Mirrors panels_base.cavity_clip_prism: draw the
        outline, offset inward, keep the single inner (solid) profile."""
        sk = common.create_sketch_on_plane(self.component, plane, tag)
        sk.isComputeDeferred = True
        cloop = common.draw_polygon_mm(sk, polygon, z_mm)
        sk.isComputeDeferred = False
        if inset_mm > 0.0:
            common.offset_loop_inward(sk, cloop, interior, z_mm, inset_mm)
            profs = [sk.profiles.item(i) for i in range(sk.profiles.count)
                     if sk.profiles.item(i).profileLoops.count == 1]
            if len(profs) != 1:
                raise RuntimeError(f"Expected 1 inset profile in {tag}, found {len(profs)}")
            prof = profs[0]
        else:
            prof = common.single_profile(sk, f" ({tag})")
        feat = self.design_ops.extrude_mm(prof, thickness_mm, name=f"{tag}_extrude")
        return common.body_of(feat, f"{tag}_body")

    def _keep_largest_lump(self, name):
        """A tall brace can split at a deep silhouette notch after the intersect;
        keep the largest lump (parametric-safe RemoveFeatures) and rename it."""
        lumps = [b for b in self.component.bRepBodies
                 if b.name == name or b.name.startswith(name + " (")]
        if len(lumps) <= 1:
            return lumps[0] if lumps else None
        lumps.sort(key=lambda b: b.volume, reverse=True)
        keep_tag = name + "__keep__"
        lumps[0].name = keep_tag
        rf = self.component.features.removeFeatures
        while True:
            others = [b for b in self.component.bRepBodies
                      if (b.name == name or b.name.startswith(name + " (")) and b.name != keep_tag]
            if not others:
                break
            rf.add(others[0])
        keeper = [b for b in self.component.bRepBodies if b.name == keep_tag]
        if not keeper:
            return None
        keeper[0].name = name
        return keeper[0]

    @staticmethod
    def _seam_x_at_y(seam_full_mm, y):
        """Interpolate the seam polyline's x at height y (the seam is x-monotone-ish
        top->bottom). Returns None if y is outside the seam's y-span."""
        pts = seam_full_mm
        ys = [p[1] for p in pts]
        ymin, ymax = min(ys), max(ys)
        if y < ymin - 1e-6 or y > ymax + 1e-6:
            return None
        for k in range(len(pts) - 1):
            (ax, ay), (bx, by) = pts[k], pts[k + 1]
            lo, hi = (ay, by) if ay <= by else (by, ay)
            if lo - 1e-6 <= y <= hi + 1e-6 and abs(by - ay) > 1e-9:
                t = (y - ay) / (by - ay)
                return ax + t * (bx - ax)
        # Fall back to the nearest endpoint x.
        return pts[0][0] if abs(y - pts[0][1]) < abs(y - pts[-1][1]) else pts[-1][0]

    @staticmethod
    def _seam_y_at_x(seam_full_mm, x):
        """Interpolate the seam polyline's y at horizontal position x (for a
        roughly HORIZONTAL seam). Returns None if x is outside the seam's x-span."""
        pts = seam_full_mm
        xs = [p[0] for p in pts]
        xmin, xmax = min(xs), max(xs)
        if x < xmin - 1e-6 or x > xmax + 1e-6:
            return None
        for k in range(len(pts) - 1):
            (ax, ay), (bx, by) = pts[k], pts[k + 1]
            lo, hi = (ax, bx) if ax <= bx else (bx, ax)
            if lo - 1e-6 <= x <= hi + 1e-6 and abs(bx - ax) > 1e-9:
                t = (x - ax) / (bx - ax)
                return ay + t * (by - ay)
        return pts[0][1] if abs(x - pts[0][0]) < abs(x - pts[-1][0]) else pts[-1][1]

    def _build_braces(self, width_mm, height_mm, count, brace_w_mm, brace_thk_mm,
                      span_mm, inset_mm, seam_mode="jagged", seam_full_mm=None,
                      seam_entry_exit_mm=None):
        """Splice plates on the REAR face straddling the GLOBAL seam, CLIPPED to the
        silhouette (inset `inset_mm`) so they follow the iceberg and never poke past
        the edge. Extruded `brace_thk_mm` DOWN from the rear face (z 0 -> -thk),
        behind the panel and outside the light path — invisible from the front.

        Joinery orientation is chosen so plates cross the seam roughly PERPENDICULAR:
          - "jagged" / "vertical" (roughly vertical seam): plates run HORIZONTAL —
            wide in x (span ACROSS the seam), narrow in y (`brace_w_mm` ALONG the
            seam), spaced along the seam HEIGHT (y). Each is centered on the seam's
            x at its y so it straddles the seam.
          - "horizontal" (horizontal seam): plates run VERTICAL — narrow in x
            (`brace_w_mm` ALONG the seam), tall in y (span ACROSS the seam), spaced
            along the seam WIDTH (x), centered on the seam's y (= height/2).
        """
        poly = outline.outline_polygon_mm(width_mm, height_mm)
        x0, y0, x1, y1 = outline.polygon_bbox(poly)
        interior = outline.interior_point_mm(poly, clearance_mm=2.0 * max(inset_mm, 1.0))
        z_top = stack.BACK_PANEL_Z0_MM          # 0.0 (rear face of the panel)
        z0_plane = z_top - brace_thk_mm         # plate bottom
        plane = common.create_plane_at_z(self.component, "00_back_braces", z0_plane)
        half_w = brace_w_mm / 2.0
        half_span = span_mm / 2.0
        # One inset-silhouette clip prism, KEPT across all plate intersects, then removed.
        clip = self._silhouette_prism(
            poly, interior, plane, z0_plane, brace_thk_mm, inset_mm, "00_brace_clip")
        if not seam_full_mm:
            raise ValueError("back braces need the seam polyline")

        # Plate centers + corner builders per seam mode. Space plates along the
        # seam's IN-SILHOUETTE span (its outline crossings), inset from the tips by
        # a margin so no plate lands outside the silhouette (a plate whose clip
        # intersect is empty makes the combine FEATURE_FAILED). Straight seams are
        # extended past the outline for the split, so use entry_exit, not the ends.
        ee = seam_entry_exit_mm or [seam_full_mm[0], seam_full_mm[-1]]
        edge_margin = max(2.0 * inset_mm, 120.0)   # keep plates off the pointy tips
        centers = []            # (xc, yc)
        if seam_mode == "horizontal":
            # HORIZONTAL seam -> VERTICAL plates (span across the seam in y), spaced
            # along the seam width (x), centered on the seam's y at each x.
            exs = sorted(p[0] for p in ee)
            xmin, xmax = exs[0] + edge_margin, exs[-1] - edge_margin
            span_x = max(xmax - xmin, 0.0)
            for k in range(count):
                frac = (k + 0.5) / count
                xc = xmin + span_x * frac
                yc = self._seam_y_at_x(seam_full_mm, xc)
                if yc is None:
                    continue
                centers.append((xc, yc))

            def corners_at(xc, yc):
                # Narrow in x (along seam), tall in y (across seam).
                return [
                    (xc - half_w, yc - half_span),
                    (xc + half_w, yc - half_span),
                    (xc + half_w, yc + half_span),
                    (xc - half_w, yc + half_span),
                ]
        else:
            # JAGGED / VERTICAL seam (roughly vertical) -> HORIZONTAL plates (span
            # across the seam in x), spaced along the seam height (y), centered on
            # the seam's x at each y.
            eys = sorted(p[1] for p in ee)
            ymin, ymax = eys[0] + edge_margin, eys[-1] - edge_margin
            span_y = max(ymax - ymin, 0.0)
            for k in range(count):
                frac = (k + 0.5) / count
                yc = ymin + span_y * frac
                xc = self._seam_x_at_y(seam_full_mm, yc)
                if xc is None:
                    continue
                centers.append((xc, yc))

            def corners_at(xc, yc):
                # Wide in x (across seam), narrow in y (along seam).
                return [
                    (xc - half_span, yc - half_w),
                    (xc + half_span, yc - half_w),
                    (xc + half_span, yc + half_w),
                    (xc - half_span, yc + half_w),
                ]

        bodies = []
        for k, (xc, yc) in enumerate(centers):
            corners = corners_at(xc, yc)
            sk = common.create_sketch_on_plane(self.component, plane, f"00_brace_{k + 1:02d}")
            sk.isComputeDeferred = True
            common.draw_polygon_mm(sk, corners, z0_plane)
            sk.isComputeDeferred = False
            prof = common.single_profile(sk, f" (back brace {k + 1})")
            feat = self.design_ops.extrude_mm(
                prof, brace_thk_mm, name=f"00_brace_{k + 1:02d}_extrude")
            name = f"back_brace_{k + 1:02d}"
            body = common.body_of(feat, name)
            # Clip to the silhouette (keep the shared clip prism for the next plate).
            self._combine(body, [clip],
                          adsk.fusion.FeatureOperations.IntersectFeatureOperation, True)
            body = self._keep_largest_lump(name)
            if body is None:
                raise RuntimeError(f"back brace {k + 1} vanished after silhouette clip")
            bodies.append(body)
        # Remove the shared clip prism (parametric-safe).
        self.component.features.removeFeatures.add(clip)
        return bodies

    def build(self, width_mm, height_mm, **kwargs):
        split = bool(kwargs.get("back_panel_split", True))
        enable_led_dips = bool(kwargs.get("enable_led_dips", True))
        led_dip_diameter_mm = float(kwargs.get("led_dip_diameter_mm", 6.35))
        led_dip_depth_mm = float(kwargs.get("led_dip_depth_mm", 1.5))
        led_positions_mm = load_led_positions_mm() if enable_led_dips else []
        enable_engrave = bool(kwargs.get("enable_panel_led_engrave", True))
        engrave_width_mm = float(kwargs.get("engrave_width_mm", 0.6))
        engrave_depth_mm = float(kwargs.get("engrave_depth_mm", 0.3))
        # Etched hole labels (D#/F#/B# beside every dowel + fastener hole on the
        # LED-mount face) — schema default == kwargs default == intent-doc number.
        enable_hole_labels = bool(kwargs.get("enable_hole_labels", True))
        hole_label_char_mm = float(kwargs.get("hole_label_char_mm", 10.0))
        hole_label_depth_mm = float(kwargs.get("hole_label_depth_mm", 0.3))

        # --- V3 dowel registration + invisible back-screw params  -------
        # The layered wall drops onto vertical 1/4" dowels registered in the back
        # panel (BLIND pockets) and is pulled down by screws driven from the back
        # (through-holes + rear head counterbores). n = wall_layer_count (from the
        # model); the dowel/fastener geometry + placement come from te_sign_v3_dowels
        # / te_sign_v3_fasteners (single source). Read all params from kwargs.
        wall_layer_count = kwargs.get("wall_layer_count", stack.WALL_LAYER_COUNT_DEFAULT)
        n = stack._validate_wall_layer_count(wall_layer_count)
        enable_dowel_pockets = bool(kwargs.get("enable_dowel_pockets", True))
        enable_screw_holes = bool(kwargs.get("enable_screw_holes", True))
        # NOTE (CHUNK 1): the ACTIVE screw-head counterbore dia is read from the
        # fastener cfg (single source) inside the screw block below; this kwargs read
        # is only a fallback for the no-screw path.
        screw_head_cb_dia_mm = float(kwargs.get("screw_head_cb_dia_mm", 14.0))
        seam_mode = str(kwargs.get("seam_mode", "jagged"))

        # Precompute the dowel-pocket + screw axes ONCE (both seam halves), on the
        # wall-ring centerline (te_sign_v3_dowels / te_sign_v3_fasteners). Each axis
        # is routed to whichever piece polygon actually contains it (the SAME
        # point-in-polygon the LED dips use) inside the cut helpers. Screws need a
        # through-stack (n >= 2); on n < 2 there is no back screw, only dowels.
        import te_sign_v3_seams as _seams_mod
        _axis_seam = _seams_mod.get_seam_polyline(
            seam_mode, sign_wh_mm=(width_mm, height_mm))
        dowel_axes_mm = []
        dowel_pocket_depth_mm = 0.0
        if enable_dowel_pockets:
            # Derive the same groove the wall used so the blind pockets sit at the
            # SAME xy as the moved wall dowels (lip-center inset). border + fit =
            # groove; default to the shipped fastener defaults when not overridden.
            _fdefs = fasteners.get_defaults()
            _pb_border = float(kwargs.get("pb_border_width_mm", _fdefs["pb_border_width_mm"]))
            _pb_fit = float(kwargs.get("pb_fit_clearance_mm", _fdefs["pb_fit_clearance_mm"]))
            _groove_w = _pb_border + _pb_fit
            pockets = dowels.back_panel_pockets(
                width_mm, height_mm, _axis_seam, groove_w=_groove_w)
            dowel_pocket_depth_mm = pockets["A"]["depth_mm"]
            for h in ("A", "B"):
                dowel_axes_mm.extend([tuple(p) for p in pockets[h]["holes_mm"]])
        screw_axes_mm = []
        tier2_screw_axis_count = 0        # Tier-2 (F2) base-fastening axes count
        screw_clear_dia_mm = 0.0
        screw_cb_depth_mm = 0.0
        if enable_screw_holes and n >= 2:
            fastener_cfg = fasteners.get_defaults()
            for k in list(fastener_cfg.keys()):
                if k in kwargs:
                    fastener_cfg[k] = kwargs[k]
            # The screw-head counterbore dia is SINGLE-SOURCED from the fastener cfg
            # (CHUNK 1), not the hand-declared back-panel default.
            screw_head_cb_dia_mm = float(fastener_cfg["screw_head_cb_dia_mm"])
            screw_clear_dia_mm = float(fastener_cfg["screw_clearance_mm"])
            # The back panel's rear head counterbore belongs to the F2 (Tier-2) SHCS,
            # so it reads the F2 cb key (base_screw_counterbore_mm 6.35), NOT the F1
            # BHCS head cb (screw_counterbore_mm 4.0). 2026-07-17 per-tier cb split.
            screw_cb_depth_mm = float(fastener_cfg["base_screw_counterbore_mm"])
            # CHUNK 1 — DROP F1 (Tier-1) from the back panel: F1 now fastens ONLY the
            # top sandwich (base bottom -> top-design insert) and never crosses the
            # back panel, so the back panel cuts ONLY F2. We STILL call place_fasteners
            # to feed the SAME Tier-1 placement into place_base_fasteners (determinism
            # + validator row 14), but we do NOT extend screw_axes_mm with its points.
            tier1 = fasteners.place_fasteners(
                width_mm, height_mm, _axis_seam, n, cfg=fastener_cfg)
            # TIER-2 (F2, UNCHANGED): the base screw crosses the back panel + seat
            # layers and threads into the panels_base border-ring insert. It gets the
            # through-clearance + rear head counterbore here (the ONLY screw axes the
            # back panel cuts now). Pass the Tier-1 placement so the F2 axes are
            # deterministic + coaxial with the walls / panels_base (determinism trap).
            tier2 = fasteners.place_base_fasteners(
                width_mm, height_mm, _axis_seam, n, cfg=fastener_cfg,
                tier1_placement=tier1)
            for h in ("A", "B"):
                pts = [tuple(f["xy_mm"]) for f in tier2.get(h, [])]
                screw_axes_mm.extend(pts)
                tier2_screw_axis_count += len(pts)

        # --- Etched hole-label schedule (D#/F#/B#), single-sourced ---------------
        # te_sign_v3_hole_schedule is THE source of the ids + label anchors (R4 /
        # the build book reuse it). Gate rows so a label never points at an uncut
        # hole: F/B only when screws are cut (enable_screw_holes and n >= 2); D only
        # when dowel pockets are cut. The groove_w handed to the schedule MUST be the
        # SAME reconciled pb_border+pb_fit the dowel pockets used (else D labels drift
        # off the pockets); the fastener cfg is the SAME one the screw pass assembled.
        hole_label_rows = []
        if enable_hole_labels:
            emit_dowels = enable_dowel_pockets
            emit_fasteners = enable_screw_holes and n >= 2
            if emit_dowels or emit_fasteners:
                _fdefs_hl = fasteners.get_defaults()
                _hl_groove_w = (
                    float(kwargs.get("pb_border_width_mm", _fdefs_hl["pb_border_width_mm"]))
                    + float(kwargs.get("pb_fit_clearance_mm", _fdefs_hl["pb_fit_clearance_mm"])))
                _hl_cfg = fasteners.get_defaults()
                for k in list(_hl_cfg.keys()):
                    if k in kwargs:
                        _hl_cfg[k] = kwargs[k]
                if emit_fasteners:
                    # B (F2 base screws) need the placers (n >= 2); D always available.
                    # CHUNK 1: the back panel no longer cuts F1 (tier1) holes — F1
                    # fastens the top sandwich, not the back panel — so DROP the tier1
                    # (F#) family from the back-panel labels (a label must never point
                    # at an uncut hole). Only D# + B# (base) remain.
                    sched = hole_schedule.hole_schedule(
                        width_mm, height_mm, _axis_seam, n, cfg=_hl_cfg,
                        groove_w=_hl_groove_w)
                    # CHUNK 2: the back panel etches D1 + F2 ONLY (the D dowel
                    # pockets + the F2 tier-2 base-screw clearance holes it cuts,
                    # both on its LED-mount top face). F1/T1/T2 live on the
                    # panels_base + top-design pieces, NOT here — a back-panel label
                    # for them would point at an uncut hole.
                    keep = {"tier2_clearance"}
                    if emit_dowels:
                        keep.add("dowel")
                    hole_label_rows = [r for r in sched["rows"] if r["family"] in keep]
                else:
                    # Only D rows requested — derive them WITHOUT invoking the
                    # fastener placers (which require n >= 2). Same ids/anchors the
                    # schedule would assign to the D family (family-major, A then B).
                    axes = dowels.dowel_axes(
                        width_mm, height_mm, _axis_seam, groove_w=_hl_groove_w)
                    poly = {
                        "A": [(float(x), float(y)) for x, y in _axis_seam["poly_A_mm"]],
                        "B": [(float(x), float(y)) for x, y in _axis_seam["poly_B_mm"]],
                    }
                    offset = float(_hl_cfg["insert_od_mm"]) / 2.0 + hole_schedule.LABEL_CLEAR_MM
                    # CHUNK 2: the fixed family tag "D1" (repeated), on the LED-mount
                    # top face (BACK_PANEL_Z1_MM) — same id/anchor/face the schedule
                    # would assign, derived WITHOUT the fastener placers (n<2 path).
                    for h in ("A", "B"):
                        for pt in axes[h]:
                            lxy = hole_schedule._label_xy(
                                (pt[0], pt[1]), poly[h], offset)
                            hole_label_rows.append({
                                "id": "D1", "family": "dowel", "half": h,
                                "xy_mm": (round(pt[0], 3), round(pt[1], 3)),
                                "label_xy_mm": tuple(round(v, 3) for v in lxy),
                                "piece": "BP_" + h,
                                "face": round(stack.BACK_PANEL_Z1_MM, 3),
                            })

        if not split:
            # v2 single-body behavior.
            polygon = outline.outline_polygon_mm(width_mm, height_mm)
            body, sketch = self._build_piece(polygon, "outline")
            led_dip_count = 0
            if enable_led_dips:
                outside = [p for p in led_positions_mm if not outline.point_in_polygon(p, polygon)]
                if outside:
                    raise ValueError(
                        f"{len(outside)} LED position(s) fall outside the back panel "
                        f"silhouette entirely (e.g. {outside[0]}) -- check "
                        f"00_gt/te_sign_v3_ribs_panels.json's LED coordinates")
                led_dip_count = self._cut_led_dips(
                    body, polygon, led_positions_mm,
                    led_dip_diameter_mm, led_dip_depth_mm, "outline")
            dowel_pocket_count = 0
            if enable_dowel_pockets:
                dowel_pocket_count = self._cut_dowel_pockets(
                    body, polygon, dowel_axes_mm, dowels.DOWEL_DIAMETER_MM,
                    dowel_pocket_depth_mm, "outline")
            screw_hole_count = 0
            if enable_screw_holes and screw_axes_mm:
                screw_hole_count = self._cut_screw_holes(
                    body, polygon, screw_axes_mm, screw_clear_dia_mm,
                    screw_head_cb_dia_mm, screw_cb_depth_mm, "outline")
            engrave_counts = {}
            if enable_engrave:
                engrave_counts = self._cut_panel_led_engrave(
                    {"outline": body}, {"outline": polygon}, width_mm, height_mm,
                    engrave_width_mm, engrave_depth_mm)
            hole_label_counts = {}
            if enable_hole_labels and hole_label_rows:
                hole_label_counts = self._etch_hole_labels(
                    {"outline": body}, {"outline": polygon}, hole_label_rows,
                    hole_label_char_mm, hole_label_depth_mm)
            return {
                "body": body,
                "sketch": sketch,
                "split": False,
                "z0_mm": stack.BACK_PANEL_Z0_MM,
                "z1_mm": stack.BACK_PANEL_Z1_MM,
                "led_dip_count": led_dip_count,
                "dowel_pocket_count": dowel_pocket_count,
                "screw_hole_count": screw_hole_count,
                "tier2_screw_hole_count": tier2_screw_axis_count,
                "engrave_counts": engrave_counts,
                "hole_label_counts": hole_label_counts,
                "wall_layer_count": n,
            }

        # v3.3 GLOBAL SEAM: 2 halves (BP_A/BP_B) on the ONE global
        # seam + rear splice plates. `seam_mode` (global, from the model) selects
        # jagged / vertical / horizontal; ALL three split layers use the SAME line.
        import te_sign_v3_seams as seams
        seam_mode = str(kwargs.get("seam_mode", "jagged"))
        pieces = panels.back_panel_pieces_mm(width_mm, height_mm, seam_mode=seam_mode)
        bodies = []
        piece_polys = []
        for pc in pieces:
            poly_mm = [tuple(p) for p in pc["polygon_mm"]]
            body, _ = self._build_piece(poly_mm, pc["id"])
            bodies.append(body)
            piece_polys.append((pc["id"], body, poly_mm))

        led_dip_count = 0
        if enable_led_dips:
            # Route each LED to whichever piece's ACTUAL built polygon contains it
            # (point-in-polygon against panels.back_panel_pieces_mm -- the real
            # split geometry -- not the designer JSON's own per-panel seam_side
            # tag, which is a display-only centroid/seam-line test). Every LED
            # must land in EXACTLY one piece; raise loudly otherwise (P0: no
            # silent fallback -- a LED with no dip, or two overlapping dips,
            # would ship silently wrong).
            membership = {i: [] for i in range(len(led_positions_mm))}
            for name, _body, poly_mm in piece_polys:
                for i, p in enumerate(led_positions_mm):
                    if outline.point_in_polygon(p, poly_mm):
                        membership[i].append(name)
            unmatched = [(i, led_positions_mm[i]) for i, m in membership.items() if len(m) == 0]
            ambiguous = [(i, led_positions_mm[i], membership[i]) for i, m in membership.items() if len(m) > 1]
            if unmatched:
                raise ValueError(
                    f"{len(unmatched)} LED position(s) fall in NEITHER back panel piece "
                    f"(e.g. index {unmatched[0][0]} at {unmatched[0][1]}) -- check the "
                    f"seam split vs. 00_gt/te_sign_v3_ribs_panels.json's LED coordinates")
            if ambiguous:
                raise ValueError(
                    f"{len(ambiguous)} LED position(s) fall in BOTH back panel pieces "
                    f"(e.g. index {ambiguous[0][0]} at {ambiguous[0][1]} matches "
                    f"{ambiguous[0][2]}) -- the piece polygons overlap, which should be "
                    f"impossible for a valid seam split")
            for name, body, poly_mm in piece_polys:
                positions = [led_positions_mm[i] for i, m in membership.items() if m == [name]]
                led_dip_count += self._cut_led_dips(
                    body, poly_mm, positions, led_dip_diameter_mm, led_dip_depth_mm, name)

        # Dowel pockets + back-screw holes, routed to whichever piece contains each
        # axis by the SAME point-in-polygon the LED dips use (the cut helpers filter
        # `axes` against each piece's polygon). One field per piece (BP_A/BP_B).
        dowel_pocket_count = 0
        if enable_dowel_pockets:
            for name, body, poly_mm in piece_polys:
                dowel_pocket_count += self._cut_dowel_pockets(
                    body, poly_mm, dowel_axes_mm, dowels.DOWEL_DIAMETER_MM,
                    dowel_pocket_depth_mm, name)
        screw_hole_count = 0
        if enable_screw_holes and screw_axes_mm:
            for name, body, poly_mm in piece_polys:
                screw_hole_count += self._cut_screw_holes(
                    body, poly_mm, screw_axes_mm, screw_clear_dia_mm,
                    screw_head_cb_dia_mm, screw_cb_depth_mm, name)

        engrave_counts = {}
        if enable_engrave:
            piece_bodies_dict = {name: body for name, body, _ in piece_polys}
            piece_polys_dict = {name: poly_mm for name, _, poly_mm in piece_polys}
            engrave_counts = self._cut_panel_led_engrave(
                piece_bodies_dict, piece_polys_dict, width_mm, height_mm,
                engrave_width_mm, engrave_depth_mm)

        # Etch the D#/F#/B# hole labels per piece (routed by point-in-polygon on the
        # HOLE center against each piece's built polygon — the back-panel split IS
        # the seam halves the schedule assigned). ONE sketch + ONE cut per piece.
        hole_label_counts = {}
        if enable_hole_labels and hole_label_rows:
            piece_bodies_dict = {name: body for name, body, _ in piece_polys}
            piece_polys_dict = {name: poly_mm for name, _, poly_mm in piece_polys}
            hole_label_counts = self._etch_hole_labels(
                piece_bodies_dict, piece_polys_dict, hole_label_rows,
                hole_label_char_mm, hole_label_depth_mm)

        # The ONE seam polyline (for placing the rear splice plates that straddle
        # the seam). Same source as the piece split above. `entry_exit_mm` are the
        # seam's crossings WITH the outline (the in-silhouette span) — the plates
        # must be spaced along THAT, not the extended polyline endpoints (straight
        # modes extend the seam beyond the outline to guarantee a full cut).
        _seam = seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
        seam_full_mm = _seam["path_full_mm"]
        seam_entry_exit_mm = _seam["entry_exit_mm"]

        brace_count = int(kwargs.get("back_brace_count", 4))
        brace_w_mm = float(kwargs.get("back_brace_width_mm", 160.0))
        brace_thk_mm = float(kwargs.get("back_brace_thickness_mm", 19.05))
        # Roughly-vertical seams (jagged/vertical) want narrow-span (x) plates;
        # a horizontal seam wants tall-span (y) plates. Default span differs.
        default_span = 1900.0 if seam_mode == "horizontal" else 400.0
        brace_span_mm = float(kwargs.get("back_brace_span_mm", default_span))
        brace_inset_mm = float(kwargs.get("back_brace_inset_mm", 40.0))
        if brace_count < 1:
            raise ValueError(f"back_brace_count must be >= 1, got {brace_count}")
        braces = self._build_braces(
            width_mm, height_mm, brace_count, brace_w_mm, brace_thk_mm,
            brace_span_mm, brace_inset_mm, seam_mode=seam_mode,
            seam_full_mm=seam_full_mm, seam_entry_exit_mm=seam_entry_exit_mm)
        bodies.extend(braces)

        # z-span reported to the model covers the braces (rear) up to the panel top.
        return {
            "bodies": bodies,
            "split": True,
            "piece_count": len(pieces),
            "brace_count": brace_count,
            "z0_mm": stack.BACK_PANEL_Z0_MM - brace_thk_mm,
            "z1_mm": stack.BACK_PANEL_Z1_MM,
            "led_dip_count": led_dip_count,
            "dowel_pocket_count": dowel_pocket_count,
            "screw_hole_count": screw_hole_count,
            "tier2_screw_hole_count": tier2_screw_axis_count,
            "engrave_counts": engrave_counts,
            "hole_label_counts": hole_label_counts,
            "wall_layer_count": n,
        }
