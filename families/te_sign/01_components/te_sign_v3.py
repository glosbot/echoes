"""
TE Sign — the TE iceberg sign as a full-scale Fusion design (LED fixture).
Phase 1: 2D centerline map for CNC cut and review.

Ground truth lives in 00_gt/:
  - te_logo.svg                 source artwork (viewBox 0 0 762 999, stroke centerlines)
  - te_sign_v3_gt_measurements.svg field sizing drawing: width 6'-9 3/4", height 8'-8"

Phase 1 draws ONLY sketch geometry (no solids):
  1. "TE_Sign_v3"        — the 73 centerline segments, scaled so the artwork bounding
     box matches the ground-truth width/height. Bottom-left of the sign sits at the
     sketch origin, Y up (SVG Y is flipped).
  2. "TE_Sign_GT_Map" — optional annotation sketch: construction bounding box,
     driven width/height dimensions, and a GT title block. Kept separate so the
     sign sketch stays clean for DXF/CAM export.
"""

import adsk.core
import adsk.fusion
import math
from fractions import Fraction

MM_PER_IN = 25.4

# Parsed from 00_gt/te_logo.svg (M/L/Z stroke centerlines), deduplicated.
# Coordinates are in SVG user units, Y down.
GT_SEGMENTS_SVG = [
    ((253.998, 738.0), (305.498, 812.5)), ((253.998, 738.0), (408.231, 533.479)), ((253.998, 738.0), (242.398, 622.0)),
    ((253.998, 738.0), (305.498, 761.375)), ((512.998, 705.0), (596.998, 622.0)), ((596.998, 622.0), (652.498, 580.0)),
    ((652.498, 580.0), (652.498, 513.0)), ((652.498, 513.0), (757.502, 330.5)), ((757.502, 330.5), (634.998, 277.0)),
    ((634.998, 277.0), (607.498, 215.0)), ((607.498, 215.0), (550.73, 225.983)), ((550.73, 225.983), (534.96, 188.253)),
    ((534.96, 188.253), (495.429, 145.751)), ((495.429, 145.751), (445.855, 168.876)), ((445.855, 168.876), (390.766, 145.751)),
    ((390.766, 145.751), (376.48, 157.136)), ((376.48, 157.136), (356.998, 91.0)), ((356.998, 91.0), (329.998, 65.0)),
    ((329.998, 65.0), (310.998, 47.0)), ((310.998, 47.0), (242.398, 171.846)), ((242.398, 171.846), (209.159, 197.871)),
    ((209.159, 197.871), (153.498, 237.0)), ((153.498, 237.0), (91.5, 277.0)), ((91.5, 277.0), (19.0, 330.5)),
    ((19.0, 330.5), (133.0, 455.5)), ((133.0, 455.5), (156.498, 580.0)), ((512.998, 705.0), (408.231, 533.479)),
    ((512.998, 705.0), (459.998, 831.5)), ((408.231, 533.479), (459.998, 831.5)), ((408.231, 533.479), (242.398, 622.0)),
    ((408.231, 533.479), (296.5, 442.0)), ((296.5, 442.0), (156.498, 580.0)), ((156.498, 580.0), (242.398, 622.0)),
    ((305.498, 812.5), (368.998, 992.0)), ((305.498, 812.5), (305.498, 761.375)), ((459.998, 831.5), (368.998, 992.0)),
    ((459.998, 831.5), (368.998, 744.0)), ((368.998, 744.0), (368.998, 992.0)), ((305.498, 761.375), (439.501, 713.5)),
    ((446.499, 384.0), (275.5, 110.0)), ((446.499, 384.0), (166.5, 228.5)), ((166.5, 228.5), (257.0, 330.0)),
    ((257.0, 330.0), (446.499, 384.0)), ((446.499, 384.0), (407.499, 532.981)), ((407.499, 532.981), (541.499, 532.981)),
    ((446.499, 384.0), (541.499, 532.981)), ((446.499, 384.0), (414.0, 237.0)), ((446.499, 384.0), (511.23, 298.981)),
    ((446.499, 384.0), (297.461, 443.0)), ((356.0, 91.5), (320.434, 182.0)), ((541.499, 532.981), (756.498, 330.0)),
    ((541.499, 532.981), (652.499, 513.0)), ((541.499, 532.981), (596.499, 623.5)), ((541.499, 532.981), (491.5, 330.0)),
    ((491.5, 330.0), (756.498, 330.0)), ((756.498, 330.0), (511.23, 298.981)), ((756.498, 330.0), (606.999, 283.0)),
    ((377.0, 156.5), (385.463, 291.379)), ((606.999, 216.5), (606.999, 283.0)), ((414.0, 237.0), (511.23, 298.981)),
    ((414.0, 237.0), (526.715, 189.0)), ((526.715, 189.0), (446.499, 169.771)), ((446.499, 169.771), (385.463, 291.379)),
    ((511.23, 298.981), (606.999, 283.0)), ((511.23, 298.981), (551.499, 225.5)), ((385.463, 291.379), (275.5, 289.034)),
    ((385.463, 291.379), (209.0, 197.5)), ((242.5, 171.0), (296.777, 243.75)), ((132.0, 453.5), (296.5, 440.499)),
    ((296.5, 440.499), (256.5, 331.999)), ((256.5, 331.999), (132.0, 453.5)), ((132.0, 453.5), (87.5, 281.0)),
    ((132.0, 453.5), (167.0, 229.5)),
]

# Artwork extents in SVG units (min x, min y, max x, max y). The GT field
# measurements bound these extents, not the SVG viewBox.
GT_BBOX_SVG = (19.0, 47.0, 757.502, 992.0)


def format_feet_inches(feet, inches):
    """6, 9.75 -> 6'-9 3/4\" (nearest 1/32 for the fractional part)."""
    whole = int(inches)
    frac = Fraction(round((inches - whole) * 32), 32)
    if frac == 1:
        whole += 1
        frac = Fraction(0)
    if frac:
        inch_txt = f"{whole} {frac.numerator}/{frac.denominator}" if whole else f"{frac.numerator}/{frac.denominator}"
    else:
        inch_txt = f"{whole}"
    return f"{feet}'-{inch_txt}\""


class TeSignV3:
    def __init__(self, component: adsk.fusion.Component):
        self.component = component

    @staticmethod
    def get_schema():
        # NOTE: GT size (width/height) lives in the model's "Global Config" card
        # (it drives every layer, not just the map). This card is map-only.
        return [
            {"label": "Map Annotations", "type": "header"},
            {"label": "GT Dimensions + Title Block", "key": "enable_gt_annotations", "type": "bool", "default": True},
            {"label": "Build Book Layer (IDs, dims, sheet)", "key": "enable_build_book", "type": "bool", "default": False},
        ]

    @staticmethod
    def get_param_keys():
        return [p["key"] for p in TeSignV3.get_schema() if "key" in p]

    def build(self, width_mm=None, height_mm=None, **kwargs):
        """Build the sign centerline map (and optional GT annotations). Returns a
        result dict. The model passes width_mm/height_mm (from Global Config); if
        omitted (standalone use), they are computed from feet/inches kwargs so the
        component still works on its own."""
        enable_gt_annotations = bool(kwargs.get("enable_gt_annotations", True))
        enable_build_book = bool(kwargs.get("enable_build_book", False))

        if width_mm is None or height_mm is None:
            width_feet = int(kwargs.get("width_feet", 6))
            width_inches = float(kwargs.get("width_inches", 9.75))
            height_feet = int(kwargs.get("height_feet", 8))
            height_inches = float(kwargs.get("height_inches", 8.0))
            if not (0.0 <= width_inches < 12.0) or not (0.0 <= height_inches < 12.0):
                raise ValueError(f"Inches must be in [0, 12): got width={width_inches}, height={height_inches}")
            width_mm = (width_feet * 12 + width_inches) * MM_PER_IN
            height_mm = (height_feet * 12 + height_inches) * MM_PER_IN
        if width_mm <= 0 or height_mm <= 0:
            raise ValueError(f"Sign size must be positive: width={width_mm}mm, height={height_mm}mm")

        # Feet/inches for annotation display, derived from the final mm size
        # (works whether the size arrived as mm or as feet/inches).
        width_feet, width_inches = divmod(width_mm / MM_PER_IN, 12.0)
        height_feet, height_inches = divmod(height_mm / MM_PER_IN, 12.0)
        width_feet, height_feet = int(round(width_feet)), int(round(height_feet))

        x0, y0, x1, y1 = GT_BBOX_SVG
        sx = width_mm / (x1 - x0)   # mm per SVG unit
        sy = height_mm / (y1 - y0)  # mm per SVG unit

        def to_mm(pt):
            """SVG point -> (x, y) in mm: bottom-left at origin, Y flipped up."""
            return ((pt[0] - x0) * sx, (y1 - pt[1]) * sy)

        def to_cm(pt):
            """SVG point -> sketch point in cm."""
            x_mm, y_mm = to_mm(pt)
            return adsk.core.Point3D.create(x_mm / 10.0, y_mm / 10.0, 0)

        # --- 1. Sign centerline sketch ------------------------------------------
        sketches = self.component.sketches
        trace_sk = sketches.add(self.component.xYConstructionPlane)
        trace_sk.name = "TE_Sign_v3"
        trace_sk.isComputeDeferred = True
        lines = trace_sk.sketchCurves.sketchLines
        for a, b in GT_SEGMENTS_SVG:
            lines.addByTwoPoints(to_cm(a), to_cm(b))
        trace_sk.isComputeDeferred = False

        # --- 2. GT map annotation sketch ----------------------------------------
        map_sk = None
        if enable_gt_annotations:
            map_sk = sketches.add(self.component.xYConstructionPlane)
            map_sk.name = "TE_Sign_GT_Map"

            w_cm = width_mm / 10.0
            h_cm = height_mm / 10.0

            # Construction bounding box around the sign extents
            rect = map_sk.sketchCurves.sketchLines.addTwoPointRectangle(
                adsk.core.Point3D.create(0, 0, 0),
                adsk.core.Point3D.create(w_cm, h_cm, 0),
            )
            for i in range(rect.count):
                rect.item(i).isConstruction = True

            # Locate the bottom and left construction lines to hang dimensions on.
            # addTwoPointRectangle order: bottom, right, top, left.
            bottom = rect.item(0)
            left = rect.item(3)

            dims = map_sk.sketchDimensions
            offset_cm = 15.0  # 150 mm standoff for dimension lines
            width_dim = dims.addDistanceDimension(
                bottom.startSketchPoint, bottom.endSketchPoint,
                adsk.fusion.DimensionOrientations.HorizontalDimensionOrientation,
                adsk.core.Point3D.create(w_cm / 2.0, -offset_cm, 0),
            )
            height_dim = dims.addDistanceDimension(
                left.startSketchPoint, left.endSketchPoint,
                adsk.fusion.DimensionOrientations.VerticalDimensionOrientation,
                adsk.core.Point3D.create(-offset_cm, h_cm / 2.0, 0),
            )
            # Reference (driven) dimensions: this is a review map, the geometry
            # is the source of truth, the dimensions only report it.
            width_dim.isDriving = False
            height_dim.isDriving = False

            # GT title block below the width dimension. Skipped when the build
            # book layer is on — its title block supersedes this one.
            if not enable_build_book:
                title = (
                    "TE SIGN - GT MAP\n"
                    f"GT width  (L-R): {format_feet_inches(width_feet, width_inches)} = {width_mm:.2f} mm\n"
                    f"GT height (U-D): {format_feet_inches(height_feet, height_inches)} = {height_mm:.2f} mm\n"
                    f"Trace only ({len(GT_SEGMENTS_SVG)} centerline segments) - CNC cut / review map, no thickness"
                )
                texts = map_sk.sketchTexts
                text_input = texts.createInput2(title, 6.0)  # 60 mm tall characters
                text_input.setAsMultiLine(
                    adsk.core.Point3D.create(0, -offset_cm - 40.0, 0),
                    adsk.core.Point3D.create(w_cm, -offset_cm - 5.0, 0),
                    adsk.core.HorizontalAlignments.LeftHorizontalAlignment,
                    adsk.core.VerticalAlignments.TopVerticalAlignment,
                    0,
                )
                texts.add(text_input)

        # --- 3. Build book layer --------------------------------------------------
        # Total centerline length (segment lengths in scaled mm) — this is also
        # the LED channel length for later phases.
        total_len_mm = sum(
            math.hypot((b[0] - a[0]) * sx, (b[1] - a[1]) * sy) for a, b in GT_SEGMENTS_SVG
        )

        book_sk = None
        if enable_build_book:
            book_sk = self._add_build_book(
                to_mm, width_mm, height_mm,
                format_feet_inches(width_feet, width_inches),
                format_feet_inches(height_feet, height_inches),
                total_len_mm,
            )

        return {
            "trace_sketch": trace_sk,
            "map_sketch": map_sk,
            "book_sketch": book_sk,
            "width_mm": width_mm,
            "height_mm": height_mm,
            "total_length_mm": total_len_mm,
            "segment_count": len(GT_SEGMENTS_SVG),
        }

    def _add_build_book(self, to_mm, width_mm, height_mm, width_txt, height_txt, total_len_mm):
        """Build the "TE_Sign_Build_Book" annotation sketch: per-segment ID labels
        (S01..S73 in GT_SEGMENTS_SVG order == sketch line order == cut-list order),
        large drawn dimension callouts, sheet frame, scale bar, and title block.
        All coordinates in mm (converted to cm at the API boundary)."""
        sk = self.component.sketches.add(self.component.xYConstructionPlane)
        sk.name = "TE_Sign_Build_Book"
        sk.isComputeDeferred = True

        lines = sk.sketchCurves.sketchLines
        texts = sk.sketchTexts

        def P(x_mm, y_mm):
            return adsk.core.Point3D.create(x_mm / 10.0, y_mm / 10.0, 0)

        def add_line(x1, y1, x2, y2, construction=False):
            ln = lines.addByTwoPoints(P(x1, y1), P(x2, y2))
            ln.isConstruction = construction
            return ln

        def add_text(txt, x_mm, y_mm, w_mm, h_mm, char_mm,
                     halign=adsk.core.HorizontalAlignments.CenterHorizontalAlignment,
                     valign=adsk.core.VerticalAlignments.MiddleVerticalAlignment):
            """Text in a box with corner (x,y) and size (w,h), char height char_mm."""
            ti = texts.createInput2(txt, char_mm / 10.0)
            ti.setAsMultiLine(P(x_mm, y_mm), P(x_mm + w_mm, y_mm + h_mm), halign, valign, 0)
            return texts.add(ti)

        # --- Segment ID labels at offset midpoints --------------------------------
        label_h = 30.0   # character height, mm
        label_off = 26.0 # perpendicular standoff from the segment midpoint, mm
        positions = []
        for idx, (a, b) in enumerate(GT_SEGMENTS_SVG, start=1):
            ax, ay = to_mm(a)
            bx, by = to_mm(b)
            mx, my = (ax + bx) / 2.0, (ay + by) / 2.0
            dx, dy = bx - ax, by - ay
            seg_len = math.hypot(dx, dy)
            if seg_len < 1e-9:
                raise ValueError(f"Segment S{idx:02d} has zero length")
            nx, ny = -dy / seg_len, dx / seg_len  # left-hand normal
            positions.append([mx + nx * label_off, my + ny * label_off])

        # Deterministic collision resolution: push overlapping labels apart
        # along the dominant separation axis until no label footprint overlaps.
        foot_w, foot_h = 110.0, 48.0  # label footprint incl. breathing room, mm
        for _ in range(200):
            moved = False
            for i in range(len(positions)):
                for j in range(i + 1, len(positions)):
                    dx = positions[j][0] - positions[i][0]
                    dy = positions[j][1] - positions[i][1]
                    if abs(dx) < foot_w and abs(dy) < foot_h:
                        push = 7.0
                        if dx == 0.0 and dy == 0.0:
                            dy = 1.0  # exact-overlap tiebreak
                        if abs(dx) / foot_w >= abs(dy) / foot_h:
                            s = 1.0 if dx >= 0 else -1.0
                            positions[i][0] -= s * push
                            positions[j][0] += s * push
                        else:
                            s = 1.0 if dy >= 0 else -1.0
                            positions[i][1] -= s * push
                            positions[j][1] += s * push
                        moved = True
            if not moved:
                break

        for idx, (cx, cy) in enumerate(positions, start=1):
            add_text(f"S{idx:02d}", cx - 50.0, cy - 20.0, 100.0, 40.0, label_h)

        # --- Drawn dimension callouts (large, render-legible) ---------------------
        dim_off = 180.0   # dimension line standoff from the sign extents
        arrow = 35.0      # arrowhead size
        dim_char = 45.0   # dimension text height

        def arrowhead(x, y, direction_x, direction_y):
            """Two short strokes forming an arrowhead at (x, y) pointing (dx, dy)."""
            ux, uy = direction_x, direction_y
            px, py = -uy, ux  # perpendicular
            add_line(x, y, x - ux * arrow + px * arrow * 0.4, y - uy * arrow + py * arrow * 0.4)
            add_line(x, y, x - ux * arrow - px * arrow * 0.4, y - uy * arrow - py * arrow * 0.4)

        # Width dimension below the sign
        yd = -dim_off
        add_line(0, -25.0, 0, yd - 25.0)                    # witness left
        add_line(width_mm, -25.0, width_mm, yd - 25.0)      # witness right
        add_line(0, yd, width_mm, yd)                       # dimension line
        arrowhead(0, yd, -1, 0)
        arrowhead(width_mm, yd, 1, 0)
        add_text(f"{width_mm:.2f} mm  ({width_txt})", width_mm / 2.0 - 500.0, yd + 15.0, 1000.0, 60.0, dim_char)

        # Height dimension left of the sign
        xd = -dim_off
        add_line(-25.0, 0, xd - 25.0, 0)                    # witness bottom
        add_line(-25.0, height_mm, xd - 25.0, height_mm)    # witness top
        add_line(xd, 0, xd, height_mm)                      # dimension line
        arrowhead(xd, 0, 0, -1)
        arrowhead(xd, height_mm, 0, 1)
        add_text(f"{height_mm:.2f} mm\n({height_txt})", xd - 620.0, height_mm / 2.0 - 70.0, 580.0, 140.0, dim_char,
                 halign=adsk.core.HorizontalAlignments.RightHorizontalAlignment)

        # --- Scale bar (bottom-left free area) -------------------------------------
        sb_y = -430.0
        add_line(0, sb_y, 500.0, sb_y)
        for tick_x in (0.0, 100.0, 200.0, 300.0, 400.0, 500.0):
            add_line(tick_x, sb_y, tick_x, sb_y + 25.0)
        add_text("0", -30.0, sb_y - 70.0, 60.0, 50.0, 35.0)
        add_text("500 mm", 380.0, sb_y - 70.0, 260.0, 50.0, 35.0)
        add_text("SCALE 1:1 (FULL SIZE)", 0.0, sb_y + 40.0, 700.0, 60.0, 40.0,
                 halign=adsk.core.HorizontalAlignments.LeftHorizontalAlignment)

        # --- Title block (bottom-right) --------------------------------------------
        tb_w, tb_h = 1800.0, 640.0
        tb_x1 = width_mm + 330.0          # right edge, inset from the sheet frame
        tb_x0 = tb_x1 - tb_w
        tb_y1, tb_y0 = -280.0, -280.0 - tb_h
        add_line(tb_x0, tb_y0, tb_x1, tb_y0)
        add_line(tb_x1, tb_y0, tb_x1, tb_y1)
        add_line(tb_x1, tb_y1, tb_x0, tb_y1)
        add_line(tb_x0, tb_y1, tb_x0, tb_y0)
        title = (
            "TE SIGN - BUILD BOOK (CNC CUT MAP)\n"
            f"GT width  (L-R): {width_txt} = {width_mm:.2f} mm\n"
            f"GT height (U-D): {height_txt} = {height_mm:.2f} mm\n"
            f"Segments: {len(GT_SEGMENTS_SVG)}  |  centerline {total_len_mm / 1000.0:.2f} m\n"
            "Total centerline = LED channel length\n"
            "IDs S01..S73 match the cut list\n"
            "Cut list: out/te_sign_v3_cut_list.csv\n"
            "Centerline map - no thickness"
        )
        add_text(title, tb_x0 + 40.0, tb_y0 + 20.0, tb_w - 80.0, tb_h - 40.0, 42.0,
                 halign=adsk.core.HorizontalAlignments.LeftHorizontalAlignment,
                 valign=adsk.core.VerticalAlignments.TopVerticalAlignment)

        # --- Sheet frame ------------------------------------------------------------
        fx0, fy0 = -860.0, -1000.0
        fx1, fy1 = width_mm + 380.0, height_mm + 150.0
        add_line(fx0, fy0, fx1, fy0)
        add_line(fx1, fy0, fx1, fy1)
        add_line(fx1, fy1, fx0, fy1)
        add_line(fx0, fy1, fx0, fy0)

        sk.isComputeDeferred = False
        return sk
