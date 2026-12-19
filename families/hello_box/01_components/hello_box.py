"""hello_box - a parametric box with an optional lid. All dimensions are millimetres.

The base is an open-top box whose floor and walls are `wall` thick. The lid is a flat
plate the size of the base footprint with a lip underneath that drops into the cavity
with `lid_clearance` of play on each side. The lid is built next to the base (not on it),
so both bodies print flat.
"""

import adsk.core
import adsk.fusion

import design_ops
import sketch_ops

#: Defaults. They MUST equal the schema defaults in 02_models/hello_box_model.py and the
#: table in intent.md (an offline test checks all three).
DEFAULTS = {
    "width": 60.0,
    "depth": 40.0,
    "height": 30.0,
    "wall": 2.0,
    "lid_enabled": True,
    "lid_clearance": 0.2,
}

#: Gap between the base and the lid footprints (mm), along +X.
LID_GAP_MM = 10.0
BASE_BODY_NAME = "hello_box_base"
LID_BODY_NAME = "hello_box_lid"


def lid_center_x(width):
    """X of the lid's centre, in mm, for a given base width."""
    return width + LID_GAP_MM


class HelloBox:
    def __init__(self, component, **kwargs):
        self.component = component
        for key, default in DEFAULTS.items():
            value = kwargs.get(key, default)
            setattr(self, key, bool(value) if isinstance(default, bool) else float(value))
        self._validate()

    def _validate(self):
        if self.wall * 2 >= min(self.width, self.depth):
            raise ValueError("wall (%.2f) leaves no cavity in a %.1f x %.1f footprint"
                             % (self.wall, self.width, self.depth))
        if self.wall >= self.height:
            raise ValueError("wall (%.2f) must be smaller than height (%.2f)" % (self.wall, self.height))
        if self.lid_clearance < 0 or 2 * self.lid_clearance >= min(self.width, self.depth) - 2 * self.wall:
            raise ValueError("lid_clearance %.2f does not fit the cavity" % self.lid_clearance)

    def build(self):
        """Create the bodies; returns {"base": BRepBody, "lid": BRepBody | None}."""
        sk = sketch_ops.SketchOps(self.component)
        dz = design_ops.DesignOps(self.component)

        sk.create_on_xy("base_outline")
        sk.rectangle_center_mm(0, 0, self.width, self.depth)
        base_feat = dz.extrude_mm(sk.get_profile(0), self.height, "base_block")
        base = base_feat.bodies.item(0)
        base.name = BASE_BODY_NAME

        sk.create_on_xy("cavity_outline", z_offset=self.wall)
        sk.rectangle_center_mm(0, 0, self.width - 2 * self.wall, self.depth - 2 * self.wall)
        # Cut one extra millimetre past the rim so the cut never ends coplanar with the top.
        dz.extrude_cut(sk.get_profile(0), (self.height - self.wall + 1.0) / 10.0, "base_cavity",
                       participant_bodies=[base])

        lid = None
        if self.lid_enabled:
            cx = lid_center_x(self.width)
            sk.create_on_xy("lid_plate_outline")
            sk.rectangle_center_mm(cx, 0, self.width, self.depth)
            lid_feat = dz.extrude_mm(sk.get_profile(0), self.wall, "lid_plate")
            lid = lid_feat.bodies.item(0)
            lid.name = LID_BODY_NAME

            sk.create_on_xy("lid_lip_outline", z_offset=self.wall)
            sk.rectangle_center_mm(cx, 0,
                                   self.width - 2 * self.wall - 2 * self.lid_clearance,
                                   self.depth - 2 * self.wall - 2 * self.lid_clearance)
            dz.extrude_join(sk.get_profile(0), self.wall / 10.0, "lid_lip")
        return {"base": base, "lid": lid}
