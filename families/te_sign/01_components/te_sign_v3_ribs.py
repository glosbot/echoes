"""
TE Sign - card 02: Internal Ribs (phase 2).

2x2 lumber ribs (actual 1-1/2" x 1-1/2" = 38.1 x 38.1 mm) attached (glued +
screwed) to the back panel, z 19.05 -> 57.15 (DECIDED: ribs
do NOT reach the diffusion plane; they are reinforcement + panel-boundary
markers).

Selection (DECIDED pipeline): the HTML rib/panel designer
exports a JSON of segment ids; the agent turns it into rib geometry + the 2x2
cut list. `use_rib_json` (default True) loads that selection from
`../00_gt/te_sign_v3_ribs_panels.json` (resolved relative to this file). The
JSON is validated LOUDLY: missing/unparseable file, wrong `design`, unknown
or out-of-range ids, and duplicates all raise — no silent fallback to random.
the selection is authoritative: NO outline-hugging exclusion is applied in
JSON mode (the wall clip handles any wall overlap).

Fallback OPTION (explicit, `use_rib_json = false`): the original SEEDED
RANDOM sparse subset (`rib_count` / `rib_seed`). In random mode, segments
that FOLLOW the sign outline are excluded from the pool (the outer wall
already covers the perimeter); segments merely touching the border at one
end stay eligible.

Each rib is a 38.1 mm square-section stick along the segment centerline, and
every rib body is clipped to the wall cavity (outline inset by the wall
thickness) so ribs never overlap the walls; a rib fully clipped away raises.
Sketches: "02_rib_<NN>" + "02_ribs_clip".
"""
import json
import math
import os
import random
import re

import adsk.core
import adsk.fusion

import design_ops
import te_sign_v3_stack as stack
import te_sign_v3_outline as outline
import te_sign_v3_layers_common as common
import te_sign_v3  # GT_SEGMENTS_SVG + GT_BBOX_SVG (single source of truth)
import te_sign_v3_trace_graph as trace_graph  # canonical welded arrangement


class TeSignV3Ribs:
    def __init__(self, component: adsk.fusion.Component):
        self.component = component
        self.design_ops = design_ops.DesignOps(component)

    # Designer-tool export (tool -> JSON -> agent pipeline), relative to this file.
    RIB_JSON_RELPATH = os.path.join("..", "00_gt", "te_sign_v3_ribs_panels.json")

    @staticmethod
    def get_schema():
        return [
            {"label": "2x2 lumber on the back panel; selection from the designer JSON (00_gt), or explicit random fallback", "type": "header"},
            {"label": "Use designer JSON selection", "key": "use_rib_json", "type": "bool", "default": True},
            {"label": "Rib count (random mode)", "key": "rib_count", "type": "int", "default": 8, "min": 1, "max": 30, "step": 1},
            {"label": "Random seed (random mode)", "key": "rib_seed", "type": "int", "default": 42, "min": 1, "max": 99999, "step": 1},
        ]

    @staticmethod
    def get_param_keys():
        return [p["key"] for p in TeSignV3Ribs.get_schema() if "key" in p]

    @classmethod
    def get_defaults(cls):
        return {p["key"]: p["default"] for p in cls.get_schema() if "key" in p}

    @staticmethod
    def _stick_corners_mm(a_mm, b_mm, half_width_mm):
        """Rectangle corners (mm) of a square-section stick along a->b (exact ends)."""
        ax, ay = a_mm
        bx, by = b_mm
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        if length <= 1e-9:
            return None
        nx, ny = -dy / length * half_width_mm, dx / length * half_width_mm
        return [(ax + nx, ay + ny), (bx + nx, by + ny), (bx - nx, by - ny), (ax - nx, ay - ny)]

    @classmethod
    def _rib_json_path(cls):
        return os.path.normpath(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), cls.RIB_JSON_RELPATH))

    @classmethod
    def load_json_selection(cls, segment_count):
        """Load + validate the designer-tool rib selection. Returns sorted
        0-based segment indices. Every failure raises — NO silent fallback."""
        path = cls._rib_json_path()
        if not os.path.isfile(path):
            raise ValueError(
                f"Rib selection JSON not found: {path} — export it from the "
                f"designer tool or set use_rib_json=false for random mode")
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            raise ValueError(f"Rib selection JSON unparseable: {path}: {e}")

        design_name = data.get("design")
        if design_name not in ("te_sign", "te_sign_v3"):
            raise ValueError(
                f"Rib selection JSON {path} is for design '{design_name}', expected 'te_sign'")
        rib_ids = data.get("ribs")
        if not isinstance(rib_ids, list) or not rib_ids:
            raise ValueError(f"Rib selection JSON {path} has no 'ribs' list (or it is empty)")

        indices = []
        for rid in rib_ids:
            m = re.fullmatch(r"S(\d{2,})", str(rid))
            if not m:
                raise ValueError(
                    f"Rib selection JSON {path}: unknown rib id {rid!r} (expected 'S##')")
            n = int(m.group(1))  # 1-based index into GT_SEGMENTS_SVG
            if not (1 <= n <= segment_count):
                raise ValueError(
                    f"Rib selection JSON {path}: rib id {rid!r} out of range "
                    f"(1..{segment_count})")
            indices.append(n - 1)
        if len(set(indices)) != len(indices):
            dupes = sorted({f"S{i + 1:02d}" for i in indices if indices.count(i) > 1})
            raise ValueError(f"Rib selection JSON {path}: duplicate rib ids {dupes}")
        return sorted(indices)

    def build(self, width_mm, height_mm, **kwargs):
        use_rib_json = bool(kwargs.get("use_rib_json", True))
        rib_count = int(kwargs.get("rib_count", 8))
        rib_seed = int(kwargs.get("rib_seed", 42))

        polygon = outline.outline_polygon_mm(width_mm, height_mm)

        x0, y0, x1, y1 = te_sign_v3.GT_BBOX_SVG
        sx = width_mm / (x1 - x0)
        sy = height_mm / (y1 - y0)

        def to_mm(pt):
            return ((pt[0] - x0) * sx, (y1 - pt[1]) * sy)

        seg_mm = [(to_mm(a), to_mm(b)) for a, b in te_sign_v3.GT_SEGMENTS_SVG]

        if use_rib_json:
            # DECIDED pipeline: the exported selection is authoritative.
            # No outline-hugging exclusion — the wall clip handles overlap.
            chosen = self.load_json_selection(len(seg_mm))
        else:
            # Explicit random fallback (seeded sparse subset).
            if rib_count < 1:
                raise ValueError(f"rib_count must be >= 1, got {rib_count}")
            # Candidate pool: exclude outline-following segments (both endpoints
            # AND the midpoint hug the boundary) — the wall already covers those.
            edge_tol_mm = stack.RIB_STOCK_MM  # 38.1 mm "hugs the boundary" threshold
            candidates = []
            for i, (a, b) in enumerate(seg_mm):
                mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
                hugs = all(
                    outline.min_distance_to_boundary(pt, polygon) <= edge_tol_mm
                    for pt in (a, mid, b)
                )
                if not hugs:
                    candidates.append(i)
            if rib_count > len(candidates):
                raise ValueError(
                    f"rib_count {rib_count} exceeds the {len(candidates)} interior candidate segments")
            rng = random.Random(rib_seed)
            chosen = sorted(rng.sample(candidates, rib_count))

        rib_ids = [f"S{i + 1:02d}" for i in chosen]

        # --- CANONICAL welded arrangement: rib sticks are sourced
        # from the SAME welded trace as the holder + top design, so rib centerlines
        # share the EXACT welded node coordinates (rib ends meet holder strips / top
        # strokes cleanly). We select the arranged SUB-EDGES whose original id is a
        # chosen rib (0-based idx -> 1-based orig_id). A rib segment split at a
        # crossing/T yields multiple collinear sub-edges (same orig_id); each is
        # stroked as its own 2x2 stick piece (they abut end-to-end at the welded
        # node, forming the same physical rib as before but weld-aligned). The
        # rib_cut_list metadata (per S## length) is unaffected — it is designer
        # export data, not derived here.
        chosen_orig_ids = [i + 1 for i in chosen]
        selected_edges, selected_nodes = trace_graph.select_arranged_edges(
            te_sign_v3.GT_SEGMENTS_SVG, chosen_orig_ids, trace_graph.WELD_TOL_SVG)
        shared_node_count = sum(1 for nd in selected_nodes if nd["degree"] >= 2)

        z0 = stack.RIBS_Z0_MM
        half_w = stack.RIB_STOCK_MM / 2.0
        plane = common.create_plane_at_z(self.component, "02_ribs", z0)

        rib_bodies = []
        # Per-orig-id sub-edge counter so split ribs get distinct body names.
        sub_index = {}
        for (a_svg, b_svg, oid) in selected_edges:
            a_mm, b_mm = to_mm(a_svg), to_mm(b_svg)
            corners = self._stick_corners_mm(a_mm, b_mm, half_w)
            if corners is None:
                raise ValueError(f"Rib segment S{oid:02d} sub-edge is degenerate")
            k = sub_index.get(oid, 0)
            sub_index[oid] = k + 1
            suffix = "" if k == 0 else f"_{k + 1}"
            tag = f"S{oid:02d}{suffix}"
            sketch = common.create_sketch_on_plane(self.component, plane, f"02_rib_{tag}")
            sketch.isComputeDeferred = True
            common.draw_polygon_mm(sketch, corners, z0)
            sketch.isComputeDeferred = False
            profile = common.single_profile(sketch, f" (rib {tag})")
            feat = self.design_ops.extrude_mm(profile, stack.RIB_STOCK_MM, name=f"02_rib_{tag}_extrude")
            rib_bodies.append((common.body_of(feat, f"rib_{tag}"), tag))

        # Clip each rib to the wall cavity: outline inset by the wall thickness.
        # (Ribs stay individual bodies — they are separate 2x2 sticks; Fusion
        # combine cannot merge disjoint solids into one body anyway.)
        interior = outline.interior_point_mm(polygon, clearance_mm=2.0 * stack.OUTER_WALL_THICKNESS_MM)
        clip_sketch = common.create_sketch_on_plane(self.component, plane, "02_ribs_clip")
        clip_sketch.isComputeDeferred = True
        loop_curves = common.draw_polygon_mm(clip_sketch, polygon, z0)
        clip_sketch.isComputeDeferred = False
        common.offset_loop_inward(clip_sketch, loop_curves, interior, z0, stack.OUTER_WALL_THICKNESS_MM)
        inner_profiles = [clip_sketch.profiles.item(i) for i in range(clip_sketch.profiles.count)
                          if clip_sketch.profiles.item(i).profileLoops.count == 1]
        if len(inner_profiles) != 1:
            raise RuntimeError(
                f"Expected exactly 1 single-loop cavity profile in 02_ribs_clip, found {len(inner_profiles)}")
        clip_feat = self.design_ops.extrude_mm(inner_profiles[0], stack.RIB_STOCK_MM, name="02_ribs_clip_extrude")
        clip_body = common.body_of(clip_feat, "ribs_clip")

        combines = self.component.features.combineFeatures
        for i, (rb, tag) in enumerate(rib_bodies):
            tools = adsk.core.ObjectCollection.create()
            tools.add(clip_body)
            cin = combines.createInput(rb, tools)
            cin.operation = adsk.fusion.FeatureOperations.IntersectFeatureOperation
            cin.isKeepToolBodies = (i < len(rib_bodies) - 1)  # last intersect consumes the clip
            cin.isNewComponent = False
            try:
                combines.add(cin)
            except Exception as e:
                raise RuntimeError(
                    f"Rib {tag} clip failed (segment likely lies entirely "
                    f"outside the wall cavity): {e}")

        # A rib fully clipped away must raise, not vanish silently.
        for body, tag in rib_bodies:
            if not body.isValid or not body.isSolid or body.volume <= 0.0:
                raise RuntimeError(
                    f"Rib {tag} degenerate after wall-cavity clip "
                    f"(fully clipped away / non-solid)")
            body.name = f"rib_{tag}"

        return {
            "bodies": [b for b, _tag in rib_bodies],
            "rib_ids": rib_ids,
            "rib_body_tags": [tag for _b, tag in rib_bodies],
            "selected_edge_count": len(selected_edges),
            "shared_node_count": shared_node_count,
            "welded": True,
            "z0_mm": stack.RIBS_Z0_MM,
            "z1_mm": stack.RIBS_Z1_MM,
        }
