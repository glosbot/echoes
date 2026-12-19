"""
ConstraintOps - Clean interface for Fusion 360 sketch constraints.
"""

import math

import adsk.core
import adsk.fusion


class ConstraintOps:
    """Helper class for sketch constraints and dimensions."""
    
    def __init__(self, sketch: adsk.fusion.Sketch):
        """
        Initialize with a target sketch.
        
        Args:
            sketch: The Fusion sketch to add constraints to.
        """
        self.sketch = sketch
        self.constraints = sketch.geometricConstraints
        self.dimensions = sketch.sketchDimensions
    
    # =========================================================================
    # Geometric Constraints
    # =========================================================================
    
    def coincident(self, point1, point2):
        """Make two points coincident."""
        return self.constraints.addCoincident(point1, point2)
    
    def concentric(self, curve1, curve2):
        """Make two curves (circles/arcs) concentric."""
        return self.constraints.addConcentric(curve1, curve2)
    
    def parallel(self, line1, line2):
        """Make two lines parallel."""
        return self.constraints.addParallel(line1, line2)
    
    def perpendicular(self, line1, line2):
        """Make two lines perpendicular."""
        return self.constraints.addPerpendicular(line1, line2)
    
    def horizontal(self, line):
        """Make a line horizontal."""
        return self.constraints.addHorizontal(line)
    
    def vertical(self, line):
        """Make a line vertical."""
        return self.constraints.addVertical(line)
    
    def tangent(self, curve1, curve2):
        """Make two curves tangent."""
        return self.constraints.addTangent(curve1, curve2)
    
    def equal(self, curve1, curve2):
        """Make two curves equal (same length/radius)."""
        return self.constraints.addEqual(curve1, curve2)
    
    def midpoint(self, point, line):
        """Constrain a point to the midpoint of a line."""
        return self.constraints.addMidPoint(point, line)
    
    def symmetric(self, entity1, entity2, line):
        """Make two entities symmetric about a line."""
        return self.constraints.addSymmetry(entity1, entity2, line)
    
    def fix(self, entity):
        """Fix an entity in place."""
        return self.constraints.addFix(entity)
    
    # =========================================================================
    # Dimensional Constraints
    # =========================================================================
    
    def dimension_line(self, line, value: float, text_point=None):
        """
        Add a length dimension to a line.
        
        Args:
            line: The sketch line.
            value: Length in cm.
            text_point: Optional position for the dimension text.
        """
        if text_point is None:
            # Place text near midpoint
            mp = line.geometry.startPoint
            text_point = adsk.core.Point3D.create(mp.x + 0.5, mp.y + 0.5, 0)
        return self.dimensions.addDistanceDimension(
            line.startSketchPoint, line.endSketchPoint,
            adsk.fusion.DimensionOrientations.AlignedDimensionOrientation,
            text_point
        )
    
    def dimension_radius(self, circle, text_point=None):
        """Add a radius dimension to a circle or arc."""
        if text_point is None:
            cp = circle.centerSketchPoint.geometry
            text_point = adsk.core.Point3D.create(cp.x + circle.radius, cp.y, 0)
        return self.dimensions.addRadialDimension(circle, text_point)
    
    def dimension_diameter(self, circle, text_point=None):
        """Add a diameter dimension to a circle or arc."""
        if text_point is None:
            cp = circle.centerSketchPoint.geometry
            text_point = adsk.core.Point3D.create(cp.x + circle.radius * 1.5, cp.y, 0)
        return self.dimensions.addDiameterDimension(circle, text_point)
    
    def dimension_angle(self, line1, line2, text_point=None):
        """Add an angle dimension between two lines."""
        if text_point is None:
            text_point = adsk.core.Point3D.create(0, 0, 0)
        return self.dimensions.addAngularDimension(line1, line2, text_point)
    
    def dimension_offset(self, point1, point2, orientation, text_point=None):
        """
        Add an offset dimension between two points.
        
        Args:
            orientation: 'horizontal' or 'vertical'
        """
        if text_point is None:
            text_point = adsk.core.Point3D.create(0, 0, 0)
        
        if orientation == 'horizontal':
            orient = adsk.fusion.DimensionOrientations.HorizontalDimensionOrientation
        else:
            orient = adsk.fusion.DimensionOrientations.VerticalDimensionOrientation

        return self.dimensions.addDistanceDimension(point1, point2, orient, text_point)

    # =========================================================================
    # Parameter-driven constraints
    # =========================================================================
    # ADDITIVE ONLY: everything above is untouched, so the families that already
    # use ConstraintOps behave exactly as before. These helpers exist so a builder
    # can say "this distance IS `seat_z`" instead of baking a number into
    # the sketch - an edit of the user parameter then moves EVERY sketch that
    # quotes it, in every component of the document.

    def align_vertical_points(self, point1, point2):
        """Same sketch X for two points (Fusion's 'vertical' point alignment)."""
        return self.constraints.addVerticalPoints(point1, point2)

    def align_horizontal_points(self, point1, point2):
        """Same sketch Y for two points."""
        return self.constraints.addHorizontalPoints(point1, point2)

    def dimension_from_origin(self, point, orientation, expression, text_offset=0.3):
        """Distance dimension sketch-origin -> `point`, DRIVEN by `expression`.

        `orientation` is 'horizontal' (sketch X) or 'vertical' (sketch Y).
        The dimension is created at the geometry's current value and only then
        re-expressed, so a matching expression moves nothing.
        """
        g = point.geometry
        tp = adsk.core.Point3D.create(g.x * 0.5 + text_offset,
                                      g.y * 0.5 + text_offset, 0.0)
        dim = self.dimension_offset(self.sketch.originPoint, point, orientation, tp)
        return set_dimension_expression(dim, expression)

    def dimension_points(self, point1, point2, orientation, expression,
                         text_offset=0.3):
        """Distance dimension between two sketch points, driven by `expression`."""
        g1, g2 = point1.geometry, point2.geometry
        tp = adsk.core.Point3D.create(0.5 * (g1.x + g2.x) + text_offset,
                                      0.5 * (g1.y + g2.y) + text_offset, 0.0)
        dim = self.dimension_offset(point1, point2, orientation, tp)
        return set_dimension_expression(dim, expression)

    def dimension_length(self, line, expression, text_offset=0.3):
        """Aligned length dimension on a line, driven by `expression`."""
        a = line.startSketchPoint.geometry
        b = line.endSketchPoint.geometry
        tp = adsk.core.Point3D.create(0.5 * (a.x + b.x) + text_offset,
                                      0.5 * (a.y + b.y) + text_offset, 0.0)
        dim = self.dimensions.addDistanceDimension(
            line.startSketchPoint, line.endSketchPoint,
            adsk.fusion.DimensionOrientations.AlignedDimensionOrientation, tp)
        return set_dimension_expression(dim, expression)

    def dimension_radius_expr(self, arc_or_circle, expression, text_offset=0.3):
        """Radial dimension on an arc/circle, driven by `expression`."""
        cp = arc_or_circle.centerSketchPoint.geometry
        tp = adsk.core.Point3D.create(cp.x + text_offset, cp.y + text_offset, 0.0)
        dim = self.dimensions.addRadialDimension(arc_or_circle, tp)
        return set_dimension_expression(dim, expression)

    def is_fully_constrained(self):
        return bool(self.sketch.isFullyConstrained)


# =============================================================================
# Module-level helpers (no sketch needed)
# =============================================================================

def set_dimension_expression(dimension, expression):
    """Point a sketch dimension at a parameter EXPRESSION. Fails loudly."""
    param = dimension.parameter
    if param is None:
        raise RuntimeError("set_dimension_expression: dimension '%s' has no "
                           "parameter (is the design parametric?)" % dimension.objectType)
    param.expression = expression
    if not dimension.isDriving:
        raise RuntimeError("set_dimension_expression: '%s' is a driven (reference) "
                           "dimension - it cannot drive the sketch" % expression)
    return dimension


def value_by_expression(expression):
    """`adsk.core.ValueInput` for a feature extent / offset given as an expression."""
    return adsk.core.ValueInput.createByString(expression)


def ensure_user_parameter(design, name, expression, unit="mm", comment=""):
    """Create-or-update ONE design-wide user parameter. Idempotent.

    Idempotent on purpose: a palette Generate re-runs this for every parameter, so
    a second build must not raise on "already exists" and must not leave a stale
    expression behind. NOTE the consequence: re-running Generate
    REWRITES an expression a user edited inside Fusion.
    """
    if design is None:
        raise ValueError("ensure_user_parameter: no design")
    if design.designType != adsk.fusion.DesignTypes.ParametricDesignType:
        raise RuntimeError(
            "ensure_user_parameter: the design is in DIRECT modelling mode; user "
            "parameters and driving dimensions need parametric mode")
    params = design.userParameters
    existing = params.itemByName(name)
    if existing is not None:
        if existing.expression != expression:
            existing.expression = expression
        if comment and existing.comment != comment:
            existing.comment = comment
        return existing
    created = params.add(name, adsk.core.ValueInput.createByString(expression),
                         unit, comment)
    if created is None:
        raise RuntimeError("ensure_user_parameter: Fusion refused parameter "
                           "'%s' = '%s' (%s)" % (name, expression, unit))
    return created


def write_user_parameters(design, rows):
    """Write an ORDERED list of `(name, expression, unit, comment)` rows.

    Order matters: a derived row may only quote names written before it, so the
    caller's ordering is the dependency order. Returns {name: value_in_unit}.
    """
    out = {}
    for row in rows:
        name, expression = row[0], row[1]
        unit = row[2] if len(row) > 2 else "mm"
        comment = row[3] if len(row) > 3 else ""
        p = ensure_user_parameter(design, name, expression, unit, comment)
        # `Parameter.value` is in INTERNAL units - cm for a length, RADIANS for an
        # angle. Convert back to the unit the parameter was declared in so the
        # caller can compare it with the millimetre numbers it asked for.
        if unit in ("deg", "degree"):
            out[name] = math.degrees(p.value)
        elif unit in ("rad", ""):
            out[name] = p.value
        else:
            out[name] = design.unitsManager.convert(p.value, "cm", unit)
    return out


AXIS = "AXIS"


def constrain_revolved_section(sketch, segments, points, expressions,
                               who="constraint_ops", require_full=True):
    """Constrain a closed (R, Z) outline that will be revolved about the axis.

    `segments[i]` must START at `points[i]` (build the loop by chaining each new
    line onto the previous line's end point). `expressions[i]` is the
    `(r_expression, z_expression)` for that point, where `AXIS` means "this point
    lies on the revolve axis" (an alignment to the sketch origin, never a
    zero-length dimension) and `None` means "hold the value it has now with a
    plain millimetre dimension" - for coordinates that are not part of the
    interface contract.

    Axis-aligned segments get a horizontal/vertical constraint; every other
    segment is positioned purely by its two endpoints' dimensions. NOTHING is
    assumed about the sketch's (u, v) -> model mapping: which sketch axis carries
    the model radius is MEASURED off the converted geometry, because a guess there
    is the YZ-sketch axis-mapping pitfall in dimension form.
    """
    n = len(points)
    if len(segments) != n or len(expressions) != n:
        raise ValueError("%s: %d points, %d segments, %d expression rows - they "
                         "must describe the same loop"
                         % (who, n, len(segments), len(expressions)))
    ops = ConstraintOps(sketch)
    sp = [segments[i].startSketchPoint for i in range(n)]
    tol = 1e-7

    # which sketch axis carries the model RADIUS? measured, never assumed: find
    # the first segment whose two ends differ in R but share Z.
    radius_is_u = None
    for i in range(n):
        j = (i + 1) % n
        if abs(points[i][1] - points[j][1]) < tol and \
           abs(points[i][0] - points[j][0]) > tol:
            a, b = sp[i].geometry, sp[j].geometry
            radius_is_u = abs(b.x - a.x) > abs(b.y - a.y)
            break
    if radius_is_u is None:
        raise ValueError("%s: the section has no constant-Z run - the sketch's "
                         "axis mapping cannot be measured" % who)
    r_orient = "horizontal" if radius_is_u else "vertical"
    z_orient = "vertical" if radius_is_u else "horizontal"

    same_z = [abs(points[i][1] - points[(i + 1) % n][1]) < tol for i in range(n)]
    same_r = [abs(points[i][0] - points[(i + 1) % n][0]) < tol for i in range(n)]
    for i in range(n):
        if same_z[i] and same_r[i]:
            raise ValueError("%s: section segment %d is degenerate" % (who, i))
        if same_z[i]:
            (ops.horizontal if radius_is_u else ops.vertical)(segments[i])
        elif same_r[i]:
            (ops.vertical if radius_is_u else ops.horizontal)(segments[i])

    def _groups(same):
        parent = list(range(n))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i in range(n):
            if same[i]:
                a, b = find(i), find((i + 1) % n)
                if a != b:
                    parent[a] = b
        out = {}
        for i in range(n):
            out.setdefault(find(i), []).append(i)
        return list(out.values())

    applied = []
    for axis, same, slot, orient in (("R", same_r, 0, r_orient),
                                     ("Z", same_z, 1, z_orient)):
        for grp in _groups(same):
            exprs = {expressions[i][slot] for i in grp}
            if len(exprs) != 1:
                raise ValueError("%s: section points %s share a %s but were given "
                                 "different expressions %s"
                                 % (who, grp, axis, sorted(exprs, key=str)))
            expr = exprs.pop()
            i0 = grp[0]
            if expr == AXIS:
                if radius_is_u:
                    ops.align_vertical_points(sketch.originPoint, sp[i0])
                else:
                    ops.align_horizontal_points(sketch.originPoint, sp[i0])
                applied.append("%s[%d]=axis" % (axis, i0))
                continue
            if expr is None:
                expr = "%.6f mm" % points[i0][slot]
            ops.dimension_from_origin(sp[i0], orient, expr)
            applied.append("%s[%d]=%s" % (axis, i0, expr))

    full = bool(sketch.isFullyConstrained)
    if require_full and not full:
        raise ValueError(
            "%s: sketch '%s' is NOT fully constrained after %d constraints - an "
            "under-constrained section can drift when a parameter is edited"
            % (who, sketch.name, len(applied)))
    return {"fully_constrained": full,
            "radius_axis": "u" if radius_is_u else "v",
            "driven_by": applied}


def require_user_parameters(design, names, who="constraint_ops"):
    """Raise unless every name already exists - no silent fallback to a literal."""
    if design is None:
        raise ValueError("%s: no design" % who)
    missing = [n for n in names if design.userParameters.itemByName(n) is None]
    if missing:
        raise RuntimeError(
            "%s: the design is missing user parameters %s. The model writes the "
            "interface parameter set BEFORE any part builds - build through "
            "the family's model class, not the component class alone." % (who, missing))
    return True
