"""
TE Sign - card 04: Top Design Layer (phase 2).

The FULL sign artwork - all 73 centerline segments - widened into strips and
extruded as a 3/4" (19.05 mm) opaque CNC-cut panel, GLUED ON TOP OF THE
POLYCARB front panel (DECIDED; when the front panel is
disabled it sits directly on the walls - the model passes z0_mm).
These are the OPAQUE face lines of the sign (the dark artwork between the
glowing panels). Sketches: "04_top_strip_<NN>" per strip, plus an optional
"04_top_clip" footprint.

PROVISIONAL (open question in intent.md): centerlines
have no width, so a strip width must be chosen. Default `top_strip_width_in` = 1.0";
the material of the CNC-cut face is also undecided.

Performance note (AGENTS.md known trap, real): 73 overlapping strip rectangles in ONE
sketch fragment into hundreds of profiles and make the boolean cut minutes-slow.
This component instead draws ONE simple rectangle per sketch (1 profile each),
extrudes each as a new body, then does a SINGLE combine-join into one body, and a
single combine-intersect against the outline footprint to clip. Feature count is
~73 extrudes + 2 combines; expect a ~1-3 min build - submit wait:false and poll.
"""
import math

import adsk.core
import adsk.fusion

import design_ops
import te_sign_v3_stack as stack
import te_sign_v3_outline as outline
import te_sign_v3_layers_common as common
import te_sign_v3  # module-level GT_SEGMENTS_SVG + GT_BBOX_SVG (single source of truth)
import te_sign_v3_trace_graph as trace_graph  # pure-python weld_trace_graph + WELD_TOL_SVG
import te_sign_v3_seams as seams  # the ONE shared jagged node-path seam (W1)
import te_sign_v3_fasteners as fasteners  # T7: insert axes + insert_od/length (single source)
import te_sign_v3_hole_schedule as hole_schedule  # etched T1 type-tag labels (single source)


class TeSignV3TopDesign:
    def __init__(self, component: adsk.fusion.Component):
        self.component = component
        self.design_ops = design_ops.DesignOps(component)
        # Scratch slot for the in-memory temp-brep lattice union, passed from
        # _build_temp_lattice_solids to _add_temp_lattice_body within one build.
        self._temp_lattice_body = None

    @staticmethod
    def get_schema():
        # BUG #1 FIX: the opaque top MUST fully cover the
        # panels_base holder from the front. Every panel_base segment is a subset
        # of the 73-trace, so a top strip already runs over each one — but only if
        # the top strip is at least as WIDE as the panels_base came strip. The v2
        # default (1.0") was NARROWER than the panels_base strip (1.5"), so the
        # holder peeked out 0.25"/side. Default raised to 1.75" (>= pb strip 1.5"
        # + margin); the build also drives/validates the EFFECTIVE top strip width
        # from the panels_base strip width passed in by the model (loud coverage
        # check: effective top width >= pb strip width).
        return [
            {"label": "Full 73-segment artwork, opaque BIRCH cut on the flush top (v3: n-dependent, 114.3 at n=5) over panels_base + panels", "type": "header"},
            {"label": "Thickness (mm) — 3/4\" default, tunable 3/4\"..1.5\" (19.05..38.1)", "key": "top_design_thickness_mm", "type": "float",
             "default": stack.TOP_DESIGN_THICKNESS_MM,
             "min": stack.TOP_DESIGN_THICKNESS_MIN_MM, "max": stack.TOP_DESIGN_THICKNESS_MAX_MM, "step": 0.5},
            {"label": "Strip width (in) — floor; auto-raised to cover the panels_base strip", "key": "top_strip_width_in", "type": "float",
             "default": 1.75, "min": 0.25, "max": 4.0, "step": 0.25},
            {"label": "Coverage margin over the panels_base strip (in) — overhang each side", "key": "top_coverage_margin_in", "type": "float",
             "default": 0.25, "min": 0.0, "max": 2.0, "step": 0.125},
            {"label": "Perimeter border strip (v3.1) — cover the wall groove uniformly", "key": "top_border_strip", "type": "bool", "default": True},
            {"label": "Clip strips to sign outline", "key": "top_clip_to_outline", "type": "bool", "default": True},
            {"label": "Split top on the GLOBAL seam (5x10 fit) — top_design_A/B", "key": "top_design_split", "type": "bool", "default": True},
            {"label": "Threaded-insert pockets (T7): blind Ø insert_od bores from the BACK face up, design face stays solid", "key": "top_design_insert_pockets", "type": "bool", "default": True},
            {"label": "Etched hole labels (T1) on the top-design BOTTOM face - mirrored so they read from below during glue-up", "type": "header"},
            {"label": "Enable etched hole labels (T1 = the top-sandwich insert this piece receives)", "key": "td_hole_labels", "type": "bool", "default": True},
            {"label": "Hole label glyph height (mm)", "key": "td_hole_label_char_mm", "type": "float",
             "default": 10.0, "min": 4.0, "max": 20.0, "step": 1.0},
            {"label": "Hole label etch depth (mm) - shallow, guarded < the top-design web", "key": "td_hole_label_depth_mm", "type": "float",
             "default": 0.3, "min": 0.1, "max": 2.0, "step": 0.1},
        ]

    @staticmethod
    def get_param_keys():
        return [p["key"] for p in TeSignV3TopDesign.get_schema() if "key" in p]

    @classmethod
    def get_defaults(cls):
        return {p["key"]: p["default"] for p in cls.get_schema() if "key" in p}

    def _strip_corners_mm(self, a_mm, b_mm, half_width_mm, ext_a=None, ext_b=None):
        """Strip rectangle (4 corners, mm) centered on segment a->b.

        `ext_a` / `ext_b` are the per-end along-segment cap extensions (mm). They
        DEFAULT to `half_width_mm` when omitted, reproducing the original
        square-cap behavior (a half-width overshoot at each end so adjacent raw
        strips overlapped at shared vertices) — kept so nothing else breaks.

        The welded-graph top_design passes a small ext (ε = 1.0 mm) at welded /
        non-free ends (the round-join disc guarantees the union there) and the
        full `half_width` at genuine degree-1 FREE ends (so a lone strip still
        gets a square cap covering its end). ext=0 gives a flush butt cap."""
        ax, ay = a_mm
        bx, by = b_mm
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        if length <= 1e-9:
            return None
        ux, uy = dx / length, dy / length      # along-segment unit
        nx, ny = -uy, ux                        # normal unit
        hw = half_width_mm
        ea = hw if ext_a is None else float(ext_a)
        eb = hw if ext_b is None else float(ext_b)
        eax, eay = ux * ea, uy * ea             # end-A cap extension
        ebx, eby = ux * eb, uy * eb             # end-B cap extension
        return [
            (ax - eax + nx * hw, ay - eay + ny * hw),
            (bx + ebx + nx * hw, by + eby + ny * hw),
            (bx + ebx - nx * hw, by + eby - ny * hw),
            (ax - eax - nx * hw, ay - eay - ny * hw),
        ]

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

    @staticmethod
    def _strip_obb_cm(a_mm, b_mm, half_width_mm, ext_a, ext_b, z0_mm, thickness_mm):
        """OrientedBoundingBox3D (in Fusion cm) for one welded edge strip — the box
        form of the SAME rectangle `_strip_corners_mm` draws, so the temp-brep solid
        is geometrically identical to the old per-strip extrude.

        The rectangle runs along the segment axis from (a − ext_a·û) to (b + ext_b·û)
        and ±half_width along the normal; height = thickness, spanning z0..z0+thk.
        Returns None for a zero-length segment (matching `_strip_corners_mm`)."""
        ax, ay = a_mm
        bx, by = b_mm
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        if length <= 1e-9:
            return None
        ux, uy = dx / length, dy / length          # along-segment unit
        ea = float(ext_a)
        eb = float(ext_b)
        # Cap endpoints (mm): the along-axis extent of the rectangle.
        p0x, p0y = ax - ux * ea, ay - uy * ea      # end-A cap point
        p1x, p1y = bx + ux * eb, by + uy * eb      # end-B cap point
        box_len_mm = length + ea + eb              # full along-axis length
        box_wid_mm = 2.0 * half_width_mm           # normal-axis width
        cx_mm = (p0x + p1x) / 2.0
        cy_mm = (p0y + p1y) / 2.0
        cz_mm = z0_mm + thickness_mm / 2.0
        center = adsk.core.Point3D.create(cx_mm / 10.0, cy_mm / 10.0, cz_mm / 10.0)
        length_dir = adsk.core.Vector3D.create(ux, uy, 0.0)
        width_dir = adsk.core.Vector3D.create(-uy, ux, 0.0)
        return adsk.core.OrientedBoundingBox3D.create(
            center, length_dir, width_dir,
            box_len_mm / 10.0, box_wid_mm / 10.0, thickness_mm / 10.0)

    def _build_temp_lattice_solids(self, welded_segments, welded_nodes, to_mm,
                                   end_ext_mm, half_width_mm, disc_r_mm,
                                   z0_mm, thickness_mm):
        """Build the full top-design lattice (welded edge strips + round-join discs)
        as IN-MEMORY TemporaryBRep solids and UNION them into ONE temp body, stashed
        on `self._temp_lattice_body` for `_add_temp_lattice_body` to add as a single
        real body. No timeline nodes, no transactions — this is where the old
        131-tool combine-JOIN's time + UI freeze go away.

        Geometry is byte-identical to the old per-feature build:
          - one createBox per welded sub-edge (same corner/width/cap math as
            `_strip_corners_mm`, via `_strip_obb_cm`), ε cap at welded/T ends and
            full half-width cap at degree-1 free ends (`end_ext_mm`);
          - one createCylinderOrCone per node of degree>=2 / T-junction, radius
            `disc_r_mm` (== hypot(half_width, ε)), height = thickness.

        The design forces STRICT overlaps at joins (ε butt caps + oversized discs),
        so every UnionType boolean has real overlap (no fragile tangent contact).
        Returns (strip_count, node_join_count, skipped)."""
        tbrep = adsk.fusion.TemporaryBRepManager.get()
        solids = []

        skipped = 0
        strip_count = 0
        for (a_svg, b_svg) in welded_segments:
            obb = self._strip_obb_cm(
                to_mm(a_svg), to_mm(b_svg), half_width_mm,
                end_ext_mm(a_svg), end_ext_mm(b_svg), z0_mm, thickness_mm)
            if obb is None:
                skipped += 1
                continue
            solids.append(tbrep.createBox(obb))
            strip_count += 1

        # Round JUNCTION DISCS: a true cylinder at every welded node of degree >= 2
        # and every T-junction (radius disc_r_mm covers the ε butt caps so the disc
        # strictly OVERLAPS every incident strip end — the round-join fix; do not
        # shrink it). Degree-1 free ends are capped square by the strip.
        node_join_count = 0
        for nd in welded_nodes:
            if not (nd["kind"] == "t_junction" or nd["degree"] >= 2):
                continue
            cx, cy = to_mm(nd["pt"])
            base = adsk.core.Point3D.create(cx / 10.0, cy / 10.0, z0_mm / 10.0)
            top = adsk.core.Point3D.create(
                cx / 10.0, cy / 10.0, (z0_mm + thickness_mm) / 10.0)
            solids.append(tbrep.createCylinderOrCone(
                base, disc_r_mm / 10.0, top, disc_r_mm / 10.0))
            node_join_count += 1

        if not solids:
            raise RuntimeError("Top design layer produced no strips")

        # Union everything into ONE temp body (in-place boolean into solids[0]).
        union = solids[0]
        for other in solids[1:]:
            tbrep.booleanOperation(
                union, other, adsk.fusion.BooleanTypes.UnionBooleanType)

        # LOUD gap check: a clean lattice unions to exactly ONE lump. A temp-brep
        # UnionType boolean always returns a SINGLE BRepBody, but a body with
        # multiple LUMPS means the pieces did not actually merge (a real gap at a
        # join). Raise rather than silently adding a fragmented body (a downstream
        # seam split would then miscount its lumps).
        try:
            lump_count = union.lumps.count
        except Exception:
            lump_count = 1
        if lump_count != 1:
            raise RuntimeError(
                f"top_design temp lattice union produced {lump_count} disjoint "
                f"lump(s), expected 1 — a strip/disc join has a real gap "
                f"(strips={strip_count}, discs={node_join_count})")

        self._temp_lattice_body = union
        return strip_count, node_join_count, skipped

    def _add_temp_lattice_body(self):
        """Add the stashed temp lattice union as ONE real BRepBody. In a PARAMETRIC
        design use a BaseFeature (single timeline node — the downstream intersect
        clip + SplitBody operate on it fine); in a DIRECT design add it directly.
        Returns the real body."""
        temp = self._temp_lattice_body
        if temp is None:
            raise RuntimeError("no temp lattice body to add")
        design = adsk.fusion.Design.cast(
            adsk.core.Application.get().activeProduct)
        is_parametric = (design is not None and
                         design.designType == adsk.fusion.DesignTypes.ParametricDesignType)
        bodies = self.component.bRepBodies
        if is_parametric:
            base_feat = self.component.features.baseFeatures.add()
            base_feat.startEdit()
            bodies.add(temp, base_feat)
            base_feat.finishEdit()
            # The body ref from bodies.add() is STALE after finishEdit() (the base
            # feature re-commits its bodies) -> re-fetch the committed body, else a
            # downstream combine fails with "input argument is invalid".
            body = base_feat.bodies.item(0)
        else:
            body = bodies.add(temp)
        self._temp_lattice_body = None
        return body

    def _cut_insert_pockets(self, body, xy_pts_mm, z_back_mm, depth_mm,
                            insert_od_mm, tag):
        """T7: cut BLIND threaded-insert pockets into ONE top-design body.

        Each pocket is a Ø`insert_od_mm` bore of `depth_mm`, cut from the BACK face
        of the top design (z = z_back_mm == the flush wall top) UPWARD (+z) into the
        body. The DESIGN FACE (top) must stay solid — the depth is bounded so a web
        remains (the caller asserts web >= top_design_web_min_mm BEFORE calling).

        ONE sketch at the back plane + ONE cut feature for the whole field (not one
        feature per pocket). The cut is scoped to THIS body only via a PLAIN PYTHON
        LIST participant (AGENTS.md known trap: an ObjectCollection there throws and, if
        swallowed, bleeds the cut across bodies). A positive extrude distance from
        the back plane drives the bore UPWARD toward (but not through) the design
        face. Returns the count cut."""
        if not xy_pts_mm:
            return 0
        r_mm = float(insert_od_mm) / 2.0
        sketch = common.create_sketch_at_z(
            self.component, f"04_{tag}_insert_pockets", z_back_mm)
        sketch.isComputeDeferred = True
        for (x_mm, y_mm) in xy_pts_mm:
            common.draw_circle_mm(sketch, x_mm, y_mm, z_back_mm, r_mm)
        sketch.isComputeDeferred = False
        profs = common.all_profiles(sketch, f" ({tag} insert pockets)")
        # +depth_mm => extrude UPWARD from the back face into the body (blind pocket
        # toward the design face). participant_bodies is a PLAIN LIST (single body).
        self.design_ops.extrude_mm(
            profs, depth_mm, name=f"04_{tag}_insert_pockets_cut",
            operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
            participant_bodies=[body])
        return len(xy_pts_mm)

    def _etch_hole_labels(self, body_by_half, rows, z0_mm, char_mm, depth_mm):
        """CHUNK 2: etch the T1 type-tag (the top-sandwich insert this piece
        RECEIVES) on the top-design BOTTOM face at z0_mm (the flush plane == the
        top-design back face). The F1 screw enters from the panels_base bottom and
        threads UP into the insert in THIS piece, so the label rides the same axis
        as F1 but is etched on the receiving piece. UN-MIRRORED (`mirror=False`)
        so it reads correctly viewing the bottom face directly.

        The etch is cut UP (+depth_mm) into the body from its back face — the SAME
        +depth convention the T7 insert pockets use (the design face stays solid).
        Rows routed PER HALF to top_design_A / _B by the row's own `half`. ONE
        sketch + ONE SketchText-collection cut per half, participant = that half
        body (PLAIN list). Text is NOT a sketch.profile. Returns {half: count}."""
        counts = {}
        for half in ("A", "B"):
            body = body_by_half[half]
            here = [r for r in rows if r["half"] == half]
            if not here:
                counts[half] = 0
                continue
            sketch = common.create_sketch_at_z(
                self.component, f"04_top_design_{half}_hole_labels", z0_mm)
            sketch.isComputeDeferred = True
            coll = adsk.core.ObjectCollection.create()
            for r in here:
                lx, ly = r["label_xy_mm"]
                box_w = char_mm * (len(r["id"]) + 1) * 0.75
                st = common.draw_text_mm(
                    sketch, r["id"], lx, ly - char_mm / 2.0, z0_mm,
                    char_mm, box_w, char_mm, mirror=False)
                coll.add(st)
            sketch.isComputeDeferred = False
            self.design_ops.extrude_mm(
                coll, depth_mm, name=f"04_top_design_{half}_hole_labels_cut",
                operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
                participant_bodies=[body])
            counts[half] = len(here)
        return counts

    def build(self, width_mm, height_mm, z0_mm=None, pb_strip_width_in=None,
              pb_border_width_mm=None, **kwargs):
        # v3 layered wall (BUILD CONTRACT): the flush plane / wall top is
        # n-dependent (n = wall_layer_count). Read it + the fastener params from
        # kwargs (defaults from te_sign_v3_stack / te_sign_v3_fasteners) so the
        # T7 insert pockets + the top-design z0 track the live layer count.
        wall_layer_count = kwargs.get(
            "wall_layer_count", stack.WALL_LAYER_COUNT_DEFAULT)
        fastener_cfg = fasteners.get_defaults()
        for _fk in fastener_cfg:
            if _fk in kwargs:
                fastener_cfg[_fk] = kwargs[_fk]

        strip_width_in = float(kwargs.get("top_strip_width_in", 1.75))
        if strip_width_in <= 0.0:
            raise ValueError(f"Top strip width must be positive, got {strip_width_in} in")
        coverage_margin_in = float(kwargs.get("top_coverage_margin_in", 0.25))
        if coverage_margin_in < 0.0:
            raise ValueError(
                f"Top coverage margin must be >= 0, got {coverage_margin_in} in")
        border_strip = bool(kwargs.get("top_border_strip", True))

        # --- BUG #1 FIX: enforce opaque-top coverage of the panels_base holder --
        # The panels_base came strips (pb_strip_width_in, default 1.5") are a
        # SUBSET of the 73-trace this layer widens; a top strip runs directly over
        # each one. To HIDE the holder from the front, the effective top strip must
        # be at least as wide as the panels_base strip (plus a margin/side). We RAISE
        # the top strip width to satisfy that and VALIDATE it loudly (no silent
        # narrower strip that would let the holder peek out).
        effective_width_in = strip_width_in
        if pb_strip_width_in is not None:
            pb_in = float(pb_strip_width_in)
            required_in = pb_in + 2.0 * coverage_margin_in
            effective_width_in = max(strip_width_in, required_in)
            top_mm = effective_width_in * stack.MM_PER_IN
            pb_mm = pb_in * stack.MM_PER_IN
            if top_mm + 1e-6 < pb_mm:
                raise ValueError(
                    f"top_design coverage FAILED: effective top strip {top_mm:.2f} mm "
                    f"< panels_base strip {pb_mm:.2f} mm — the holder would peek out; "
                    f"raise top_strip_width_in or top_coverage_margin_in")
        strip_width_in = effective_width_in
        top_strip_width_mm = strip_width_in * stack.MM_PER_IN
        half_width_mm = top_strip_width_mm / 2.0

        # --- B3 FIX: the top must cover the panels_base FOOTPRINT,
        # not just its internal strips. The panels_base border RING sits out in the
        # wall groove (inset from the outline by the wall lip), and its strips reach
        # the cavity edge. To hide it uniformly (no groove peeking from the top) the
        # top design (a) uses the SAME width for the border as the internal strips
        # (the perimeter border strip below), and (b) that width must span the whole
        # panels_base cross-section (strip OR border), i.e. the top strip width must
        # be >= the panels_base strip width AND >= the panels_base border width. The
        # perimeter border strip runs INWARD from the outline by the top strip width,
        # so it blankets the entire border-ring band + the groove.
        pb_footprint_mm = None
        if pb_strip_width_in is not None:
            pb_footprint_mm = float(pb_strip_width_in) * stack.MM_PER_IN
        if pb_border_width_mm is not None:
            pb_footprint_mm = max(pb_footprint_mm or 0.0, float(pb_border_width_mm))
        if pb_footprint_mm is not None and top_strip_width_mm + 1e-6 < pb_footprint_mm:
            raise ValueError(
                f"top_design coverage FAILED (B3): top strip {top_strip_width_mm:.2f} mm "
                f"< panels_base footprint {pb_footprint_mm:.2f} mm (max of strip/border) — "
                f"the panels_base or its wall groove would show from the top; raise "
                f"top_strip_width_in or top_coverage_margin_in")

        clip = bool(kwargs.get("top_clip_to_outline", True))
        # CHUNK 2: etched T1 type-tag (the top-sandwich insert this piece receives)
        # on the top-design BOTTOM face, MIRRORED to read from below during glue-up.
        enable_td_hole_labels = bool(kwargs.get("td_hole_labels", True))
        td_hole_label_char_mm = float(kwargs.get("td_hole_label_char_mm", 10.0))
        td_hole_label_depth_mm = float(kwargs.get("td_hole_label_depth_mm", 0.3))
        if z0_mm is None:
            # v3: the top design sits FLAT on the coplanar flush plane (wall top,
            # n-dependent) — over the recessed panels_base + flush polycarb.
            z0_mm = stack.top_design_v3_z0_mm(wall_layer_count)

        x0, y0, x1, y1 = te_sign_v3.GT_BBOX_SVG
        sx = width_mm / (x1 - x0)
        sy = height_mm / (y1 - y0)

        def to_mm(pt):
            return ((pt[0] - x0) * sx, (y1 - pt[1]) * sy)

        # WELD THE GRAPH FIRST (SVG units) — then map to mm. The raw 73 segments
        # have near-miss endpoints (~0.5-2.2 SVG units apart) that make strip
        # edges cross at shallow angles -> miter notches + enclosed pinholes. We
        # union-find cluster + T-junction snap them (WELD_TOL_SVG = 3.5 units ~=
        # 10 mm, matching the panels layer), drop zero-length segments, and get
        # per-node degree, so strokes meet cleanly and round-join discs land on
        # real shared nodes (not the useless round(x,1) buckets of the old
        # band-aid, which has been REMOVED). See te_sign_v3_trace_graph.
        welded_segments, welded_nodes = trace_graph.weld_trace_graph(
            te_sign_v3.GT_SEGMENTS_SVG, trace_graph.WELD_TOL_SVG)

        z0 = float(z0_mm)
        # thickness is tunable (3/4"..1.5"); validated in te_sign_v3_stack.
        thickness = stack.top_design_thickness_mm(
            kwargs.get("top_design_thickness_mm"))
        plane = common.create_plane_at_z(self.component, "04_top_design", z0)

        polygon = outline.outline_polygon_mm(width_mm, height_mm)

        # Node lookup (SVG-unit key -> degree) so each welded segment END knows
        # whether it terminates at a shared/T node (short ε butt cap; the disc
        # covers the join) or is a genuine degree-1 FREE end (full square cap so
        # the lone strip end is capped). key rounding matches weld_trace_graph.
        def node_key(pt):
            return (round(pt[0], 9), round(pt[1], 9))

        node_degree = {node_key(nd["pt"]): nd["degree"] for nd in welded_nodes}
        EPS_CAP_MM = 1.0        # butt-cap overlap at welded ends (ε, forces union)

        def end_ext_mm(pt_svg):
            """Cap extension for a welded segment end: ε at a non-free node
            (degree >= 2 or T-junction — the disc guarantees the union there),
            full half_width at a genuine degree-1 free end."""
            deg = node_degree.get(node_key(pt_svg), 1)
            return EPS_CAP_MM if deg >= 2 else half_width_mm

        # --- PERF: the full 73-trace lattice (strips + round-join
        # discs) is built IN MEMORY with TemporaryBRepManager and unioned into ONE
        # temp body, then added as a SINGLE real body via a BaseFeature. This
        # replaces the old build-each-strip-as-an-extrude-then-131-tool-combine-JOIN
        # (the dominant native bottleneck + UI freeze): no timeline node per strip,
        # no giant combine. The GEOMETRY is identical — every temp box reuses the
        # SAME `_strip_corners_mm` end-cap/width math and every disc the SAME
        # `hypot(half_width, ε)` radius, and the design already forces STRICT overlaps
        # at joins (ε=1mm butt caps + oversized discs) so the union has no tangent-
        # contact fragility. The result is a single solid lump (validated below).
        disc_r_mm = math.hypot(half_width_mm, EPS_CAP_MM)

        strip_count, node_join_count, skipped = self._build_temp_lattice_solids(
            welded_segments, welded_nodes, to_mm, end_ext_mm, half_width_mm,
            disc_r_mm, z0, thickness)

        # --- B3 (a): perimeter BORDER STRIP — a ring of the SAME width running
        # inward from the outline, so the panels_base border ring + wall groove
        # (which live in a band inset from the outline) are covered uniformly, not
        # only up to where an internal strip happens to reach the edge. Built as a
        # ring (outline minus outline-inset-by-strip-width) via Fusion's native
        # Sketch.offset (owns the concave-corner cleanup), kept as a real extrude
        # feature, and joined into the base-feature lattice body below.
        border_body = None
        if border_strip:
            interior = outline.interior_point_mm(
                polygon, clearance_mm=2.0 * stack.OUTER_WALL_THICKNESS_MM)
            bsk = common.create_sketch_on_plane(self.component, plane, "04_top_border")

            # Outer loop = outline itself; inner loop = outline inset by the strip
            # width. Draw the outline (outer) then the inset (inner) → ring profile.
            bsk.isComputeDeferred = True
            outer_src = common.draw_polygon_mm(bsk, polygon, z0)
            bsk.isComputeDeferred = False
            common.offset_loop_inward(bsk, outer_src, interior, z0, top_strip_width_mm)
            border_profile = common.ring_profile(bsk, " (top border strip)")
            bfeat = self.design_ops.extrude_mm(
                border_profile, thickness, name="04_top_border_extrude")
            border_body = common.body_of(bfeat, "top_border_ring")

        # Build the ONE lattice body from the temp union (BaseFeature in a parametric
        # design; direct add in a direct design), then join the border ring into it.
        top_body = self._add_temp_lattice_body()
        if border_body is not None:
            self._combine(top_body, [border_body],
                          adsk.fusion.FeatureOperations.JoinFeatureOperation, False)
        top_body.name = "top_design"

        # Optional clip to the silhouette footprint via combine-intersect.
        if clip:
            clip_sketch = common.create_sketch_on_plane(self.component, plane, "04_top_clip")
            clip_sketch.isComputeDeferred = True
            common.draw_polygon_mm(clip_sketch, polygon, z0)
            clip_sketch.isComputeDeferred = False
            clip_profile = common.single_profile(clip_sketch, " (top design clip)")
            clip_feat = self.design_ops.extrude_mm(
                clip_profile, thickness, name="04_top_clip_extrude")
            clip_body = common.body_of(clip_feat, "top_design_clip")
            self._combine(top_body, [clip_body],
                          adsk.fusion.FeatureOperations.IntersectFeatureOperation, False)
            top_body.name = "top_design"

        # --- W4: SPLIT the top on the SAME GLOBAL seam --------------------------
        # Import the seam from te_sign_v3_seams (single source — no copy). Sweep the
        # seam surface through the top's z-span and split -> top_design_A/B, each a
        # single solid (loud lump check).
        top_split = bool(kwargs.get("top_design_split", True))
        seam_mode = str(kwargs.get("seam_mode", "jagged"))
        top_bodies = [top_body]
        split_info = {"split": False}
        if top_split:
            seam = seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
            seam_pts = [tuple(p) for p in seam["path_full_mm"]]
            lumps = common.split_body_by_seam_surface(
                self.component, self.design_ops, top_body, seam_pts,
                z0, z0 + thickness, "04_top")
            solids = [b for b in lumps if b.isSolid and b.volume > 1e-6]
            if len(solids) != 2:
                raise RuntimeError(
                    f"top_design seam split produced {len(solids)} solid lump(s), "
                    f"expected exactly 2 (same global seam as the holder)")
            # A/B by lower-left-most point — uniform with the holder + back panel.
            def _ll_key(b):
                bb = b.boundingBox
                return (round(bb.minPoint.x, 6), round(bb.minPoint.y, 6))
            solids.sort(key=_ll_key)
            solids[0].name = "top_design_A"
            solids[1].name = "top_design_B"
            top_bodies = solids
            for tb in top_bodies:
                if not tb.isValid or not tb.isSolid:
                    raise RuntimeError(f"{tb.name} invalid or non-solid after seam split")
            split_info = {"split": True, "seam_mode": seam_mode,
                          "seam_num_cut_nodes": seam["num_cut_nodes"]}

        # --- T7: BLIND THREADED-INSERT POCKETS (from the BACK face up) -----------
        # CHUNK 1: the F1 screw arrives from the panels_base BOTTOM, not the back
        # panel — it fastens the top sandwich (base + polycarb + top design) from
        # below and threads into a knife-thread insert set into the top design's BACK
        # face. NO PLACEMENT CHANGE here: the pockets are single-sourced from
        # fasteners.place_fasteners, so they already track the corrected F1 ring. We
        # bore a Ø insert_od pocket of (insert_length + 1) depth UPWARD from the flush
        # wall top (z = flush_top_z_mm(n) == the top design's BACK face) at every F1
        # axis. The DESIGN FACE (top) MUST stay solid: assert a web >=
        # top_design_web_min_mm remains in front of the pocket BEFORE cutting (P0 loud
        # — a pocket that breaks the face is a design error, not something to silently
        # clamp). Placement + insert dims come from te_sign_v3_fasteners (single
        # source); n = wall_layer_count. There is exactly ONE insert-cut site (the
        # _cut_insert_pockets calls just below), so nothing else can drift the F1 ring.
        insert_pockets = bool(kwargs.get("top_design_insert_pockets", True))
        insert_info = {"cut": False}
        # The top-design back face IS the flush wall top; the design face is one
        # thickness above it. z0 == flush_top_z_mm(n) here (see top_design_v3_z0_mm).
        insert_od_mm = float(fastener_cfg["insert_od_mm"])
        insert_length_mm = float(fastener_cfg["insert_length_mm"])
        pocket_depth_mm = insert_length_mm + 1.0
        web_min_mm = float(fastener_cfg["top_design_web_min_mm"])
        if insert_pockets and wall_layer_count >= 2:
            # WEB ASSERTION (before any cut): solid left in front of the blind
            # pocket == top-design thickness - pocket depth. Must be >= the minimum.
            web_mm = thickness - pocket_depth_mm
            if web_mm + 1e-6 < web_min_mm:
                raise RuntimeError(
                    f"top_design insert pocket web FAILED: {web_mm:.2f} mm remains "
                    f"in front of a {pocket_depth_mm:.2f} mm pocket (insert_length "
                    f"{insert_length_mm} + 1) in a {thickness:.2f} mm top design — "
                    f"< {web_min_mm} mm minimum (the design face would be too thin / "
                    f"broken through); thicken the top design or shorten the insert")

            # Placement on the wall-ring groove-band centerline (per half), with all
            # keep-outs — the SAME single source T8/back_panel/panels_base consume.
            seam = seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
            placement = fasteners.place_fasteners(
                width_mm, height_mm, seam, wall_layer_count, cfg=fastener_cfg)

            def _pts(half):
                return [tuple(f["xy_mm"]) for f in placement.get(half, [])]

            # RE-FETCH the committed body(ies) by name right before cutting. The
            # top-design lattice is a BaseFeature body and the A/B halves are split
            # outputs — refs captured earlier can go STALE (AGENTS.md known trap: a
            # combine on a stale body throws "input argument is invalid"). Look the
            # body up fresh in self.component.bRepBodies by its committed name.
            def _fresh(name):
                for b in self.component.bRepBodies:
                    if b.name == name:
                        return b
                raise RuntimeError(
                    f"T7 insert pockets: body {name!r} not found for re-fetch "
                    f"(stale-ref guard) — bodies now "
                    f"{[b.name for b in self.component.bRepBodies]}")

            cut_counts = {}
            if top_split:
                a_body = _fresh("top_design_A")
                b_body = _fresh("top_design_B")
                cut_counts["A"] = self._cut_insert_pockets(
                    a_body, _pts("A"), z0, pocket_depth_mm, insert_od_mm, "topA")
                cut_counts["B"] = self._cut_insert_pockets(
                    b_body, _pts("B"), z0, pocket_depth_mm, insert_od_mm, "topB")
                # top_bodies refs may be stale post-cut — re-bind to fresh bodies.
                top_bodies = [_fresh("top_design_A"), _fresh("top_design_B")]
            else:
                whole = _fresh("top_design")
                cut_counts["all"] = self._cut_insert_pockets(
                    whole, _pts("A") + _pts("B"), z0, pocket_depth_mm,
                    insert_od_mm, "top")
                top_bodies = [_fresh("top_design")]

            insert_info = {
                "cut": True,
                "insert_od_mm": round(insert_od_mm, 3),
                "insert_length_mm": round(insert_length_mm, 3),
                "pocket_depth_mm": round(pocket_depth_mm, 3),
                "web_mm": round(web_mm, 3),
                "web_min_mm": web_min_mm,
                "pocket_count": sum(cut_counts.values()),
                "pocket_count_by_half": cut_counts,
                "pocket_back_face_z_mm": round(z0, 3),
            }

        # --- CHUNK 2: etched T1 type-tag on the top-design BOTTOM face -----------
        # T1 = the top-sandwich insert THIS piece receives (F1 threads UP into it
        # from the panels_base bottom). The label rides the SAME axis as the T7
        # insert pockets (single-sourced from the hole schedule's insert_top rows,
        # == the tier1 placement), etched on the piece's back face and MIRRORED so
        # it reads from below during glue-up. Gated on the split (per-half bodies)
        # and the inserts being present (n>=2, the pockets were actually cut).
        td_hole_label_counts = {}
        if (enable_td_hole_labels and top_split and wall_layer_count >= 2
                and insert_pockets):
            def _fresh_td(name):
                for b in self.component.bRepBodies:
                    if b.name == name:
                        return b
                raise RuntimeError(
                    f"T1 hole labels: body {name!r} not found for re-fetch "
                    f"(stale-ref guard) — bodies now "
                    f"{[b.name for b in self.component.bRepBodies]}")

            hl_cfg = fasteners.get_defaults()
            for _hk in hl_cfg:
                if _hk in kwargs:
                    hl_cfg[_hk] = kwargs[_hk]
            hl_seam = seams.get_seam_polyline(
                seam_mode, sign_wh_mm=(width_mm, height_mm))
            # groove_w does not move the F1/T1 fastener xy; pass the reconciled
            # border+fit when available (else the fastener defaults) for consistency.
            _pb_border = (float(pb_border_width_mm) if pb_border_width_mm is not None
                          else float(hl_cfg["pb_border_width_mm"]))
            hl_groove_w = _pb_border + float(hl_cfg["pb_fit_clearance_mm"])
            sched = hole_schedule.hole_schedule(
                width_mm, height_mm, hl_seam, wall_layer_count, cfg=hl_cfg,
                groove_w=hl_groove_w)
            td_rows = [r for r in sched["rows"] if r["family"] == "insert_top"]
            # DEPTH GUARD (P0 loud): the etch is cut UP into the back face; it shares
            # that face with the T7 insert pockets. Keep it shallow — well under the
            # solid web in front of the design face (thickness - pocket_depth).
            web_mm = thickness - pocket_depth_mm
            if td_hole_label_depth_mm >= web_mm - 1e-6:
                raise RuntimeError(
                    f"top_design hole-label etch depth {td_hole_label_depth_mm} mm "
                    f">= the web {web_mm:.2f} mm in front of the T7 insert pocket — "
                    f"a label would break the design face; shorten the label depth")
            body_by_half = {"A": _fresh_td("top_design_A"),
                            "B": _fresh_td("top_design_B")}
            td_hole_label_counts = self._etch_hole_labels(
                body_by_half, td_rows, z0, td_hole_label_char_mm,
                td_hole_label_depth_mm)
            # Re-bind top_bodies to fresh refs (post-cut the earlier refs are stale).
            top_bodies = [_fresh_td("top_design_A"), _fresh_td("top_design_B")]

        return {
            "body": top_bodies[0],
            "bodies": top_bodies,
            "split_info": split_info,
            "insert_info": insert_info,
            "td_hole_label_counts": td_hole_label_counts,
            "strip_count": strip_count,
            "welded_segment_count": len(welded_segments),
            "welded_node_count": len(welded_nodes),
            "round_join_count": node_join_count,
            "border_strip": border_strip,
            "strip_width_in": strip_width_in,       # effective (coverage-raised)
            "strip_width_mm": round(top_strip_width_mm, 2),
            "pb_strip_width_in": pb_strip_width_in,
            "pb_border_width_mm": pb_border_width_mm,
            "pb_footprint_mm": None if pb_footprint_mm is None else round(pb_footprint_mm, 2),
            "covers_panels_base": (pb_footprint_mm is None or
                                   top_strip_width_mm + 1e-6 >= pb_footprint_mm),
            "coverage_margin_in": coverage_margin_in,
            "thickness_mm": round(thickness, 2),
            "skipped": skipped,
            "clipped": clip,
            "z0_mm": z0,
            "z1_mm": z0 + thickness,
        }
