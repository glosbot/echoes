"""focus_ops - focus views, a family-agnostic engine.

A focus view is VIEW-ONLY: every real body of the standing
build is ghosted (BRepBody opacity), the area under work stands out as opaque GREEN markers (a copy of a source body
intersected with the area's box(es)) in a review-only ROOT component `99 Focus N - <title>`, and a named view holds the
camera. Geometry, print bodies, interference inputs and exports never change.

THE DOCUMENT CONTRACT (the family's build / operator writes it; the server and the palette only read it). Attributes on
the ROOT component, group `echoes`:

  focus_areas   JSON list of area definitions in ASSEMBLY coordinates (mm), <= 5, each
                {name, index, title, bodies: [body], regions: [{body, box, label}], context: [body],
                 camera: {eye, target, up, extent_mm}}
                box = {"frame_deg": a, "u": [u0, u1], "v": [v0, v1], "z": [z0, z1]};
                world XY = u * (cos a, sin a) + v * (-sin a, cos a).
  focus_active  the active area's name, or "off" (= the normal view; read back as ""). NEVER stored empty: Fusion
                does not take an empty attribute value (an Off that wrote "" would keep the old area); every write is
                read back and a mismatch raises.
  focus_ghost   (written by the engine) the ghost opacity last used, 0..0.6 (the palette slider's value).
  overlays      (optional) JSON list [{name, title, component, hide_bodies: [body], ghost_bodies: [body]}] - review-only
                ROOT components (mock layers) the viewer can switch on / off; on = component visible, `hide_bodies`
                hidden, `ghost_bodies` ghosted (only while no focus area is active - an active area owns every opacity).
  focus_scope   (optional) JSON list of ROOT occurrence component names whose bodies are the "real" bodies (e.g.
                ["MyAssembly"]); empty / absent = every root body and every root occurrence except the focus and
                overlay components.

A document without `echoes/focus_areas` has no focus AREAS: `state()` answers ok:true with `areas: []` + a note, and
the only switch it takes is OFF (Off exists for every design): every body of every component back to opacity 1, every `99 Focus` component hidden (`reset_view`,
view-only, never an attribute written there). Area / overlay switches still need the declaration (FocusError).

Markers are created LAZILY: only the area that is selected gets its `99 Focus N` component (the definitions of every
area are data); a switch to an area whose component already exists with the expected markers reuses it.

Two layers:
  * PURE (no adsk; offline-testable): validate_areas / validate_overlays, parse_declaration / encode_declaration,
    plan_switch, desired_state, the box math.
  * FUSION (adsk imported inside the functions only; everything duck-typed so fakes drive it offline):
    read_declaration / write_declaration, real_bodies, ensure_area, apply_view (+ its verify), switch, state,
    run_request (the ONE entry of GET/POST /api/focus and the palette's Focus view card).

No dialogs: request / declaration errors raise FocusError BEFORE anything changes; nothing here calls ui.messageBox.

COMPONENT FOCUS (additive - see the section at the end of this file): root attributes
`echoes/component_focus` (a list of named body / occurrence selections, any length) + `component_focus_active`; the
palette's "Component focus" dropdown and POST /api/focus {"component": name | "off"}. Exclusive with area focus.
"""

import json
import math
import time

GROUP = "echoes"
ATTR_AREAS = "focus_areas"
ATTR_ACTIVE = "focus_active"
ATTR_OVERLAYS = "overlays"
ATTR_SCOPE = "focus_scope"
ATTR_GHOST = "focus_ghost"
OFF = "off"                               # the request word AND the stored focus_active of the normal view
GHOST_RANGE = (0.0, 0.6)                  # the palette slider: 0..60 %

FOCUS_BODY_PREFIX = "FOCUS_"
FOCUS_COMPONENT_PREFIX = "99 Focus "
MAX_FOCUS_AREAS = 5
GHOST = 0.15
CONTEXT = 0.45
FOCUS_RGB = (20, 200, 80, 255)            # GREEN - not a mockup colour (mockups are typically orange / purple / grey)
FOCUS_APPEARANCE = "ECHOES_FOCUS_GREEN"
ACCEPTED_APPEARANCES = (FOCUS_APPEARANCE,)
AREA_KEYS = ("name", "index", "title", "bodies", "regions", "context", "camera")
#: optional area key `solid`: whole bodies that stay at opacity 1.0 (the area's host parts - e.g. the box a
#: lid sits on); `bodies` is the older name of the same list (both are honoured)
OVERLAY_KEYS = ("name", "title", "component", "hide_bodies", "ghost_bodies")
NUDGE_MM = 0.1                            # markers on a SOLID host move this far toward the camera (no z-fighting)
MIN_MARKER_DIAG_MM = 8.0                  # an area's markers together must read at arm's length
FRAME_FACTOR = 2.2                        # the view shows ~2.2 x the regions' extent: markers fill ~1/3..1/2
FRAME_RANGE_MM = (20.0, 180.0)
AREA_HASH_ATTR = "focus_area_hash"        # on each 99 Focus component: the definition its markers were built from


class FocusError(ValueError):
    """A declaration / request problem. Raised BEFORE anything in the design changes."""


# ================================================================================================= pure
def is_focus_name(name):
    """True for a focus marker body or a focus component name (never printed, never exported)."""
    if not isinstance(name, str):
        return False
    return name.startswith(FOCUS_BODY_PREFIX) or name.startswith(FOCUS_COMPONENT_PREFIX)


def component_name(area):
    return "%s%d - %s" % (FOCUS_COMPONENT_PREFIX, int(area["index"]), area["title"])


def component_prefix(area):
    return "%s%d - " % (FOCUS_COMPONENT_PREFIX, int(area["index"]))


def marker_name(area, k):
    return "%s%s_%d" % (FOCUS_BODY_PREFIX, area["name"], int(k))


def _axes(frame_deg):
    a = math.radians(frame_deg)
    return (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))


def frame_pt(frame_deg, u, v, z):
    eu, ev = _axes(frame_deg)
    return (eu[0] * u + ev[0] * v, eu[1] * u + ev[1] * v, z)


def box_center(box):
    return frame_pt(box["frame_deg"], 0.5 * sum(box["u"]), 0.5 * sum(box["v"]), 0.5 * sum(box["z"]))


def box_corners(box):
    return [frame_pt(box["frame_deg"], u, v, z) for u in box["u"] for v in box["v"] for z in box["z"]]


def _norm(v):
    n = math.sqrt(sum(c * c for c in v))
    if n < 1e-9:
        raise FocusError("focus_ops: zero vector")
    return tuple(c / n for c in v)


def area_solid(area):
    """The area's whole bodies at opacity 1.0 (`bodies` + `solid`, in order, no duplicates)."""
    out = []
    for n in list(area.get("bodies") or []) + list(area.get("solid") or []):
        if n not in out:
            out.append(n)
    return out


def regions_bbox(area):
    """(lo, hi) of the union of the area's region boxes (mm, assembly frame), or None without regions. PURE."""
    pts = [c for r in area.get("regions") or [] for c in box_corners(r["box"])]
    if not pts:
        return None
    return (tuple(min(p[i] for p in pts) for i in range(3)), tuple(max(p[i] for p in pts) for i in range(3)))


def area_view(area):
    """The area's camera, FRAMED on its markers (PURE): target = the centre of the region boxes' union, the view
    direction from the area's own eye / target, the frame width = FRAME_FACTOR x the union's diagonal (clamped), up
    orthogonalised. Areas without regions keep their stored target / extent."""
    cam = area["camera"]
    d = _norm(tuple(cam["eye"][i] - cam["target"][i] for i in range(3)))          # target -> eye
    bb = regions_bbox(area)
    if bb:
        target = tuple(0.5 * (bb[0][i] + bb[1][i]) for i in range(3))
        diag = math.sqrt(sum((bb[1][i] - bb[0][i]) ** 2 for i in range(3)))
        frame = min(max(FRAME_FACTOR * diag, FRAME_RANGE_MM[0]), FRAME_RANGE_MM[1])
    else:
        target, frame = tuple(cam["target"]), float(cam["extent_mm"])
    up = tuple(cam["up"])
    dot = sum(up[i] * -d[i] for i in range(3))
    up = _norm(tuple(up[i] + dot * d[i] for i in range(3)))
    return {"target": target, "dir": d, "up": up, "frame_mm": frame,
            "distance_mm": math.dist(cam["eye"], cam["target"])}


def framed_eye(view, fov_rad=None):
    """The eye for `view`: at the distance where a perspective camera of angle `fov_rad` shows `frame_mm` (None =
    the area's stored distance, e.g. an orthographic camera, where viewExtents does the framing). PURE."""
    if fov_rad and 0.05 < fov_rad < 3.0:
        dist = 0.5 * view["frame_mm"] / math.tan(0.5 * fov_rad)
    else:
        dist = view["distance_mm"]
    return tuple(view["target"][i] + dist * view["dir"][i] for i in range(3))


def area_fingerprint(area):
    """What a focus component's markers are built from (name, regions, solid hosts, view direction) -> 16 hex."""
    import hashlib
    key = {"name": area["name"], "regions": area["regions"], "solid": area_solid(area),
           "dir": [round(x, 4) for x in area_view(area)["dir"]], "nudge": NUDGE_MM}
    return hashlib.sha1(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def validate_areas(areas, envelope=None, min_areas=0, prefix="focus_ops"):
    """Fail loudly on a malformed area list. `envelope` = {"x": (lo, hi), "y": .., "z": ..} (mm) or None (a family
    passes its assembly envelope); `min_areas` = 1 for a family's own list (an empty declaration is legal for a
    document that only declares overlays)."""
    errs = []
    if not isinstance(areas, list):
        raise FocusError("%s: focus areas must be a list, got %s" % (prefix, type(areas).__name__))
    if not (min_areas <= len(areas) <= MAX_FOCUS_AREAS):
        errs.append("%d areas (%d..%d)" % (len(areas), min_areas, MAX_FOCUS_AREAS))
    names = [a.get("name") if isinstance(a, dict) else None for a in areas]
    if len(set(names)) != len(names):
        errs.append("duplicate area names %r" % names)
    idx = [a.get("index") if isinstance(a, dict) else None for a in areas]
    if len(set(idx)) != len(idx):
        errs.append("duplicate area indices %r" % idx)
    for a in areas:
        if not isinstance(a, dict):
            errs.append("an area is not an object: %r" % (a,))
            continue
        nm = a.get("name")
        miss = [k for k in AREA_KEYS if k not in a]
        if miss:
            errs.append("%s: missing %r" % (nm, miss))
            continue
        if not isinstance(nm, str) or not nm or nm == OFF:
            errs.append("bad area name %r ('%s' is reserved)" % (nm, OFF))
        if not isinstance(a["index"], int) or not (1 <= a["index"] <= MAX_FOCUS_AREAS):
            errs.append("%s: index %r (1..%d)" % (nm, a["index"], MAX_FOCUS_AREAS))
        if "solid" in a and (not isinstance(a["solid"], list) or not all(isinstance(x, str) for x in a["solid"])):
            errs.append("%s: solid must be a list of body names" % nm)
            continue
        if not area_solid(a) and not a["regions"]:
            errs.append("%s: no focus body and no region" % nm)
        for k, rg in enumerate(a["regions"]):
            b = rg.get("box") or {}
            for ax in ("u", "v", "z"):
                lo, hi = (b.get(ax) or (0.0, 0.0))
                if not hi - lo > 0.1:
                    errs.append("%s region %d: %s span %r" % (nm, k, ax, b.get(ax)))
            if envelope and b:
                for (x, y, z) in box_corners(b):
                    if not (envelope["x"][0] <= x <= envelope["x"][1] and envelope["y"][0] <= y <= envelope["y"][1]
                            and envelope["z"][0] <= z <= envelope["z"][1]):
                        errs.append("%s region %d: corner (%.2f, %.2f, %.2f) outside the envelope" % (nm, k, x, y, z))
                        break
            if not rg.get("body"):
                errs.append("%s region %d: no source body" % (nm, k))
        cam = a["camera"]
        try:
            if math.dist(cam["eye"], cam["target"]) < 1.0:
                errs.append("%s: camera eye == target" % nm)
            else:
                vd = _norm(tuple(cam["target"][i] - cam["eye"][i] for i in range(3)))
                if abs(sum(vd[i] * cam["up"][i] for i in range(3))) > 1e-3:   # the stored numbers are rounded to 1e-4
                    errs.append("%s: camera up not orthogonal to the view" % nm)
            if not float(cam["extent_mm"]) > 0:
                errs.append("%s: camera extent_mm %r" % (nm, cam["extent_mm"]))
        except (KeyError, TypeError, IndexError) as e:
            errs.append("%s: bad camera %r (%s)" % (nm, cam, e))
        if set(area_solid(a)) & set(a["context"]):
            errs.append("%s: a body is both solid and context" % nm)
    if errs:
        raise FocusError("%s: invalid focus areas: %s" % (prefix, "; ".join(errs)))
    return True


def validate_overlays(overlays):
    errs = []
    if not isinstance(overlays, list):
        raise FocusError("focus_ops: overlays must be a list, got %s" % type(overlays).__name__)
    names = [o.get("name") if isinstance(o, dict) else None for o in overlays]
    if len(set(names)) != len(names):
        errs.append("duplicate overlay names %r" % names)
    for o in overlays:
        if not isinstance(o, dict):
            errs.append("an overlay is not an object: %r" % (o,))
            continue
        miss = [k for k in OVERLAY_KEYS if k not in o]
        if miss:
            errs.append("%s: missing %r" % (o.get("name"), miss))
            continue
        if not isinstance(o["name"], str) or not o["name"]:
            errs.append("bad overlay name %r" % (o["name"],))
        if not isinstance(o["component"], str) or not o["component"] or is_focus_name(o["component"]):
            errs.append("%s: bad component %r" % (o["name"], o["component"]))
        for k in ("hide_bodies", "ghost_bodies"):
            if not isinstance(o[k], list) or not all(isinstance(x, str) for x in o[k]):
                errs.append("%s: %s must be a list of body names" % (o["name"], k))
    if errs:
        raise FocusError("focus_ops: invalid overlays: %s" % "; ".join(errs))
    return True


def _loads(raw, what):
    try:
        return json.loads(raw)
    except (TypeError, ValueError) as e:
        raise FocusError("focus_ops: root attribute %s/%s is not valid JSON (%s)" % (GROUP, what, e))


def check_ghost(ghost):
    """The ghost opacity as a float inside GHOST_RANGE, or FocusError."""
    if isinstance(ghost, bool) or not isinstance(ghost, (int, float)) or not (
            GHOST_RANGE[0] - 1e-9 <= float(ghost) <= GHOST_RANGE[1] + 1e-9):
        raise FocusError("focus_ops: ghost must be a number in %.2f..%.2f, got %r" % (GHOST_RANGE + (ghost,)))
    return round(float(ghost), 4)


def context_for(ghost):
    """Context bodies (e.g. the moving part around the feature) are never fainter than the ghost."""
    return max(CONTEXT, ghost)


def parse_ghost(raw):
    """(ghost, warning) from the raw focus_ghost attribute (None -> the default)."""
    if raw is None or raw == "":
        return GHOST, None
    try:
        return check_ghost(float(raw)), None
    except (ValueError, FocusError):
        return GHOST, "%s/%s = %r is not a ghost value - read as %.2f" % (GROUP, ATTR_GHOST, raw, GHOST)


def parse_declaration(areas_json, active=None, overlays_json=None, scope_json=None, ghost_raw=None):
    """The raw attribute strings -> {areas, active, overlays, scope, ghost, warnings}; None when `areas_json` is None
    (= the document declares no focus areas). Raises FocusError on a malformed declaration."""
    if areas_json is None:
        return None
    areas = _loads(areas_json, ATTR_AREAS)
    validate_areas(areas)
    overlays = _loads(overlays_json, ATTR_OVERLAYS) if overlays_json else []
    validate_overlays(overlays)
    scope = _loads(scope_json, ATTR_SCOPE) if scope_json else []
    if not isinstance(scope, list) or not all(isinstance(s, str) and s for s in scope):
        raise FocusError("focus_ops: %s/%s must be a list of root component names, got %r" % (GROUP, ATTR_SCOPE, scope))
    warnings = []
    active = "" if active in (None, "", OFF) else active
    if active and active not in [a["name"] for a in areas]:
        warnings.append("%s/%s = %r is not a declared area - read as the normal view" % (GROUP, ATTR_ACTIVE, active))
        active = ""
    ghost, warn = parse_ghost(ghost_raw)
    if warn:
        warnings.append(warn)
    return {"areas": sorted(areas, key=lambda a: a["index"]), "active": active, "overlays": overlays,
            "scope": scope, "ghost": ghost, "warnings": warnings}


def encode_declaration(areas, active="", overlays=None, scope=None, ghost=None):
    """-> {attribute name: NON-EMPTY string} (validated) for write_declaration. The normal view is stored as 'off'."""
    overlays = list(overlays or [])
    scope = list(scope or [])
    validate_areas(areas)
    validate_overlays(overlays)
    active = active or ""
    if active and active not in [a["name"] for a in areas]:
        raise FocusError("focus_ops: active %r is not among the declared areas %r" % (active, [a["name"] for a in areas]))
    return {ATTR_AREAS: json.dumps(areas, sort_keys=True), ATTR_ACTIVE: active or OFF,
            ATTR_OVERLAYS: json.dumps(overlays, sort_keys=True), ATTR_SCOPE: json.dumps(scope),
            ATTR_GHOST: "%.4f" % check_ghost(GHOST if ghost is None else ghost)}


def area_by_name(decl, name):
    for a in decl["areas"]:
        if a["name"] == name:
            return a
    raise FocusError("focus_ops: unknown focus area %r (declared: %s)" % (name, [a["name"] for a in decl["areas"]]))


def overlay_by_name(decl, name):
    for o in decl["overlays"]:
        if o["name"] == name:
            return o
    raise FocusError("focus_ops: unknown overlay %r (declared: %s)" % (name, [o["name"] for o in decl["overlays"]]))


def plan_switch(decl, active, overlays_on, area=None, overlay=None, on=None, present=None, ghost=None):
    """The requested view -> (new active, {overlay: on}). `area` = a declared name or 'off'; `overlay` + `on` switch
    one overlay; `ghost` alone keeps both (a re-ghost); `present` = {overlay: bool} (an absent overlay cannot be
    switched on). Raises FocusError on an unknown name / an absent overlay / nothing asked. PURE."""
    if area is None and overlay is None and ghost is None:
        raise FocusError("focus_ops: nothing to switch - give 'area' (a declared area or 'off'), 'overlay' + 'on' "
                         "and / or 'ghost'")
    new_active = active or ""
    if area is not None:
        new_active = "" if area == OFF else area_by_name(decl, area)["name"]
    new_ov = dict((o["name"], bool(overlays_on.get(o["name"], False))) for o in decl["overlays"])
    if overlay is not None:
        if not isinstance(on, bool):
            raise FocusError("focus_ops: 'on' must be true or false with 'overlay' (got %r)" % (on,))
        ov = overlay_by_name(decl, overlay)
        if on and present is not None and not present.get(ov["name"], False):
            raise FocusError("focus_ops: overlay %r is declared but its component %r is not in the document - build it "
                             "with the family's operator first" % (ov["name"], ov["component"]))
        new_ov[ov["name"]] = on
    return new_active, new_ov


def desired_state(decl, active, overlays_on, body_names, ghost=GHOST, context=CONTEXT):
    """What the view must look like. PURE. -> {opacity: {body: v}, hide: [body], show: [body],
    focus_visible: component name | None, overlays: {overlay: on}}.

    Rules: an ACTIVE area ghosts every real body (`ghost`), its context bodies at `context`, its focus bodies at 1.0 -
    the area owns every opacity. With NO active area every body is 1.0, except the `ghost_bodies` of the overlays that
    are on. The `hide_bodies` of the overlays that are on are hidden (light bulb off); those of the overlays that are
    off are shown again."""
    act = area_by_name(decl, active) if active else None
    op = dict((n, (ghost if act else 1.0)) for n in body_names)
    on = [o for o in decl["overlays"] if overlays_on.get(o["name"])]
    if act:
        for n in act["context"]:
            op[n] = context
        for n in area_solid(act):
            op[n] = 1.0
    else:
        for o in on:
            for n in o["ghost_bodies"]:
                if n in op:
                    op[n] = ghost
    hide = set()
    for o in on:
        hide.update(o["hide_bodies"])
    show = set()
    for o in decl["overlays"]:
        if not overlays_on.get(o["name"]):
            show.update(o["hide_bodies"])
    show -= hide
    return {"opacity": op, "hide": sorted(hide), "show": sorted(show),
            "focus_visible": component_name(act) if act else None,
            "overlays": dict((o["name"], bool(overlays_on.get(o["name"]))) for o in decl["overlays"])}


def referenced_bodies(decl, active=None, overlays_on=None):
    """Body names the view needs to resolve uniquely (the active area's + the overlays' that are on / switched)."""
    need = set()
    areas = [area_by_name(decl, active)] if active else []
    for a in areas:
        need.update(area_solid(a))
        need.update(a["context"])
        need.update(r["body"] for r in a["regions"])
    for o in decl["overlays"]:
        need.update(o["hide_bodies"])
        need.update(o["ghost_bodies"])
    return need


# ================================================================================================= Fusion side
def _attr_value(root, name):
    a = root.attributes.itemByName(GROUP, name)
    return None if a is None else a.value


def set_attr(root, name, value):
    """Set one `echoes` root attribute and READ IT BACK; raises when the document did not take the value (Fusion
    refuses an empty value, so none is ever written)."""
    if not isinstance(value, str) or value == "":
        raise FocusError("focus_ops: refusing to write an empty / non-string %s/%s (%r)" % (GROUP, name, value))
    attrs = root.attributes
    a = attrs.itemByName(GROUP, name)
    if a is None:
        attrs.add(GROUP, name, value)
    else:
        a.value = value
    got = attrs.itemByName(GROUP, name)
    if got is None or got.value != value:
        raise RuntimeError("focus_ops: root attribute %s/%s did not take %r (read back %r)"
                           % (GROUP, name, value, None if got is None else got.value))
    return value


def read_declaration(root):
    """The document's declaration, or None when it declares no focus areas."""
    return parse_declaration(_attr_value(root, ATTR_AREAS), _attr_value(root, ATTR_ACTIVE),
                             _attr_value(root, ATTR_OVERLAYS), _attr_value(root, ATTR_SCOPE),
                             _attr_value(root, ATTR_GHOST))


def write_declaration(root, areas, active="", overlays=None, scope=None, ghost=None):
    """Write (replace) the `echoes` root attributes, each read back; returns the declaration READ BACK. `ghost` None
    keeps the stored value (or the default)."""
    if ghost is None:
        ghost = parse_ghost(_attr_value(root, ATTR_GHOST))[0]
    enc = encode_declaration(areas, active, overlays, scope, ghost)
    for k in (ATTR_AREAS, ATTR_OVERLAYS, ATTR_SCOPE, ATTR_GHOST, ATTR_ACTIVE):
        set_attr(root, k, enc[k])
    got = read_declaration(root)
    if got is None or [a["name"] for a in got["areas"]] != [a["name"] for a in sorted(areas, key=lambda a: a["index"])] \
            or got["active"] != (active or ""):
        raise RuntimeError("focus_ops: the declaration did not read back")
    return got


def write_active(root, active):
    """focus_active = the area name, or 'off' for the normal view (read back; never empty)."""
    return set_attr(root, ATTR_ACTIVE, active or OFF)


def write_ghost(root, ghost):
    return set_attr(root, ATTR_GHOST, "%.4f" % check_ghost(ghost))


def document_name(root):
    try:
        return root.parentDesign.parentDocument.name
    except Exception:                                         # informational only (a fake / a closing document)
        return None


def no_declaration_message(root):
    return ("document %r declares no focus areas (root attribute %s/%s is missing) - focus views are not available "
            "here" % (document_name(root), GROUP, ATTR_AREAS))


def _root_occurrences(root):
    return [root.occurrences.item(i) for i in range(root.occurrences.count)]


def focus_occurrences(root):
    """[(occurrence, component name)] of the root-level focus components."""
    return [(o, o.component.name) for o in _root_occurrences(root) if o.component.name.startswith(FOCUS_COMPONENT_PREFIX)]


def overlay_occurrences(root, overlay):
    return [o for o in _root_occurrences(root) if o.component.name == overlay["component"]]


def overlay_presence(root, decl):
    """{overlay: (present, on)} from the overlay components' light bulbs."""
    out = {}
    for o in decl["overlays"]:
        occs = overlay_occurrences(root, o)
        if len(occs) > 1:
            raise FocusError("focus_ops: overlay %r: %d root occurrences named %r" % (o["name"], len(occs), o["component"]))
        out[o["name"]] = (bool(occs), bool(occs and occs[0].isLightBulbOn))
    return out


def real_bodies(root, decl):
    """[(name, proxy body)] of every real body in the declared scope: focus components, FOCUS_ bodies and the overlay
    components are skipped. Names may repeat (only the names a view references must be unique - see by_name)."""
    skip = set(o["component"] for o in decl.get("overlays") or [])
    out = []

    def walk(occ):
        nm = occ.component.name
        if is_focus_name(nm) or nm in skip:
            return
        for j in range(occ.bRepBodies.count):
            b = occ.bRepBodies.item(j)
            if not is_focus_name(b.name):
                out.append((b.name, b))
        for j in range(occ.childOccurrences.count):
            walk(occ.childOccurrences.item(j))

    occs = _root_occurrences(root)
    scope = decl.get("scope") or []
    if scope:
        for s in scope:
            hits = [o for o in occs if o.component.name == s]
            if len(hits) != 1:
                raise FocusError("focus_ops: scope %r: %d root occurrences (want exactly 1) - no standing build?"
                                 % (s, len(hits)))
            walk(hits[0])
    else:
        for j in range(root.bRepBodies.count):
            b = root.bRepBodies.item(j)
            if not is_focus_name(b.name):
                out.append((b.name, b))
        for o in occs:
            walk(o)
    return out


def by_name(bodies, names):
    """{name: body} for `names`; FocusError on a missing or ambiguous name."""
    idx = {}
    for n, b in bodies:
        idx.setdefault(n, []).append(b)
    miss = sorted(n for n in names if n not in idx)
    dup = sorted(n for n in names if len(idx.get(n, [])) > 1)
    if miss or dup:
        raise FocusError("focus_ops: bodies missing %r / ambiguous %r in the standing build (present: %s)"
                         % (miss, dup, sorted(idx)))
    return dict((n, idx[n][0]) for n in names)


def body_rows(bodies):
    return sorted((n, round(b.volume * 1000.0, 6), b.faces.count) for n, b in bodies)


def _native(body):
    nat = getattr(body, "nativeObject", None)
    return nat if nat else body


def _set_opacity(body, value):
    _native(body).opacity = float(value)


def _set_visible(body, on):
    _native(body).isLightBulbOn = bool(on)


def _oriented_box(box):
    import adsk.core
    cx, cy, cz = box_center(box)
    eu, ev = _axes(box["frame_deg"])
    return adsk.core.OrientedBoundingBox3D.create(
        adsk.core.Point3D.create(cx / 10.0, cy / 10.0, cz / 10.0),
        adsk.core.Vector3D.create(eu[0], eu[1], 0.0), adsk.core.Vector3D.create(ev[0], ev[1], 0.0),
        (box["u"][1] - box["u"][0]) / 10.0, (box["v"][1] - box["v"][0]) / 10.0, (box["z"][1] - box["z"][0]) / 10.0)


def _perspective_angle(c):
    """The live camera's perspective angle (rad), or None for an orthographic camera / an unreadable value."""
    import adsk.core
    try:
        if c.cameraType == adsk.core.CameraTypes.OrthographicCameraType:
            return None
        a = float(c.perspectiveAngle)
        return a if 0.05 < a < 3.0 else None
    except Exception:                                   # framing falls back to the area's stored distance (reported)
        return None


def _area_camera(app, area):
    """A copy of the viewport camera aimed at the area and FRAMED on its markers (area_view / framed_eye)."""
    import adsk.core
    v = area_view(area)
    c = app.activeViewport.camera
    c.isSmoothTransition = False
    eye = framed_eye(v, _perspective_angle(c))
    c.eye = adsk.core.Point3D.create(*[x / 10.0 for x in eye])
    c.target = adsk.core.Point3D.create(*[x / 10.0 for x in v["target"]])
    c.upVector = adsk.core.Vector3D.create(*v["up"])
    c.isFitView = False
    c.viewExtents = 0.5 * v["frame_mm"] / 10.0          # cm; framing for an orthographic camera
    return c


def _replace_named_view(design, cam, name):
    nv = design.namedViews
    for i in reversed(range(nv.count)):
        v = nv.item(i)
        if v.name == name:
            v.deleteMe()
    view = nv.add(cam, name)
    if view is None:
        raise RuntimeError("focus_ops: namedViews.add(%r) returned None" % name)
    return view


def _focus_appearance(design):
    """The design's focus appearance (created once by copying a generic library appearance). Raises when no library appearance exists - never a silent default colour."""
    import adsk.core
    for i in range(design.appearances.count):
        if design.appearances.item(i).name == FOCUS_APPEARANCE:
            return design.appearances.item(i)
    libs = adsk.core.Application.get().materialLibraries
    base = None
    for li in range(libs.count):
        lib = libs.item(li)
        for ai in range(lib.appearances.count):
            cand = lib.appearances.item(ai)
            if "Generic" in cand.name or "Opaque" in cand.name:
                base = cand
                break
        if base:
            break
    if base is None:
        for li in range(libs.count):
            if libs.item(li).appearances.count > 0:
                base = libs.item(li).appearances.item(0)
                break
    if base is None:
        raise RuntimeError("focus_ops: no library appearance to copy for %s" % FOCUS_APPEARANCE)
    app_ = design.appearances.addByCopy(base, FOCUS_APPEARANCE)
    r, g, b, _a = FOCUS_RGB
    for pi in range(app_.appearanceProperties.count):
        prop = app_.appearanceProperties.item(pi)
        if isinstance(prop, adsk.core.ColorProperty):
            prop.value = adsk.core.Color.create(int(r), int(g), int(b), 255)
            break
    return app_


def _markers_of(occ):
    return dict((occ.bRepBodies.item(j).name, occ.bRepBodies.item(j)) for j in range(occ.bRepBodies.count))


def ensure_area(root, area, bodies, force=False, app=None, log=None):
    """The area's `99 Focus N - <title>` component with one marker per region. Reused when it exists with exactly the
    expected marker names AND its stored fingerprint (echoes/focus_area_hash) matches the definition, and not `force`;
    otherwise every focus component of the same index is deleted and the component is (re)built. A marker whose
    source body is SOLID in this area is moved NUDGE_MM toward the area's camera (no z-fighting with its opaque
    host). Creates / replaces the area's named view. -> report dict."""
    import adsk.core
    import adsk.fusion
    t0 = time.time()
    want = [marker_name(area, k) for k in range(1, len(area["regions"]) + 1)]
    cname = component_name(area)
    fp = area_fingerprint(area)
    same = [(o, nm) for o, nm in focus_occurrences(root) if nm == cname or nm.startswith(component_prefix(area))]
    if not force and len(same) == 1 and same[0][1] == cname and sorted(_markers_of(same[0][0])) == sorted(want) \
            and _attr_value(same[0][0].component, AREA_HASH_ATTR) == fp:
        return {"component": cname, "reused": True, "markers": len(want), "seconds": round(time.time() - t0, 2)}
    design = root.parentDesign
    srcs = by_name(bodies, set(r["body"] for r in area["regions"]))
    solid = set(area_solid(area))
    toward = area_view(area)["dir"]
    tbm = adsk.fusion.TemporaryBRepManager.get()
    tmps = []                                     # every marker solid FIRST: a failing region leaves the design as it was
    for k, rg in enumerate(area["regions"], start=1):
        tmp = tbm.copy(srcs[rg["body"]])
        if not tbm.booleanOperation(tmp, tbm.createBox(_oriented_box(rg["box"])),
                                    adsk.fusion.BooleanTypes.IntersectionBooleanType):
            raise RuntimeError("focus_ops: %s region %d: the intersection failed" % (area["name"], k))
        if tmp.faces.count == 0 or tmp.lumps.count == 0:
            raise RuntimeError("focus_ops: %s region %d (%s x %r) is EMPTY - the box misses the body"
                               % (area["name"], k, rg["body"], rg["box"]))
        if rg["body"] in solid:
            m = adsk.core.Matrix3D.create()
            m.translation = adsk.core.Vector3D.create(*[NUDGE_MM / 10.0 * c for c in toward])
            if not tbm.transform(tmp, m):
                raise RuntimeError("focus_ops: %s region %d: the nudge toward the camera failed" % (area["name"], k))
        tmps.append((marker_name(area, k), tmp))
    for o, _nm in same:
        o.deleteMe()
    parametric = design.designType == adsk.fusion.DesignTypes.ParametricDesignType
    occ = root.occurrences.addNewComponent(adsk.core.Matrix3D.create())
    comp = occ.component
    comp.name = cname
    appearance = _focus_appearance(design) if tmps else None
    for mname, tmp in tmps:
        if parametric:
            bf = comp.features.baseFeatures.add()
            bf.startEdit()
            comp.bRepBodies.add(tmp, bf)
            bf.finishEdit()
            bf.name = mname
            if bf.bodies.count != 1:
                raise RuntimeError("focus_ops: %s: base feature holds %d bodies" % (mname, bf.bodies.count))
            mb = bf.bodies.item(0)
        else:
            mb = comp.bRepBodies.add(tmp)
        mb.name = mname
        mb.appearance = appearance
        mb.opacity = 1.0
    set_attr(comp, AREA_HASH_ATTR, fp)
    app = app or adsk.core.Application.get()
    _replace_named_view(design, _area_camera(app, area), cname)
    rep = {"component": cname, "reused": False, "markers": len(want), "seconds": round(time.time() - t0, 2)}
    if log:
        log("focus_ops: built %s (%d markers) in %.2f s" % (cname, len(want), rep["seconds"]))
    return rep


def verify_view(root, decl, active, overlays_on, before, ghost=GHOST, context=CONTEXT):
    """The skill's checks on the CURRENT view vs desired_state. -> (errors, metrics)."""
    errs, met = [], {}
    design = root.parentDesign
    bodies = real_bodies(root, decl)
    after = body_rows(bodies)
    met["real_bodies"] = len(after)
    if before is not None and after != before:
        errs.append("real bodies changed (set / volume / faces): %r" % sorted(set(after) ^ set(before)))
    want = desired_state(decl, active, overlays_on, [n for n, _b in bodies], ghost, context)
    bad_op = {}
    for n, b in bodies:
        if abs(b.opacity - want["opacity"][n]) > 1e-6:
            bad_op[n] = (round(b.opacity, 3), want["opacity"][n])
    if bad_op:
        errs.append("opacity (got, want): %r" % bad_op)
    met["opacity"] = {"ghost": sum(1 for v in want["opacity"].values() if v == ghost),
                      "context": sum(1 for v in want["opacity"].values() if v == context),
                      "one": sum(1 for v in want["opacity"].values() if v == 1.0)}
    named = by_name(bodies, set(want["hide"]) | set(want["show"]))
    for n in want["hide"]:
        if named[n].isLightBulbOn:
            errs.append("body %r should be hidden" % n)
    for n in want["show"]:
        if not named[n].isLightBulbOn:
            errs.append("body %r should be visible" % n)
    occs = focus_occurrences(root)
    vis = [nm for o, nm in occs if o.isLightBulbOn]
    met["focus_components"] = [nm for _o, nm in occs]
    met["visible"] = vis
    if len(occs) > MAX_FOCUS_AREAS:
        errs.append("%d focus components > %d" % (len(occs), MAX_FOCUS_AREAS))
    if vis != ([want["focus_visible"]] if want["focus_visible"] else []):
        errs.append("visible focus components %r != %r" % (vis, want["focus_visible"]))
    pres = overlay_presence(root, decl)
    met["overlays"] = dict((k, {"present": p, "on": on}) for k, (p, on) in pres.items())
    for k, (p, on) in pres.items():
        if p and on != want["overlays"][k]:
            errs.append("overlay %r on=%r, want %r" % (k, on, want["overlays"][k]))
    mk = {}
    if active:
        act = area_by_name(decl, active)
        occ = [o for o, nm in occs if nm == component_name(act)]
        if len(occ) != 1:
            errs.append("%s: %d components %r" % (active, len(occ), component_name(act)))
        else:
            got = _markers_of(occ[0])
            srcs = by_name(bodies, set(r["body"] for r in act["regions"]))
            solid = set(area_solid(act))
            lo, hi = [1e9] * 3, [-1e9] * 3
            for k, rg in enumerate(act["regions"], start=1):
                mn = marker_name(act, k)
                b = got.get(mn)
                if b is None:
                    errs.append("%s: marker %s missing (have %r)" % (active, mn, sorted(got)))
                    continue
                sb, bb = srcs[rg["body"]].boundingBox, b.boundingBox
                for i, ax in enumerate("xyz"):
                    lo[i] = min(lo[i], getattr(bb.minPoint, ax) * 10.0)
                    hi[i] = max(hi[i], getattr(bb.maxPoint, ax) * 10.0)
                # cm: 1e-3 mm, + the nudge of a marker on a solid host
                tol = 1e-4 + (NUDGE_MM / 10.0 if rg["body"] in solid else 0.0)
                inside = (bb.minPoint.x >= sb.minPoint.x - tol and bb.minPoint.y >= sb.minPoint.y - tol
                          and bb.minPoint.z >= sb.minPoint.z - tol and bb.maxPoint.x <= sb.maxPoint.x + tol
                          and bb.maxPoint.y <= sb.maxPoint.y + tol and bb.maxPoint.z <= sb.maxPoint.z + tol)
                app_name = b.appearance.name if b.appearance else None
                mk[mn] = {"source": rg["body"], "solid": bool(b.isSolid), "volume_mm3": round(b.volume * 1000.0, 3),
                          "inside_source_bbox": inside, "opacity": round(b.opacity, 3), "appearance": app_name}
                if not (b.isSolid and inside and b.volume > 0 and abs(b.opacity - 1.0) < 1e-9
                        and app_name in ACCEPTED_APPEARANCES):
                    errs.append("marker %s: %r" % (mn, mk[mn]))
            if act["regions"] and hi[0] > lo[0]:
                diag = math.sqrt(sum((hi[i] - lo[i]) ** 2 for i in range(3)))
                met["marker_extent_mm"] = round(diag, 2)
                if diag < MIN_MARKER_DIAG_MM:
                    errs.append("%s: the markers together span %.1f mm < %.1f mm - too small to read"
                                % (active, diag, MIN_MARKER_DIAG_MM))
        names = [design.namedViews.item(i).name for i in range(design.namedViews.count)]
        if names.count(component_name(act)) != 1:
            errs.append("named view %r count %d" % (component_name(act), names.count(component_name(act))))
    met["markers"] = mk
    names = [design.namedViews.item(i).name for i in range(design.namedViews.count)]
    met["named_views"] = [n for n in names if n.startswith(FOCUS_COMPONENT_PREFIX)]
    return errs, met


def reset_all_opacity(design):
    """Every body of EVERY component of the design back to opacity 1 (view-only; never deletes, never hides).
    -> number of bodies changed."""
    n = 0
    comps = design.allComponents
    for i in range(comps.count):
        bodies = comps.item(i).bRepBodies
        for j in range(bodies.count):
            b = bodies.item(j)
            if abs(b.opacity - 1.0) > 1e-9:
                b.opacity = 1.0
                n += 1
    return n


def reset_view(root, app=None, log=None):
    """OFF on ANY document (with or without a declaration): every body of every component opaque, every `99 Focus`
    component hidden; overlays untouched; `focus_active` = 'off' only where that attribute already exists. -> report."""
    t0 = time.time()
    design = root.parentDesign
    changed = reset_all_opacity(design)
    hidden = []
    for o, nm in focus_occurrences(root):
        if o.isLightBulbOn:
            o.isLightBulbOn = False
            hidden.append(nm)
    if root.attributes.itemByName(GROUP, ATTR_ACTIVE) is not None:
        write_active(root, "")
    try:
        import adsk.core
        (app or adsk.core.Application.get()).activeViewport.refresh()
    except Exception as e:                                    # a refresh is cosmetic; report it, never hide it
        if log:
            log("focus_ops: viewport refresh after Off failed: %r" % (e,))
    errs = []
    left = [nm for o, nm in focus_occurrences(root) if o.isLightBulbOn]
    if left:
        errs.append("focus components still visible: %r" % left)
    comps = design.allComponents
    faint = sum(1 for i in range(comps.count) for j in range(comps.item(i).bRepBodies.count)
                if abs(comps.item(i).bRepBodies.item(j).opacity - 1.0) > 1e-9)
    if faint:
        errs.append("%d bodies not opaque after Off" % faint)
    rep = {"ok": not errs, "active": "", "errors": errs, "reset_bodies": changed, "hidden": hidden, "built": [],
           "seconds": round(time.time() - t0, 2)}
    if log:
        log("focus_ops: OFF (any document): %d bodies reset, hidden %r in %.2f s" % (changed, hidden, rep["seconds"]))
    return rep


def apply_view(root, decl, active, overlays_on=None, force=(), ghost=None, context=None, app=None, log=None,
               verify=True, camera=True):
    """Make the view = (`active` area or '' for the normal view, `overlays_on` {overlay: bool}; None = keep the
    components' current light bulbs). `ghost` None = the declared (last used) value; `context` None =
    max(0.45, ghost). `force` = area names whose markers are rebuilt (the family operator after a plan change); the
    active area's markers are otherwise created only when missing (a re-ghost never rebuilds them). `camera` = put
    the viewport on the active area's named view (False for an overlay / ghost-only switch). The normal view first
    resets every body of every component to opacity 1 (Off works for the whole document). Writes + reads back
    `focus_active` / `focus_ghost` when the document carries the declaration. Never deletes a real body.
    -> report {ok, active, overlays, ghost, errors, ...}."""
    import adsk.core
    t0 = time.time()
    ghost = check_ghost(decl.get("ghost", GHOST) if ghost is None else ghost)
    context = context_for(ghost) if context is None else context
    pres = overlay_presence(root, decl)
    if overlays_on is None:
        overlays_on = dict((k, on) for k, (_p, on) in pres.items())
    overlays_on = dict((o["name"], bool(overlays_on.get(o["name"], False))) for o in decl["overlays"])
    absent_on = [k for k, on in overlays_on.items() if on and not pres[k][0]]
    if absent_on:
        raise FocusError("focus_ops: overlay(s) %r switched on but their component is not in the document" % absent_on)
    if active:
        area_by_name(decl, active)
    need = set(referenced_bodies(decl, active))
    for n in force:
        need.update(r["body"] for r in area_by_name(decl, n)["regions"])
    bodies = real_bodies(root, decl)
    by_name(bodies, need)                                     # missing / ambiguous -> FocusError, nothing changed yet
    before = body_rows(bodies) if verify else None
    app = app or adsk.core.Application.get()
    built = []
    for n in sorted(set(force) | ({active} if active else set()), key=lambda x: area_by_name(decl, x)["index"]):
        built.append(ensure_area(root, area_by_name(decl, n), bodies, force=(n in force), app=app, log=log))
    if not active:
        reset_all_opacity(root.parentDesign)
    want = desired_state(decl, active, overlays_on, [n for n, _b in bodies], ghost, context)
    for n, b in bodies:
        _set_opacity(b, want["opacity"][n])
    named = by_name(bodies, set(want["hide"]) | set(want["show"]))
    for n in want["hide"]:
        _set_visible(named[n], False)
    for n in want["show"]:
        _set_visible(named[n], True)
    for o, nm in focus_occurrences(root):
        o.isLightBulbOn = (nm == want["focus_visible"])
    for ov in decl["overlays"]:
        for o in overlay_occurrences(root, ov):
            o.isLightBulbOn = want["overlays"][ov["name"]]
    if active:
        act = area_by_name(decl, active)
        names = [root.parentDesign.namedViews.item(i).name for i in range(root.parentDesign.namedViews.count)]
        if camera or names.count(component_name(act)) != 1:
            _replace_named_view(root.parentDesign, _area_camera(app, act), component_name(act))
        if camera:
            app.activeViewport.camera = _area_camera(app, act)
    app.activeViewport.refresh()
    declared = root.attributes.itemByName(GROUP, ATTR_AREAS) is not None
    if declared:
        write_active(root, active)
        write_ghost(root, ghost)
    rep = {"active": active, "overlays": want["overlays"], "ghost": ghost, "built": built, "errors": [],
           "metrics": {}}
    if verify:
        errs, met = verify_view(root, decl, active, overlays_on, before, ghost, context)
        if declared:
            stored = _attr_value(root, ATTR_ACTIVE)
            if stored != (active or OFF):
                errs.append("stored %s/%s = %r, want %r" % (GROUP, ATTR_ACTIVE, stored, active or OFF))
        rep["errors"], rep["metrics"] = errs, met
    rep["ok"] = not rep["errors"]
    rep["seconds"] = round(time.time() - t0, 2)
    if log:
        log("focus_ops: view active=%r overlays=%r ghost=%.2f in %.2f s (%d errors)"
            % (active, want["overlays"], ghost, rep["seconds"], len(rep["errors"])))
    return rep


def switch(root, area=None, overlay=None, on=None, ghost=None, force=(), context=None, app=None, log=None):
    """Switch the view of a document that DECLARES focus areas (the server / palette path): `area` (a name or 'off'),
    `overlay` + `on`, `ghost` (alone = re-ghost the active area, no marker rebuild, no camera move). Raises FocusError
    (before any change) when the document declares nothing, or on an unknown area / overlay / a bad ghost."""
    decl = read_declaration(root)
    if decl is None:
        raise FocusError(no_declaration_message(root))
    if ghost is not None:
        ghost = check_ghost(ghost)
    pres = overlay_presence(root, decl)
    new_active, new_ov = plan_switch(decl, decl["active"], dict((k, on_) for k, (_p, on_) in pres.items()),
                                     area=area, overlay=overlay, on=on,
                                     present=dict((k, p) for k, (p, _on) in pres.items()), ghost=ghost)
    if area is None and overlay is None and not new_active:
        # a ghost change in the normal view: nothing is ghosted - store the value for the next area, change no view
        write_ghost(root, ghost)
        return {"ok": True, "active": "", "overlays": new_ov, "ghost": ghost, "built": [], "errors": [],
                "metrics": {}, "seconds": 0.0, "warnings": decl["warnings"],
                "note": "focus is off - the ghost value is stored for the next area"}
    rep = apply_view(root, decl, new_active, new_ov, force=force, ghost=ghost, context=context, app=app, log=log,
                     camera=(area is not None and area != OFF))
    rep["warnings"] = decl["warnings"]
    return rep


def detect_active(root, decl):
    """The area whose focus component is visible now ('' for none). FocusError when more than one is visible."""
    vis = [nm for o, nm in focus_occurrences(root) if o.isLightBulbOn]
    hits = [a["name"] for a in decl["areas"] if component_name(a) in vis]
    if len(vis) > 1:
        raise FocusError("focus_ops: %d focus components visible %r - not one view" % (len(vis), vis))
    return hits[0] if hits else ""


NO_AREAS_NOTE = "no focus areas declared in this document - Off resets the view"


def state(root):
    """GET /api/focus: {ok, document, areas: [{name, title, index, generated}], active, ghost, overlays: [{name,
    title, present, on}], warnings[, note]} + (additive) components: [{name, title, group}],
    component_active. A document without a declaration answers ok:true, areas [] + a note (the card then shows only
    Off). Read-only."""
    doc = document_name(root)
    decl = read_declaration(root)
    if decl is None:
        out = {"ok": True, "document": doc, "areas": [], "active": "", "overlays": [], "warnings": [],
               "ghost": parse_ghost(_attr_value(root, ATTR_GHOST))[0], "declared": False, "note": NO_AREAS_NOTE}
        return _with_components(root, out)
    comps = set(nm for _o, nm in focus_occurrences(root))
    pres = overlay_presence(root, decl)
    out = {"ok": True, "document": doc, "active": decl["active"], "ghost": decl["ghost"], "declared": True,
           "warnings": decl["warnings"],
           "areas": [{"name": a["name"], "title": a["title"], "index": a["index"],
                      "generated": component_name(a) in comps} for a in decl["areas"]],
           "overlays": [{"name": o["name"], "title": o["title"], "present": pres[o["name"]][0],
                         "on": pres[o["name"]][1]} for o in decl["overlays"]]}
    return _with_components(root, out)


class FocusTargetChanged(RuntimeError):
    """The active document is no longer the design the caller checked. Nothing was changed."""


def _same_design(a, b):
    """Identity that survives Fusion's proxy objects: `is` first, `==` second; an error counts as 'different'."""
    if a is None or b is None:
        return False
    try:
        return a is b or bool(a == b)
    except Exception:
        return False


def run_request(app, payload, design=None):
    """THE entry of GET / POST /api/focus and of the palette's Focus view card (main thread only).
    payload = {"action": "get"} | {"action": "set", "area": name | "off", "overlay": name, "on": bool, "ghost": 0..0.6}.
    `design` = the design the caller already checked (the server passes the driver-owned design it tested). When
    given, every write goes to THAT design and never to a second read of `app.activeProduct`; a 'set' first proves
    the active product is still that design (the viewport camera belongs to the active document) and raises
    FocusTargetChanged before any change otherwise. Without `design` the ACTIVE design is used (direct ops callers).
    Never switches documents, never clears, never saves, never opens a dialog.
    'off' works on EVERY document (reset_view when nothing is declared, or the declaration is unreadable).
    -> state() (+ for 'set': ok, active, ghost, seconds, errors, built[, note]). FocusError -> ok:false + error,
    nothing changed."""
    import adsk.fusion
    checked = design is not None
    if not checked:
        design = adsk.fusion.Design.cast(app.activeProduct)
    if design is None:
        return {"ok": False, "document": None, "areas": [], "active": "", "overlays": [], "warnings": [],
                "error": "no active Fusion design", "errors": ["no active Fusion design"]}
    root = design.rootComponent
    payload = payload or {}
    action = payload.get("action") or "get"
    if action == "get":
        return state(root)
    if action != "set":
        raise FocusError("focus_ops: unknown action %r (expected 'get' or 'set')" % (action,))
    if checked and not _same_design(adsk.fusion.Design.cast(app.activeProduct), design):
        raise FocusTargetChanged("refusing to change the focus view: the active document changed after the "
                                 "ownership check. Nothing was changed.")
    t0 = time.time()
    area, overlay, on, ghost = payload.get("area"), payload.get("overlay"), payload.get("on"), payload.get("ghost")
    component = payload.get("component")
    # COMPONENT FOCUS (additive): a `component` request, or a ghost alone while a component is active
    if component is not None or (area is None and overlay is None and ghost is not None
                                 and component_active_name(root)):
        return run_component_request(app, root, component, ghost, area=area, overlay=overlay, t0=t0)
    warn = []
    try:
        try:
            decl = read_declaration(root)
        except FocusError as e:
            if area != OFF or overlay is not None:
                raise
            decl, warn = None, ["the declaration is unreadable (%s) - Off reset the view only" % e]
        if decl is None:
            if overlay is not None or area not in (None, OFF):
                raise FocusError(no_declaration_message(root))
            if area == OFF:
                rep = reset_view(root, app=app)
            else:                                           # a ghost alone with nothing declared: nothing to do
                check_ghost(ghost)
                rep = {"ok": True, "active": "", "errors": [], "built": [], "seconds": 0.0,
                       "note": "no focus areas declared - the ghost slider has nothing to ghost"}
        else:
            rep = switch(root, area=area, overlay=overlay, on=on, ghost=ghost, app=app)
        if area is not None:
            clear_component_active(root)                    # area focus and component focus are exclusive
    except FocusError as e:
        try:
            out = state(root)
        except FocusError:                                    # the declaration itself is unreadable
            out = {"document": document_name(root), "areas": [], "active": "", "overlays": [], "warnings": []}
        out.update({"ok": False, "error": str(e), "errors": [str(e)], "seconds": round(time.time() - t0, 2)})
        return out
    try:
        out = state(root)
    except FocusError as e:                                   # an unreadable declaration after an Off
        out = {"ok": True, "document": document_name(root), "areas": [], "active": "", "overlays": [],
               "warnings": [str(e)]}
    # `active` / `ghost` come from the DOCUMENT (state() read them back), never from the request
    errs = list(rep["errors"])
    if out.get("active", "") != rep["active"]:
        errs.append("the document reads focus_active %r after switching to %r" % (out.get("active"), rep["active"]))
    out.update({"ok": not errs, "errors": errs, "seconds": rep["seconds"], "built": rep["built"],
                "warnings": list(out.get("warnings") or []) + warn + list(rep.get("warnings") or [])})
    if rep.get("note"):
        out["note"] = rep["note"]
    if errs:
        out["error"] = "; ".join(errs)
    return out


# ================================================================================================= component focus
# COMPONENT FOCUS. ADDITIVE to the area contract above:
#
#   component_focus         JSON list, any length, of {name, title, group, bodies: [selector], camera?: {eye, target,
#                           up, extent_mm}} (mm, assembly frame). A selector is
#                             "<body name>"                 one body (unique in the document),
#                             "<component name>:<body>"     one body qualified by its own component (the families'
#                                                           notation, e.g. "Lid:Handle"),
#                             "component:<occurrence>"      every body under ONE occurrence, matched by its occurrence
#                                                           name ("Lid:1") or its component name.
#                           A missing or ambiguous selector is a FocusError before anything changes.
#   component_focus_active  the active component's name, or "off" (never stored empty).
#
# View rule (component_desired_state): the component's bodies at opacity 1.0, every other body of the design at the
# ghost opacity (focus_ghost, the same slider), every `99 Focus` component hidden, no markers; the camera framed on the
# component's bounding box (FRAME_FACTOR x its diagonal, clamped to FRAME_RANGE_MM, from the live camera's direction)
# unless the entry gives a camera. Component focus and area focus are EXCLUSIVE: a component switch stores
# focus_active = off (where it exists), an area request stores component_focus_active = off. Off = reset_view.
ATTR_COMPONENTS = "component_focus"
ATTR_COMPONENT_ACTIVE = "component_focus_active"
COMPONENT_KEYS = ("name", "title", "group", "bodies")
COMPONENT_SELECTOR = "component:"
DEFAULT_VIEW_DIR = tuple(c / math.sqrt(3.0) for c in (1.0, -1.0, 1.0))   # iso from +X -Y +Z (no live camera direction)


def validate_components(components):
    """Fail loudly on a malformed component list (any length, empty = none declared)."""
    if not isinstance(components, list):
        raise FocusError("focus_ops: component focus must be a list, got %s" % type(components).__name__)
    errs = []
    names = [c.get("name") if isinstance(c, dict) else None for c in components]
    if len(set(names)) != len(names):
        errs.append("duplicate component names %r" % sorted(set(n for n in names if names.count(n) > 1), key=str))
    for c in components:
        if not isinstance(c, dict):
            errs.append("a component entry is not an object: %r" % (c,))
            continue
        nm = c.get("name")
        miss = [k for k in COMPONENT_KEYS if k not in c]
        if miss:
            errs.append("%s: missing %r" % (nm, miss))
            continue
        if not isinstance(nm, str) or not nm.strip() or nm == OFF:
            errs.append("bad component name %r ('%s' is reserved)" % (nm, OFF))
        for k in ("title", "group"):
            if not isinstance(c[k], str) or not c[k].strip():
                errs.append("%s: %s must be a non-empty string" % (nm, k))
        b = c["bodies"]
        if not isinstance(b, list) or not b or not all(isinstance(x, str) and x.strip() for x in b):
            errs.append("%s: bodies must be a non-empty list of selectors" % nm)
        elif any(x.startswith(COMPONENT_SELECTOR) and not x[len(COMPONENT_SELECTOR):].strip() for x in b):
            errs.append("%s: empty '%s' selector" % (nm, COMPONENT_SELECTOR))
        cam = c.get("camera")
        if cam is not None:
            try:
                if len(cam["up"]) != 3 or len(cam["eye"]) != 3 or len(cam["target"]) != 3:
                    errs.append("%s: camera eye / target / up need 3 numbers" % nm)
                elif math.dist(cam["eye"], cam["target"]) < 1.0:
                    errs.append("%s: camera eye == target" % nm)
                _norm(tuple(float(x) for x in cam["up"]))
                if not float(cam["extent_mm"]) > 0:
                    errs.append("%s: camera extent_mm %r" % (nm, cam["extent_mm"]))
            except (KeyError, TypeError, ValueError, IndexError) as e:
                errs.append("%s: bad camera %r (%s)" % (nm, cam, e))
    if errs:
        raise FocusError("focus_ops: invalid component focus: %s" % "; ".join(errs))
    return True


def parse_components(raw, active_raw=None):
    """Raw attribute strings -> {components, active, warnings}; None when `raw` is None (nothing declared)."""
    if raw is None:
        return None
    comps = _loads(raw, ATTR_COMPONENTS)
    validate_components(comps)
    warnings = []
    active = "" if active_raw in (None, "", OFF) else active_raw
    if active and active not in [c["name"] for c in comps]:
        warnings.append("%s/%s = %r is not a declared component - read as off" % (GROUP, ATTR_COMPONENT_ACTIVE, active))
        active = ""
    return {"components": comps, "active": active, "warnings": warnings}


def component_by_name(cdecl, name):
    for c in cdecl["components"]:
        if c["name"] == name:
            return c
    raise FocusError("focus_ops: unknown component %r (declared: %s)" % (name, [c["name"] for c in cdecl["components"]]))


def component_groups(components):
    """[(group, [entry, ...])] in the order the groups first appear (the dropdown's optgroups). PURE."""
    out = []
    for c in components:
        for g, lst in out:
            if g == c["group"]:
                lst.append(c)
                break
        else:
            out.append((c["group"], [c]))
    return out


def component_desired_state(keys, selected, ghost=GHOST):
    """{key: opacity}: the selected bodies 1.0, every other body `ghost`. PURE."""
    sel = set(selected)
    return dict((k, (1.0 if k in sel else ghost)) for k in keys)


def component_view(entry, bbox_mm, live_dir=None, live_up=None):
    """The camera for a component (PURE): the entry's own camera when it has one (target / extent as given), else
    target = the centre of `bbox_mm` ((lo, hi), mm), frame = FRAME_FACTOR x its diagonal (clamped), the view
    direction of the live camera (or DEFAULT_VIEW_DIR), up orthogonalised (Z, else Y / X)."""
    cam = entry.get("camera")
    if cam:
        d = _norm(tuple(cam["eye"][i] - cam["target"][i] for i in range(3)))
        target, frame, up = tuple(cam["target"]), float(cam["extent_mm"]), tuple(cam["up"])
        dist = math.dist(cam["eye"], cam["target"])
    else:
        lo, hi = bbox_mm
        target = tuple(0.5 * (lo[i] + hi[i]) for i in range(3))
        diag = math.sqrt(sum((hi[i] - lo[i]) ** 2 for i in range(3)))
        frame = min(max(FRAME_FACTOR * diag, FRAME_RANGE_MM[0]), FRAME_RANGE_MM[1])
        d = _norm(live_dir) if live_dir else DEFAULT_VIEW_DIR
        up = tuple(live_up) if live_up else (0.0, 0.0, 1.0)
        dist = max(2.0 * frame, 100.0)
    upo = None
    for cand in (up, (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)):   # up along the view: the next axis
        dot = sum(cand[i] * -d[i] for i in range(3))
        upo = tuple(cand[i] + dot * d[i] for i in range(3))
        if math.sqrt(sum(c * c for c in upo)) > 1e-6:
            break
    return {"target": target, "dir": d, "up": _norm(upo), "frame_mm": frame, "distance_mm": dist}


def read_components(root):
    """The document's component declaration, or None when it declares none."""
    return parse_components(_attr_value(root, ATTR_COMPONENTS), _attr_value(root, ATTR_COMPONENT_ACTIVE))


def write_component_declaration(root, components, active=""):
    """Write (replace) echoes/component_focus + component_focus_active ('off' unless `active`), each read back; returns
    the declaration READ BACK. A family build / checks job calls it after every build (a clean-slate rebuild makes a
    stored active component stale, so the default is off). Declaration only - the view is not touched."""
    validate_components(components)
    if active and active not in [c["name"] for c in components]:
        raise FocusError("focus_ops: active component %r is not declared" % (active,))
    set_attr(root, ATTR_COMPONENTS, json.dumps(components, sort_keys=True))
    set_attr(root, ATTR_COMPONENT_ACTIVE, active or OFF)
    got = read_components(root)
    if got is None or [c["name"] for c in got["components"]] != [c["name"] for c in components] \
            or got["active"] != (active or ""):
        raise RuntimeError("focus_ops: the component declaration did not read back")
    return got


def component_active_name(root):
    """The stored active component ('' for off / none / an unreadable declaration - the area path then runs)."""
    try:
        cd = read_components(root)
    except FocusError:
        return ""
    return cd["active"] if cd else ""


def clear_component_active(root):
    """component_focus_active = off where it is declared (an area request, Off). No-op elsewhere."""
    if root.attributes.itemByName(GROUP, ATTR_COMPONENT_ACTIVE) is not None \
            and _attr_value(root, ATTR_COMPONENT_ACTIVE) != OFF:
        set_attr(root, ATTR_COMPONENT_ACTIVE, OFF)


def _with_components(root, out):
    """state() + components / component_active (additive keys; a malformed declaration is a warning here and a
    FocusError on a component request)."""
    out["warnings"] = list(out.get("warnings") or [])
    try:
        cd = read_components(root)
    except FocusError as e:
        out.update({"components": [], "component_active": ""})
        out["warnings"].append(str(e))
        return out
    if cd is None:
        out.update({"components": [], "component_active": ""})
        return out
    out["components"] = [{"name": c["name"], "title": c["title"], "group": c["group"]} for c in cd["components"]]
    out["component_active"] = cd["active"]
    out["warnings"].extend(cd["warnings"])
    return out


def component_rows(root):
    """Every body of the design in assembly context except focus components / FOCUS_ bodies -> [{name, qual, chain,
    body}]; qual = '<own component name>:<body name>', chain = [(path, occurrence name, component name)] of the
    occurrences above the body (root bodies: qual = name, chain [])."""
    rows = []
    for j in range(root.bRepBodies.count):
        b = root.bRepBodies.item(j)
        if not is_focus_name(b.name):
            rows.append({"name": b.name, "qual": b.name, "chain": [], "body": b})

    def walk(occ, path, chain):
        cname = occ.component.name
        if is_focus_name(cname):
            return
        chain = chain + [(path, getattr(occ, "name", None), cname)]
        for j in range(occ.bRepBodies.count):
            b = occ.bRepBodies.item(j)
            if not is_focus_name(b.name):
                rows.append({"name": b.name, "qual": "%s:%s" % (cname, b.name), "chain": chain, "body": b})
        for j in range(occ.childOccurrences.count):
            walk(occ.childOccurrences.item(j), "%s/%d" % (path, j), chain)

    for i, o in enumerate(_root_occurrences(root)):
        walk(o, str(i), [])
    return rows


def resolve_component(entry, rows):
    """The row indices of the entry's bodies. FocusError (nothing changed) on a missing / ambiguous selector."""
    sel, miss, amb = set(), [], []
    for s in entry["bodies"]:
        if s.startswith(COMPONENT_SELECTOR):
            t = s[len(COMPONENT_SELECTOR):].strip()
            occs = set()
            for r in rows:
                for path, oname, cname in r["chain"]:
                    if t in (oname, cname):
                        occs.add(path)
            top = set(p for p in occs if not any(p.startswith(q + "/") for q in occs))
            if not top:
                miss.append(s)
            elif len(top) > 1:
                amb.append("%s (%d occurrences)" % (s, len(top)))
            else:
                p = top.pop()
                sel.update(i for i, r in enumerate(rows) if any(c[0] == p for c in r["chain"]))
        else:
            hits = [i for i, r in enumerate(rows) if s in (r["name"], r["qual"])]
            if not hits:
                miss.append(s)
            elif len(hits) > 1:
                amb.append("%s (%d bodies: %s)" % (s, len(hits), sorted(set(rows[i]["qual"] for i in hits))))
            else:
                sel.add(hits[0])
    if miss or amb:
        raise FocusError("focus_ops: component %r: selectors missing %r / ambiguous %r in the standing build"
                         % (entry["name"], miss, amb))
    return sorted(sel)


def _bbox_of(bodies):
    lo, hi = [1e18] * 3, [-1e18] * 3
    for b in bodies:
        bb = b.boundingBox
        for i, ax in enumerate("xyz"):
            lo[i] = min(lo[i], getattr(bb.minPoint, ax) * 10.0)
            hi[i] = max(hi[i], getattr(bb.maxPoint, ax) * 10.0)
    return tuple(lo), tuple(hi)


def _live_dir_up(c):
    """(target -> eye direction, up) of the live camera, or (None, None) when it cannot be read (then the default
    iso direction frames the component - reported in the metrics as `view_dir`)."""
    try:
        d = tuple(float(getattr(c.eye, a)) - float(getattr(c.target, a)) for a in "xyz")
        up = tuple(float(getattr(c.upVector, a)) for a in "xyz")
        _norm(d)
        _norm(up)
        return d, up
    except (AttributeError, TypeError, ValueError, FocusError):
        return None, None


def _component_camera(app, entry, bodies):
    import adsk.core
    c = app.activeViewport.camera
    c.isSmoothTransition = False
    d, up = _live_dir_up(c)
    v = component_view(entry, _bbox_of(bodies), d, up)
    eye = framed_eye(v, _perspective_angle(c))
    c.eye = adsk.core.Point3D.create(*[x / 10.0 for x in eye])
    c.target = adsk.core.Point3D.create(*[x / 10.0 for x in v["target"]])
    c.upVector = adsk.core.Vector3D.create(*v["up"])
    c.isFitView = False
    c.viewExtents = 0.5 * v["frame_mm"] / 10.0
    v["view_dir"] = "entry camera" if entry.get("camera") else ("live camera" if d else "default iso")
    return c, v


def apply_component(root, cdecl, name, ghost=None, app=None, camera=True, log=None):
    """Make the view = component `name` in focus (see the section header). -> report {ok, component, ghost, errors,
    seconds, metrics}. Every selector is resolved BEFORE anything changes."""
    import adsk.core
    t0 = time.time()
    entry = component_by_name(cdecl, name)
    ghost = check_ghost(parse_ghost(_attr_value(root, ATTR_GHOST))[0] if ghost is None else ghost)
    rows = component_rows(root)
    sel = resolve_component(entry, rows)
    app = app or adsk.core.Application.get()
    want = component_desired_state(range(len(rows)), sel, ghost)
    for i, r in enumerate(rows):
        _set_opacity(r["body"], want[i])
    for o, _nm in focus_occurrences(root):
        o.isLightBulbOn = False
    if root.attributes.itemByName(GROUP, ATTR_ACTIVE) is not None:
        write_active(root, "")                                    # exclusive with area focus
    set_attr(root, ATTR_COMPONENT_ACTIVE, entry["name"])
    write_ghost(root, ghost)
    met = {"bodies": len(rows), "selected": len(sel)}
    if camera:
        cam, v = _component_camera(app, entry, [rows[i]["body"] for i in sel])
        app.activeViewport.camera = cam
        met.update({"frame_mm": round(v["frame_mm"], 2), "view_dir": v["view_dir"]})
    app.activeViewport.refresh()
    errs = []
    bad = [(rows[i]["qual"], round(r["body"].opacity, 3), want[i]) for i, r in enumerate(rows)
           if abs(r["body"].opacity - want[i]) > 1e-6]
    if bad:
        errs.append("%d bodies with the wrong opacity (body, got, want): %r" % (len(bad), bad[:12]))
    vis = [nm for o, nm in focus_occurrences(root) if o.isLightBulbOn]
    if vis:
        errs.append("focus components still visible: %r" % vis)
    if _attr_value(root, ATTR_COMPONENT_ACTIVE) != entry["name"]:
        errs.append("stored %s/%s = %r, want %r" % (GROUP, ATTR_COMPONENT_ACTIVE,
                                                    _attr_value(root, ATTR_COMPONENT_ACTIVE), entry["name"]))
    rep = {"ok": not errs, "component": entry["name"], "ghost": ghost, "errors": errs, "metrics": met,
           "seconds": round(time.time() - t0, 2)}
    if log:
        log("focus_ops: component %r (%d of %d bodies) ghost=%.2f in %.2f s (%d errors)"
            % (entry["name"], len(sel), len(rows), ghost, rep["seconds"], len(errs)))
    return rep


def switch_component(root, component=None, ghost=None, app=None, log=None):
    """The component half of a 'set': `component` = a declared name or 'off'; None + `ghost` = re-ghost the active
    component (no camera move). FocusError before any change on an undeclared document / unknown name / bad ghost.
    'off' works on every document (= reset_view + component_focus_active off where declared)."""
    if ghost is not None:
        ghost = check_ghost(ghost)
    if component == OFF:
        rep = reset_view(root, app=app, log=log)
        clear_component_active(root)
        rep["component"] = ""
        return rep
    cd = read_components(root)
    if cd is None:
        raise FocusError("focus_ops: document %r declares no component focus (root attribute %s/%s is missing)"
                         % (document_name(root), GROUP, ATTR_COMPONENTS))
    if component is None:
        if not cd["active"]:
            raise FocusError("focus_ops: no component is active - nothing to re-ghost")
        return apply_component(root, cd, cd["active"], ghost=ghost, app=app, camera=False, log=log)
    return apply_component(root, cd, component, ghost=ghost, app=app, camera=True, log=log)


def run_component_request(app, root, component, ghost, area=None, overlay=None, t0=None):
    """run_request's component branch -> state() + {ok, errors, seconds, built: [], component}. A FocusError comes
    back as ok:false + error (nothing changed)."""
    t0 = time.time() if t0 is None else t0
    try:
        if component is not None and (area is not None or overlay is not None):
            raise FocusError("focus_ops: 'component' cannot be combined with 'area' / 'overlay'")
        if component is not None and (not isinstance(component, str) or not component.strip()):
            raise FocusError("focus_ops: 'component' must be a declared component name or 'off', got %r" % (component,))
        rep = switch_component(root, component.strip() if component is not None else None, ghost, app=app)
    except FocusError as e:
        try:
            out = state(root)
        except FocusError:                                        # the AREA declaration itself is unreadable
            out = _with_components(root, {"document": document_name(root), "areas": [], "active": "",
                                          "overlays": [], "warnings": []})
        out.update({"ok": False, "error": str(e), "errors": [str(e)], "seconds": round(time.time() - t0, 2)})
        return out
    try:
        out = state(root)
    except FocusError as e:
        out = _with_components(root, {"ok": True, "document": document_name(root), "areas": [], "active": "",
                                      "overlays": [], "warnings": [str(e)]})
    errs = list(rep["errors"])
    if out.get("component_active", "") != rep["component"]:
        errs.append("the document reads component_focus_active %r after switching to %r"
                    % (out.get("component_active"), rep["component"]))
    out.update({"ok": not errs, "errors": errs, "seconds": rep["seconds"], "built": [], "component": rep["component"]})
    if errs:
        out["error"] = "; ".join(errs)
    return out
