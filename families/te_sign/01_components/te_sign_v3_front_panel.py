"""
TE Sign - card 05: Front Panel / Polycarb Panels.

v2 (fallback): a single B48 polycarbonate diffusion SHEET across the sign
footprint, displayed semi-transparent.

v3 (PANELIZED): the polycarb is NO LONGER one solid sheet — it
is CUT ON THE RIB TRACE into exactly 11 panels (the LED zones). Each panel is a
separate cut polycarb PIECE that seats in the panels_base rebate, TOP FLUSH with
the wall top at z = 158.75 (the flush optimization). The 11 panel polygons are
FINAL and locked in `00_gt/te_sign_v3_ribs_panels.json` key `panels[]` — each entry
carries a closed `polygon_mm` (mm, origin bottom-left, Y up — the same convention
every TE Sign layer uses), `bbox_mm`, `area_mm2`, `boundary_pids`. When `panels[]`
is present, we build ONE body per panel (`panel_P##`) extruded at the polycarb z
from te_sign_v3_stack:

    (z0, z1) = stack.panel_rebate_z(n, poly)   top FLUSH at stack.flush_top_z_mm(n)

i.e. 1/4" (6.35 mm) thick, TOP FLUSH at the n-dependent wall top (n=5 -> 146.05).
The old fixed PANEL_POLY_Z0/Z1_MM constants are RETIRED (v3 layered wall). If
`panels[]` is EMPTY/absent, we fall back to the v2 solid sheet so nothing breaks.

DECIDED: B48 polycarbonate, glued into the panels_base
rebates; the 3/4" opaque top design cut is glued on top, flat on the flush plane.

Sketches: "05_panel_P##" per panel (v3) or "05_front_panel" (v2 fallback).
"""
import json
import os

import adsk.core
import adsk.fusion

import design_ops
import te_sign_v3_stack as stack
import te_sign_v3_outline as outline
import te_sign_v3_layers_common as common
import te_sign_v3_seams as seams          # CHUNK 1: shared seam for the F1 axes
import te_sign_v3_fasteners as fasteners  # CHUNK 1: F1 (Tier-1) placement (single source)
import math


def _poly_area(poly):
    s = 0.0
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        s += ax * by - bx * ay
    return abs(s) / 2.0


def _self_intersects(poly):
    def ccw(a, b, c):
        return (c[1] - a[1]) * (b[0] - a[0]) - (b[1] - a[1]) * (c[0] - a[0])

    def cross(p1, p2, p3, p4):
        d1, d2 = ccw(p3, p4, p1), ccw(p3, p4, p2)
        d3, d4 = ccw(p1, p2, p3), ccw(p1, p2, p4)
        return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))

    n = len(poly)
    for i in range(n):
        for j in range(i + 1, n):
            if abs(i - j) <= 1 or (i == 0 and j == n - 1):
                continue
            if cross(poly[i], poly[(i + 1) % n], poly[j], poly[(j + 1) % n]):
                return True
    return False


def _simple_polygon(poly):
    """Repair a self-intersecting panel outline (e.g. from edge-stitch bridging)
    into a simple polygon by angular sort around the centroid. Only applied when
    the input actually self-intersects AND the sorted result is both simple and
    area-preserving (< 3% change, so a star-convex facet is safe); otherwise the
    original is returned so a genuinely non-convex case fails loudly downstream
    rather than being silently distorted."""
    pts = [(float(x), float(y)) for x, y in poly]
    if not _self_intersects(pts):
        return pts
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    sorted_pts = sorted(pts, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
    a0 = _poly_area(pts)
    if (not _self_intersects(sorted_pts) and a0 > 0
            and abs(_poly_area(sorted_pts) - a0) / a0 < 0.03):
        return sorted_pts
    return pts


def _signed_area(poly):
    s = 0.0
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        s += ax * by - bx * ay
    return s / 2.0


def _inset_polygon_py(poly, dist_mm):
    """SAFE pure-python inward inset of a simple polygon by `dist_mm`, used only
    for the small (~0.5 mm) air-gap clearance — NOT for the seating fit (the
    combine-CUT guarantees the fit; see _build_panels). Each edge is pushed inward
    along its inner normal by `dist_mm` and consecutive edges are re-intersected.

    Robust for TINY offsets on concave loops (unlike Fusion's Sketch.offset, which
    misbehaves on the concave "bridged" panels). Returns the inset polygon, or the
    ORIGINAL polygon unchanged if the result would self-intersect or collapse — so
    the clearance is best-effort and never a failure (the cut still fits the panel).
    """
    if dist_mm <= 0.0:
        return poly
    n = len(poly)
    if n < 3:
        return poly
    # Orient CCW so the inward normal of edge (p_i -> p_{i+1}) is (-dy, dx) hat.
    ccw = _signed_area(poly) > 0.0
    pts = list(poly) if ccw else list(reversed(poly))
    n = len(pts)

    # Offset each edge inward, store as (point-on-line, direction).
    lines = []
    for i in range(n):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % n]
        dx, dy = bx - ax, by - ay
        L = math.hypot(dx, dy)
        if L <= 1e-9:
            return poly            # degenerate edge — bail, keep original
        ux, uy = dx / L, dy / L
        nx, ny = -uy, ux           # inward normal for CCW
        ox, oy = ax + nx * dist_mm, ay + ny * dist_mm
        lines.append(((ox, oy), (ux, uy)))

    def intersect(l0, l1):
        (p0x, p0y), (d0x, d0y) = l0
        (p1x, p1y), (d1x, d1y) = l1
        den = d0x * d1y - d0y * d1x
        if abs(den) < 1e-12:
            return None            # parallel
        t = ((p1x - p0x) * d1y - (p1y - p0y) * d1x) / den
        return (p0x + t * d0x, p0y + t * d0y)

    out = []
    for i in range(n):
        pt = intersect(lines[i - 1], lines[i])
        if pt is None:
            return poly            # parallel neighbours — bail, keep original
        out.append(pt)

    # Guard: inset must stay simple, keep orientation, and not collapse/blow up.
    a_in = _signed_area(out)
    a_src = _signed_area(pts)
    if _self_intersects(out) or a_in <= 0.0 or a_in >= a_src:
        return poly                # unsafe result — keep original (press-fit)
    result = out if ccw else list(reversed(out))
    return result


class TeSignV3FrontPanel:
    def __init__(self, component: adsk.fusion.Component):
        self.component = component
        self.design_ops = design_ops.DesignOps(component)

    # Same designer-tool JSON the ribs / panels_base read (panels[] lives here too).
    PANELS_JSON_RELPATH = os.path.join("..", "00_gt", "te_sign_v3_ribs_panels.json")

    @staticmethod
    def get_schema():
        return [
            {"label": "Polycarb PANELS (v3): 11 cut pieces in the panels_base rebates, TOP FLUSH at z 158.75; solid sheet fallback if panels[] is empty", "type": "header"},
            {"label": "Thickness (mm) — v2 solid-sheet fallback only (v3 uses the flush polycarb z)", "key": "front_panel_thickness_mm", "type": "float",
             "default": stack.FRONT_PANEL_THICKNESS_MM, "min": 1.0, "max": 25.4, "step": 0.5},
            {"label": "Panel display opacity (0-1)", "key": "panel_opacity", "type": "float",
             "default": 0.35, "min": 0.05, "max": 1.0, "step": 0.05},
            # BUG B: each panel polygon runs to the panels_base
            # trace CENTERLINES, so a raw panel edge lands on the raised CENTER
            # LAND (flush at z 158.75) and COLLIDES with it instead of dropping
            # onto the lower rebate LEDGE. The panel is INSET inward by
            # (center_land_width/2 + this) so its edge sits on the ledge band and
            # rests on the ledge floor. This seat clearance is the small extra
            # inset beyond the land half-width (air between panel edge and land).
            {"label": "Panel seat clearance (mm) — inset beyond the land half-width so the edge sits on the ledge", "key": "panel_seat_clearance_mm", "type": "float",
             "default": 0.5, "min": 0.0, "max": 3.0, "step": 0.1},
            {"label": "F1 sandwich-screw clearance holes through the polycarb (a hole not touching a panel is a legal no-op)", "key": "panel_f1_clearance", "type": "bool", "default": True},
        ]

    @staticmethod
    def get_param_keys():
        return [p["key"] for p in TeSignV3FrontPanel.get_schema() if "key" in p]

    @classmethod
    def get_defaults(cls):
        return {p["key"]: p["default"] for p in cls.get_schema() if "key" in p}

    @classmethod
    def _panels_json_path(cls):
        return os.path.normpath(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), cls.PANELS_JSON_RELPATH))

    @classmethod
    def load_panels(cls):
        """Load the locked `panels[]` from the designer JSON. Returns a list of
        {id, polygon_mm} dicts (id like 'P1'..'P11', polygon a closed outline in
        mm — origin bottom-left, Y up). Returns [] if the file is missing or
        `panels[]` is empty/absent (v2 solid-sheet fallback). Every MALFORMED
        panel entry raises loudly (no silent skip) — an empty list is the only
        allowed 'no panels' signal."""
        path = cls._panels_json_path()
        if not os.path.isfile(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            raise ValueError(f"panels JSON unparseable: {path}: {e}")
        if data.get("design") not in ("te_sign", "te_sign_v3"):
            raise ValueError(
                f"panels JSON {path} is for design {data.get('design')!r}, expected 'te_sign'")
        panels = data.get("panels")
        if not isinstance(panels, list) or not panels:
            return []
        out = []
        for k, entry in enumerate(panels):
            if not isinstance(entry, dict):
                raise ValueError(f"panels JSON {path}: panels[{k}] is not an object")
            poly = entry.get("polygon_mm")
            if not isinstance(poly, list) or len(poly) < 3:
                raise ValueError(
                    f"panels JSON {path}: panels[{k}] polygon_mm needs >= 3 points")
            pts = []
            for j, pt in enumerate(poly):
                try:
                    x, y = float(pt[0]), float(pt[1])
                except Exception:
                    raise ValueError(
                        f"panels JSON {path}: panels[{k}].polygon_mm[{j}] is not [x, y]")
                pts.append((x, y))
            # Drop a repeated closing vertex if the export included one — the
            # draw_polygon_mm helper closes the loop itself.
            if len(pts) >= 2 and pts[0] == pts[-1]:
                pts = pts[:-1]
                if len(pts) < 3:
                    raise ValueError(
                        f"panels JSON {path}: panels[{k}] degenerate after de-closing")
            pid = str(entry.get("id") or f"P{k + 1}")
            out.append({"id": pid, "polygon_mm": pts})
        return out

    def _build_solid_sheet(self, width_mm, height_mm, opacity, thickness_mm,
                           wall_layer_count=None):
        """v2 fallback: one semi-transparent polycarb sheet ON the walls."""
        # v3 layered wall: the flush plane (wall top == sheet bottom) is
        # n-dependent (n = wall_layer_count). Migrated off the RETIRED fixed
        # FRONT_PANEL_Z0_MM / front_panel_z1_mm(thickness) constant + signature.
        n = (stack.WALL_LAYER_COUNT_DEFAULT if wall_layer_count is None
             else wall_layer_count)
        z1 = stack.front_panel_z1_mm(thickness_mm, n)  # validates thickness > 0
        polygon = outline.outline_polygon_mm(width_mm, height_mm)
        z0 = stack.flush_top_z_mm(n)

        sketch = common.create_sketch_at_z(self.component, "05_front_panel", z0)
        sketch.isComputeDeferred = True
        common.draw_polygon_mm(sketch, polygon, z0)
        sketch.isComputeDeferred = False

        profile = common.single_profile(sketch, " (front panel)")
        feature = self.design_ops.extrude_mm(
            profile, thickness_mm, name="05_front_panel_extrude")
        body = common.body_of(feature, "front_panel")
        body.opacity = opacity
        return {
            "body": body,
            "sketch": sketch,
            "panelized": False,
            "panel_count": 1,
            "z0_mm": z0,
            "z1_mm": z1,
        }

    @staticmethod
    def _panel_seat_inset_mm(pb_strip_width_in, pb_rebate_width_in, seat_clearance_mm):
        """BUG B: the inward inset that lands a panel edge on the rebate LEDGE.

        The panels_base came cross-section per strip is::

            |__ledge__|   land   |__ledge__|
               floor   ^raised^    floor          (panels rest on the ledges)

        with (all mm), matching te_sign_v3_panels_base.build():
            strip_width  = pb_strip_width_in  * 25.4        (default 1.5" = 38.1)
            rebate_width = pb_rebate_width_in * 25.4        (default 0.1875" = 4.7625)
            land_width   = strip_width - 2*rebate_width     (default 28.575)
            land_half    = land_width / 2                   (default 14.2875)
            ledge_width  = rebate_width  (per side)         (default 4.7625)

        A raw panel edge runs along the strip CENTERLINE → it sits on the raised
        land (flush top) and collides. Inset the panel edge inward by
        `land_half + seat_clearance` so it crosses the land↔ledge boundary
        (land_half from the centerline) and lands `seat_clearance` INTO the ledge
        band, resting on the ledge floor (z = 158.75 − poly_thickness). Loud if
        the land is non-positive or the seat clearance would overrun the ledge."""
        strip_width_mm = float(pb_strip_width_in) * stack.MM_PER_IN
        rebate_width_mm = float(pb_rebate_width_in) * stack.MM_PER_IN
        land_width_mm = strip_width_mm - 2.0 * rebate_width_mm
        if land_width_mm <= 0.0:
            raise ValueError(
                f"panel seat: came center land <= 0 (strip {strip_width_mm:.2f} - "
                f"2*rebate {rebate_width_mm:.2f} mm) — reduce pb_rebate_width_in")
        land_half_mm = land_width_mm / 2.0
        seat_clearance_mm = float(seat_clearance_mm)
        if seat_clearance_mm < 0.0:
            raise ValueError(
                f"panel_seat_clearance_mm must be >= 0, got {seat_clearance_mm} mm")
        # The panel edge must stay ON the ledge (ledge width == rebate_width per
        # side): seat_clearance is how far past the land↔ledge boundary the edge
        # lands. It must be < ledge width or the edge falls off the ledge's outer
        # (strip) edge.
        if seat_clearance_mm >= rebate_width_mm:
            raise ValueError(
                f"panel_seat_clearance_mm {seat_clearance_mm} mm >= ledge width "
                f"{rebate_width_mm:.2f} mm — the panel edge would overrun the ledge; "
                f"reduce the clearance or widen pb_rebate_width_in")
        return land_half_mm + seat_clearance_mm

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

    def _cut_f1_clearance(self, panel_bodies, axes_mm, clear_dia_mm, z0, z1):
        """CHUNK 1: cut the F1 (Tier-1 sandwich) screw CLEARANCE holes straight
        THROUGH the polycarb at every F1 axis. F1 is driven from the panels_base
        bottom UP into the top-design insert; where an F1 axis crosses a polycarb
        panel the shank needs a clearance hole so the panel does not foul it.

        ONE sketch at the panel rebate z1 (top) + ONE cut over the full rebate
        z-span (z1 -> z0, plus a hair so it is a clean through-cut), participant =
        ALL panel bodies (a PLAIN python list — AGENTS.md known trap). An F1 axis that
        falls in a holder cell (no panel there) simply cuts nothing — that is a
        LEGAL no-op, never an error. Returns the count of panel bodies TOUCHED by
        the cut (faces added), for the report's f1_clearance_touched."""
        bodies = [b for b in (panel_bodies or []) if b is not None]
        if not axes_mm or not bodies or clear_dia_mm <= 0.0:
            return 0
        r_mm = float(clear_dia_mm) / 2.0
        through_mm = (z1 - z0) + 1.0
        sketch = common.create_sketch_at_z(self.component, "05_panel_f1_clearance", z1)
        sketch.isComputeDeferred = True
        for (x_mm, y_mm) in axes_mm:
            common.draw_circle_mm(sketch, x_mm, y_mm, z1, r_mm)
        sketch.isComputeDeferred = False
        profs = common.all_profiles(sketch, " (panel F1 clearance holes)")
        # Snapshot per-body face counts to detect which panels the cut actually
        # touched (a hole in a holder cell touches none — a legal no-op). BRepBody
        # is UNHASHABLE, so key the snapshot by list index, not the body object.
        before = [b.faces.count for b in bodies]
        self.design_ops.extrude_mm(
            profs, -through_mm, name="05_panel_f1_clearance_cut",
            operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
            participant_bodies=list(bodies))
        touched = 0
        for i, b in enumerate(bodies):
            try:
                if b.isValid and b.faces.count > before[i]:
                    touched += 1
            except Exception:
                pass
        return touched

    def _build_panels(self, panels, opacity,
                      pb_strip_width_in, pb_rebate_width_in, seat_clearance_mm,
                      holder_body=None, wall_body=None, holder_bodies=None,
                      wall_bodies=None, wall_layer_count=None,
                      pb_poly_thickness_mm=None,
                      width_mm=None, height_mm=None, seam_mode="custom",
                      f1_clearance=True, f1_cfg=None):
        """v3: one polycarb body per locked panel, CUT to fit the panels_base
        pocket, TOP FLUSH at z 158.75. Extruded from the panel z-span in
        te_sign_v3_stack (152.40 -> 158.75, 1/4" thick).

        BUG B — ROBUST CUT-TO-FIT (revised): the earlier
        pure-offset seating (Fusion Sketch.offset inward) MISBEHAVED on the concave
        "bridged" panels (P5..P9) — its outward-retry / self-intersection cleanup
        left those loops under-inset, so their edges still hit the raised center
        LAND (real overlaps up to ~3810 mm³). Instead:

          1. build each panel from its FULL polygon (silhouette-accurate, no
             fragile inset), extruded 152.40 -> 158.75;
          2. a small pure-python inward inset by `seat_clearance` (default 0.5 mm)
             gives the air gap — SAFE at that tiny distance, and best-effort
             (falls back to the full polygon if it would self-intersect);
          3. combine-CUT the panels_base `holder_body` OUT of each panel. The tool
             copy is KEPT (`isKeepToolBodies=True`) for panels 0..N-2 and CONSUMED
             (`isKeepToolBodies=False`) on the FINAL panel's cut, so the last cut
             both trims the panel AND removes the copy — no leftover 2nd panels_base
             body and no fragile deleteMe (Fusion refuses to delete a tool that is
             referenced by earlier combine features in the timeline). The cut
             removes exactly the raised-land intrusions in the panel's z-span ->
             ZERO panel↔holder interference GUARANTEED regardless of concavity; the
             panel still rests on the ledge floor (152.40), top flush at 158.75.

        `holder_body` is the panels_base body copied into THIS component by the
        model (so the cut tool is in-context). Consuming it on the last cut leaves
        exactly ONE panels_base body (the original, in its own occurrence) — else
        the copy overlaps the original and reads as a spurious ~6.6M mm^3
        panels_base↔panels_base self-interference. A try/finally best-effort
        deleteMe covers the ERROR path where the last cut is never reached (e.g. a
        bisection raises earlier). If `holder_body` is None (panels_base disabled or
        not passed), fall back to the full-polygon panels with NO cut — loudly noted
        in the result (`cut_to_fit=False`) so a missing holder can't silently skip
        the fit.

        B1 — `wall_body` is the OUTER WALL copied into this
        component the same way. Each panel is ALSO combine-CUT by the wall so no
        panel material overlaps the wall (panels near the perimeter otherwise reach
        the wall inner face). Cutting BOTH the holder and the wall out of every panel
        guarantees panels↔wall = 0 AND panels↔panels_base = 0. Both tool copies are
        KEPT for panels 0..N-2 and CONSUMED on the LAST panel so no leftover tool
        copy lingers (which would read as a spurious self-interference with the
        original wall/holder). If `wall_body` is None the wall cut is skipped
        (flagged `cut_wall=False`) — never a silent skip.

        The cut result is read DIRECTLY from the combine feature's `.bodies`
        collection (NOT re-scanned by name — Fusion renames a split-off lump
        "panel_P# (1)", which an `== name` match would miss, leaving the sliver
        behind). A holder strip can clip a panel CORNER into a tiny sliver: keep the
        LARGEST lump as the panel, drop any offcut < 1% of it AND < 500 mm^3, and
        RAISE if two+ SUBSTANTIAL pieces result (a genuine bisection — a real design
        conflict, raised, not silently merged). Loud validation: each panel
        body isSolid, top flush at 158.75, exactly len(panels) bodies."""
        # v3 layered wall: the polycarb rebate (z-span) and the flush plane are
        # n-dependent. Migrated off the RETIRED fixed PANEL_POLY_Z0/Z1_MM +
        # FLUSH_TOP_Z_MM constants to panel_rebate_z(n, poly) / flush_top_z_mm(n).
        # The rebate depth is DRIVEN by the live polycarb thickness (default the
        # module's PANEL_POLY_THICKNESS_MM inside panel_rebate_z).
        n = (stack.WALL_LAYER_COUNT_DEFAULT if wall_layer_count is None
             else wall_layer_count)
        z0, z1 = stack.panel_rebate_z(n, pb_poly_thickness_mm)   # (152.40, 146.05+)
        thickness_mm = z1 - z0                    # 6.35 (1/4") at defaults
        if thickness_mm <= 0.0:
            raise ValueError(
                f"polycarb panel thickness non-positive: {thickness_mm} mm")
        flush_z = stack.flush_top_z_mm(n)         # n=5 -> 146.05 (FLUSH plane)
        tol = 0.5                                 # mm (same tol the model uses)

        # Validate the seat geometry (loud on bad came params) and derive the small
        # air-gap clearance. The CUT does the seating; this inset is only the gap.
        seat_inset_mm = self._panel_seat_inset_mm(
            pb_strip_width_in, pb_rebate_width_in, seat_clearance_mm)
        clearance_mm = max(0.0, float(seat_clearance_mm))

        # W3: the holder is SPLIT into panels_base_A + _B, so the
        # model copies BOTH halves in. Accept a LIST (`holder_bodies`) and cut each
        # panel by every holder tool; keep back-compat with the single `holder_body`.
        holder_tools = []
        if holder_bodies:
            holder_tools = [hb for hb in holder_bodies if hb is not None]
        elif holder_body is not None:
            holder_tools = [holder_body]
        cut_to_fit = len(holder_tools) > 0
        # Phase 2: the outer wall is SPLIT into outer_wall_A +
        # outer_wall_B, so the model copies BOTH halves in. Accept a LIST
        # (`wall_bodies`) and cut each panel by every wall tool; keep back-compat
        # with the single `wall_body`. Cutting every wall body out of every panel
        # guarantees panels<->wall = 0 for BOTH independent walls.
        wall_tools = []
        if wall_bodies:
            wall_tools = [wb for wb in wall_bodies if wb is not None]
        elif wall_body is not None:
            wall_tools = [wall_body]
        cut_wall = len(wall_tools) > 0
        # Sliver thresholds for the post-cut cleanup (a holder strip / wall can clip
        # a panel corner off): drop any offcut whose volume is < SLIVER_FRAC of the
        # largest lump AND < SLIVER_ABS_MM3 (a real sliver, not a real bisection).
        SLIVER_FRAC = 0.01                        # 1% of the largest piece
        SLIVER_ABS_MM3 = 500.0                    # or < 500 mm^3 absolute

        # Item 5 (S4): union ALL cut copies (holder_A + holder_B + wall) into ONE
        # tool body via a SINGLE combine-JOIN, then cut each of the 11 panels with
        # that ONE tool — one combine-CUT per panel instead of one per copy
        # (previously 2 holder halves + wall = 3 cuts x 11 = 33 combines; now 11).
        # Cutting by (A ∪ B ∪ wall) is IDENTICAL to cutting by A then B then wall
        # (subtraction distributes over union), so the surviving panel solids and
        # their volumes are byte-identical; only the boolean call count drops.
        #
        # The unified tool is CONSUMED on the LAST panel's cut (keep_tools=False)
        # and KEPT for panels 0..N-2, exactly as the per-tool logic did — so no
        # tool copy lingers as a spurious self-interference with the originals in
        # their own occurrences. The individual input copies are consumed by the
        # JOIN (keep_tools=False) into the single unified tool body.
        raw_copies = list(holder_tools) + list(wall_tools)
        unified_tool = None
        if raw_copies:
            unified_tool = raw_copies[0]
            if len(raw_copies) > 1:
                # Single JOIN of the copies -> one tool body. The copies are
                # consumed (isKeepToolBodies=False), leaving exactly one tool.
                self._combine(
                    unified_tool, raw_copies[1:],
                    adsk.fusion.FeatureOperations.JoinFeatureOperation, False)
            unified_tool.name = "panels_cut_tool"

        # One (label, tool_body) entry — the unified tool. `label` names both
        # sources for the trims diagnostic.
        cut_label = "holder+wall" if (cut_to_fit and cut_wall) else (
            "holder" if cut_to_fit else "wall")
        cut_tools = [(cut_label, unified_tool)] if unified_tool is not None else []
        tools_consumed = {label: False for label, _ in cut_tools}

        bodies = []
        errors = []
        trims = []          # (pid, label, dropped_count) — perimeter corner-tabs shaved by a cut
        last_i = len(panels) - 1

        def _cut_and_clean(body, name, pid, label, tool_body, keep_tool):
            """Combine-CUT `tool_body` out of `body`; keep the LARGEST lump, drop
            tiny slivers, raise on a genuine bisection. Returns the surviving body,
            or None (with an error appended) if the panel vanished / was bisected."""
            try:
                self._combine(
                    body, [tool_body],
                    adsk.fusion.FeatureOperations.CutFeatureOperation,
                    keep_tools=keep_tool)
            except Exception as e:
                raise RuntimeError(f"panel {pid}: {label} cut FAILED: {e}")
            # Collect the panel's OWN lumps by NAME PREFIX — Fusion renames a
            # split-off lump "panel_P# (1)" (caught by the prefix); the KEPT tool
            # keeps its own name and is excluded.
            lumps = [b for b in self.component.bRepBodies
                     if b.name == name or b.name.startswith(name + " (")]
            if not lumps:
                errors.append(f"panel {pid}: vanished after {label} cut")
                return None
            if len(lumps) > 1:
                lumps.sort(key=lambda b: b.volume, reverse=True)     # cm^3
                largest_mm3 = lumps[0].volume * 1000.0
                # Classify by VOLUME (read-only). A lump is a sliver if it is a
                # tiny FRACTION of the panel (<1%) OR tiny in ABSOLUTE terms
                # (<500 mm^3). The wall cut shaves the outer edge off perimeter
                # panels; at concave outline features that shave disconnects a
                # small corner tab (~1000 mm^3, ~0.1% of the panel) that belongs
                # to the wall zone, not the panel. Relative-OR-absolute catches
                # those; a REAL bisection (a second piece >=1%) raises loudly.
                substantial = []
                for extra in lumps[1:]:
                    v_mm3 = extra.volume * 1000.0
                    if not (v_mm3 < SLIVER_FRAC * largest_mm3 or v_mm3 < SLIVER_ABS_MM3):
                        substantial.append(v_mm3)
                vols = [round(b.volume * 1000.0) for b in lumps]  # for diagnostics
                if substantial:
                    errors.append(
                        f"panel {pid}: {label} cut BISECTED it into "
                        f"{len(substantial) + 1} substantial pieces "
                        f"(largest {largest_mm3:.0f} mm^3, others "
                        f"{[round(v) for v in substantial]} mm^3) — real design "
                        f"conflict, resolve the panel/{label} overlap")
                    return None
                # All non-largest lumps are slivers. TAG the keeper (lumps[0]) with
                # a UNIQUE temp name FIRST (still valid, cannot collide with
                # `name`/`name (n)`), then remove every OTHER matching lump.
                # PARAMETRIC-SAFE DELETION: use RemoveFeatures.add(), NOT
                # body.deleteMe(). In a parametric design a combine feature's
                # output bodies are timeline-owned; deleteMe() on one output can
                # roll back / drop the whole feature, taking the keeper with it
                # (the P4/P11 "vanish" cascade). A RemoveFeature deletes exactly
                # one body as a new timeline node, leaving siblings intact.
                keep_tag = name + "__keep__"
                lumps[0].name = keep_tag
                remove_feats = self.component.features.removeFeatures
                dropped = 0
                guard = 0
                while guard < 40:
                    guard += 1
                    others = [b for b in self.component.bRepBodies
                              if (b.name == name or b.name.startswith(name + " ("))
                              and b.name != keep_tag]
                    if not others:
                        break
                    remove_feats.add(others[0])   # parametric-safe drop of a sliver
                    dropped += 1
                keeper = [b for b in self.component.bRepBodies if b.name == keep_tag]
                if not keeper:
                    all_names = [b.name for b in self.component.bRepBodies]
                    errors.append(
                        f"panel {pid}: vanished during {label} sliver cleanup "
                        f"(lump volumes {vols} mm^3, largest {largest_mm3:.0f}; "
                        f"bodies now {all_names})")
                    return None
                keeper[0].name = name
                if dropped:
                    trims.append((pid, label, dropped))
                return keeper[0]
            return lumps[0]

        try:
            for i, entry in enumerate(panels):
                pid = entry["id"]
                name = f"panel_{pid}"
                pts = _simple_polygon(entry["polygon_mm"])   # repair self-intersecting exports
                # Small air-gap inset (best-effort, safe pure-python; keeps full poly
                # if it would self-intersect). The cut guarantees the fit either way.
                seat_pts = _inset_polygon_py(pts, clearance_mm) if clearance_mm > 0.0 else pts
                sketch = common.create_sketch_at_z(
                    self.component, f"05_panel_{pid}", z0)
                sketch.isComputeDeferred = True
                common.draw_polygon_mm(sketch, seat_pts, z0)
                sketch.isComputeDeferred = False
                profile = common.single_profile(sketch, f" (panel {pid})")
                feature = self.design_ops.extrude_mm(
                    profile, thickness_mm, name=f"05_panel_{pid}_extrude")
                body = common.body_of(feature, name)

                # ROBUST CUT-TO-FIT: subtract each tool (holder, then wall). KEEP
                # each tool copy for panels 0..N-2, CONSUME it on the LAST panel
                # (keep_tools=False) so the final cut removes it.
                vanished = False
                for label, tool_body in cut_tools:
                    keep_tool = (i != last_i)
                    body = _cut_and_clean(body, name, pid, label, tool_body, keep_tool)
                    if not keep_tool:
                        tools_consumed[label] = True
                    if body is None:
                        vanished = True
                        break
                if vanished:
                    continue
                body.opacity = opacity

                # LOUD per-panel validation: solid + single lump + top flush at 158.75.
                if not body.isValid or not body.isSolid:
                    errors.append(f"panel {pid}: body invalid or non-solid")
                body_top_mm = body.boundingBox.maxPoint.z * 10.0  # cm -> mm
                if abs(body_top_mm - flush_z) > tol:
                    errors.append(
                        f"panel {pid}: top {body_top_mm:.2f} mm != flush plane {flush_z} mm")
                bodies.append(body)
        finally:
            # Best-effort fallback for the ERROR path only: if a tool was never
            # consumed (the last cut was never reached — e.g. a bisection raised
            # earlier), remove its copy so it can't linger as a spurious 2nd
            # wall/holder body overlapping the original.
            for label, tool_body in cut_tools:
                if not tools_consumed[label] and tool_body is not None:
                    try:
                        if tool_body.isValid:
                            tool_body.deleteMe()
                    except Exception:
                        pass

        if len(bodies) != len(panels):
            errors.append(
                f"panel body count {len(bodies)} != panel count {len(panels)}")
        if errors:
            raise RuntimeError("polycarb panels FAILED: " + "; ".join(errors))

        # --- CHUNK 1: F1 (Tier-1 sandwich) clearance holes through the polycarb ---
        # The F1 screw passes UP from the base bottom through the top sandwich into
        # the top-design insert; where an F1 axis crosses a polycarb panel the panel
        # needs a shank clearance hole. Placement is the SAME single source (
        # fasteners.place_fasteners on the SAME seam + cfg) the panels_base / walls /
        # back-panel consumers use, so the holes are coaxial. A hole that lands in a
        # holder cell (no panel) is a LEGAL no-op (record touched, do NOT raise).
        f1_clearance_touched = 0
        if (f1_clearance and width_mm is not None and height_mm is not None
                and (wall_layer_count or stack.WALL_LAYER_COUNT_DEFAULT) >= 2):
            n_f1 = int(wall_layer_count or stack.WALL_LAYER_COUNT_DEFAULT)
            cfg = fasteners.get_defaults()
            for k, v in (f1_cfg or {}).items():
                if k in cfg:
                    cfg[k] = v
            seam = seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
            placement = fasteners.place_fasteners(
                width_mm, height_mm, seam, n_f1, cfg=cfg)
            axes = [tuple(f["xy_mm"]) for hh in ("A", "B")
                    for f in placement.get(hh, [])]
            f1_clearance_touched = self._cut_f1_clearance(
                bodies, axes, float(cfg["screw_clearance_mm"]), z0, z1)

        return {
            "bodies": bodies,
            "cut_to_fit": cut_to_fit,
            "cut_wall": cut_wall,
            "seat_clearance_mm": round(clearance_mm, 3),
            "seat_inset_ref_mm": round(seat_inset_mm, 3),
            "panelized": True,
            "panel_count": len(bodies),
            "panel_ids": [e["id"] for e in panels],
            "wall_trims": [f"{pid}/{label}x{n}" for pid, label, n in trims],
            "f1_clearance_touched": f1_clearance_touched,
            "z0_mm": z0,
            "z1_mm": z1,
        }

    # panels_base defaults MUST match te_sign_v3_panels_base.get_defaults() — the
    # panel seat inset is reconciled against the SAME came strip/ledge geometry
    # the holder builds. The model passes the live panels_base values in; these
    # defaults only cover a direct/standalone call.
    _PB_STRIP_WIDTH_IN_DEFAULT = 1.5
    # Mirror of the panels_base schema default (Schema Is Contract): 3/16" since
    # the 2026-07-17 3/4" redesign (was 3/8"). The model injects the live value;
    # this fallback only fires on an isolated direct build().
    _PB_REBATE_WIDTH_IN_DEFAULT = 0.1875

    def build(self, width_mm, height_mm, holder_body=None, wall_body=None,
              holder_bodies=None, wall_bodies=None, **kwargs):
        # `panel_opacity` is the v3 config; keep back-compat with any caller
        # still passing `front_panel_opacity`.
        opacity = float(kwargs.get(
            "panel_opacity", kwargs.get("front_panel_opacity", 0.35)))
        if not (0.0 < opacity <= 1.0):
            raise ValueError(f"panel_opacity must be in (0, 1], got {opacity}")

        # v3 layered wall (BUILD CONTRACT): the flush plane / rebate z is
        # n-dependent. Read wall_layer_count (n) + the live polycarb thickness
        # from kwargs (defaults from te_sign_v3_stack); thread them to the
        # builders so the retired fixed z-planes never leak in.
        wall_layer_count = kwargs.get(
            "wall_layer_count", stack.WALL_LAYER_COUNT_DEFAULT)
        pb_poly_thickness_mm = kwargs.get("pb_poly_thickness_mm")

        panels = self.load_panels()
        if panels:
            # BUG B: panels are CUT to fit the panels_base pocket. The came params
            # (pb_strip_width_in / pb_rebate_width_in) validate the seat geometry
            # and set the air-gap; the model passes the LIVE panels_base values so
            # they track any UI change (defaults mirror panels_base for a direct
            # call). `holder_body` is the panels_base body copied into THIS
            # component by the model — the in-context cut tool (see _build_panels).
            # panel_seat_clearance_mm is this layer's own schema param.
            pb_strip_width_in = float(kwargs.get(
                "pb_strip_width_in", self._PB_STRIP_WIDTH_IN_DEFAULT))
            pb_rebate_width_in = float(kwargs.get(
                "pb_rebate_width_in", self._PB_REBATE_WIDTH_IN_DEFAULT))
            seat_clearance_mm = float(kwargs.get("panel_seat_clearance_mm", 0.5))
            # CHUNK 1: F1 clearance holes through the polycarb. Merge any fastener
            # overrides from kwargs over the defaults (same cfg-merge pattern
            # panels_base uses) so the F1 axes are coaxial with every other consumer.
            f1_clearance = bool(kwargs.get("panel_f1_clearance", True))
            seam_mode = str(kwargs.get("seam_mode", "custom"))
            f1_cfg = fasteners.get_defaults()
            for _k in list(f1_cfg.keys()):
                if _k in kwargs:
                    f1_cfg[_k] = kwargs[_k]
            return self._build_panels(
                panels, opacity,
                pb_strip_width_in, pb_rebate_width_in, seat_clearance_mm,
                holder_body=holder_body, wall_body=wall_body,
                holder_bodies=holder_bodies, wall_bodies=wall_bodies,
                wall_layer_count=wall_layer_count,
                pb_poly_thickness_mm=pb_poly_thickness_mm,
                width_mm=width_mm, height_mm=height_mm, seam_mode=seam_mode,
                f1_clearance=f1_clearance, f1_cfg=f1_cfg)

        # v2 solid-sheet fallback (panels[] empty/absent).
        thickness_mm = float(kwargs.get(
            "front_panel_thickness_mm", stack.FRONT_PANEL_THICKNESS_MM))
        return self._build_solid_sheet(
            width_mm, height_mm, opacity, thickness_mm,
            wall_layer_count=wall_layer_count)
