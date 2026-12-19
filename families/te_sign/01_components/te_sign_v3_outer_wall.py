"""
TE Sign v3 - card 01: LAYERED Outer Wall  — NATIVE build.

The outer wall is a STACK of `n` flat plywood layers (each
WALL_LAYER_THICKNESS_MM = 19.05 mm thick, "3/4\" Baltic birch"), split per seam
half, standing on the back panel:

    z0 of layer i = WALL_Z0 (19.05) + (i-1) * WALL_LAYER_THICKNESS_MM
    z1 of layer i = z0 + WALL_LAYER_THICKNESS_MM
    wall top      = flush_top_z_mm(n) = WALL_Z0 + n * WALL_LAYER_THICKNESS_MM

Every z-plane is n-DEPENDENT; the OLD fixed single-height z-plane constants are
RETIRED in te_sign_v3_stack and this component consumes the n-parameterized API
instead -- wall_z1_mm(n), flush_top_z_mm(n), wall_groove_z0_mm(n),
wall_layer_z_span_mm(i, n), WALL_LAYER_THICKNESS_MM, WALL_Z0.

NATIVE FUSION BUILD (this file) — the old external-geometry-lib
footprint helpers on te_sign_v3_walls (the per-half footprint list, the seam
ribbon polygon list, and the lib-based centerline) were REMOVED and replaced by
PURE functions. Each (layer, half) body is now built natively, per the proven
TE_Sign/te_sign_outer_wall template, from the PURE walls API:

  te_sign_v3_walls.layer_specs(n, groove_w) gives per-layer band widths + whether
  a layer carries the one-sided seam ribbon:
    * layers 1..n-1 (SEAT layers, has_ribbon=True): a full-thickness wall RING
      (band = 38.1) unioned with a HALF-thickness one-sided seam SLAB, clipped to
      the half's silhouette.
    * layer n (LIP layer, has_ribbon=False): OUTER LIP ring only (band =
      38.1 - groove_w), no slab -> the panels_base drops flush onto layer n-1's
      top (the EMERGENT groove; groove depth == one wall layer by construction).

Per layer the RING is built exactly like the old wall: draw the outline at the
layer z0, offset_loop_inward by the layer band width, ring_profile, extrude one
WALL_LAYER_THICKNESS_MM. Then split_body_by_seam_surface -> two solids assigned to
halves A/B by body-centroid point_in_polygon against seam poly_A/poly_B. For SEAT
layers each half gets a NATIVE seam slab: extrude the pure
walls.seam_ribbon_polygon_mm(seam, half_interior_pt) over the layer z-span, then
INTERSECT with that half's silhouette prism (clip the extended ends) and JOIN into
the half's ring. Bodies are renamed wall_L{i}_A / wall_L{i}_B.

HOLES (single sources: te_sign_v3_dowels + te_sign_v3_fasteners):
  * 1/4" dowel THROUGH-holes at every dowel axis, cut through every wall layer.
  * F2 (Tier-2) base-screw CLEARANCE holes (Ø screw_clearance_mm) down the SEAT
    layers (1..n-1) at every base-fastener axis.

CHUNK 1: F1 (Tier-1) NO LONGER crosses the walls — it fastens ONLY the top sandwich
(panels_base + polycarb + top design) from the base bottom up. So the wall cuts NO
F1 clearance hole and needs NO wall boss disc; place_fasteners is still called only
to feed the coaxial Tier-1 placement into place_base_fasteners (F2 determinism).

Every cut is SCOPED to a single layer body (participant_bodies is a plain python
list -- the participantBodies gotcha) and every sketch point is converted via
modelToSketchSpace (never assume a non-XY sketch axis mapping -- here all sketches
are on XY-parallel offset planes, drawn through the common helpers).
"""
import adsk.core
import adsk.fusion

import design_ops
import te_sign_v3_stack as stack
import te_sign_v3_outline as outline
import te_sign_v3_layers_common as common
import te_sign_v3_seams as seams
import te_sign_v3_walls as walls
import te_sign_v3_dowels as dowels
import te_sign_v3_fasteners as fasteners


class TeSignV3OuterWall:
    def __init__(self, component: adsk.fusion.Component):
        self.component = component
        self.design_ops = design_ops.DesignOps(component)

    @staticmethod
    def get_schema():
        return [
            {"label": "Layered outer wall: n flat 1\" plywood layers per seam half, flush top", "type": "header"},
            {"label": "Wall layer count (n) — stack height = n x 19.05 mm; wall top / flush plane is n-dependent", "key": "wall_layer_count", "type": "int",
             "default": stack.WALL_LAYER_COUNT_DEFAULT,
             "min": stack.WALL_LAYER_COUNT_MIN, "max": stack.WALL_LAYER_COUNT_MAX, "step": 1},
            {"label": "Emergent-groove width (mm) — panels_base border + fit; lip = 38.1 - this must stay > 0", "key": "wall_groove_width_mm", "type": "float",
             "default": 20.5, "min": 4.0, "max": 36.0, "step": 0.5},
            {"label": "Wall boss disc width (mm) — 0 = off; added only at fastener axes where the land is too narrow", "key": "wall_boss_width_mm", "type": "float",
             "default": 0.0, "min": 0.0, "max": 40.0, "step": 0.5},
        ]

    @staticmethod
    def get_param_keys():
        return [p["key"] for p in TeSignV3OuterWall.get_schema() if "key" in p]

    @classmethod
    def get_defaults(cls):
        return {p["key"]: p["default"] for p in cls.get_schema() if "key" in p}

    # ------------------------------------------------------------------------ #
    #  Low-level combine / body helpers
    # ------------------------------------------------------------------------ #
    def _combine(self, target_body, tool_bodies, operation, keep_tools=False):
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
    def _body_centroid_xy_mm(body):
        """(x, y) mm of a body's centroid (physical properties, cm -> mm)."""
        props = body.physicalProperties
        c = props.centerOfMass
        return (c.x * 10.0, c.y * 10.0)

    # ------------------------------------------------------------------------ #
    #  Native ring / prism builders (proven TE_Sign template, per layer)
    # ------------------------------------------------------------------------ #
    def _build_ring_body(self, polygon_mm, interior_mm, band_width_mm,
                         z0_mm, z1_mm, name):
        """Extrude ONE full ring layer body z0->z1: draw the outline at z0, offset
        it inward by `band_width_mm` (Fusion-native offset_loop_inward), take the
        multi-loop ring_profile, extrude. Returns the BRepBody named `name`."""
        sketch = common.create_sketch_at_z(self.component, f"{name}_sk", z0_mm)
        sketch.isComputeDeferred = True
        loop_curves = common.draw_polygon_mm(sketch, polygon_mm, z0_mm)
        sketch.isComputeDeferred = False
        common.offset_loop_inward(
            sketch, loop_curves, interior_mm, z0_mm, band_width_mm)
        profile = common.ring_profile(sketch, f" ({name} ring)")
        feature = self.design_ops.extrude_mm(
            profile, (z1_mm - z0_mm), name=f"{name}_extrude")
        return common.body_of(feature, name)

    def _extrude_prism_body(self, polygon_mm, z0_mm, z1_mm, name):
        """Extrude a closed polygon (mm, XY) into a solid prism z0->z1. Used for a
        half's silhouette prism (the intersect clip) and for the seam slab
        profile. Returns the body named `name`."""
        sketch = common.create_sketch_at_z(self.component, f"{name}_sk", z0_mm)
        sketch.isComputeDeferred = True
        common.draw_polygon_mm(sketch, polygon_mm, z0_mm)
        sketch.isComputeDeferred = False
        profile = common.single_profile(sketch, f" ({name})")
        feature = self.design_ops.extrude_mm(
            profile, (z1_mm - z0_mm), name=f"{name}_extrude")
        return common.body_of(feature, name)

    def _build_seam_slab(self, seam, clip_poly_mm, toward_pt_mm, z0_mm, z1_mm, name):
        """Build the HALF-thickness seam slab for one half of a SEAT layer. Returned
        as its own body; the ring-build caller JOINS it into that half's wall body.

        Closed profile = the one-sided seam ribbon polygon (PURE
        walls.seam_ribbon_polygon_mm: seam polyline + that polyline offset
        SEAM_WALL_THICKNESS toward THIS half's interior). Extrude z0->z1, then
        INTERSECT with `clip_poly_mm` extruded z0->z1. `clip_poly_mm` is the wall
        CAVITY (outline inset by OUTER_WALL_THICKNESS) so the slab stops at the
        perimeter pieces' inner face and BUTTS them (no overlap at the two seam-
        endpoint junctions), and its one-sidedness keeps it on this half. Slab_A and
        slab_B sit on OPPOSITE sides of the same polyline => they butt at the seam.
        Returns the clipped slab body."""
        ribbon = walls.seam_ribbon_polygon_mm(seam, toward_pt_mm)
        slab = self._extrude_prism_body(ribbon, z0_mm, z1_mm, name)
        clip = self._extrude_prism_body(clip_poly_mm, z0_mm, z1_mm, f"{name}_clip")
        self._combine(
            slab, [clip], adsk.fusion.FeatureOperations.IntersectFeatureOperation,
            keep_tools=False)
        if not slab.isValid or not slab.isSolid:
            raise RuntimeError(
                f"{name}: seam slab invalid/non-solid after silhouette intersect")
        return slab

    def _build_layer_halves(self, spec, polygon_mm, interior_mm, seam,
                            poly_A, poly_B, toward_A, toward_B, z0_mm, z1_mm):
        """Build both halves (A, B) of ONE wall layer natively.

        1) ring: outline offset inward by the layer band width, extruded z0->z1;
        2) split_body_by_seam_surface -> two solids; assign to A/B by centroid
           point_in_polygon against poly_A / poly_B (loud on ambiguity);
        3) SEAT layers (spec has_ribbon): each half gets a native seam slab (pure
           ribbon polygon INTERSECTed with the half silhouette prism) JOINed in.
        Bodies are renamed wall_L{i}_A / wall_L{i}_B. Returns {"A": body, "B":
        body}."""
        i = spec["layer"]
        ring = self._build_ring_body(
            polygon_mm, interior_mm, spec["band_width_mm"], z0_mm, z1_mm,
            f"wall_L{i}_ring")

        # Split the ring on the seam surface -> two C-shaped solids. The seam
        # polyline is already extended past the outline at both ends (see
        # te_sign_v3_seams), so it fully crosses the ring at top + bottom.
        seam_pts = [tuple(p) for p in seam["polyline_mm"]]
        halves = common.split_body_by_seam_surface(
            self.component, self.design_ops, ring, seam_pts, z0_mm, z1_mm,
            f"wall_L{i}")
        if len(halves) != 2:
            raise RuntimeError(
                f"wall L{i} seam split produced {len(halves)} solid(s), expected 2")

        # Assign each C-half to A/B by centroid containment.
        ring_A = ring_B = None
        for h in halves:
            cx, cy = self._body_centroid_xy_mm(h)
            in_A = outline.point_in_polygon((cx, cy), poly_A)
            in_B = outline.point_in_polygon((cx, cy), poly_B)
            if in_A and not in_B:
                if ring_A is not None:
                    raise RuntimeError(
                        f"wall L{i}: both ring halves fell in poly_A")
                ring_A = h
            elif in_B and not in_A:
                if ring_B is not None:
                    raise RuntimeError(
                        f"wall L{i}: both ring halves fell in poly_B")
                ring_B = h
            else:
                raise RuntimeError(
                    f"wall L{i}: ring-half centroid ({cx:.1f},{cy:.1f}) not "
                    f"cleanly inside exactly one silhouette half "
                    f"(A={in_A}, B={in_B})")
        if ring_A is None or ring_B is None:
            raise RuntimeError(
                f"wall L{i}: could not assign both ring halves to A/B")

        # SEAT layers carry the one-sided seam slab per half; the LIP layer does
        # not (so the panels_base seats flush on the layer below — emergent groove).
        if spec["has_ribbon"]:
            slab_A = self._build_seam_slab(
                seam, poly_A, toward_A, z0_mm, z1_mm, f"wall_L{i}_slab_A")
            slab_B = self._build_seam_slab(
                seam, poly_B, toward_B, z0_mm, z1_mm, f"wall_L{i}_slab_B")
            self._combine(
                ring_A, [slab_A],
                adsk.fusion.FeatureOperations.JoinFeatureOperation)
            self._combine(
                ring_B, [slab_B],
                adsk.fusion.FeatureOperations.JoinFeatureOperation)

        ring_A.name = f"wall_L{i}_A"
        ring_B.name = f"wall_L{i}_B"
        for b in (ring_A, ring_B):
            if not b.isValid or not b.isSolid:
                raise RuntimeError(
                    f"{b.name} invalid/non-solid after seam split/slab")
        return {"A": ring_A, "B": ring_B}

    # ------------------------------------------------------------------------ #
    #  Boss discs + through-holes (per layer body, scoped)
    # ------------------------------------------------------------------------ #
    def _union_boss_discs(self, body, centers_mm, z0_mm, z1_mm, boss_diameter_mm, name):
        """Union a Ø boss_diameter_mm disc (extruded z0->z1) onto `body` at each xy
        in `centers_mm`. Used where the groove band is too narrow for the insert so
        the fastener has enough land. NEW-BODY discs then JOIN into `body` (scoped).
        Returns the number of discs added."""
        if not centers_mm or boss_diameter_mm <= 0.0:
            return 0
        r_mm = boss_diameter_mm / 2.0
        added = 0
        for (cx_mm, cy_mm) in centers_mm:
            sketch = common.create_sketch_at_z(
                self.component, f"{name}_boss_{added}", z0_mm)
            sketch.isComputeDeferred = True
            common.draw_circle_mm(sketch, cx_mm, cy_mm, z0_mm, r_mm)
            sketch.isComputeDeferred = False
            profile = common.single_profile(sketch, f" ({name} boss disc)")
            feat = self.design_ops.extrude_mm(
                profile, (z1_mm - z0_mm), name=f"{name}_boss_{added}_extrude")
            disc = common.body_of(feat, f"{name}_boss_{added}")
            self._combine(
                body, [disc], adsk.fusion.FeatureOperations.JoinFeatureOperation)
            added += 1
        return added

    def _cut_through_holes(self, bodies, centers_mm, radius_mm, z0_mm, z1_mm, name):
        """Cut vertical Ø=2*radius_mm through-holes (z0->z1) at each xy in
        `centers_mm`, scoped to `bodies` (a PLAIN python list of BRepBody — never an
        ObjectCollection, or the cut bleeds across every body in the design). Each
        circle cuts whichever listed body it sits inside; an axis in empty space
        cuts nothing (healthy, faces.count==0). ONE sketch + ONE cut feature for the
        whole field. Returns the count cut."""
        bodies = [b for b in (bodies or []) if b is not None]
        if not centers_mm or radius_mm <= 0.0 or not bodies:
            return 0
        sketch = common.create_sketch_at_z(self.component, f"{name}_sk", z0_mm)
        sketch.isComputeDeferred = True
        for (cx_mm, cy_mm) in centers_mm:
            common.draw_circle_mm(sketch, cx_mm, cy_mm, z0_mm, radius_mm)
        sketch.isComputeDeferred = False
        profiles = common.all_profiles(sketch, f" ({name})")
        self.design_ops.extrude_mm(
            profiles, (z1_mm - z0_mm), name=f"{name}_cut",
            operation=adsk.fusion.FeatureOperations.CutFeatureOperation,
            participant_bodies=list(bodies))
        return len(centers_mm)

    # ------------------------------------------------------------------------ #
    #  Build
    # ------------------------------------------------------------------------ #
    def build(self, width_mm, height_mm, **kwargs):
        """Build the layered outer wall: n layers x 2 halves = 2n bodies
        (wall_L{i}_{A|B}), each a native ring split on the seam (+ a one-sided seam
        slab on seat layers), with dowel through-holes + screw clearance holes +
        optional bosses.

        kwargs (schema-driven; defaults from get_defaults / the pure modules):
          wall_layer_count   int  1..6  (default stack.WALL_LAYER_COUNT_DEFAULT=5)
          wall_groove_width_mm float       emergent-groove / panels_base band width
          wall_boss_width_mm   float        Ø of the boss disc (0 = off)
          seam_mode          str          seam family (default "custom")
          + fastener params (fastener_count_per_half, insert_od_mm, ...) forwarded
            to the pure placement modules. Dowels have NO spacing knob — each cut
            piece gets AT MOST 3 (start/mid/end) on the LIP centerline (te_sign_v3_
            dowels), so ONE dowel registers every layer incl. the top lip.

        Returns {"bodies":[...wall_L bodies...], "z_spans":{...}}.
        """
        n = kwargs.get("wall_layer_count", stack.WALL_LAYER_COUNT_DEFAULT)
        n = stack._validate_wall_layer_count(n)
        if n < 2:
            raise ValueError(
                f"outer wall needs n>=2 wall layers (n={n} has no lip layer above "
                f"a seat layer for the emergent panels_base groove)")

        groove_width_mm = float(kwargs.get("wall_groove_width_mm", 20.5))
        boss_width_mm = float(kwargs.get("wall_boss_width_mm", 0.0))
        seam_mode = kwargs.get("seam_mode", "custom")

        # LOUD: an outer lip must remain to conceal the panels_base border.
        lip_mm = stack.OUTER_WALL_THICKNESS_MM - groove_width_mm
        if lip_mm <= 0.0:
            raise ValueError(
                f"wall groove width {groove_width_mm} mm >= wall thickness "
                f"{stack.OUTER_WALL_THICKNESS_MM} mm — no outer lip remains to "
                f"conceal the panels_base (lip = {lip_mm} mm)")

        # Shared geometry sources (single source each).
        polygon = outline.outline_polygon_mm(width_mm, height_mm)
        interior = outline.interior_point_mm(
            polygon, clearance_mm=2.0 * stack.OUTER_WALL_THICKNESS_MM)
        seam = seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
        poly_A = [(float(x), float(y)) for x, y in seam["poly_A_mm"]]
        poly_B = [(float(x), float(y)) for x, y in seam["poly_B_mm"]]
        # Interior reference points (well inside each half) so the one-sided seam
        # ribbon offset picks the correct side.
        toward_A = outline.interior_point_mm(
            poly_A, clearance_mm=stack.OUTER_WALL_THICKNESS_MM)
        toward_B = outline.interior_point_mm(
            poly_B, clearance_mm=stack.OUTER_WALL_THICKNESS_MM)

        # --- Per-layer specs (single source: pure walls.layer_specs) -----------
        specs = walls.layer_specs(n, groove_w=groove_width_mm)
        spec_by_layer = {s["layer"]: s for s in specs}

        # --- Dowel through-holes (every layer, both halves): <=3 per cut piece -
        dowel_holes = dowels.layer_through_holes(width_mm, height_mm, seam, n,
                                                 groove_w=groove_width_mm)
        dowel_by_key = {}
        for entry in dowel_holes:
            dowel_by_key[(entry["layer"], entry["half"])] = entry

        # --- Fastener clearance-hole axes (per half; all layers) ---------------
        # CHUNK 1 — DROP F1 (Tier-1) from the wall: F1 now fastens ONLY the top
        # sandwich (base bottom -> top-design insert) and NEVER crosses the walls, so
        # the wall cuts NO F1 clearance hole and needs NO wall boss disc. We STILL
        # call place_fasteners to feed the SAME Tier-1 placement into
        # place_base_fasteners (determinism — the F2 axes must stay coaxial with the
        # back panel + panels_base), but its points are otherwise unused here.
        fcfg = fasteners.get_defaults()
        for k in list(fcfg.keys()):
            if k in kwargs:
                fcfg[k] = kwargs[k]
        # the schema boss width lives on this component; feed it to placement (F1 no
        # longer uses it, but placement still reports boss=False cleanly).
        fcfg["wall_boss_width_mm"] = boss_width_mm
        placement = fasteners.place_fasteners(width_mm, height_mm, seam, n, cfg=fcfg)
        screw_clearance_r_mm = float(fcfg["screw_clearance_mm"]) / 2.0
        boss_required = bool(placement["meta"]["boss"])   # always False post-CHUNK 1
        # TIER-2 (F2, UNCHANGED): the base screw passes DOWN the seat layers (1..n-1)
        # to a blind insert in the panels_base bottom, so it needs the SAME clearance
        # hole cut down each SEAT layer. Placement is derived coaxially with the back
        # panel + panels_base by feeding the SAME Tier-1 placement into
        # place_base_fasteners (determinism trap). At inset 26.0 the LIP layer (layer
        # n, has_ribbon=False) has NO material there — SKIP Tier-2 axes on the lip
        # (only cut where spec["has_ribbon"]).
        tier2 = fasteners.place_base_fasteners(
            width_mm, height_mm, seam, n, cfg=fcfg, tier1_placement=placement)
        # per-half Tier-2 (F2) axes only (F1 axes + boss discs are dropped, CHUNK 1).
        tier2_axes = {}
        for h in ("A", "B"):
            tier2_axes[h] = [f["xy_mm"] for f in tier2.get(h, [])]

        # --- Build every (layer i, half h) body --------------------------------
        # Build each layer's two halves natively, THEN cut its holes/bosses. A/B
        # bodies are collected in the same (half-major) order the old code
        # returned so downstream callers see the same ordering.
        bodies_by_key = {}
        for i in range(1, n + 1):
            z0, z1 = stack.wall_layer_z_span_mm(i, n)
            spec = spec_by_layer.get(i)
            if spec is None:
                raise RuntimeError(f"outer wall: no layer spec for layer {i}")
            halves = self._build_layer_halves(
                spec, polygon, interior, seam, poly_A, poly_B,
                toward_A, toward_B, z0, z1)

            for h in ("A", "B"):
                body = halves[h]
                name = f"wall_L{i}_{h}"

                # CHUNK 1: NO F1 (Tier-1) boss disc + NO F1 clearance hole in the wall
                # — F1 fastens the top sandwich and never crosses the walls. Only the
                # dowel through-holes and the F2 (Tier-2) seat-layer clearance holes
                # are cut here.

                # Dowel through-holes at every dowel axis for this half.
                dentry = dowel_by_key.get((i, h))
                if dentry is not None:
                    self._cut_through_holes(
                        [body], dentry["holes_mm"], dentry["radius_mm"],
                        z0, z1, f"{name}_dowel")

                # TIER-2 base-screw clearance holes down the SEAT layers only
                # (skip the lip layer n — no material at inset 26.0 there). SAME
                # clearance diameter as Tier-1; cut through this layer's z-span.
                if spec["has_ribbon"]:
                    self._cut_through_holes(
                        [body], tier2_axes[h], screw_clearance_r_mm,
                        z0, z1, f"{name}_base_screw")

                if not body.isValid or not body.isSolid:
                    raise RuntimeError(
                        f"{name} invalid/non-solid after holes/boss")
                bodies_by_key[(i, h)] = body

        # Half-major ordering (A: L1..Ln, then B: L1..Ln) — matches the prior API.
        bodies = []
        for h in ("A", "B"):
            for i in range(1, n + 1):
                bodies.append(bodies_by_key[(i, h)])

        z_spans = {
            "wall_z0_mm": stack.WALL_Z0,
            "wall_z1_mm": stack.wall_z1_mm(n),
            "flush_top_z_mm": stack.flush_top_z_mm(n),
            "wall_groove_z0_mm": stack.wall_groove_z0_mm(n),
            "layer_thickness_mm": stack.WALL_LAYER_THICKNESS_MM,
            "wall_layer_count": n,
            "per_layer": {
                i: stack.wall_layer_z_span_mm(i, n) for i in range(1, n + 1)
            },
        }
        return {
            "bodies": bodies,
            "body": bodies[0],                 # legacy single-body callers
            # Top-level z0_mm/z1_mm are the layer-return CONTRACT the model's
            # per-layer z-span check (te_sign_v3_model.build_artifact) reads on
            # EVERY layer. The native layered-wall rebuild dropped them (they only
            # lived nested in z_spans), so the model raised KeyError('z0_mm') right
            # after the wall and aborted the build — panels_base/panels/top_design
            # never got built. The wall spans WALL_Z0 .. wall_z1_mm(n) (== the
            # flush plane); restore the keys so the cascade completes.
            "z0_mm": stack.WALL_Z0,
            "z1_mm": stack.wall_z1_mm(n),
            "z_spans": z_spans,
            "wall_layer_count": n,
            "seam_mode": seam_mode,
            "groove_width_mm": groove_width_mm,
            "lip_width_mm": lip_mm,
            "boss_width_mm": boss_width_mm,
            "boss_required": boss_required,
        }
