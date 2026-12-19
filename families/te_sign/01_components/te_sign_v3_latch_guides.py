"""
TE Sign - card 06: Latch Guides (phase 2).

The polycarb + opaque-top sandwich is fastened to the outer walls with strong
draw latches on the SIDE of the sign (DECIDED). This card
marks WHERE: `latch_count` (default 8) positions evenly spaced by arc length
around the outline perimeter, each a small guide block on the wall's outer
face straddling the wall-top / sandwich joint (latch body on the wall, catch
on the top stack).

Guides are MARKERS, not printable/cuttable parts — individual bodies
"latch_guide_<NN>" spanning z from 60 mm below the wall top to the top of the
opaque layer, sticking 15 mm out from the wall so they read clearly in renders
and the exploded view.
"""
import math

import adsk.core
import adsk.fusion

import design_ops
import te_sign_v3_stack as stack
import te_sign_v3_outline as outline
import te_sign_v3_layers_common as common

GUIDE_WIDTH_MM = 50.0    # along the wall
GUIDE_DEPTH_MM = 15.0    # sticking out from the wall face
GUIDE_OVERLAP_MM = 2.0   # into the wall so the marker visually attaches
GUIDE_DROP_MM = 60.0     # below the wall top


class TeSignV3LatchGuides:
    def __init__(self, component: adsk.fusion.Component):
        self.component = component
        self.design_ops = design_ops.DesignOps(component)

    @staticmethod
    def get_schema():
        return [
            {"label": "Side latch positions (markers only): strong latches clamp the polycarb + opaque top to the walls", "type": "header"},
            {"label": "Latch count", "key": "latch_count", "type": "int", "default": 8, "min": 2, "max": 24, "step": 1},
        ]

    @staticmethod
    def get_param_keys():
        return [p["key"] for p in TeSignV3LatchGuides.get_schema() if "key" in p]

    @classmethod
    def get_defaults(cls):
        return {p["key"]: p["default"] for p in cls.get_schema() if "key" in p}

    @staticmethod
    def _perimeter_points(polygon, count):
        """`count` (point, unit_dir) samples evenly spaced by arc length,
        offset half a spacing so no sample lands exactly on the start vertex."""
        n = len(polygon)
        edge_lens = []
        for i in range(n):
            a, b = polygon[i], polygon[(i + 1) % n]
            edge_lens.append(math.hypot(b[0] - a[0], b[1] - a[1]))
        total = sum(edge_lens)
        samples = []
        for k in range(count):
            target = (k + 0.5) * total / count
            acc = 0.0
            for i in range(n):
                if acc + edge_lens[i] >= target:
                    a, b = polygon[i], polygon[(i + 1) % n]
                    t = (target - acc) / edge_lens[i]
                    px, py = a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])
                    ux, uy = (b[0] - a[0]) / edge_lens[i], (b[1] - a[1]) / edge_lens[i]
                    samples.append(((px, py), (ux, uy)))
                    break
                acc += edge_lens[i]
        if len(samples) != count:
            raise RuntimeError(f"Latch sampling produced {len(samples)} of {count} positions")
        return samples

    def build(self, width_mm, height_mm, z_top1_mm=None, **kwargs):
        latch_count = int(kwargs.get("latch_count", 8))
        if latch_count < 2:
            raise ValueError(f"latch_count must be >= 2, got {latch_count}")

        # v3 layered wall (BUILD CONTRACT): the wall top (guide anchor) is
        # n-dependent. Migrated off the RETIRED fixed OUTER_WALL_Z1_MM constant to
        # flush_top_z_mm(n). n = wall_layer_count from kwargs (default from stack).
        wall_layer_count = kwargs.get(
            "wall_layer_count", stack.WALL_LAYER_COUNT_DEFAULT)
        flush_z = stack.flush_top_z_mm(wall_layer_count)

        polygon = outline.outline_polygon_mm(width_mm, height_mm)  # CCW
        samples = self._perimeter_points(polygon, latch_count)

        # Top-of-latch z: the model passes the live sandwich top (z_top1_mm ==
        # top-design front face). When called in isolation, default it so it TRACKS
        # flush_top_z_mm(n) + the top-design thickness (n-parameterized, no fixed
        # plane). The guide starts GUIDE_DROP_MM below the flush wall top.
        if z_top1_mm is None:
            z_top1_mm = stack.top_design_z1_mm(
                thickness_mm=kwargs.get("top_design_thickness_mm"),
                n=wall_layer_count)
        z0 = flush_z - GUIDE_DROP_MM
        height_mm_guide = float(z_top1_mm) - z0
        if height_mm_guide <= 0:
            raise ValueError(f"Latch guide span is non-positive (z_top1={z_top1_mm}, z0={z0})")

        plane = common.create_plane_at_z(self.component, "06_latch_guides", z0)
        half_w = GUIDE_WIDTH_MM / 2.0

        bodies = []
        for k, ((px, py), (ux, uy)) in enumerate(samples):
            # CCW polygon: interior is left of travel, outward normal is right.
            nx, ny = uy, -ux
            corners = [
                (px - ux * half_w - nx * GUIDE_OVERLAP_MM, py - uy * half_w - ny * GUIDE_OVERLAP_MM),
                (px + ux * half_w - nx * GUIDE_OVERLAP_MM, py + uy * half_w - ny * GUIDE_OVERLAP_MM),
                (px + ux * half_w + nx * GUIDE_DEPTH_MM, py + uy * half_w + ny * GUIDE_DEPTH_MM),
                (px - ux * half_w + nx * GUIDE_DEPTH_MM, py - uy * half_w + ny * GUIDE_DEPTH_MM),
            ]
            sketch = common.create_sketch_on_plane(self.component, plane, f"06_latch_{k + 1:02d}")
            sketch.isComputeDeferred = True
            common.draw_polygon_mm(sketch, corners, z0)
            sketch.isComputeDeferred = False
            profile = common.single_profile(sketch, f" (latch guide {k + 1})")
            feat = self.design_ops.extrude_mm(profile, height_mm_guide, name=f"06_latch_{k + 1:02d}_extrude")
            bodies.append(common.body_of(feat, f"latch_guide_{k + 1:02d}"))

        # Guides stay individual bodies (disjoint markers around the perimeter).
        return {
            "bodies": bodies,
            "count": latch_count,
            "z0_mm": z0,
            "z1_mm": float(z_top1_mm),
        }
