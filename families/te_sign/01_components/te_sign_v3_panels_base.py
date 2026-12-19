"""
TE Sign - card 03: Panels Base / Holder (v3 panelized redesign).

The morphed-ribs -> POLYCARB HOLDER. A 3/4" plywood CNC lattice built FROM the
`panel_base` trace segments (a curated union of ribs + wall segments in
`00_gt/te_sign_v3_ribs_panels.json`, key `panel_base`) PLUS a wall-shaped PERIMETER
BORDER RING. Together they form a rebated "room" the cut polycarb panels sit into,
supported around their FULL boundary (border ledge + strip ledges).

v3 WALL-GROOVE JOINT + FLUSH OPTIMIZATION:
  - The panels_base is recessed FLUSH into the wall's inner-top groove: its TOP
    is at the wall top (z 158.75); its bottom = 158.75 - panels_base thickness
    (139.70 by default). See te_sign_v3_stack (PANEL_BASE_Z0/Z1).
  - Every top edge (border ring + strips) carries a REBATE SLOT of depth =
    polycarb thickness, cut down from the flush top plane, so a panel drops in
    and its TOP seats FLUSH at 158.75. The came cross-section: a full-width
    bearing FLOOR at the rebate depth with a raised CENTER LAND flush at the top
    running down the middle of each strip / the inner border edge.
      strip:   |__ledge__|  land  |__ledge__|      (panels rest on the ledges)
                  floor  ^raised^  floor
    Coverage rule (loud): the top design's strip width must cover
    (center land + 2*clearance); enforced by the top-design layer / model checks.

TODO (multi-piece split): the holder is built here as ONE body set (border ring
+ per-segment strips). Splitting it into <=5x10 pieces joined by BACK-side braces
hidden in the strip shadow is a later refinement — flagged, not yet done. The
5x10 fit of the WHOLE holder bbox is validated loudly below regardless.

Geometry sources: te_sign_v3 (GT_SEGMENTS_SVG), te_sign_v3_outline (silhouette),
te_sign_v3_panels (panel_base id parsing), z-spans from te_sign_v3_stack. Sketches:
"03_pb_border", "03_pb_strip_<NN>", "03_pb_land_*".
"""
import json
import math
import os
import re

import adsk.core
import adsk.fusion

import design_ops
import te_sign_v3_stack as stack
import te_sign_v3_outline as outline
import te_sign_v3_layers_common as common
import te_sign_v3_panels as panels
import te_sign_v3  # GT_SEGMENTS_SVG + GT_BBOX_SVG (single source of truth)
import te_sign_v3_trace_graph as trace_graph  # canonical welded arrangement
import te_sign_v3_seams as seams  # the ONE shared jagged node-path seam (W1)
import te_sign_v3_fasteners as fasteners  # invisible back-screw placement + geometry
import te_sign_v3_hole_schedule as hole_schedule  # etched F1/T2 type-tag labels (single source)


class TeSignV3PanelsBase:
    def __init__(self, component: adsk.fusion.Component):
        self.component = component
        self.design_ops = design_ops.DesignOps(component)

    # Same designer-tool JSON the ribs read (panel_base key lives here too).
    PB_JSON_RELPATH = os.path.join("..", "00_gt", "te_sign_v3_ribs_panels.json")

    @staticmethod
    def get_schema():
        return [
            {"label": "3/4\" ply holder from panel_base trace + border ring, recessed FLUSH in the wall groove", "type": "header"},
            {"label": "Strip width (in) — full came width per segment", "key": "pb_strip_width_in", "type": "float",
             "default": 1.5, "min": 0.5, "max": 4.0, "step": 0.25},
            {"label": "Border ring width (mm) — border+fit_clearance must be < 38.1 (wall thk), so an outer lip remains", "key": "pb_border_width_mm", "type": "float",
             "default": 20.0, "min": 6.0, "max": 34.0, "step": 0.5},
            {"label": "Groove fit clearance (mm) — gap between border ring and groove walls (groove_width = border + this)", "key": "pb_fit_clearance_mm", "type": "float",
             "default": 0.5, "min": 0.0, "max": 3.0, "step": 0.1},
            {"label": "Rebate ledge width per side (3/16 in)", "key": "pb_rebate_width_in", "type": "float",
             "default": 0.1875, "min": 0.125, "max": 1.5, "step": 0.125},
            {"label": "Polycarb thickness (mm) — rebate depth = this (< base thk)", "key": "pb_poly_thickness_mm", "type": "float",
             "default": stack.PANEL_POLY_THICKNESS_MM, "min": 3.0, "max": 15.0, "step": 0.5},
            {"label": "Panel-edge clearance (mm)", "key": "pb_clearance_mm", "type": "float",
             "default": 0.5, "min": 0.0, "max": 3.0, "step": 0.1},
            {"label": "Split holder on the shared node-path seam (5x10 fit) + hidden underside splices", "type": "header"},
            {"label": "Split panels_base (node-path seam)", "key": "panels_base_split", "type": "bool", "default": True},
            {"label": "Underside splice span (mm, across the seam)", "key": "pb_splice_span_mm", "type": "float",
             "default": 300.0, "min": 60.0, "max": 800.0, "step": 20.0},
            {"label": "Underside splice thickness (mm, below the holder)", "key": "pb_splice_thickness_mm", "type": "float",
             "default": 19.05, "min": 6.0, "max": 40.0, "step": 1.0},
            {"label": "Tier-2 base insert pockets (base->wall fastening)", "key": "pb_base_insert_pockets", "type": "bool", "default": True},
            {"label": "Etched hole labels (F1 + T2) on the base BOTTOM face - mirrored so they read from below during glue-up", "type": "header"},
            {"label": "Enable etched hole labels (F1 top-sandwich clearance / T2 base-insert)", "key": "pb_hole_labels", "type": "bool", "default": True},
            {"label": "Hole label glyph height (mm)", "key": "pb_hole_label_char_mm", "type": "float",
             "default": 10.0, "min": 4.0, "max": 20.0, "step": 1.0},
            {"label": "Hole label etch depth (mm) - shallow, guarded < the base web over the F1 counterbores", "key": "pb_hole_label_depth_mm", "type": "float",
             "default": 0.3, "min": 0.1, "max": 2.0, "step": 0.1},
        ]

    @staticmethod
    def get_param_keys():
        return [p["key"] for p in TeSignV3PanelsBase.get_schema() if "key" in p]

    @classmethod
    def get_defaults(cls):
        return {p["key"]: p["default"] for p in cls.get_schema() if "key" in p}

    @classmethod
    def _pb_json_path(cls):
        return os.path.normpath(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), cls.PB_JSON_RELPATH))

    @staticmethod
    def _seg_id_to_index(sid, segment_count, path):
        """'S##' string -> 0-based index, validated. Raises on bad/out-of-range."""
        m = re.fullmatch(r"S(\d{2,})", str(sid))
        if not m:
            raise ValueError(f"panels_base JSON {path}: bad segment id {sid!r} (expected 'S##')")
        n = int(m.group(1))
        if not (1 <= n <= segment_count):
            raise ValueError(
                f"panels_base JSON {path}: segment id {sid!r} out of range 1..{segment_count}")
        return n - 1

    @classmethod
    def load_panel_base_ids(cls, segment_count):
        """Load + validate the `panel_base` segment ids from the designer JSON.

        Thin DELEGATE to te_sign_v3_panels.load_panel_base_ids — the ONE parse
        source for the panel_base trace (so the holder strips + the Tier-2 base-node
        derivation in te_sign_v3_fasteners share exactly one id/geometry source; zero
        geometry change here). Returns (seg_indices, drawn_segments_svg)."""
        return panels.load_panel_base_ids(segment_count, path=cls._pb_json_path())

    # Node/free-end tolerance (mm) for deciding whether a strip END meets another
    # selected panel_base segment (a real node → extend the square cap) or is a
    # FREE end (→ cap FLUSH so no spike/notch pokes into open space).
    #
    # Sized to the design's snap tolerance: the artwork was drawn as overlapping
    # paths whose "shared" corners sit up to ~2 SVG units apart (~5.6 mm at the
    # sign size); the repo bridges them at snap tol 2.0 SVG units everywhere. For
    # the panel_base set the endpoint-gap distribution is bimodal: 18 exact shared
    # ends at 0 mm, two near-miss shared corners at 2.49 mm and 4.20 mm, then a big
    # jump to >=102.9 mm (genuine interior free ends). 6.0 mm cleanly captures the
    # real nodes (incl. the 4.20 mm near-miss) while excluding every free end —
    # so the lattice stays connected at real nodes and only true free ends cap
    # flush. (A tighter 1.0 mm would wrongly cut the near-miss nodes.)
    NODE_TOL_MM = 6.0

    @staticmethod
    def _strip_corners_mm(a_mm, b_mm, half_width_mm,
                          extend_a=True, extend_b=True):
        """Strip rectangle (4 corners, mm) centered on a->b.

        BUG A FIX: the square cap that extends an end by
        half_width (so strips OVERLAP at a shared vertex → connected lattice)
        is only applied toward a REAL NODE (an end shared with another selected
        panel_base segment). At a FREE end (or a T-junction, where the strip
        already lands inside the mating strip's body) the cap is FLUSH
        (no extension), otherwise the half_width overshoot sticks out past the
        silhouette / from under the top layer as a spike/notch.

        `extend_a` / `extend_b` gate the per-end extension. Extend at nodes to
        keep the union connected; cap flush at free ends to kill spikes."""
        ax, ay = a_mm
        bx, by = b_mm
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        if length <= 1e-9:
            return None
        ux, uy = dx / length, dy / length
        nx, ny = -uy, ux
        hw = half_width_mm
        # Per-end along-segment cap extension: half_width toward a node, 0 (flush)
        # at a free end.
        eax, eay = (ux * hw, uy * hw) if extend_a else (0.0, 0.0)
        ebx, eby = (ux * hw, uy * hw) if extend_b else (0.0, 0.0)
        return [
            (ax - eax + nx * hw, ay - eay + ny * hw),
            (bx + ebx + nx * hw, by + eby + ny * hw),
            (bx + ebx - nx * hw, by + eby - ny * hw),
            (ax - eax - nx * hw, ay - eay - ny * hw),
        ]

    @classmethod
    def _node_extension_flags(cls, seg_mm):
        """For each segment in `seg_mm` (list of ((ax,ay),(bx,by)) mm pairs),
        return (extend_a, extend_b): whether END a / END b is a REAL NODE shared
        with ANOTHER selected segment's endpoint (→ extend the square cap to
        overlap and keep the lattice connected) or a FREE end (→ cap flush, no
        spike). BUG A: only shared-endpoint nodes get the half_width overshoot."""
        tol = cls.NODE_TOL_MM
        endpoints = []
        for (a, b) in seg_mm:
            endpoints.append(a)
            endpoints.append(b)

        def is_node(pt, self_i):
            for k, other in enumerate(endpoints):
                if k // 2 == self_i:            # skip this segment's own two ends
                    continue
                if math.hypot(pt[0] - other[0], pt[1] - other[1]) <= tol:
                    return True
            return False

        flags = []
        for i, (a, b) in enumerate(seg_mm):
            flags.append((is_node(a, i), is_node(b, i)))
        return flags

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

    # --- PERF: TempBRep strip+disc lattice construction -------
    # The came lattice used to build ONE sketch+extrude PER strip and PER join
    # disc (2 passes: floor + land), ~30 timeline features each pass, each
    # costing multiple SECONDS regardless of geometric complexity (measured:
    # ~3-4s/strip extrude, ~2-2.3s/disc extrude — the per-FEATURE transaction
    # overhead, not the geometry). This mirrors the exact fix already proven in
    # te_sign_v3_top_design.py: build the whole lattice in memory with
    # TemporaryBRepManager (no timeline, no transactions) and add it as ONE
    # BaseFeature body. Geometry is byte-identical to the old per-feature
    # build — same corner math as `_strip_corners_mm`, same disc radius/centers.
    @staticmethod
    def _strip_obb_mm(a_mm, b_mm, half_width_mm, ext_a_mm, ext_b_mm,
                      z0_mm, thickness_mm):
        """OrientedBoundingBox3D (Fusion cm) for the strip rectangle a->b, extended
        by ext_a_mm/ext_b_mm along the axis at each end, `half_width_mm` on each
        side of the normal, at z0_mm for thickness_mm. Same footprint as
        `_strip_corners_mm(a_mm, b_mm, half_width_mm, ext_a_mm>0, ext_b_mm>0)`
        would draw (a full half-width extension IS the boolean-True case here —
        panels_base has no epsilon-cap scheme, so ext is 0 or half_width_mm)."""
        ax, ay = a_mm
        bx, by = b_mm
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        if length <= 1e-9:
            return None
        ux, uy = dx / length, dy / length
        p0x, p0y = ax - ux * ext_a_mm, ay - uy * ext_a_mm
        p1x, p1y = bx + ux * ext_b_mm, by + uy * ext_b_mm
        box_len_mm = length + ext_a_mm + ext_b_mm
        box_wid_mm = 2.0 * half_width_mm
        cx_mm = (p0x + p1x) / 2.0
        cy_mm = (p0y + p1y) / 2.0
        cz_mm = z0_mm + thickness_mm / 2.0
        center = adsk.core.Point3D.create(cx_mm / 10.0, cy_mm / 10.0, cz_mm / 10.0)
        length_dir = adsk.core.Vector3D.create(ux, uy, 0.0)
        width_dir = adsk.core.Vector3D.create(-uy, ux, 0.0)
        return adsk.core.OrientedBoundingBox3D.create(
            center, length_dir, width_dir,
            box_len_mm / 10.0, box_wid_mm / 10.0, thickness_mm / 10.0)

    # ε oversize (mm) on the join-disc radius: the strip's SIDE edge at a node it
    # extends into (overshoot = half_width) sits EXACTLY at perpendicular distance
    # half_width from the node center — i.e. exactly TANGENT to a disc of radius
    # half_width. Fusion's native combineFeatures tolerates that tangency fine
    # (proven: the old per-feature build used exactly this geometry), but the
    # lower-level TemporaryBRepManager.booleanOperation is NOT tolerant of exact
    # tangency and can hang/degrade badly on it — confirmed by a real hang when
    # this constant was first left at 0. Oversizing the disc by this epsilon
    # forces STRICT overlap (mirrors te_sign_v3_top_design's ε-cap + oversized-disc
    # scheme exactly, same magnitude). Negligible after cavity-clip/silhouette-clip.
    TEMP_LATTICE_DISC_EPS_MM = 1.0

    def _build_temp_lattice(self, seg_mm, node_flags, join_nodes_mm,
                            half_width_mm, z0_mm, thickness_mm, tag):
        """Build a strip+disc lattice (came floor OR land pass) as IN-MEMORY
        TemporaryBRep solids, unioned into ONE temp body. No timeline nodes, no
        transactions — this is where the per-extrude transaction cost goes away.
        Raises loudly if the union does not merge into exactly 1 lump (a real
        join gap — same class of check top_design's lattice union uses)."""
        tbrep = adsk.fusion.TemporaryBRepManager.get()
        disc_r_mm = math.hypot(half_width_mm, self.TEMP_LATTICE_DISC_EPS_MM)
        solids = []
        for idx, (a, b) in enumerate(seg_mm):
            ext_a, ext_b = node_flags[idx]
            ext_a_mm = half_width_mm if ext_a else 0.0
            ext_b_mm = half_width_mm if ext_b else 0.0
            obb = self._strip_obb_mm(a, b, half_width_mm, ext_a_mm, ext_b_mm,
                                     z0_mm, thickness_mm)
            if obb is None:
                continue
            solids.append(tbrep.createBox(obb))
        for (cx, cy) in join_nodes_mm:
            base = adsk.core.Point3D.create(cx / 10.0, cy / 10.0, z0_mm / 10.0)
            top = adsk.core.Point3D.create(
                cx / 10.0, cy / 10.0, (z0_mm + thickness_mm) / 10.0)
            solids.append(tbrep.createCylinderOrCone(
                base, disc_r_mm / 10.0, top, disc_r_mm / 10.0))
        if not solids:
            return None
        union = solids[0]
        for other in solids[1:]:
            tbrep.booleanOperation(union, other, adsk.fusion.BooleanTypes.UnionBooleanType)
        try:
            lump_count = union.lumps.count
        except Exception:
            lump_count = 1
        if lump_count != 1:
            raise RuntimeError(
                f"panels_base {tag} temp lattice union produced {lump_count} "
                f"disjoint lump(s), expected 1 — a strip/disc join has a real gap")
        return union

    def _add_temp_body(self, temp, name):
        """Add a stashed temp lattice union as ONE real BRepBody (BaseFeature in a
        parametric design; direct add in a direct design). Mirrors
        te_sign_v3_top_design._add_temp_lattice_body exactly (incl. the stale-body
        re-fetch after finishEdit)."""
        design = adsk.fusion.Design.cast(adsk.core.Application.get().activeProduct)
        is_parametric = (design is not None and
                         design.designType == adsk.fusion.DesignTypes.ParametricDesignType)
        bodies = self.component.bRepBodies
        if is_parametric:
            base_feat = self.component.features.baseFeatures.add()
            base_feat.startEdit()
            bodies.add(temp, base_feat)
            base_feat.finishEdit()
            body = base_feat.bodies.item(0)
        else:
            body = bodies.add(temp)
        body.name = name
        return body

    @staticmethod
    def _seg_intersect(p1, p2, p3, p4, eps=1e-9):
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

    @classmethod
    def _seam_strip_crossings(cls, seam_full, seg_mm, max_count):
        """Points where the seam polyline CROSSES a came-strip centerline (mm) — the
        ONLY valid splice locations for a straight seam (a splice must sit under a
        strip so it hides in the strip's shadow and has holder floor above it). At
        each such crossing a strip genuinely bridges the seam. Deduplicated; capped
        at `max_count`, spread evenly along the seam so splices aren't clustered."""
        crossings = []
        for si in range(len(seam_full) - 1):
            s0, s1 = seam_full[si], seam_full[si + 1]
            for (a, b) in seg_mm:
                pt = cls._seg_intersect(s0, s1, a, b)
                if pt is None:
                    continue
                if not any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < 1.0
                           for q in crossings):
                    crossings.append(pt)
        if not crossings or len(crossings) <= max_count:
            return crossings
        # Cap: keep an even spread by seam-arc position.
        p0 = seam_full[0]
        crossings.sort(key=lambda p: math.hypot(p[0] - p0[0], p[1] - p0[1]))
        keep = []
        for i in range(max_count):
            keep.append(crossings[round(i * (len(crossings) - 1) / (max_count - 1))]
                        if max_count > 1 else crossings[0])
        # Dedupe the sampled indices.
        out = []
        for p in keep:
            if not any(math.hypot(p[0] - q[0], p[1] - q[1]) < 1.0 for q in out):
                out.append(p)
        return out

    @staticmethod
    def _bridging_strip_at(pt, seg_mm, half_strip):
        """The holder came STRIP whose centerline runs closest THROUGH `pt` (a seam
        cut point). Returns (a_mm, b_mm, (ux,uy)) of that strip's centerline, or
        None if no strip centerline passes within half the strip width of pt (so a
        splice there could not hide under a strip). the shadow rule: the splice
        must follow the came strip it bridges, so it sits entirely in the strip's
        opaque shadow (open holder cells have no floor anyway)."""
        best = None
        bestd = float("inf")
        for (a, b) in seg_mm:
            dx, dy = b[0] - a[0], b[1] - a[1]
            L = math.hypot(dx, dy)
            if L <= 1e-9:
                continue
            t = max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / (L * L)))
            fx, fy = a[0] + t * dx, a[1] + t * dy
            d = math.hypot(pt[0] - fx, pt[1] - fy)
            if d < bestd:
                bestd = d
                best = (a, b, (dx / L, dy / L))
        # Accept only if the cut point lies within the strip footprint half-width
        # (else the splice can't hide under this strip). +ε for the disc overlap.
        if best is None or bestd > half_strip + 1e-6:
            return None
        return best

    def _build_underside_splices(self, width_mm, height_mm, seam, strip_width_mm,
                                 splice_span_mm, splice_thk_mm, z_base0,
                                 seg_mm, join_nodes_mm, splice_count=4):
        """Hidden splice plates UNDER the holder bridging the seam, each lying
        ENTIRELY within the OPAQUE holder shadow (came strips + node discs) around
        its cut point — the light-cavity fix: a splice that pokes past a strip
        into an OPEN holder cell would shadow the panels from the LEDs (and would
        have no holder floor beneath it anyway). So each plate:

          - RUNS ALONG the came strip it bridges (strip centerline axis), NOT across
            the seam — width ≤ the strip width (`strip_width_mm`), centered on the
            strip centerline, length `splice_span_mm` along the strip so it spans
            the seam symmetrically and grabs both halves;
          - is then INTERSECTED with the SHADOW footprint (the adjacent came strips +
            the node disc, built as one clip prism) so no corner escapes into an open
            cell even where the strip bends;
          - is cavity-clipped to the wall inner face (never enters the wall).

        z (z_base0 - splice_thk -> z_base0), below the holder floor, hidden. Named
        `pb_splice_##`. In JAGGED mode a plate sits at each cut-node disc; in the
        straight modes (no discs) plates are evenly spaced along the seam AND only
        kept where a strip actually bridges the seam. Returns the splice bodies."""
        z0 = z_base0 - splice_thk_mm
        plane = common.create_plane_at_z(self.component, "03_pb_splice", z0)
        polygon = outline.outline_polygon_mm(width_mm, height_mm)
        interior = outline.interior_point_mm(
            polygon, clearance_mm=2.0 * stack.OUTER_WALL_THICKNESS_MM)
        cavity_inset_mm = stack.OUTER_WALL_THICKNESS_MM
        half_strip = strip_width_mm / 2.0
        # Splice half-width ALONG the strip normal (<= the strip half-width so it
        # stays inside the strip footprint) and half-length ALONG the strip axis.
        half_w = half_strip                     # across the strip (== strip width)
        half_len = splice_span_mm / 2.0         # along the strip (spans the seam)

        seam_full = [tuple(p) for p in seam["path_full_mm"]]
        cut_pts = [tuple(p) for p in seam["cut_node_pts_mm"]]
        if not cut_pts:
            # Straight seam: no node discs. Place splices where the seam CROSSES a
            # came-strip centerline (the only spots a strip actually bridges the
            # seam and can hide the splice in its shadow).
            cut_pts = self._seam_strip_crossings(seam_full, seg_mm, splice_count)

        def build_prism(corners, tag):
            sk = common.create_sketch_on_plane(self.component, plane, tag)
            sk.isComputeDeferred = True
            common.draw_polygon_mm(sk, corners, z0)
            sk.isComputeDeferred = False
            prof = common.single_profile(sk, f" ({tag})")
            feat = self.design_ops.extrude_mm(prof, splice_thk_mm, name=f"{tag}_extrude")
            return common.body_of(feat, f"{tag}_body")

        splices = []
        made = 0
        for (cx, cy) in cut_pts:
            bridge = self._bridging_strip_at((cx, cy), seg_mm, half_strip)
            if bridge is None:
                # No came strip bridges the seam here (open cell) — no splice: it
                # would shadow the panels and have no holder floor. Skip loudly-ish
                # (a jagged cut node ALWAYS has >= 2 incident strips, so this only
                # trims stray straight-mode candidates).
                continue
            made += 1
            i = made
            (sa, sb, (ux, uy)) = bridge
            nx, ny = -uy, ux                    # strip normal
            # Splice runs ALONG the strip (ux,uy), width across the strip (nx,ny),
            # centered on the cut point so it spans the seam symmetrically.
            corners = [
                (cx + ux * half_len + nx * half_w, cy + uy * half_len + ny * half_w),
                (cx - ux * half_len + nx * half_w, cy - uy * half_len + ny * half_w),
                (cx - ux * half_len - nx * half_w, cy - uy * half_len - ny * half_w),
                (cx + ux * half_len - nx * half_w, cy + uy * half_len - ny * half_w),
            ]
            body = build_prism(corners, f"03_pb_splice_{i:02d}")
            body.name = f"pb_splice_{i:02d}"

            # SHADOW clip: intersect with the union of the came strips + node discs
            # adjacent to this cut point (within reach of the splice), so no corner
            # escapes the opaque footprint even where the strip bends at the node.
            reach = half_len + strip_width_mm
            shadow_tools = []
            for si, (a, b) in enumerate(seg_mm):
                # Include a strip if its centerline passes within `reach` of the cut.
                dx, dy = b[0] - a[0], b[1] - a[1]
                L = math.hypot(dx, dy)
                if L <= 1e-9:
                    continue
                t = max(0.0, min(1.0, ((cx - a[0]) * dx + (cy - a[1]) * dy) / (L * L)))
                fx, fy = a[0] + t * dx, a[1] + t * dy
                if math.hypot(cx - fx, cy - fy) > reach:
                    continue
                quad = self._strip_corners_mm(a, b, half_strip, True, True)
                if quad is None:
                    continue
                shadow_tools.append(build_prism(quad, f"03_pb_splice_shadow_{i:02d}_{si:02d}"))
            # Node discs near the cut point (radius half_strip) as octagon prisms.
            for (jx, jy) in join_nodes_mm:
                if math.hypot(cx - jx, cy - jy) > reach:
                    continue
                oct_pts = []
                for k in range(8):
                    ang = math.pi / 8.0 + k * (math.pi / 4.0)
                    oct_pts.append((jx + half_strip * math.cos(ang),
                                    jy + half_strip * math.sin(ang)))
                shadow_tools.append(
                    build_prism(oct_pts, f"03_pb_splice_disc_{i:02d}_{len(shadow_tools):02d}"))
            if not shadow_tools:
                raise RuntimeError(
                    f"pb splice {i}: no shadow footprint found at cut point "
                    f"({cx:.1f}, {cy:.1f}) — cannot hide the splice under a strip")
            # Union the shadow tools into one, then intersect the splice with it.
            shadow = shadow_tools[0]
            if len(shadow_tools) > 1:
                self._combine(shadow, shadow_tools[1:],
                              adsk.fusion.FeatureOperations.JoinFeatureOperation, False)
            self._combine(body, [shadow],
                          adsk.fusion.FeatureOperations.IntersectFeatureOperation, False)

            # Cavity-clip so the splice stays inside the wall inner face.
            csk = common.create_sketch_on_plane(
                self.component, plane, f"03_pb_splice_clip_{i:02d}")
            csk.isComputeDeferred = True
            cloop = common.draw_polygon_mm(csk, polygon, z0)
            csk.isComputeDeferred = False
            common.offset_loop_inward(csk, cloop, interior, z0, cavity_inset_mm)
            cprofs = [csk.profiles.item(j) for j in range(csk.profiles.count)
                      if csk.profiles.item(j).profileLoops.count == 1]
            if len(cprofs) != 1:
                raise RuntimeError(
                    f"pb splice {i}: expected 1 cavity profile, found {len(cprofs)}")
            cfeat = self.design_ops.extrude_mm(
                cprofs[0], splice_thk_mm, name=f"03_pb_splice_clip_{i:02d}_extrude")
            cbody = common.body_of(cfeat, f"pb_splice_clip_{i:02d}")
            self._combine(body, [cbody],
                          adsk.fusion.FeatureOperations.IntersectFeatureOperation, False)
            if not body.isValid or not body.isSolid:
                raise RuntimeError(f"pb splice {i} invalid/non-solid after clips")
            splices.append(body)
        return splices

    def _cut_border_screw_holes(self, body, width_mm, height_mm, seam, n,
                                z_base0, z_top, fastener_cfg, wall_thk_mm):
        """Cut screw CLEARANCE holes straight THROUGH the panels_base border ring
        at every fastener axis (the invisible back-screw stack passes
        through the back panel + wall + border ring and threads into the top
        design). Placement comes from te_sign_v3_fasteners.place_fasteners (the
        SAME wall-ring groove-band centerline the back-panel dowels/fasteners use —
        single source), so every screw hits solid border-ring material.

        ONE sketch + ONE cut for the whole field (mirrors the LED-dip pattern in
        the back panel), participantBodies scoped to just `body` as a plain list.
        The holes are cut DOWN through the full holder z-span (z_top -> z_base0) so
        the clearance hole is a true through-hole in the border ring. Ø == the
        screw clearance-hole diameter. Returns the count cut."""
        placement = fasteners.place_fasteners(
            width_mm, height_mm, seam, n, cfg=fastener_cfg,
            wall_thk=wall_thk_mm)
        axes_mm = [f["xy_mm"] for h in ("A", "B") for f in placement.get(h, [])]
        if not axes_mm:
            return 0
        clear_dia_mm = float(fastener_cfg["screw_clearance_mm"])
        r_mm = clear_dia_mm / 2.0
        depth_mm = z_top - z_base0                       # full holder thickness
        sketch = common.create_sketch_at_z(
            self.component, "03_pb_border_screw_holes", z_top)
        sketch.isComputeDeferred = True
        for x_mm, y_mm in axes_mm:
            common.draw_circle_mm(sketch, x_mm, y_mm, z_top, r_mm)
        sketch.isComputeDeferred = False
        profs = common.all_profiles(sketch, " (panels_base border screw holes)")
        # participant_bodies as a plain list (design_ops normalizes) — scope the
        # cut to ONLY the border-ring holder body so it can't bleed elsewhere.
        self.design_ops.extrude_mm(
            profs, -depth_mm, name="03_pb_border_screw_holes_cut",
            operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
            participant_bodies=[body])
        return len(axes_mm)

    def _cut_f1_bottom_counterbore(self, body, axes_mm, z_base0, cb_depth_mm,
                                   cb_dia_mm, tag):
        """CHUNK 1: cut the F1 (Tier-1 sandwich) head COUNTERBORE UP into the base
        BOTTOM face at every F1 axis, so the 1" button-head (BHCS) sandwich screw's
        head recesses blind in the base under the polycarb rebate (cb 4.0, web 8.7).

        Each counterbore is a Ø`cb_dia_mm` bore of `cb_depth_mm`, cut from the base
        BOTTOM face (z = z_base0) UPWARD (+cb_depth_mm) into the body. Pairs with the
        through-clearance hole (_cut_border_screw_holes, cut DOWN from the top): the
        screw shank passes through the clearance hole while its head sinks into this
        wider counterbore from below.

        SIGN-CONVENTION TRAP (heeded): +cb_depth_mm => extrude UPWARD from the base
        bottom into the body (a blind counterbore toward the rebate floor), the SAME
        +depth convention as _cut_base_insert_pockets / top_design's insert pockets —
        NOT the -depth top-face cut. The caller asserts the row-16 web BEFORE calling
        (base_thk - poly - cb_depth = 19.05 - 6.35 - 4.0 = 8.7 >= 8.0) so the
        counterbore never breaks into the polycarb rebate.

        ONE sketch at the base bottom plane + ONE cut feature for the whole field,
        scoped to THIS body via a PLAIN PYTHON LIST participant (AGENTS.md known trap).
        Returns the count cut."""
        if not axes_mm:
            return 0
        r_mm = float(cb_dia_mm) / 2.0
        sketch = common.create_sketch_at_z(
            self.component, f"03_{tag}_f1_counterbore", z_base0)
        sketch.isComputeDeferred = True
        for (x_mm, y_mm) in axes_mm:
            common.draw_circle_mm(sketch, x_mm, y_mm, z_base0, r_mm)
        sketch.isComputeDeferred = False
        profs = common.all_profiles(sketch, f" ({tag} F1 bottom counterbores)")
        self.design_ops.extrude_mm(
            profs, cb_depth_mm, name=f"03_{tag}_f1_counterbore_cut",
            operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
            participant_bodies=[body])
        return len(axes_mm)

    def _cut_base_insert_pockets(self, body, axes_mm, z_base0, depth_mm,
                                 insert_od_mm, tag):
        """TIER-2 (two-tier base fastening): cut BLIND threaded-insert pockets into
        ONE panels_base half body, from the base BOTTOM face UP into the base.

        Each pocket is a Ø`insert_od_mm` bore of `depth_mm`, cut from the base
        BOTTOM face (z = z_base0 == the groove floor, 95.25 at n=5) UPWARD (+z)
        into the body — the base screw threads UP into it from the seat stack below.

        SIGN-CONVENTION TRAP: this mirrors te_sign_v3_top_design._cut_insert_pockets
        (a +depth_mm UPWARD extrude from the back face), NOT the DOWNWARD border-hole
        cut (`_cut_border_screw_holes`, which uses -depth from the top). The design
        floor above must stay solid — the caller asserts the under-web BEFORE calling.

        ONE sketch at the base bottom plane + ONE cut feature for the whole field
        (not one per pocket). The cut is scoped to THIS body only via a PLAIN PYTHON
        LIST participant (AGENTS.md known trap: an ObjectCollection there throws and, if
        swallowed, bleeds the cut across bodies). Returns the count cut."""
        if not axes_mm:
            return 0
        r_mm = float(insert_od_mm) / 2.0
        sketch = common.create_sketch_at_z(
            self.component, f"03_{tag}_base_insert_pockets", z_base0)
        sketch.isComputeDeferred = True
        for (x_mm, y_mm) in axes_mm:
            common.draw_circle_mm(sketch, x_mm, y_mm, z_base0, r_mm)
        sketch.isComputeDeferred = False
        profs = common.all_profiles(sketch, f" ({tag} base insert pockets)")
        # +depth_mm => extrude UPWARD from the base bottom face into the body (blind
        # pocket toward the design floor). participant_bodies is a PLAIN LIST.
        self.design_ops.extrude_mm(
            profs, depth_mm, name=f"03_{tag}_base_insert_pockets_cut",
            operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
            participant_bodies=[body])
        return len(axes_mm)

    def _etch_hole_labels(self, body_by_half, rows, z_base0, char_mm, depth_mm):
        """CHUNK 2: etch each hole's type tag (F1 / T2) on the panels_base BOTTOM
        face at z_base0 (the groove floor). Clone of the back-panel method but:
          * the sketch is at the base BOTTOM plane and the cut goes UP (+depth_mm)
            into the base,
          * the text is UN-MIRRORED (`mirror=False`) so it reads
            correctly when viewing the bottom face directly from below,
          * rows are routed PER HALF to panels_base_A / _B by the row's own `half`
            (A/B keys ride the SAME lower-left-most convention the seam split uses).

        `body_by_half` = {"A": panels_base_A, "B": panels_base_B}; `rows` are the
        already-filtered hole_schedule rows for the F1 (tier1_clearance) + T2
        (insert_base) families whose etch face is this base bottom. ONE sketch +
        ONE SketchText-collection cut per HALF, participant = that half body
        (PLAIN list). Text is NOT a sketch.profile — the SketchTexts feed the
        extrude input directly. Returns {half: count}.

        Guard: `depth_mm` must stay shallow — the caller asserts it against the
        base web over the F1 counterbores BEFORE calling."""
        counts = {}
        for half in ("A", "B"):
            body = body_by_half[half]
            here = [r for r in rows if r["half"] == half]
            if not here:
                counts[half] = 0
                continue
            sketch = common.create_sketch_at_z(
                self.component, f"03_pb_{half}_hole_labels", z_base0)
            sketch.isComputeDeferred = True
            coll = adsk.core.ObjectCollection.create()
            for r in here:
                lx, ly = r["label_xy_mm"]
                box_w = char_mm * (len(r["id"]) + 1) * 0.75
                st = common.draw_text_mm(
                    sketch, r["id"], lx, ly - char_mm / 2.0, z_base0,
                    char_mm, box_w, char_mm, mirror=False)
                coll.add(st)
            sketch.isComputeDeferred = False
            # +depth_mm => UPWARD from the base bottom into the body (blind etch),
            # the SAME +depth convention as the base insert pockets. Participant is
            # a PLAIN LIST scoped to this half body (AGENTS.md known trap).
            self.design_ops.extrude_mm(
                coll, depth_mm, name=f"03_pb_{half}_hole_labels_cut",
                operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
                participant_bodies=[body])
            counts[half] = len(here)
        return counts

    def build(self, width_mm, height_mm, **kwargs):
        strip_width_in = float(kwargs.get("pb_strip_width_in", 1.5))
        border_width_mm = float(kwargs.get("pb_border_width_mm", 20.0))
        fit_clearance_mm = float(kwargs.get("pb_fit_clearance_mm", 0.5))
        rebate_width_in = float(kwargs.get("pb_rebate_width_in", 0.1875))
        poly_thk_mm = float(kwargs.get("pb_poly_thickness_mm", stack.PANEL_POLY_THICKNESS_MM))
        clearance_mm = float(kwargs.get("pb_clearance_mm", 0.5))
        split_holder = bool(kwargs.get("panels_base_split", True))
        splice_span_mm = float(kwargs.get("pb_splice_span_mm", 300.0))
        splice_thk_mm = float(kwargs.get("pb_splice_thickness_mm", 19.05))
        # V3 LAYERED WALL : the flush plane / panels_base z-span are now
        # n-DEPENDENT (n = wall_layer_count). Read n from kwargs (default the stack's
        # WALL_LAYER_COUNT_DEFAULT); every z-plane below derives from it via the
        # te_sign_v3_stack functions. The old fixed PANEL_BASE_Z0/Z1 constants are
        # RETIRED (stack.__getattr__ raises loudly on any stale access).
        wall_layer_count = kwargs.get("wall_layer_count", stack.WALL_LAYER_COUNT_DEFAULT)
        n = stack._validate_wall_layer_count(wall_layer_count)
        # INVISIBLE back-screw clearance holes through the border ring :
        # a screw driven from the back passes through the border ring at each
        # fastener axis. Gated by enable_fastener_holes; the fastener geometry +
        # placement comes from te_sign_v3_fasteners (single source).
        enable_fastener_holes = bool(kwargs.get("enable_fastener_holes", True))
        # TIER-2 (two-tier base fastening): blind threaded-insert pockets cut UP into
        # the base BOTTOM face at the deeper Tier-2 axis ring, one per placed base
        # fastener, routed PER HALF onto panels_base_A / _B. Gated by this schema
        # key (default True); the base placement + geometry come from
        # te_sign_v3_fasteners (single source, coaxial with the wall / back panel).
        enable_base_insert_pockets = bool(kwargs.get("pb_base_insert_pockets", True))
        # CHUNK 2: etched F1 (top-sandwich clearance) + T2 (base-insert) type-tags on
        # the base BOTTOM face, MIRRORED so they read from below during glue-up. The
        # ids/anchors/faces come from te_sign_v3_hole_schedule (single source).
        enable_pb_hole_labels = bool(kwargs.get("pb_hole_labels", True))
        pb_hole_label_char_mm = float(kwargs.get("pb_hole_label_char_mm", 10.0))
        pb_hole_label_depth_mm = float(kwargs.get("pb_hole_label_depth_mm", 0.3))
        # GLOBAL seam mode: one of te_sign_v3_seams.SEAM_MODES; the
        # model passes it in. Same mode reshapes the back panel + top design.
        seam_mode = str(kwargs.get("seam_mode", "jagged"))

        strip_width_mm = strip_width_in * stack.MM_PER_IN
        rebate_width_mm = rebate_width_in * stack.MM_PER_IN
        base_thk_mm = stack.PANEL_BASE_THICKNESS_MM
        wall_thk_mm = stack.OUTER_WALL_THICKNESS_MM   # 38.1

        # --- BUG #2 FIX — wall-groove <-> border-ring reconciliation ------------
        # The panels_base border ring must SEAT INTO the wall's inner-top groove so
        # the wall's outer lip wraps and HIDES the border from outside (NOT flush
        # beside the wall). Measure inset `d` inward from the OUTLINE (wall OUTER
        # face at d=0, wall INNER face at d = wall_thk = 38.1).
        #
        # v3.1 (B2 reconciliation): the fit clearance now sits on the border ring's
        # OUTER side (toward the groove's outer face), so the border's INNER edge
        # lands EXACTLY on the wall inner face (d = wall_thk). That lets the INTERNAL
        # strips — which are cavity-clipped to the wall inner face (d = wall_thk) —
        # MEET the border ring and union into ONE connected lattice with no gap,
        # while the internal strips never enter the wall (they stop at d = wall_thk)
        # and only the border ring sits out in the groove band. Reconciliation:
        #
        #   groove_width      = border_width + fit_clearance     (te_sign_v3_outer_wall)
        #   wall OUTER LIP    = wall_thk - groove_width          (must stay > 0)
        #   border INNER edge = inset wall_thk                   = the wall inner face
        #   border OUTER edge = inset (wall_thk - border_width)  = lip + fit_clearance
        #                     -> fit_clearance of air on the OUTER side (toward the
        #                        groove outer face); the border still nests in the
        #                        groove band [lip, wall_thk].
        groove_width_mm = border_width_mm + fit_clearance_mm
        lip_width_mm = wall_thk_mm - groove_width_mm
        border_inner_inset_mm = wall_thk_mm                     # == wall inner face (meets strips)
        border_outer_inset_mm = wall_thk_mm - border_width_mm   # lip + fit_clearance

        # --- LOUD validations (flush optimization + geometry sanity) ------------
        if strip_width_mm <= 0.0:
            raise ValueError(f"panels_base strip width must be positive, got {strip_width_in} in")
        if border_width_mm <= 0.0:
            raise ValueError(f"panels_base border width must be positive, got {border_width_mm} mm")
        if fit_clearance_mm < 0.0:
            raise ValueError(f"panels_base fit clearance must be >= 0, got {fit_clearance_mm} mm")
        # The outer wall lip must remain (border_width + fit_clearance < wall thk),
        # or the wall can't conceal the panels_base border from outside.
        if lip_width_mm <= 0.0:
            raise ValueError(
                f"panels_base border {border_width_mm} mm + fit clearance "
                f"{fit_clearance_mm} mm = groove {groove_width_mm} mm must be "
                f"< wall thickness {wall_thk_mm} mm so an outer wall lip "
                f"({lip_width_mm:.2f} mm) remains to conceal the border")
        # rebate depth = polycarb thickness must be < base thickness (no cut-through).
        # V3: n is the FIRST arg; pb_poly_thickness_mm DRIVES the rebate depth.
        stack.panel_rebate_z(n, poly_thickness_mm=poly_thk_mm,
                             base_thickness_mm=base_thk_mm)    # raises if poly >= base
        # Came coverage: center land = strip - 2*rebate must be positive AND the top
        # design must be able to cover (land + 2*clearance) — the coverage rule.
        land_width_mm = strip_width_mm - 2.0 * rebate_width_mm
        if land_width_mm <= 0.0:
            raise ValueError(
                f"panels_base came center land <= 0 (strip {strip_width_mm:.2f} - "
                f"2*rebate {rebate_width_mm:.2f} mm); reduce rebate width")
        # Flush loud-check (base top == flush plane). V3: n is REQUIRED (flush plane
        # is n-dependent — the layered wall).
        stack.assert_flush(n, panel_base_thickness_mm=base_thk_mm,
                           poly_thickness_mm=poly_thk_mm)

        # z-spans: full base (n-dependent) -> flush top; rebate floor at flush - poly.
        # V3: PANEL_BASE_Z0/Z1 constants RETIRED; derive from n via stack functions.
        z_base0, z_top = stack.panel_base_z_span_mm(n, base_thk_mm)  # n=5 -> (95.25, 114.3)
        z_floor = z_top - poly_thk_mm                 # rebate floor (bearing plane)
        floor_thickness_mm = z_floor - z_base0        # bearing-floor slab height
        if floor_thickness_mm <= 0.0:
            raise ValueError(
                f"panels_base rebate floor below base bottom (poly {poly_thk_mm} >= base {base_thk_mm})")

        # --- Segment set (mm) from panel_base + optional drawn segments ---------
        x0, y0, x1, y1 = te_sign_v3.GT_BBOX_SVG
        sx = width_mm / (x1 - x0)
        sy = height_mm / (y1 - y0)

        def to_mm(pt):
            return ((pt[0] - x0) * sx, (y1 - pt[1]) * sy)

        # --- CANONICAL welded arrangement: the holder strips are
        # sourced from the SAME welded trace as the top design (te_sign_v3_trace_graph),
        # so the holder strips, rib sticks, and top strokes all align exactly and
        # share clean junctions. We select the arranged SUB-EDGES whose original
        # segment id is in the panel_base set (a source segment split at a crossing/T
        # yields multiple sub-edges with the same orig_id — filtering by id keeps all
        # of them, covering the full original trace, now welded). Node degree is
        # recomputed among ONLY the selected edges, so a shared holder node (>= 2
        # selected strips meeting) gets a round-join disc while a strip that merely
        # crosses a non-selected segment reads as a free end for this layer.
        seg_indices, drawn_svg = self.load_panel_base_ids(len(te_sign_v3.GT_SEGMENTS_SVG))
        panel_base_orig_ids = [i + 1 for i in seg_indices]     # 0-based idx -> 1-based S## / orig_id
        selected_edges, selected_nodes = trace_graph.select_arranged_edges(
            te_sign_v3.GT_SEGMENTS_SVG, panel_base_orig_ids, trace_graph.WELD_TOL_SVG)

        # Welded-node lookup (SVG key -> degree) so each strip END knows whether it
        # meets another SELECTED strip (>= 2 → the round-join disc guarantees the
        # union; extend the cap) or is a genuine free end for this layer (cap flush,
        # no spike). Key rounding matches select_arranged_edges / arrange.
        def _node_key(pt):
            return (round(pt[0], 6), round(pt[1], 6))

        selected_node_degree = {_node_key(nd["pt"]): nd["degree"] for nd in selected_nodes}

        def _end_is_node(pt_svg):
            return selected_node_degree.get(_node_key(pt_svg), 1) >= 2

        # Centerlines (mm) for the came strips: arranged welded sub-edges, plus any
        # free-drawn point-pair segments from panel_base_drawn (not part of the
        # arrangement — capped flush, no shared node). Each entry carries its
        # per-end node flags (extend toward a shared node, flush at a free end).
        seg_mm = []
        seg_flags = []
        for (a_svg, b_svg, _oid) in selected_edges:
            seg_mm.append((to_mm(a_svg), to_mm(b_svg)))
            seg_flags.append((_end_is_node(a_svg), _end_is_node(b_svg)))
        for a_svg, b_svg in drawn_svg:
            seg_mm.append((to_mm(a_svg), to_mm(b_svg)))
            seg_flags.append((False, False))   # free-drawn: not in the graph, cap flush

        # Round-join disc centers (mm) at every welded node shared by >= 2 SELECTED
        # sub-edges — a holder junction of holder strips. Emitted at both the bearing
        # floor (half_strip radius) and the raised land (land_half radius) so the came
        # cross-section stays continuous through the junction.
        join_nodes_mm = [to_mm(nd["pt"]) for nd in selected_nodes if nd["degree"] >= 2]

        polygon = outline.outline_polygon_mm(width_mm, height_mm)
        interior = outline.interior_point_mm(
            polygon, clearance_mm=2.0 * stack.OUTER_WALL_THICKNESS_MM)
        half_strip = strip_width_mm / 2.0

        # --- Build the BEARING-FLOOR slab (border ring + strips) at floor height -
        # Border ring seats INTO the wall groove (v3.1): its INNER edge lands on the
        # wall INNER face (inset wall_thk) so the cavity-clipped internal strips meet
        # it and union into one lattice; its OUTER edge is border_width outward
        # (inset wall_thk - border_width = lip + fit_clearance), sitting in the groove
        # band with fit_clearance on the outer side. The wall's outer lip wraps and
        # hides the border from outside (BUG #2 / B2 — see the reconciliation block).
        plane_floor = common.create_plane_at_z(self.component, "03_pb_floor", z_base0)

        # Border ring sketch (two inset loops, source outlines deleted).
        border_sketch = common.create_sketch_on_plane(self.component, plane_floor, "03_pb_border")

        def inset_loop(sketch, dist_mm):
            sketch.isComputeDeferred = True
            src = common.draw_polygon_mm(sketch, polygon, z_base0)
            sketch.isComputeDeferred = False
            common.offset_loop_inward(sketch, src, interior, z_base0, dist_mm)
            for c in src:
                c.deleteMe()

        inset_loop(border_sketch, border_outer_inset_mm)   # ring outer (lip + fit_clearance, in the groove)
        inset_loop(border_sketch, border_inner_inset_mm)   # ring inner == wall inner face (meets strips)
        border_profile = common.ring_profile(border_sketch, " (panels_base border ring)")
        border_feat = self.design_ops.extrude_mm(
            border_profile, floor_thickness_mm, name="03_pb_border_extrude")
        floor_body = common.body_of(border_feat, "panels_base")

        # BUG A / canonical arrangement: each segment END's cap is extended toward a
        # real welded NODE (>= 2 selected sub-edges meet there — the round-join disc
        # guarantees the union) or capped FLUSH at a free end (no protruding spike).
        # The per-end flags come from the welded-graph node degree (seg_flags),
        # matching top_design; the round-join discs at those nodes make the lattice
        # meet cleanly. (Free-drawn point-pair segments are flagged flush above.)
        node_flags = seg_flags

        # --- B2 FIX: the INTERNAL strips must stop at the inner
        # wall face — they must NOT run out into the wall groove / the wall. Only
        # the BORDER RING sits in the groove band. So the internal strips are clipped
        # to the CAVITY = the outline inset by the FULL wall thickness (38.1 mm) —
        # the SAME inset the ribs use — while the border ring keeps its groove-seated
        # position. Prior code clipped the whole slab (border + strips) to the
        # groove-outer edge (12.6 mm inset), which let strip ends poke into the wall
        # groove and collide with the wall. Build the strips as a SEPARATE body,
        # clip it to the cavity, THEN join it into the border-based body.
        cavity_inset_mm = stack.OUTER_WALL_THICKNESS_MM   # 38.1 (== rib clip)

        def cavity_clip_prism(plane_z, sketch_z_mm, height_mm, tag):
            """A prism over the CAVITY footprint (outline inset by wall_thk) used to
            combine-intersect the internal strips so they stop at the inner wall
            face. `sketch_z_mm` is the model-space z of the plane (for the point
            conversion). Returns a fresh clip body (consumed by the intersect)."""
            csk = common.create_sketch_on_plane(self.component, plane_z, tag)
            csk.isComputeDeferred = True
            cloop = common.draw_polygon_mm(csk, polygon, sketch_z_mm)
            csk.isComputeDeferred = False
            common.offset_loop_inward(csk, cloop, interior, sketch_z_mm, cavity_inset_mm)
            profs = [csk.profiles.item(i) for i in range(csk.profiles.count)
                     if csk.profiles.item(i).profileLoops.count == 1]
            if len(profs) != 1:
                raise RuntimeError(
                    f"Expected 1 cavity profile in {tag}, found {len(profs)}")
            cfeat = self.design_ops.extrude_mm(profs[0], height_mm, name=f"{tag}_extrude")
            return common.body_of(cfeat, f"{tag}_body")

        # Strip FLOOR bodies + join discs: TempBRep lattice, unioned in-memory and
        # added as ONE body (PERF) — replaces the old per-strip +
        # per-disc sketch+extrude loop (measured ~3-4s/extrude, ~90s total for the
        # floor pass alone, pure per-feature transaction overhead). Byte-identical
        # geometry: same corner math (_strip_obb_mm mirrors _strip_corners_mm),
        # same node-gated caps, same disc radius/centers. Round-join discs (came
        # half-width radius) fill the miter notches at shared nodes exactly as the
        # old per-disc extrudes did.
        temp_floor = self._build_temp_lattice(
            seg_mm, node_flags, join_nodes_mm, half_strip, z_base0,
            floor_thickness_mm, "floor")
        if temp_floor is not None:
            strip_body = self._add_temp_body(temp_floor, "pb_strip_floor")
            # Clip the joined strips to the cavity (stop at the inner wall face).
            clip_body = cavity_clip_prism(
                plane_floor, z_base0, floor_thickness_mm, "03_pb_strip_clip")
            self._combine(strip_body, [clip_body],
                          adsk.fusion.FeatureOperations.IntersectFeatureOperation, False)
            # Now join the clipped strips into the border-based body.
            self._combine(floor_body, [strip_body],
                          adsk.fusion.FeatureOperations.JoinFeatureOperation, False)
        floor_body.name = "panels_base"

        # --- Build the raised CENTER LANDS (flush top) on the border + strips ---
        # Lands run from the rebate floor (z_floor) up to the flush top (z_top),
        # narrower than the strips by 2*rebate (the ledges the panels rest on).
        # These join the floor slab into one panels_base body -> the came profile.
        land_half = land_width_mm / 2.0
        border_land_width_mm = max(0.0, border_width_mm - rebate_width_mm)
        plane_land = common.create_plane_at_z(self.component, "03_pb_land", z_floor)
        land_bodies = []

        # Border land: the raised land is on the OUTER part of the border ring
        # (toward the groove/wall lip), and the bearing LEDGE is on the INNER side
        # (facing the cavity) where the perimeter panel edges rest. So the border
        # ring [border_outer_inset, wall_thk] splits into:
        #   land  = [border_outer_inset, wall_thk - rebate_width]   (raised, flush top)
        #   ledge = [wall_thk - rebate_width, wall_thk]             (bearing floor)
        # Panels come from the cavity (inset >= wall_thk) and rest on the inner
        # ledge band. Insets track the v3.1 groove-seated border position.
        if border_land_width_mm > 1e-6:
            bl_sketch = common.create_sketch_on_plane(self.component, plane_land, "03_pb_border_land")
            inset_loop(bl_sketch, border_outer_inset_mm)                     # land outer (== ring outer)
            inset_loop(bl_sketch, border_inner_inset_mm - rebate_width_mm)   # land inner (inboard of the ledge)
            bl_profile = common.ring_profile(bl_sketch, " (panels_base border land)")
            bl_feat = self.design_ops.extrude_mm(
                bl_profile, poly_thk_mm, name="03_pb_border_land_extrude")
            land_bodies.append(common.body_of(bl_feat, "pb_border_land"))

        # Strip center LANDS + join discs: SAME TempBRep treatment as the floor
        # pass above (same node_flags gating, radius = land_half instead of
        # half_strip, z at z_floor for poly_thk_mm instead of z_base0 for
        # floor_thickness_mm). Byte-identical geometry to the old per-strip +
        # per-disc extrude loop.
        temp_land = self._build_temp_lattice(
            seg_mm, node_flags, join_nodes_mm, land_half, z_floor,
            poly_thk_mm, "land")
        if temp_land is not None:
            land_body = self._add_temp_body(temp_land, "pb_strip_land")
            land_clip = cavity_clip_prism(
                plane_land, z_floor, poly_thk_mm, "03_pb_land_clip")
            self._combine(land_body, [land_clip],
                          adsk.fusion.FeatureOperations.IntersectFeatureOperation, False)
            land_bodies.append(land_body)

        if land_bodies:
            self._combine(floor_body, land_bodies,
                          adsk.fusion.FeatureOperations.JoinFeatureOperation, False)
        floor_body.name = "panels_base"

        # --- BUG A: DEFINITIVE silhouette clip over the WHOLE holder ------------
        # The TOP DESIGN layer (full 73-trace clipped to the silhouette) is the
        # definitive outer boundary; the panels_base must NEVER protrude past it.
        # The earlier groove-outer clip trims the floor slab to the groove face,
        # but the raised lands (and any node-extended strip cap near the edge) are
        # joined AFTER it — so clip the ENTIRE assembled holder to the OUTLINE
        # SILHOUETTE footprint (same combine-intersect pattern te_sign_v3_top_design
        # uses). The clip solid spans the full holder z-span (z_base0 → z_top), so
        # both the bearing floor and the raised lands are trimmed. Kills every
        # perimeter overshoot; the flush free-end caps above kill interior spikes.
        holder_height_mm = z_top - z_base0                # == base thickness
        sil_sketch = common.create_sketch_on_plane(
            self.component, plane_floor, "03_pb_silhouette_clip")
        sil_sketch.isComputeDeferred = True
        common.draw_polygon_mm(sil_sketch, polygon, z_base0)
        sil_sketch.isComputeDeferred = False
        sil_profile = common.single_profile(sil_sketch, " (panels_base silhouette clip)")
        sil_feat = self.design_ops.extrude_mm(
            sil_profile, holder_height_mm, name="03_pb_silhouette_clip_extrude")
        sil_body = common.body_of(sil_feat, "pb_silhouette_clip")
        self._combine(floor_body, [sil_body],
                      adsk.fusion.FeatureOperations.IntersectFeatureOperation, False)
        floor_body.name = "panels_base"

        if not floor_body.isValid or not floor_body.isSolid:
            raise RuntimeError("panels_base body invalid or non-solid after assembly")

        # --- INVISIBLE back-screw clearance holes through the border ring (T6) ---
        # Cut the screw clearance holes NOW (single assembled holder body, BEFORE
        # the seam split) so each screw axis lands in the border ring. Placement +
        # geometry come from te_sign_v3_fasteners (single source); the fastener cfg
        # is built from the fastener kwargs (schema-driven; defaults from the
        # fasteners module). n>=2 is required for a through-stack, so skip on n<2.
        screw_hole_count = 0
        if enable_fastener_holes and n >= 2:
            fastener_cfg = fasteners.get_defaults()
            for k in list(fastener_cfg.keys()):
                if k in kwargs:
                    fastener_cfg[k] = kwargs[k]
            # Keep the fastener view of the groove band in sync with THIS layer's
            # actual border + fit clearance (the placement's boss check reads them).
            fastener_cfg["pb_border_width_mm"] = border_width_mm
            fastener_cfg["pb_fit_clearance_mm"] = fit_clearance_mm
            fastener_cfg["pb_poly_thickness_mm"] = poly_thk_mm
            screw_seam = seams.get_seam_polyline(
                seam_mode, sign_wh_mm=(width_mm, height_mm))
            screw_hole_count = self._cut_border_screw_holes(
                floor_body, width_mm, height_mm, screw_seam, n,
                z_base0, z_top, fastener_cfg, wall_thk_mm)

        # --- 5x10 fit check on the whole holder bbox (surfaced, not fatal) ------
        bb = floor_body.boundingBox
        bbox_w_mm = (bb.maxPoint.x - bb.minPoint.x) * 10.0
        bbox_h_mm = (bb.maxPoint.y - bb.minPoint.y) * 10.0
        fits_whole = panels.fits_sheet(bbox_w_mm, bbox_h_mm, panels.PLYWOOD_SHEET_MM)

        # --- W3: SPLIT the holder on the ONE shared node-path seam --------------
        # Sketch the seam polyline, sweep an OPEN surface through the holder z-span
        # (z_base0 -> z_top) and SplitBodyFeature -> panels_base_A / panels_base_B.
        # LOUD if either side is not a single solid lump (a disconnected lattice ->
        # scorer bug). The SAME seam splits the back panel + top design.
        holder_bodies = [floor_body]
        split_info = {"split": False}
        base_insert_pocket_count = 0
        if split_holder:
            seam = seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
            seam_pts = [tuple(p) for p in seam["path_full_mm"]]
            lumps = common.split_body_by_seam_surface(
                self.component, self.design_ops, floor_body, seam_pts,
                z_base0, z_top, "03_pb")
            solids = [b for b in lumps if b.isSolid and b.volume > 1e-6]
            if len(solids) != 2:
                raise RuntimeError(
                    f"panels_base seam split produced {len(solids)} solid lump(s), "
                    f"expected exactly 2 (seam disconnects the lattice -> scorer bug)")
            # Assign A/B deterministically: A = the lump containing the lower-left-
            # most point (min (x, then y) corner), B = the other. Matches the A/B
            # rule te_sign_v3_seams uses for the outline halves, so body names are
            # uniform across all seam modes.
            def _ll_key(b):
                bb = b.boundingBox
                return (round(bb.minPoint.x, 6), round(bb.minPoint.y, 6))
            solids.sort(key=_ll_key)
            solids[0].name = "panels_base_A"
            solids[1].name = "panels_base_B"
            holder_bodies = solids
            for hb in holder_bodies:
                if not hb.isValid or not hb.isSolid:
                    raise RuntimeError(f"{hb.name} invalid or non-solid after seam split")
            split_info = {
                "split": True,
                "seam_mode": seam_mode,
                "seam_num_cut_nodes": seam["num_cut_nodes"],
                "half_bbox_mm": {
                    k: [round((b.boundingBox.maxPoint.x - b.boundingBox.minPoint.x) * 10.0, 2),
                        round((b.boundingBox.maxPoint.y - b.boundingBox.minPoint.y) * 10.0, 2)]
                    for k, b in (("A", holder_bodies[0]), ("B", holder_bodies[1]))},
            }

            # --- Hidden underside SPLICE plates under strips at each cut node ----
            # A plate ~ strip-width wide bridges the seam under each cut node, at
            # z BELOW the holder (z_base0 - splice_thk -> z_base0), so it hides in
            # the strip shadow (open cavity below the holder). Cavity-clipped so it
            # never reaches the wall.
            splices = self._build_underside_splices(
                width_mm, height_mm, seam, strip_width_mm, splice_span_mm,
                splice_thk_mm, z_base0, seg_mm, join_nodes_mm, splice_count=4)
            split_info["splice_count"] = len(splices)
            holder_bodies = holder_bodies + splices

        # --- CHUNK 1: F1 (Tier-1 sandwich) head COUNTERBORE up into the base bottom -
        # The F1 screw is driven from the base BOTTOM up into the top-design insert.
        # Its through-clearance is the border-ring hole cut above (_cut_border_screw_
        # holes at the tier-1 axes); ADD the head COUNTERBORE here — a wider Ø
        # screw_head_cb_dia bore cut UP `screw_counterbore_mm` from the base bottom,
        # so the screw head recesses blind in the base under the polycarb rebate.
        # Routed PER HALF onto panels_base_A / _B by point-in-polygon (same as the
        # tier-2 pockets). n>=2 required (a sandwich stack needs the base + top).
        f1_counterbore_count = 0
        if enable_fastener_holes and n >= 2:
            f1_cfg = fasteners.get_defaults()
            for k in list(f1_cfg.keys()):
                if k in kwargs:
                    f1_cfg[k] = kwargs[k]
            f1_cfg["pb_border_width_mm"] = border_width_mm
            f1_cfg["pb_fit_clearance_mm"] = fit_clearance_mm
            f1_cfg["pb_poly_thickness_mm"] = poly_thk_mm
            f1_seam = seams.get_seam_polyline(
                seam_mode, sign_wh_mm=(width_mm, height_mm))
            # SAME Tier-1 placement the border through-holes used (single source).
            f1_place = fasteners.place_fasteners(
                width_mm, height_mm, f1_seam, n, cfg=f1_cfg, wall_thk=wall_thk_mm)
            cb_dia_mm = float(f1_cfg["screw_head_cb_dia_mm"])
            cb_depth_mm = float(f1_cfg["screw_counterbore_mm"])
            # LOUD web guard (the validator row-16 math): the counterbore eats
            # cb_depth UP into the base_thk-tall base; below the poly rebate the
            # residual web must stay >= 8.0 so the counterbore never breaks into the
            # polycarb rebate. RAISE before cutting (P0: no silent under-support).
            web_under_cb_mm = base_thk_mm - poly_thk_mm - cb_depth_mm
            if web_under_cb_mm < 8.0 - 1e-6:
                raise RuntimeError(
                    f"panels_base F1 head counterbore depth {cb_depth_mm} mm leaves "
                    f"web {web_under_cb_mm:.2f} mm (= base_thk {base_thk_mm} - poly "
                    f"{poly_thk_mm} - cb {cb_depth_mm}) < 8.0 mm under the rebate — "
                    f"the F1 head counterbore would break into the polycarb rebate")
            if split_holder:
                # A-axes -> panels_base_A, B-axes -> panels_base_B (same lower-left-
                # most A/B convention the split + tier-2 pockets use).
                body_by_half = {"A": holder_bodies[0], "B": holder_bodies[1]}
                for h in ("A", "B"):
                    axes = [tuple(f["xy_mm"]) for f in f1_place.get(h, [])]
                    f1_counterbore_count += self._cut_f1_bottom_counterbore(
                        body_by_half[h], axes, z_base0, cb_depth_mm, cb_dia_mm,
                        f"pb_{h}")
            else:
                axes = [tuple(f["xy_mm"]) for hh in ("A", "B")
                        for f in f1_place.get(hh, [])]
                f1_counterbore_count += self._cut_f1_bottom_counterbore(
                    holder_bodies[0], axes, z_base0, cb_depth_mm, cb_dia_mm, "pb")

        # --- TIER-2 base insert pockets (two-tier base->wall fastening) ----------
        # Blind Ø insert_od pockets cut UP into the base BOTTOM face at the deeper
        # Tier-2 axis ring, one per placed base fastener, routed PER HALF onto
        # panels_base_A / _B (point-in-polygon against the seam halves). The base
        # placement comes from te_sign_v3_fasteners with the SAME Tier-1 placement
        # this layer's border holes used, so every consumer's Tier-2 axes are
        # coaxial (determinism trap). n>=2 required for a base screw stack.
        if enable_base_insert_pockets and n >= 2:
            base_cfg = fasteners.get_defaults()
            for k in list(base_cfg.keys()):
                if k in kwargs:
                    base_cfg[k] = kwargs[k]
            base_cfg["pb_border_width_mm"] = border_width_mm
            base_cfg["pb_fit_clearance_mm"] = fit_clearance_mm
            base_cfg["pb_poly_thickness_mm"] = poly_thk_mm
            base_seam = seams.get_seam_polyline(
                seam_mode, sign_wh_mm=(width_mm, height_mm))
            # SAME Tier-1 placement the border holes derive (single source) so the
            # Tier-2 axes match the wall / back panel exactly.
            tier1 = fasteners.place_fasteners(
                width_mm, height_mm, base_seam, n, cfg=base_cfg, wall_thk=wall_thk_mm)
            tier2 = fasteners.place_base_fasteners(
                width_mm, height_mm, base_seam, n, cfg=base_cfg,
                tier1_placement=tier1)
            insert_od_mm = float(base_cfg["insert_od_mm"])
            insert_len_mm = float(base_cfg["insert_length_mm"])
            pocket_depth_mm = insert_len_mm + 1.0                 # 13.7 (blind bore)
            # WEB GUARD (defense in depth over the row-13 validator): the base
            # bottom face is at z_base0; the pocket eats pocket_depth UP into the
            # base_thk-tall base. At an axis that sits UNDER the poly rebate ledge
            # (base_axis + od/2 > wall_thk - rebate) the poly thickness also eats
            # into the remaining web, so require the residual web >= the min. RAISE
            # LOUDLY before cutting (P0: no silent under-support).
            base_axis_mm = float(base_cfg["base_axis_inset_mm"])
            rebate_w_mm = float(base_cfg["pb_rebate_width_mm"])
            web_under_min_mm = float(base_cfg["base_web_under_rebate_min_mm"])
            under_rebate = (base_axis_mm + insert_od_mm / 2.0
                            > wall_thk_mm - rebate_w_mm + 1e-6)
            web_left_mm = base_thk_mm - pocket_depth_mm
            if under_rebate:
                web_left_mm -= poly_thk_mm
            if web_left_mm < web_under_min_mm - 1e-6:
                raise RuntimeError(
                    f"panels_base Tier-2 base insert pocket depth {pocket_depth_mm} "
                    f"mm leaves web {web_left_mm:.2f} mm < min "
                    f"{web_under_min_mm} mm under the base bottom "
                    f"(base_thk {base_thk_mm}, under_rebate={under_rebate}, "
                    f"poly {poly_thk_mm}) — the base screw would break the design "
                    f"floor")
            # Route each half's axes to its own body (per-half participant-scoped
            # cut). Split mode: A-axes -> panels_base_A, B-axes -> panels_base_B
            # (seam A/B keys ride the SAME lower-left-most convention the split
            # uses). Non-split: both fields land on the single body.
            if split_holder:
                body_by_half = {"A": holder_bodies[0], "B": holder_bodies[1]}
                for h in ("A", "B"):
                    axes = [tuple(f["xy_mm"]) for f in tier2.get(h, [])]
                    base_insert_pocket_count += self._cut_base_insert_pockets(
                        body_by_half[h], axes, z_base0, pocket_depth_mm,
                        insert_od_mm, f"pb_{h}")
            else:
                axes = [tuple(f["xy_mm"]) for h in ("A", "B")
                        for f in tier2.get(h, [])]
                base_insert_pocket_count += self._cut_base_insert_pockets(
                    holder_bodies[0], axes, z_base0, pocket_depth_mm,
                    insert_od_mm, "pb")

        # --- CHUNK 2: etched F1 + T2 type-tags on the base BOTTOM face -----------
        # F1 (top-sandwich clearance, this piece is the ENTRY face) and T2 (the
        # base insert this piece RECEIVES) both live on the base bottom, MIRRORED so
        # they read from below during glue-up. Single-sourced from the hole schedule
        # (F1 = tier1_clearance rows, T2 = insert_base rows). Gated on the screw
        # holes / inserts being present (n>=2, the F1 through-clearance + T2 pocket
        # were actually cut) and on the split (per-half bodies A/B to route into).
        pb_hole_label_counts = {}
        if (enable_pb_hole_labels and n >= 2 and split_holder
                and enable_fastener_holes):
            hl_cfg = fasteners.get_defaults()
            for k in list(hl_cfg.keys()):
                if k in kwargs:
                    hl_cfg[k] = kwargs[k]
            hl_cfg["pb_border_width_mm"] = border_width_mm
            hl_cfg["pb_fit_clearance_mm"] = fit_clearance_mm
            hl_cfg["pb_poly_thickness_mm"] = poly_thk_mm
            hl_seam = seams.get_seam_polyline(
                seam_mode, sign_wh_mm=(width_mm, height_mm))
            # groove_w = the reconciled border+fit (the schedule's dowel_axes uses it;
            # it does not move the F1/T2 fastener xy, but keep it consistent).
            hl_groove_w = border_width_mm + fit_clearance_mm
            sched = hole_schedule.hole_schedule(
                width_mm, height_mm, hl_seam, n, cfg=hl_cfg, groove_w=hl_groove_w)
            # This piece etches F1 (tier1_clearance) + T2 (insert_base) — the two
            # families whose etch FACE is the panels_base bottom.
            keep = {"tier1_clearance", "insert_base"}
            pb_rows = [r for r in sched["rows"] if r["family"] in keep]
            # DEPTH GUARD (P0 loud): the etch is cut UP into the base bottom; over an
            # F1 counterbore the base web below the poly rebate is base_thk-poly-cb,
            # and the F1 counterbore itself has already eaten cb_depth from the bottom.
            # The shallow label must not reach that counterbore floor: keep it < the
            # residual bottom web under the F1 counterbore.
            cb_depth_guard = float(hl_cfg["screw_counterbore_mm"])
            web_below_f1_cb = cb_depth_guard   # the etch shares the bottom face with the F1 cb
            if pb_hole_label_depth_mm >= web_below_f1_cb - 1e-6:
                raise RuntimeError(
                    f"panels_base hole-label etch depth {pb_hole_label_depth_mm} mm "
                    f">= the F1 counterbore depth {cb_depth_guard} mm on the same "
                    f"base bottom face — a label over an F1 axis would break into the "
                    f"counterbore; shorten the label depth")
            body_by_half = {"A": holder_bodies[0], "B": holder_bodies[1]}
            pb_hole_label_counts = self._etch_hole_labels(
                body_by_half, pb_rows, z_base0, pb_hole_label_char_mm,
                pb_hole_label_depth_mm)

        return {
            "body": holder_bodies[0],
            "bodies": holder_bodies,
            "split_info": split_info,
            "segment_count": len(seg_mm),
            "selected_edge_count": len(selected_edges),
            "drawn_segment_count": len(drawn_svg),
            "shared_node_count": len(join_nodes_mm),
            "welded": True,
            "strip_width_mm": round(strip_width_mm, 2),
            "border_width_mm": round(border_width_mm, 2),
            "rebate_width_mm": round(rebate_width_mm, 2),
            "land_width_mm": round(land_width_mm, 2),
            "poly_thickness_mm": round(poly_thk_mm, 2),
            "clearance_mm": clearance_mm,
            # BUG #2 fix — groove/border reconciliation (numbers for the model check).
            "fit_clearance_mm": round(fit_clearance_mm, 2),
            "groove_width_mm": round(groove_width_mm, 2),
            "wall_lip_mm": round(lip_width_mm, 2),
            "border_outer_inset_mm": round(border_outer_inset_mm, 2),
            "border_inner_inset_mm": round(border_inner_inset_mm, 2),
            "z_floor_mm": round(z_floor, 2),
            "whole_bbox_mm": [round(bbox_w_mm, 2), round(bbox_h_mm, 2)],
            "fits_5x10_whole": fits_whole,
            # z0 drops to the underside splices when the holder is split (they hide
            # below the holder floor); z1 stays the flush top. V3: n-dependent spans.
            "z0_mm": (z_base0 - splice_thk_mm
                      if (split_holder and split_info.get("splice_count", 0) > 0)
                      else z_base0),
            "z1_mm": z_top,
            "wall_layer_count": n,
            "screw_hole_count": screw_hole_count,
            # CHUNK 1: F1 (Tier-1 sandwich) head counterbores cut UP into the base
            # bottom (one per placed F1 axis, both halves).
            "f1_counterbore_count": f1_counterbore_count,
            # Tier-2 base insert pockets: total across halves + per-half count (the
            # base_fastener_count_per_half placed per seam half).
            "base_insert_pocket_count": base_insert_pocket_count,
            "base_insert_pockets_per_half": (base_insert_pocket_count // 2
                                             if base_insert_pocket_count else 0),
            # CHUNK 2: etched F1 + T2 type-tags on the base bottom (per half).
            "pb_hole_label_counts": pb_hole_label_counts,
        }
