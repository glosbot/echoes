"""
TE Sign - shared adsk-side helpers for the phase-2 layer components.

Every layer draws its outline-derived geometry through these helpers so the
sketch-space conversion (modelToSketchSpace - never assume a plane's (u,v)
axis mapping) and the inward-offset route (Fusion's native Sketch.offset,
which handles concave-corner topology cleanup) live in exactly one place.

All *_mm arguments are millimeters; conversion to Fusion's internal cm
happens here at the adsk boundary.
"""
import adsk.core
import adsk.fusion


def _log(msg):
    adsk.core.Application.get().log(msg)


def create_plane_at_z(component, name, z_mm):
    """XY-parallel construction plane at z_mm (or the XY plane for z=0)."""
    plane = component.xYConstructionPlane
    if abs(z_mm) > 1e-9:
        planes = component.constructionPlanes
        plane_input = planes.createInput()
        plane_input.setByOffset(
            plane, adsk.core.ValueInput.createByReal(z_mm / 10.0))
        plane = planes.add(plane_input)
        plane.name = f"{name}_plane"
    return plane


def create_sketch_at_z(component, name, z_mm):
    """New named sketch on an XY-parallel plane at z_mm."""
    plane = create_plane_at_z(component, name, z_mm)
    sketch = component.sketches.add(plane)
    sketch.name = name
    return sketch


def create_sketch_on_plane(component, plane, name):
    sketch = component.sketches.add(plane)
    sketch.name = name
    return sketch


def draw_polygon_mm(sketch, pts_mm, z_mm):
    """Draw a closed polygon on a sketch from model-space (x, y) mm points.

    Every vertex goes through sketch.modelToSketchSpace exactly once and the
    converted points are shared by adjacent lines, so the loop closes exactly
    (the repo gotcha about non-XY sketch axis mappings applies to offset
    planes too - never hand-map model axes to sketch axes).

    Returns the list of SketchLines.
    """
    if len(pts_mm) < 3:
        raise ValueError(f"Polygon needs >= 3 points, got {len(pts_mm)}")
    sketch_pts = [
        sketch.modelToSketchSpace(
            adsk.core.Point3D.create(x / 10.0, y / 10.0, z_mm / 10.0))
        for x, y in pts_mm
    ]
    lines = sketch.sketchCurves.sketchLines
    out = []
    n = len(sketch_pts)
    for i in range(n):
        out.append(lines.addByTwoPoints(sketch_pts[i], sketch_pts[(i + 1) % n]))
    return out


def draw_circle_mm(sketch, cx_mm, cy_mm, z_mm, r_mm):
    """Draw ONE true circle (1 profile) on `sketch` at model-space center
    (cx_mm, cy_mm, z_mm) with radius r_mm.

    The center is converted through sketch.modelToSketchSpace (the non-XY sketch
    axis-mapping gotcha applies to offset construction planes too -- never assume
    sketch (u,v) == model (x,y)). Radius is a scalar distance so it converts
    directly (mm -> cm). Returns the SketchCircle. Prefer this over
    sketch_ops.circle_mm on offset planes: that helper draws at raw (x/10, y/10,
    0) in sketch space WITHOUT the model-space conversion, which lands wrong on
    any non-XY / offset plane.
    """
    if r_mm <= 0.0:
        raise ValueError(f"Circle radius must be positive, got {r_mm} mm")
    center = sketch.modelToSketchSpace(
        adsk.core.Point3D.create(cx_mm / 10.0, cy_mm / 10.0, z_mm / 10.0))
    return sketch.sketchCurves.sketchCircles.addByCenterRadius(center, r_mm / 10.0)


def draw_text_mm(sketch, text, x_mm, y_mm, z_mm, char_mm, box_w_mm, box_h_mm,
                 mirror=False):
    """Add ONE multi-line SketchText to `sketch`, its text box spanning model-space
    corners (x_mm, y_mm) .. (x_mm + box_w_mm, y_mm + box_h_mm) at z_mm, glyphs
    char_mm tall.

    Both box corners are converted through sketch.modelToSketchSpace (the offset-
    plane axis-mapping gotcha applies to text too — never assume sketch (u,v) ==
    model (x,y)). The glyphs are left/middle-aligned inside the box so the anchor
    (x_mm, y_mm) reads as the text's lower-left.

    `mirror=True` lays the text out MIRRORED about the anchor's x, so the glyphs
    read correctly when the piece is viewed from BELOW (flipped over) — i.e. an
    etch on a piece's BOTTOM face. We x-mirror the box's x-extent about the anchor:
    the box then runs LEFT from the anchor (x_mm - box_w_mm .. x_mm) instead of
    right, and the text is right-aligned so it still starts at the anchor when the
    flipped piece is read left-to-right. Both corners still go through
    modelToSketchSpace exactly once (offset-plane axis gotcha). NOTE: this
    bottom-face mirroring is the Fusion-API-risky bit — the MANAGER verifies glyph
    readability in Fusion and flips the flag if it reads wrong.

    Returns the SketchText.
    """
    if not text:
        raise ValueError("draw_text_mm: empty text")
    if char_mm <= 0.0:
        raise ValueError(f"draw_text_mm: char height must be > 0, got {char_mm} mm")
    texts = sketch.sketchTexts
    text_input = texts.createInput2(text, char_mm / 10.0)
    # Mirror: negate the box x-extent about the anchor (box runs LEFT of x_mm), so
    # the layout is x-flipped for a piece read from below; else the normal box runs
    # RIGHT of x_mm. The y-extent (and thus the middle-vertical anchor) is unchanged.
    x1_mm = (x_mm - box_w_mm) if mirror else (x_mm + box_w_mm)
    h_align = (adsk.core.HorizontalAlignments.RightHorizontalAlignment if mirror
               else adsk.core.HorizontalAlignments.LeftHorizontalAlignment)
    p0 = sketch.modelToSketchSpace(
        adsk.core.Point3D.create(x_mm / 10.0, y_mm / 10.0, z_mm / 10.0))
    p1 = sketch.modelToSketchSpace(
        adsk.core.Point3D.create(
            x1_mm / 10.0, (y_mm + box_h_mm) / 10.0, z_mm / 10.0))
    text_input.setAsMultiLine(
        p0, p1,
        h_align,
        adsk.core.VerticalAlignments.MiddleVerticalAlignment,
        0.0)
    return texts.add(text_input)


def _curves_bbox_area(curves):
    """Footprint area (sketch space) of the union bounding box of curves."""
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")
    for c in curves:
        bb = c.boundingBox
        min_x = min(min_x, bb.minPoint.x)
        min_y = min(min_y, bb.minPoint.y)
        max_x = max(max_x, bb.maxPoint.x)
        max_y = max(max_y, bb.maxPoint.y)
    return (max_x - min_x) * (max_y - min_y)


def offset_loop_inward(sketch, loop_curves, interior_pt_mm, z_mm, offset_mm):
    """Offset a closed loop of sketch curves INWARD by offset_mm using
    Fusion's native Sketch.offset (preferred route: Fusion owns the
    concave-corner/topology cleanup).

    interior_pt_mm: (x, y) model-space mm point strictly inside the loop -
    it picks the offset side. The result is validated by comparing bounding
    boxes: the offset loop must be strictly smaller. If the first attempt
    lands outward (the API's side convention is not trusted), the curves are
    deleted and the offset is retried with the opposite sign - logged, and a
    second failure raises.

    Returns the ObjectCollection of new curves.
    """
    if offset_mm <= 0.0:
        raise ValueError(f"Inward offset must be positive, got {offset_mm} mm")

    coll = adsk.core.ObjectCollection.create()
    for c in loop_curves:
        coll.add(c)
    ix, iy = interior_pt_mm
    dir_pt = sketch.modelToSketchSpace(
        adsk.core.Point3D.create(ix / 10.0, iy / 10.0, z_mm / 10.0))

    original_area = _curves_bbox_area(loop_curves)

    def try_offset(dist_cm):
        return sketch.offset(coll, dir_pt, dist_cm)

    new_curves = try_offset(offset_mm / 10.0)
    if new_curves is None or new_curves.count == 0:
        raise RuntimeError(f"Sketch.offset produced no curves (offset {offset_mm} mm)")

    new_list = [new_curves.item(i) for i in range(new_curves.count)]
    if _curves_bbox_area(new_list) >= original_area:
        # Landed outward: flip the sign once, loudly. Not a fallback - the
        # inward requirement is validated either way and a second miss raises.
        _log(f"TE Sign layers: Sketch.offset(+{offset_mm} mm) landed outward; retrying with negative offset")
        for c in new_list:
            c.deleteMe()
        new_curves = try_offset(-offset_mm / 10.0)
        if new_curves is None or new_curves.count == 0:
            raise RuntimeError(f"Sketch.offset produced no curves (offset -{offset_mm} mm)")
        new_list = [new_curves.item(i) for i in range(new_curves.count)]
        if _curves_bbox_area(new_list) >= original_area:
            raise RuntimeError(
                f"Sketch.offset would not offset inward by {offset_mm} mm in either direction")
    return new_curves


def single_profile(sketch, context=""):
    """The sketch's one and only profile; raises loudly otherwise."""
    count = sketch.profiles.count
    if count != 1:
        raise RuntimeError(
            f"Expected exactly 1 profile in sketch '{sketch.name}'{context}, found {count}")
    return sketch.profiles.item(0)


def all_profiles(sketch, context=""):
    """Every profile in a sketch as ONE ObjectCollection, so many disjoint
    closed shapes (e.g. a field of small circles) cut/extrude in a SINGLE
    feature instead of one feature per shape. Raises loudly if the sketch has
    no profiles at all (a caller expecting cuttable shapes got none)."""
    count = sketch.profiles.count
    if count == 0:
        raise RuntimeError(f"Expected >= 1 profile in sketch '{sketch.name}'{context}, found 0")
    coll = adsk.core.ObjectCollection.create()
    for i in range(count):
        coll.add(sketch.profiles.item(i))
    return coll


def small_profiles(sketch, max_area_mm2, context=""):
    """Every profile in a sketch whose area is <= max_area_mm2, as ONE
    ObjectCollection. Use this instead of all_profiles() whenever the sketch
    traces a CLOSED LOOP made of many small overlapping shapes (e.g. a thin
    engraved outline built from a ring of quads + join discs): Fusion's
    profile finder reports BOTH the small ring fragments AND the entire area
    enclosed by the loop as its own giant profile -- all_profiles() would grab
    that giant interior profile too and cut a shallow layer across nearly the
    whole enclosed region instead of just the thin traced line. Raises loudly
    if nothing survives the filter (every profile was too big, or the sketch
    is empty) -- a caller expecting small cuttable shapes got none."""
    coll = adsk.core.ObjectCollection.create()
    max_area_cm2 = max_area_mm2 / 100.0
    for i in range(sketch.profiles.count):
        prof = sketch.profiles.item(i)
        if prof.areaProperties().area <= max_area_cm2:
            coll.add(prof)
    if coll.count == 0:
        raise RuntimeError(
            f"Expected >= 1 profile <= {max_area_mm2} mm^2 in sketch "
            f"'{sketch.name}'{context}, found 0 (of {sketch.profiles.count} total)")
    return coll


def ring_profile(sketch, context=""):
    """The single multi-loop (ring) profile of a sketch that holds an outer
    loop plus inward-offset loop(s). Raises loudly if there is not exactly
    one multi-loop profile."""
    ring_profiles = []
    for i in range(sketch.profiles.count):
        prof = sketch.profiles.item(i)
        if prof.profileLoops.count >= 2:
            ring_profiles.append(prof)
    if len(ring_profiles) != 1:
        raise RuntimeError(
            f"Expected exactly 1 ring profile in sketch '{sketch.name}'{context}, "
            f"found {len(ring_profiles)} of {sketch.profiles.count} profiles")
    return ring_profiles[0]


def body_of(extrude_feature, name):
    """The single body created by an extrude, renamed; raises if not 1 body."""
    if extrude_feature.bodies.count != 1:
        raise RuntimeError(
            f"Extrude '{extrude_feature.name}' produced {extrude_feature.bodies.count} bodies, expected 1")
    body = extrude_feature.bodies.item(0)
    body.name = name
    return body


def draw_open_polyline_mm(sketch, pts_mm, z_mm):
    """Draw an OPEN polyline (chain of sketch lines, NOT closed) from model-space
    (x, y) mm points. Every vertex goes through modelToSketchSpace once, shared by
    adjacent lines. Returns the list of SketchLines (in order)."""
    if len(pts_mm) < 2:
        raise ValueError(f"Open polyline needs >= 2 points, got {len(pts_mm)}")
    sketch_pts = [
        sketch.modelToSketchSpace(
            adsk.core.Point3D.create(x / 10.0, y / 10.0, z_mm / 10.0))
        for x, y in pts_mm
    ]
    lines = sketch.sketchCurves.sketchLines
    out = []
    for i in range(len(sketch_pts) - 1):
        out.append(lines.addByTwoPoints(sketch_pts[i], sketch_pts[i + 1]))
    return out


def split_body_by_seam_surface(component, design_ops, target_body,
                               seam_pts_mm, z0_mm, z1_mm, tag):
    """Split `target_body` along the vertical SEAM SURFACE swept from the open
    seam polyline `seam_pts_mm` (mm, in the XY plane) through z0_mm -> z1_mm.

    1) sketch the open seam polyline on an XY plane at z0_mm,
    2) extrude it as an OPEN-profile SURFACE (no cap) up through the body z-span,
    3) SplitBodyFeature(target_body, surface) -> two (or more) solids.

    Returns the list of resulting solid bodies (Fusion keeps the original body
    reference + adds the split-off lump(s)). The caller checks the lump count +
    renames. Raises loudly if the surface or split fails.
    """
    plane = create_plane_at_z(component, f"{tag}_seam", z0_mm)
    sketch = create_sketch_on_plane(component, plane, f"{tag}_seam_line")
    sketch.isComputeDeferred = True
    lines = draw_open_polyline_mm(sketch, seam_pts_mm, z0_mm)
    sketch.isComputeDeferred = False

    # Build an OPEN profile from the chained seam lines and extrude it as a surface
    # (surface = open profile -> Fusion makes a sheet body, not a solid).
    curves = adsk.core.ObjectCollection.create()
    for ln in lines:
        curves.add(ln)
    open_profile = component.createOpenProfile(curves, False)

    extrudes = component.features.extrudeFeatures
    ext_in = extrudes.createInput(
        open_profile, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    # Force a SURFACE result (thin, no solid) so it can act as a split tool.
    try:
        ext_in.isSolid = False
    except Exception:
        pass
    height_mm = (z1_mm - z0_mm)
    ext_in.setDistanceExtent(
        False, adsk.core.ValueInput.createByReal(height_mm / 10.0))
    surf_feat = extrudes.add(ext_in)
    if surf_feat.bodies.count < 1:
        raise RuntimeError(f"{tag}: seam surface extrude produced no body")
    surface_body = surf_feat.bodies.item(0)

    # Split the target solid with the surface.
    splits = component.features.splitBodyFeatures
    split_in = splits.createInput(target_body, surface_body, True)
    splits.add(split_in)

    # The extruded open-profile surface is a stray zero-volume SHEET body left in
    # the component after the split (Fusion keeps the tool body). Delete it so no
    # non-solid surface sheet lingers — verified to otherwise leave e.g.
    # panels_base/Body## at vol=0.0. deleteMe() first (a sheet body is not a valid
    # RemoveFeature target); RemoveFeature is the parametric-safe fallback. Done
    # BEFORE collecting results so the leftover-body assertion below is clean.
    try:
        if surface_body.isValid:
            surface_body.deleteMe()
    except Exception:
        try:
            if surface_body.isValid:
                component.features.removeFeatures.add(surface_body)
        except Exception:
            pass

    # Collect the resulting solids by name prefix (Fusion renames split lumps
    # "<name> (1)"); the surface body is a sheet (isSolid False) and excluded.
    base = target_body.name
    result = [b for b in component.bRepBodies
              if (b.name == base or b.name.startswith(base + " (")) and b.isSolid]

    # LOUD guards (no silent fallback): the split must yield exactly 2 solid pieces
    # and leave NO non-solid / zero-volume stray bodies anywhere in the component.
    if len(result) != 2:
        raise RuntimeError(
            f"{tag}: seam split produced {len(result)} solid piece(s) named off "
            f"'{base}', expected exactly 2")
    stray = [b.name for b in component.bRepBodies
             if (not b.isSolid) or b.volume <= 1e-9]
    if stray:
        raise RuntimeError(
            f"{tag}: seam split left {len(stray)} stray non-solid/zero-volume "
            f"body(ies) in the component: {stray}")
    return result


def split_bodies_into_sub_occurrences(layer_occ, body_names):
    """Move each body in `layer_occ.component.bRepBodies` whose name is in
    `body_names` into its OWN new sub-occurrence (named after the body), so it
    shows as its own node in the Fusion browser and can be hidden/shown
    independently of its siblings. Bodies NOT in `body_names` are left as
    direct bodies of `layer_occ.component`, unchanged (e.g. splice/brace bodies
    that bridge both split halves stay in the parent layer occurrence).

    `layer_occ` must be the layer's OWN occurrence (matches the convention
    `copyToComponent`/`moveToComponent` already use elsewhere in this design —
    both take an OCCURRENCE, not a Component).

    Returns {body_name: fresh_body} for every moved body. IMPORTANT: the
    ORIGINAL body reference passed in becomes STALE after `moveToComponent`
    (same class of staleness as a BaseFeature body after `finishEdit` — see
    te_sign_v3_top_design._add_temp_lattice_body) — callers MUST use the returned
    fresh reference for anything downstream (e.g. copyToComponent as a cut
    tool), not the pre-move object. Raises loudly if a named body is missing
    or if the move does not land it in its new sub-occurrence.
    """
    import adsk.core
    identity = adsk.core.Matrix3D.create()
    # Snapshot the target bodies BEFORE moving any of them — mutating
    # bRepBodies while iterating it (each move removes one) is unsafe.
    targets = [b for b in list(layer_occ.component.bRepBodies) if b.name in body_names]
    found_names = {b.name for b in targets}
    missing = set(body_names) - found_names
    if missing:
        raise RuntimeError(
            f"split_bodies_into_sub_occurrences: body name(s) {sorted(missing)} "
            f"not found in {layer_occ.component.name!r} (have "
            f"{sorted(b.name for b in layer_occ.component.bRepBodies)})")
    fresh = {}
    for b in targets:
        name = b.name
        sub_occ = layer_occ.component.occurrences.addNewComponent(identity)
        sub_occ.component.name = name
        b.moveToComponent(sub_occ)
        moved = [nb for nb in sub_occ.component.bRepBodies if nb.name == name]
        if not moved:
            raise RuntimeError(
                f"split_bodies_into_sub_occurrences: {name!r} not found in its "
                f"new sub-occurrence after moveToComponent")
        fresh[name] = moved[0]
    return fresh
