"""
TE Sign v3 — INVISIBLE fastening (PURE/§4; F1 v2 = CHUNK 1).

F1 (Tier-1) — TOP-SANDWICH fastener (CHUNK 1 fix): F1 fastens ONLY the top
sandwich (panels_base + polycarb + top design) as a self-contained unit. The
screw is driven from the panels_base BOTTOM face UP into a knife-thread INSERT set
in the top design — it does NOT cross the back panel or the walls. The sandwich
stack is 19.05 mm (PANEL_BASE_THICKNESS_MM at 3/4" stock; the polycarb sits in the
base rebate and adds no travel), so the F1 screw is a CONSTANT 1" (25.4 mm, 1/4"-20)
BUTTON-HEAD cap screw, n-INDEPENDENT, giving engagement 10.35 mm at cb 4.0. Nothing
shows on the front.

F2 (Tier-2) — base->wall fastener (UNCHANGED): a base screw driven from the back
crosses the back panel + (n-1) seat layers and threads into an insert in the
panels_base border ring. That path is GOOD and frozen — CHUNK 1 does not touch it.

This module owns:
  * the fastener PARAMS + defaults (schema-driven, single source),
  * PLACEMENT of `fastener_count_per_half` screws per half, evenly spaced by arc
    length along the wall-ring groove-band CENTERLINE (te_sign_v3_walls), with
    KEEP-OUTS: >= 40 mm from the seam, >= 2*insert_od from any dowel, >= 15 mm
    from any LED, and strictly OUTSIDE every locked panel polygon,
  * a wall BOSS disc where the land is too narrow (else it raises),
  * `validate_fastener_configs(cfg, n, ...)` — the cross-validation matrix
    (rows 1-11), each row RAISING with the offending numbers on a breach (P0: loud).
    Row 7 (fastener xy keep-outs) re-asserts per point when the geometry context is
    supplied; row 11 gates explicit GT inserts on panels_base being enabled.

PURE Python — NO external geometry libraries, so this module imports inside Fusion's
embedded interpreter. The keep-out distance / point-in-polygon tests use
te_sign_v3_outline (pure) + walls.offset_polygon_inward (pure cavity inset).
Deterministic. z is te_sign_v3_stack's; this module is 2D placement + the config
matrix (which reaches into stack for the z-dependent engagement check).
"""
import math

import te_sign_v3_stack as stack
import te_sign_v3_walls as walls
import te_sign_v3_dowels as dowels
import te_sign_v3_outline as outline
import te_sign_v3_panels as panels


# R1: how far (mm) to EXTEND each panels_base came-strip centerline past its
# endpoints before intersecting it with the base ring loop — so a strip whose
# drawn centerline stops just shy of the ring still yields the node where its axis
# WOULD meet the ring. 60 mm comfortably bridges the ~40 mm border-band gap while
# staying local (a strip that misses the ring by > 60 mm contributes no node).
NODE_PROJECTION_EXT_MM = 60.0


# --------------------------------------------------------------------------- #
#  Fastener params + defaults (EXACTLY these numbers)
# --------------------------------------------------------------------------- #
FASTENER_DEFAULTS = {
    "fastener_count_per_half": 6,
    "screw_diameter_mm": 6.35,        # 1/4"
    "screw_length_mm": 25.4,          # 1" 1/4"-20 BUTTON-HEAD cap screw (F1 v2, n-INDEPENDENT)
    "screw_counterbore_mm": 4.0,      # F1 BHCS head recess (h~3.35 hides in 4.0; row-16 web 8.7)
    "base_screw_counterbore_mm": 6.35,# F2 SHCS rear recess in the back panel (kept fully hidden)
    "screw_clearance_mm": 7.5,        # clearance-hole dia (screw < clear <= screw+2)
    "screw_head_cb_dia_mm": 14.0,     # screw-head counterbore dia (SINGLE source; consumers read it here)
    "insert_od_mm": 12.7,             # knife-thread insert OD (1/4"-20)
    "insert_length_mm": 12.7,         # insert length
    "wall_boss_width_mm": 0.0,        # 0 = boss OFF (added only where land is narrow)
    "seam_keepout_mm": 40.0,          # >= 40 mm from the seam
    "led_keepout_mm": 15.0,           # >= 15 mm from any LED
    # F1 (Tier-1) auto axis inset (mm from the outline). CHUNK 1: F1 now fastens the
    # top sandwich (base bottom -> top-design insert), so the valid band is the
    # counterbore-on-the-border-ring band tier1_band_bounds_mm() = [25.1, 31.1]:
    # a Ø14 head counterbore in the base bottom must clear the lip inner edge
    # (lip+fit+cb_dia/2) and the outline (wall_thk-cb_dia/2). The default 27.85 sits
    # inside it, so PLACEMENT IS UNCHANGED from the pre-CHUNK-1 ring. Enforced in-band
    # by validate_fastener_configs row 15 (cfg-only).
    "fastener_axis_inset_mm": 27.85,  # inside the F1 band [25.1, 31.1]; placement unchanged
    "top_design_thickness_mm": stack.TOP_DESIGN_THICKNESS_MM,   # 19.05 (3/4", follows stack)
    "pb_border_width_mm": 20.0,       # panels_base border (groove band = border+fit)
    "pb_fit_clearance_mm": 0.5,
    "pb_poly_thickness_mm": stack.PANEL_POLY_THICKNESS_MM,      # 6.35
    "top_design_web_min_mm": 5.0,     # solid web in front of a blind insert (web 5.35 in a 3/4" top; depth-stop drill)
    # --- TIER-2 base fastening (two-tier system, chunk 1) --------------------
    "base_fastener_count_per_half": 4,   # base screws per seam half
    "base_screw_length_mm": 101.6,       # 4" (Tier-2 stock; base_screw_stack_mm(n)+6.35 at n=5)
    "base_axis_inset_mm": 24.9,          # base ring inset; keeps the Ø12.7 T2 insert clear of the 3/16" rebate (24.9+6.35 <= 38.1-4.7625)
    "base_web_under_rebate_min_mm": 4.0, # min solid web under the rebate ledge
    "pb_rebate_width_mm": 4.7625,        # panels_base rebate-ledge radial width (3/16"; mirror pb_rebate_width_in 0.1875)
    # R1: SNAP Tier-2 base fasteners onto the strip<->wall NODES (where a came-strip
    # centerline meets the base ring), so each base screw lands under a holder strip
    # (solid wood both sides). Escape hatch: False => pure arc-resample placement.
    "base_snap_to_nodes": True,
}


def get_defaults():
    """A fresh copy of the fastener defaults (never hand-roll these elsewhere)."""
    return dict(FASTENER_DEFAULTS)


def _cfg(cfg=None):
    """Merge a partial cfg over the defaults (loud on unknown keys)."""
    out = dict(FASTENER_DEFAULTS)
    for k, v in (cfg or {}).items():
        if k not in out:
            raise ValueError(f"fasteners: unknown config key {k!r}")
        out[k] = v
    return out


# --------------------------------------------------------------------------- #
#  Keep-out sources (LED positions + panel polygons), scaled to the sign size
# --------------------------------------------------------------------------- #
def _load_leds_and_panels_raw():
    """Read LED positions + panel polygons DIRECTLY from the designer JSON (the
    SAME single source te_sign_v3_back_panel.load_led_positions_mm /
    load_panel_polygons_mm consume). We read the JSON here rather than importing
    te_sign_v3_back_panel so this pure module never pulls in the Fusion-only
    design_ops chain. Loud (P0) if the file has no LED data at all."""
    import json
    import os
    import te_sign_v3_seams as seams
    with open(seams._PB_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)
    leds_block = data.get("leds") or {}
    leds = []
    for panel_entry in leds_block.get("per_panel") or []:
        for led in panel_entry.get("leds") or []:
            leds.append((float(led["x_mm"]), float(led["y_mm"])))
    if not leds:
        for puck in leds_block.get("pucks") or []:
            leds.append((float(puck["x_mm"]), float(puck["y_mm"])))
    if not leds:
        raise ValueError(
            f"fasteners: LED JSON {seams._PB_JSON} has no leds.per_panel / pucks")
    panels = []
    for p in data.get("panels") or []:
        poly = [(float(x), float(y)) for x, y in (p.get("polygon_mm") or [])]
        if len(poly) >= 3:
            panels.append({"id": p.get("id", "?"), "polygon_mm": poly})
    return leds, panels


def _scaled_leds_and_panels(width_mm, height_mm):
    """LED points + panel polygons (mm) scaled from the designer-JSON GT size into
    the requested sign mm space — the SAME map te_sign_v3_seams uses for the custom
    seam (identity when the sign is the JSON GT default)."""
    import te_sign_v3_seams as seams
    loaded = seams.load_custom_seam()
    jw, jh = loaded["json_gt_mm"]
    sx = float(width_mm) / jw
    sy = float(height_mm) / jh
    raw_leds, raw_panels = _load_leds_and_panels_raw()
    leds = [(x * sx, y * sy) for (x, y) in raw_leds]
    panels = []
    for entry in raw_panels:
        poly = [(x * sx, y * sy) for (x, y) in entry["polygon_mm"]]
        if len(poly) >= 3:
            panels.append({"id": entry["id"], "polygon_mm": poly})
    return leds, panels


def _resample_by_arc(pts, count):
    """`count` points evenly spaced by arc length along an open polyline
    (endpoints included). Reuses the dowel resampler's math."""
    if count < 1:
        raise ValueError("_resample_by_arc: count must be >= 1")
    seglens = []
    total = 0.0
    for i in range(len(pts) - 1):
        d = math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        seglens.append(d)
        total += d
    if total <= 1e-9:
        raise ValueError("_resample_by_arc: zero-length polyline")
    if count == 1:
        # midpoint by arc length
        targets = [total / 2.0]
    else:
        step = total / (count - 1)
        targets = [k * step for k in range(count)]
    out = []
    for target in targets:
        acc = 0.0
        seg = 0
        while seg < len(seglens) - 1 and acc + seglens[seg] < target - 1e-9:
            acc += seglens[seg]
            seg += 1
        s = seglens[seg] or 1.0
        t = max(0.0, min(1.0, (target - acc) / s))
        a, b = pts[seg], pts[seg + 1]
        out.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
    return out


def _longest_line(lines):
    """The longest polyline in a list (the main centerline arc for a half)."""
    best, best_len = None, -1.0
    for ln in lines:
        L = sum(math.hypot(ln[i + 1][0] - ln[i][0], ln[i + 1][1] - ln[i][1])
                for i in range(len(ln) - 1))
        if L > best_len:
            best, best_len = ln, L
    return best


def _seam_distance_mm(pt, seam_polyline):
    """Min distance from `pt` to the seam polyline (min over its consecutive
    segments) — pure, via outline.distance_point_to_segment."""
    return min(
        outline.distance_point_to_segment(pt, seam_polyline[i], seam_polyline[i + 1])
        for i in range(len(seam_polyline) - 1))


def _keepouts_ok(pt, seam_polyline, dowel_pts, led_pts, cavity_poly, cfg):
    """True iff `pt` satisfies EVERY keep-out (validation matrix row 7). Returns
    (ok, reason).

    NOTE on the "outside panel polygons" keep-out: the locked panel polygons in
    the designer JSON tile the WHOLE silhouette out to the outline (they are the
    full front faces, including the part hidden behind the opaque wall), so a
    literal "outside every panel polygon" test is infeasible on the wall-ring
    centerline. The physically-meaningful constraint is that a fastener must stay
    in the OPAQUE WALL BAND and NOT punch into the LIT DIFFUSION CAVITY (outline
    inset by the wall thickness) with its insert-radius margin — that is what keeps
    a fastener off a lit panel. LEDs additionally get their own 15 mm keep-out.

    `seam_polyline` is the raw seam vertex list (mm); `cavity_poly` is the lit-
    cavity polygon vertex list (mm) — both pure, no external geometry lib."""
    # seam
    if _seam_distance_mm(pt, seam_polyline) < cfg["seam_keepout_mm"]:
        return False, "seam"
    # dowels (>= 2*insert_od)
    dk = dowels.dowel_keepout_radius_mm(cfg["insert_od_mm"])
    for d in dowel_pts:
        if math.hypot(pt[0] - d[0], pt[1] - d[1]) < dk:
            return False, "dowel"
    # LEDs (>= 15 mm)
    for l in led_pts:
        if math.hypot(pt[0] - l[0], pt[1] - l[1]) < cfg["led_keepout_mm"]:
            return False, "led"
    # OUTSIDE the lit diffusion cavity (with an insert-radius margin) — the
    # fastener must live in the opaque wall band, never over the diffusion area.
    # cavity+r is emulated purely: violating == inside the cavity OR within r of
    # its boundary (== the point disc of radius r overlaps the buffered cavity).
    r = cfg["insert_od_mm"] / 2.0
    if cavity_poly is not None:
        if (outline.point_in_polygon(pt, cavity_poly) or
                outline.min_distance_to_boundary(pt, cavity_poly) < r):
            return False, "cavity"
    return True, "ok"


def insert_band_bounds_mm(cfg=None):
    """LEGACY (designer mirror). The valid INSET band (mm, measured from the outline)
    for the pre-CHUNK-1 full-stack back->front insert axis so the screw passed
    through SOLID material the whole stack: seat layers 1..n-1 are solid at any
    inset, and at the lip layer the screw goes through the panels_base BORDER ring.
      band  = pb_border + pb_fit          (the groove width the border seats in)
      d_min = wall_thk - band + insert_od/2   (clear of the lip's inner edge)
      d_max = wall_thk - insert_od/2          (clear of the outline)
    Defaults -> (23.95, 31.75) mm. The designer's Inserts tab (V6) mirrors these
    EXACT numbers — keep them in sync (there is a cross-check test).

    CHUNK 1: the F1 axis in-band check now uses tier1_band_bounds_mm (the sandwich
    counterbore-on-the-border-ring band); this function is kept as 
    mirror only."""
    c = _cfg(cfg)
    wt = stack.OUTER_WALL_THICKNESS_MM
    band = float(c["pb_border_width_mm"]) + float(c["pb_fit_clearance_mm"])
    r = float(c["insert_od_mm"]) / 2.0
    return (wt - band + r, wt - r)


def tier1_band_bounds_mm(cfg=None):
    """The valid INSET band (mm, from the outline) for the F1 v2 SANDWICH fastener
    axis (CHUNK 1). F1 is driven from the panels_base BOTTOM up into the top-design
    insert with a Ø screw_head_cb_dia_mm head counterbore blind in the base bottom;
    that counterbore must land wholly on the border ring — clear of the lip's inner
    edge and clear of the outline:
      d_min = lip + fit + cb_dia/2   (clear of the lip's inner edge)
      d_max = wall_thk - cb_dia/2    (clear of the outline)
    where lip = wall_thk - (pb_border + pb_fit). Defaults -> (25.1, 31.1) mm; the
    default fastener_axis_inset_mm (27.85) sits inside it (placement unchanged).
    Sibling of base_insert_band_bounds_mm; repointed by validate row 15."""
    c = _cfg(cfg)
    wt = stack.OUTER_WALL_THICKNESS_MM
    fit = float(c["pb_fit_clearance_mm"])
    lip = wt - (float(c["pb_border_width_mm"]) + fit)
    r = float(c["screw_head_cb_dia_mm"]) / 2.0
    return (lip + fit + r, wt - r)


def base_insert_band_bounds_mm(cfg=None):
    """The valid INSET band (mm, from the outline) for a TIER-2 BASE insert axis so
    the base insert seats in the panels_base BORDER RING that fills the groove —
    inside the lip (whose radial width is the base ring's outer bound) and clear of
    the outline:
      lip_w = wall_thk - (pb_border_width + pb_fit)     (the outer lip radial width)
      d_min = lip_w + pb_fit + insert_od/2              (clear of the lip's inner edge)
      d_max = wall_thk - insert_od/2                    (clear of the outline)
    Defaults -> (24.45, 31.75) mm. Sibling of insert_band_bounds_mm (Tier-1); the
    base axis inset (FASTENER_DEFAULTS['base_axis_inset_mm']) must fall in this band
    (validate_fastener_configs row 13 checks it)."""
    c = _cfg(cfg)
    wt = stack.OUTER_WALL_THICKNESS_MM
    fit = float(c["pb_fit_clearance_mm"])
    lip_w = wt - (float(c["pb_border_width_mm"]) + fit)
    r = float(c["insert_od_mm"]) / 2.0
    return (lip_w + fit + r, wt - r)


def _load_inserts_scaled(width_mm, height_mm):
    """Explicit threaded-insert points from the GT `inserts` block, scaled from the
    json GT size to (width, height) — mirrors _scaled_leds_and_panels. Returns []
    when there is no inserts block / it is empty (=> auto-placement). Each entry:
    {"id", "xy_mm", "group", "board_id"}."""
    import json
    import te_sign_v3_seams as seams
    with open(seams._PB_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)
    block = data.get("inserts") or {}
    pts = block.get("points") or []
    if not pts:
        return []
    jw, jh = seams.load_custom_seam()["json_gt_mm"]
    sx, sy = width_mm / float(jw), height_mm / float(jh)
    return [{"id": str(p.get("id", "?")),
             "xy_mm": (float(p["x_mm"]) * sx, float(p["y_mm"]) * sy),
             "group": p.get("group"), "board_id": p.get("board_id")} for p in pts]


def _place_explicit(points, width_mm, height_mm, seam, seam_polyline,
                    dowel_axes, led_pts, cavity_poly, c, boss):
    """Validate + place the EXPLICIT insert points (from the designer tool Inserts
    tab). Each point must: fall cleanly in one seam half, lie in the insert band
    (full-stack solidity), pass every keep-out, and keep >= 2*insert_od from other
    inserts. Collects ALL violations and RAISES one ValueError naming each (P0)."""
    poly_A = [(float(x), float(y)) for x, y in seam["poly_A_mm"]]
    poly_B = [(float(x), float(y)) for x, y in seam["poly_B_mm"]]
    op = outline.outline_polygon_mm(width_mm, height_mm)
    d_min, d_max = tier1_band_bounds_mm(c)   # F1 v2 sandwich band (CHUNK 1)
    out = {"A": [], "B": [], "meta": {"boss": boss, "source": "gt_inserts",
                                      "path": "sandwich",
                                      "boss_width_mm": float(c["wall_boss_width_mm"])}}
    errs = []
    placed = []
    for p in points:
        xy, pid = p["xy_mm"], p["id"]
        in_A = outline.point_in_polygon(xy, poly_A)
        in_B = outline.point_in_polygon(xy, poly_B)
        if in_A == in_B:
            errs.append(f"insert {pid} at ({xy[0]:.1f},{xy[1]:.1f}) is not cleanly "
                        f"in one seam half"); continue
        h = "A" if in_A else "B"
        d = outline.min_distance_to_boundary(xy, op)
        if not (d_min - 1e-6 <= d <= d_max + 1e-6):
            errs.append(f"insert {pid}: inset {d:.2f} mm is outside the fastening "
                        f"band [{d_min:.2f},{d_max:.2f}] mm — no solid stack behind "
                        f"it"); continue
        ok, why = _keepouts_ok(xy, seam_polyline, dowel_axes[h], led_pts,
                               cavity_poly, c)
        if not ok:
            errs.append(f"insert {pid}: violates the {why} keep-out"); continue
        if any(math.hypot(xy[0] - q[0], xy[1] - q[1]) < 2.0 * float(c["insert_od_mm"])
               for q in placed):
            errs.append(f"insert {pid}: closer than {2.0*float(c['insert_od_mm'])} "
                        f"mm to another insert"); continue
        placed.append(xy)
        out[h].append({"xy_mm": (round(xy[0], 3), round(xy[1], 3)), "boss": boss})
    if errs:
        raise ValueError(
            "place_fasteners: explicit insert points invalid (fix in the designer "
            "Inserts tab):\n  " + "\n  ".join(errs))
    if not out["A"] and not out["B"]:
        raise ValueError("place_fasteners: inserts block present but no valid points")
    return out


def place_fasteners(width_mm, height_mm, seam, n, cfg=None, wall_thk=None):
    """Place fasteners. If the GT carries an explicit `inserts` block (from the designer tool
    points), those drive placement (validated LOUD); otherwise place
    `fastener_count_per_half` screws per half on the wall-ring groove-band
    centerline, evenly by arc length, nudged to satisfy every keep-out. Returns
    {"A": [pt, ...], "B": [pt, ...], "meta": {..., "source": "gt_inserts"|"auto"}}.

    CHUNK 1: F1 fastens ONLY the top sandwich (base bottom -> top-design insert) and
    no longer touches the walls, so there is NO wall-BOSS requirement — every
    fastener is emitted with boss=False and meta['path']=='sandwich'. Loud if a half
    cannot seat the requested count without violating a keep-out."""
    c = _cfg(cfg)
    n = stack._validate_wall_layer_count(n)
    if n < 2:
        raise ValueError("place_fasteners: fasteners need n >= 2 wall layers")
    count = int(c["fastener_count_per_half"])
    if count < 1:
        raise ValueError(f"fastener_count_per_half must be >= 1, got {count}")

    # CHUNK 1: F1 no longer crosses the walls, so the wall-BOSS requirement branch is
    # REMOVED — every fastener is boss=False (the F1 head counterbore lives in the
    # panels_base bottom, guarded in-band by tier1_band_bounds_mm / validate row 15).
    band_mm = float(c["pb_border_width_mm"]) + float(c["pb_fit_clearance_mm"])
    boss = False

    wt = stack.OUTER_WALL_THICKNESS_MM if wall_thk is None else float(wall_thk)
    # R2: the Tier-1 auto axis rides the INSERT BAND (fastener_axis_inset_mm =
    # 27.85, the band midpoint) instead of the wall_thk/2 groove-band centerline
    # (19.05). At 19.05 a Ø7.5 hole spanned inset [15.30, 22.80] and half-cut the
    # LIP inner edge + the border ring (the half-holes). At 27.85 the hole lands
    # fully on the border ring / the seat layers. `wall_thk` still drives the cavity
    # keep-out below. Row 15 enforces this inset stays in-band.
    axis_inset = float(c["fastener_axis_inset_mm"])
    cl = walls.ring_centerline_at_inset_mm(width_mm, height_mm, seam, axis_inset)
    seam_polyline = [tuple(p) for p in seam["polyline_mm"]]
    dowel_axes = dowels.dowel_axes(width_mm, height_mm, seam, wall_thk=wall_thk)
    led_pts, _panel_entries = _scaled_leds_and_panels(width_mm, height_mm)
    # The LIT DIFFUSION CAVITY = the silhouette inset by the wall thickness. A
    # fastener must stay OUTSIDE it (in the opaque wall band) — see _keepouts_ok.
    # Pure mitred inward offset (walls.offset_polygon_inward), no external lib.
    cavity_poly = walls.offset_polygon_inward(
        outline.outline_polygon_mm(width_mm, height_mm), wt)

    # Explicit insert points from the GT (designer Inserts tab) drive placement
    # when present; otherwise auto-place along the groove-band centerline (below).
    explicit = _load_inserts_scaled(width_mm, height_mm)
    if explicit:
        return _place_explicit(explicit, width_mm, height_mm, seam, seam_polyline,
                               dowel_axes, led_pts, cavity_poly, c, boss)

    # R1: the Tier-2 base fasteners are placed FIRST onto the strip<->wall NODES,
    # and the Tier-1 auto ring AVOIDS those nodes so the two rings never collide and
    # each base node stays free for a base screw (nodes placed first, tier1 dodges).
    # Deterministic: base_node_axes is a pure function of the same cfg+geometry every
    # consumer uses. Gated by base_snap_to_nodes (True); the node keep-out radius is
    # the same 2*insert_od the two-tier separation (row 14) enforces.
    node_sep = 2.0 * float(c["insert_od_mm"])
    avoid_nodes = []
    if bool(c["base_snap_to_nodes"]):
        _nodes = base_node_axes(width_mm, height_mm, seam, c)
        avoid_nodes = list(_nodes.get("A", [])) + list(_nodes.get("B", []))

    out = {"A": [], "B": [], "meta": {"boss": boss, "source": "auto",
                                      "path": "sandwich",
                                      "boss_width_mm": float(c["wall_boss_width_mm"]),
                                      "band_mm": band_mm,
                                      "axis_inset_mm": axis_inset}}
    for h in ("A", "B"):
        line = _longest_line(cl[h])
        if line is None or len(line) < 2:
            raise ValueError(f"place_fasteners: half {h} has no centerline")
        # Oversample candidate positions, then greedily pick `count` that satisfy
        # every keep-out and stay spread out (>= min spacing between fasteners).
        cand = _resample_by_arc(line, max(count * 8, 40))
        dowel_h = dowel_axes[h]
        # Fasteners must not crowd: at least an insert diameter of clear centerline
        # between any two (physical minimum), and ideally the even arc spacing.
        min_phys_spacing = 2.0 * float(c["insert_od_mm"])
        min_spacing = max(min_phys_spacing, _line_length(line) / (count * 2.0))
        chosen = []
        for pt in cand:
            ok, _why = _keepouts_ok(pt, seam_polyline, dowel_h, led_pts,
                                    cavity_poly, c)
            if not ok:
                continue
            # avoid the base-fastener strip nodes (R1: tier1 dodges tier2 nodes)
            if any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < node_sep
                   for q in avoid_nodes):
                continue
            if any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < min_spacing
                   for q in chosen):
                continue
            chosen.append(pt)
            if len(chosen) >= count:
                break
        if len(chosen) < count:
            raise ValueError(
                f"place_fasteners: half {h} could only seat {len(chosen)} of "
                f"{count} fasteners without violating a keep-out "
                f"(seam>={c['seam_keepout_mm']}, led>={c['led_keepout_mm']}, "
                f"dowel>={dowels.dowel_keepout_radius_mm(c['insert_od_mm'])}, "
                f"outside panels) — relax a keep-out or reduce the count")
        out[h] = [{"xy_mm": (round(pt[0], 3), round(pt[1], 3)), "boss": boss}
                  for pt in chosen]
    return out


def _line_length(line):
    return sum(math.hypot(line[i + 1][0] - line[i][0], line[i + 1][1] - line[i][1])
               for i in range(len(line) - 1))


def _seg_intersect(p1, p2, p3, p4, eps=1e-9):
    """Intersection point of segments p1-p2 and p3-p4, or None (parallel / no
    overlap). Pure — copied from te_sign_v3_panels_base._seg_intersect."""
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


def _arc_pos_along_loop(pt, loop):
    """Cumulative arc position (mm) of the loop point closest to `pt`, measured from
    loop vertex 0 — used to sort node axes deterministically around the ring."""
    acc = 0.0
    best_pos, best_d = 0.0, float("inf")
    m = len(loop)
    for i in range(m):
        a = loop[i]
        b = loop[(i + 1) % m]
        ex, ey = b[0] - a[0], b[1] - a[1]
        L2 = ex * ex + ey * ey or 1.0
        t = max(0.0, min(1.0, ((pt[0] - a[0]) * ex + (pt[1] - a[1]) * ey) / L2))
        fx, fy = a[0] + t * ex, a[1] + t * ey
        d = math.hypot(pt[0] - fx, pt[1] - fy)
        if d < best_d:
            best_d = d
            best_pos = acc + t * math.hypot(ex, ey)
        acc += math.hypot(ex, ey)
    return best_pos


def base_node_axes(width_mm, height_mm, seam, cfg=None):
    """Where each panels_base came-STRIP centerline meets the BASE RING (the outline
    inset by base_axis_inset_mm) — the strip<->wall NODES the Tier-2 base fasteners
    SNAP onto (R1). A base screw seated at a node lands under a holder strip, with
    solid holder wood to either side.

    Pure: the ring loop = walls.offset_polygon_inward(outline, base_axis_inset_mm);
    each strip from panels.panel_base_segments_mm is EXTENDED by NODE_PROJECTION_EXT_MM
    at both ends along its axis, then intersected with every ring-loop segment. Hits
    are deduped within 1.0 mm, sorted by arc position along the ring from vertex 0,
    and classified into halves by point_in_polygon vs seam poly_A/poly_B (ambiguous
    hits are dropped). Returns {"A": [(x,y)...], "B": [...]} RAW — NO keep-outs
    applied (the placer applies them). Deterministic (same cfg+geometry everywhere)."""
    c = _cfg(cfg)
    inset = float(c["base_axis_inset_mm"])
    ring = walls.offset_polygon_inward(
        outline.outline_polygon_mm(width_mm, height_mm), inset)
    m = len(ring)
    poly_A = [(float(x), float(y)) for x, y in seam["poly_A_mm"]]
    poly_B = [(float(x), float(y)) for x, y in seam["poly_B_mm"]]

    strips = panels.panel_base_segments_mm(width_mm, height_mm)
    hits = []
    for (a, b) in strips:
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy)
        if L <= 1e-9:
            continue
        ux, uy = dx / L, dy / L
        ext = NODE_PROJECTION_EXT_MM
        pa = (a[0] - ux * ext, a[1] - uy * ext)
        pb = (b[0] + ux * ext, b[1] + uy * ext)
        for i in range(m):
            r0 = ring[i]
            r1 = ring[(i + 1) % m]
            pt = _seg_intersect(pa, pb, r0, r1)
            if pt is None:
                continue
            if any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < 1.0 for q in hits):
                continue
            hits.append(pt)

    hits.sort(key=lambda p: _arc_pos_along_loop(p, ring))
    out = {"A": [], "B": []}
    for pt in hits:
        in_A = outline.point_in_polygon(pt, poly_A)
        in_B = outline.point_in_polygon(pt, poly_B)
        if in_A and not in_B:
            out["A"].append((pt[0], pt[1]))
        elif in_B and not in_A:
            out["B"].append((pt[0], pt[1]))
        # ambiguous (both / neither) — drop; a node on the seam is not a clean half.
    return out


def _farthest_point_greedy(pts, count, seeds=None):
    """Pick `count` of `pts` that are maximally spread (farthest-point sampling).
    Seeds the first pick as the point farthest from any `seeds` (else pts[0]), then
    repeatedly adds the point maximizing the min distance to the already-picked set.
    Deterministic (ties break on input order). Returns the picked subset (<= count)."""
    remaining = list(pts)
    if not remaining or count <= 0:
        return []
    picked = []
    ref = list(seeds or [])
    if ref:
        first = max(remaining,
                    key=lambda p: min(math.hypot(p[0] - r[0], p[1] - r[1])
                                      for r in ref))
    else:
        first = remaining[0]
    picked.append(first)
    remaining.remove(first)
    while remaining and len(picked) < count:
        nxt = max(remaining,
                  key=lambda p: min(math.hypot(p[0] - q[0], p[1] - q[1])
                                    for q in picked))
        picked.append(nxt)
        remaining.remove(nxt)
    return picked


def place_base_fasteners(width_mm, height_mm, seam, n, cfg=None, tier1_placement=None):
    """Place TIER-2 BASE fasteners (into the panels_base border ring). R1: base
    screws SNAP to the strip<->wall NODES (base_node_axes — where a came-strip
    centerline meets the base ring), so each lands under a holder strip with solid
    wood both sides. Two phases:

      Phase 1 (nodes): filter base_node_axes[h] by _keepouts_ok (seam>=40, LED>=15,
        dowel>=2*insert_od, outside the lit cavity) + >= 2*insert_od from every
        tier1_placement[h] point + >= 2*insert_od mutual. Take them greedily in ring-
        arc order; if more than `count` survive, farthest-point greedy for spread.
      Phase 2 (arc fallback): if Phase 1 seated < count, run the arc-resample greedy
        over the base_axis_inset_mm centerline for the rest, ADDITIONALLY rejecting
        any candidate < 2*insert_od from ANY node (keep the node corridors free), and
        print a LOUD line naming k-of-count-on-nodes + arc-fallback.

    gated by cfg['base_snap_to_nodes'] (True); False => pure arc (source "arc").
    Still RAISES (P0) if the combined phases can't seat `count`. meta gains
    node_count_{A,B}, fallback_count_{A,B}, source in {"nodes","nodes+arc","arc"}.

    Returns {"A": [{"xy_mm", "boss"}...], "B": [...], "meta": {"tier": 2, ...}}."""
    c = _cfg(cfg)
    n = stack._validate_wall_layer_count(n)
    if n < 2:
        raise ValueError("place_base_fasteners: base fasteners need n >= 2 wall layers")
    count = int(c["base_fastener_count_per_half"])
    if count < 1:
        raise ValueError(f"base_fastener_count_per_half must be >= 1, got {count}")

    inset = float(c["base_axis_inset_mm"])
    wt = stack.OUTER_WALL_THICKNESS_MM
    cl = walls.ring_centerline_at_inset_mm(width_mm, height_mm, seam, inset)
    seam_polyline = [tuple(p) for p in seam["polyline_mm"]]
    dowel_axes = dowels.dowel_axes(width_mm, height_mm, seam)
    led_pts, _panel_entries = _scaled_leds_and_panels(width_mm, height_mm)
    cavity_poly = walls.offset_polygon_inward(
        outline.outline_polygon_mm(width_mm, height_mm), wt)

    sep = 2.0 * float(c["insert_od_mm"])       # tier1<->tier2 min center distance
    snap = bool(c["base_snap_to_nodes"])
    # Nodes (both halves combined) — Phase-2 candidates must clear ALL of them so the
    # arc fallback doesn't crowd a corridor a strip node already claims.
    nodes = base_node_axes(width_mm, height_mm, seam, c) if snap else {"A": [], "B": []}
    all_nodes = list(nodes.get("A", [])) + list(nodes.get("B", []))

    out = {"A": [], "B": [], "meta": {"tier": 2,
                                      "base_axis_inset_mm": inset,
                                      "sep_mm": sep,
                                      "node_count_A": 0, "node_count_B": 0,
                                      "fallback_count_A": 0, "fallback_count_B": 0}}
    used_fallback = False
    used_nodes = False
    for h in ("A", "B"):
        dowel_h = dowel_axes[h]
        t1 = []
        if tier1_placement is not None:
            t1 = [f["xy_mm"] for f in tier1_placement.get(h, [])]

        chosen = []
        # --- Phase 1: strip<->wall nodes (keep-out-clean, tier1-clear, mutual). ----
        node_seated = 0
        if snap:
            valid_nodes = []
            for pt in nodes.get(h, []):
                ok, _why = _keepouts_ok(pt, seam_polyline, dowel_h, led_pts,
                                        cavity_poly, c)
                if not ok:
                    continue
                if any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < sep for q in t1):
                    continue
                valid_nodes.append(pt)
            # Greedy in ring-arc order (base_node_axes already sorted), enforcing
            # mutual >= sep; if the survivors exceed count, spread by farthest-point.
            picked = []
            for pt in valid_nodes:
                if any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < sep for q in picked):
                    continue
                picked.append(pt)
            if len(picked) > count:
                picked = _farthest_point_greedy(picked, count)
            chosen.extend(picked)
            node_seated = len(picked)
            if node_seated:
                used_nodes = True

        # --- Phase 2: arc-resample fallback for any remaining count. ---------------
        fb_seated = 0
        if len(chosen) < count:
            line = _longest_line(cl[h])
            if line is None or len(line) < 2:
                raise ValueError(f"place_base_fasteners: half {h} has no centerline")
            cand = _resample_by_arc(line, max(count * 8, 40))
            min_phys_spacing = 2.0 * float(c["insert_od_mm"])
            min_spacing = max(min_phys_spacing, _line_length(line) / (count * 2.0))
            last_reason = "ok"
            for pt in cand:
                if len(chosen) >= count:
                    break
                ok, why = _keepouts_ok(pt, seam_polyline, dowel_h, led_pts,
                                       cavity_poly, c)
                if not ok:
                    last_reason = why
                    continue
                if any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < sep for q in t1):
                    last_reason = "tier1"
                    continue
                # keep the strip-node corridors free (reject near ANY node A+B)
                if snap and any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < sep
                                for q in all_nodes):
                    last_reason = "node"
                    continue
                if any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < min_spacing
                       for q in chosen):
                    continue
                chosen.append(pt)
                fb_seated += 1
            if len(chosen) < count:
                raise ValueError(
                    f"place_base_fasteners: half {h} could only seat {len(chosen)} of "
                    f"{count} base fasteners without violating a keep-out (last blocked "
                    f"by: {last_reason}; seam>={c['seam_keepout_mm']}, "
                    f"led>={c['led_keepout_mm']}, "
                    f"dowel>={dowels.dowel_keepout_radius_mm(c['insert_od_mm'])}, "
                    f"tier1>={sep}, node>={sep}, outside cavity) — relax a keep-out or "
                    f"reduce the count")

        if fb_seated:
            used_fallback = True
            if snap:
                # LOUD only in node-snap mode: some base screws fell back to the arc
                # centerline because a half had fewer than `count` clean strip nodes.
                print(f"[te_sign_v3_fasteners] base fasteners: half {h} seated "
                      f"{node_seated} of {count} on strip nodes; {fb_seated} "
                      f"arc-fallback")

        out["meta"][f"node_count_{h}"] = node_seated
        out["meta"][f"fallback_count_{h}"] = fb_seated
        out[h] = [{"xy_mm": (round(pt[0], 3), round(pt[1], 3)), "boss": False}
                  for pt in chosen]

    if not snap:
        out["meta"]["source"] = "arc"
    elif used_fallback:
        out["meta"]["source"] = "nodes+arc"
    elif used_nodes:
        out["meta"]["source"] = "nodes"
    else:
        out["meta"]["source"] = "arc"
    return out


# --------------------------------------------------------------------------- #
#  CONFIG CROSS-VALIDATION MATRIX (each row RAISES with numbers)
# --------------------------------------------------------------------------- #
def validate_fastener_configs(cfg, n, placement=None, wood_cost_usd=None,
                              wood_budget_usd=200.0, panels_base_enabled=None,
                              has_explicit_inserts=None,
                              width_mm=None, height_mm=None, seam=None,
                              base_placement=None, validate_tier2=None):
    """Validate the full fastener/stack config against the validation matrix. Called
    LOUD, PRE-geometry (T8). RAISES ValueError naming the offending numbers on ANY
    breach (P0: no silent fallback). Returns a dict of the computed values on
    success (for the report).

    `placement` (optional): the place_fasteners(...) result — enables row 7 (xy
    keep-out re-assert). When `width_mm`/`height_mm`/`seam` are ALSO supplied,
    row 7 re-runs the FULL keep-out check per placement point (catches a
    hand-edited xy); without the geometry context row 7 stays deferred.
    `wood_cost_usd` (optional): enables row 10 (else row 10 is reported as
    deferred to the T11 cost module).
    `has_explicit_inserts` (optional bool) + `panels_base_enabled` (optional bool):
    enable row 11 — with explicit GT insert points the layer-n (lip) screw path
    runs through the panels_base BORDER RING, so panels_base MUST be enabled or
    there is no solid stack behind the lip-layer screw. When `has_explicit_inserts`
    is None row 11 is deferred (reported)."""
    c = _cfg(cfg)
    errs = []
    n = stack._validate_wall_layer_count(n)     # row 9 (int 1..6) — loud here

    screw_len = float(c["screw_length_mm"])
    cb = float(c["screw_counterbore_mm"])
    insert_len = float(c["insert_length_mm"])
    insert_od = float(c["insert_od_mm"])
    clear = float(c["screw_clearance_mm"])
    screw_dia = float(c["screw_diameter_mm"])
    top_thk = float(c["top_design_thickness_mm"])
    web_min = float(c["top_design_web_min_mm"])
    band = float(c["pb_border_width_mm"]) + float(c["pb_fit_clearance_mm"])
    poly_thk = float(c["pb_poly_thickness_mm"])
    groove_w = band                              # wall groove == panels_base band
    wall_thk = stack.OUTER_WALL_THICKNESS_MM

    # ROW 9 (extra): n==1 is legal geometry but fasteners need n>=2.
    if n < 2:
        errs.append(f"[row9] n={n}: fasteners need n>=2 wall layers (n=1 has no "
                    f"through-stack for a back screw)")

    # ROW 1 — F1 v2 SANDWICH engagement (CHUNK 1). F1 fastens ONLY the top sandwich
    # (base bottom -> top-design insert); the sandwich stack is 19.05 mm (n-INDEPENDENT,
    # the polycarb sits in the rebate). e = screw_len + cb - 19.05; 0.6*insert_len <= e
    # <= pocket. The default is the 1" (25.4 mm) BHCS: 25.4 + 4.0 - 19.05 = 10.35.
    e = stack.sandwich_screw_engagement_mm(screw_len, cb)
    pocket = insert_len                          # the insert bore depth
    lo = 0.6 * insert_len
    if e < lo - 1e-6:
        need_screw = stack.sandwich_screw_stack_mm() + lo - cb
        errs.append(
            f"[row1] F1 sandwich engagement {e:.2f} mm < 0.6*insert_len {lo:.2f} mm "
            f"(the 1\" BHCS is the default: 25.4 + 4.0 - 19.05 = 10.35); the sandwich "
            f"stack is n-INDEPENDENT (19.05 mm), so need a screw >= {need_screw:.1f} mm")
    if e > pocket + 1e-6:
        errs.append(
            f"[row1] F1 sandwich engagement {e:.2f} mm > insert pocket {pocket:.2f} "
            f"mm (screw bottoms out / punches the design face)")

    # ROW 2 — insert_len + 1 <= top_thk - web_min.
    if insert_len + 1.0 > top_thk - web_min + 1e-6:
        errs.append(
            f"[row2] insert_len+1 ({insert_len + 1.0:.1f}) > top_thk - web "
            f"({top_thk - web_min:.1f}); the blind insert would break the design "
            f"face (top_thk {top_thk}, web {web_min})")

    # ROW 3 — screw < clearance <= screw+2 ; insert_od >= screw+4.
    if not (screw_dia < clear <= screw_dia + 2.0 + 1e-6):
        errs.append(
            f"[row3] clearance {clear} must be > screw {screw_dia} and "
            f"<= screw+2 ({screw_dia + 2.0})")
    if insert_od < screw_dia + 4.0 - 1e-6:
        errs.append(
            f"[row3] insert_od {insert_od} < screw+4 ({screw_dia + 4.0}) — too "
            f"little wall around the insert bore")

    # ROW 4 — RETIRED (CHUNK 1). F1 no longer crosses the walls, so there is no wall
    # BOSS requirement / groove-band-vs-clearance check. Reported as retired below;
    # not renumbered (rows 5..16 keep their numbers). deficit kept 0 for the report.
    deficit = 0.0

    # ROW 15 — F1 (Tier-1) auto axis inset must lie in the F1 SANDWICH BAND (cfg-only,
    # always enforced like row 3). CHUNK 1: the F1 axis carries a Ø screw_head_cb_dia
    # head counterbore blind in the base bottom; if the inset falls outside
    # tier1_band_bounds_mm that counterbore would run OFF the border ring (over the
    # lip inner edge / past the outline) — the counterbore-off-border-ring failure.
    fastener_axis = float(c["fastener_axis_inset_mm"])
    ib_min, ib_max = tier1_band_bounds_mm(c)
    if not (ib_min - 1e-6 <= fastener_axis <= ib_max + 1e-6):
        errs.append(
            f"[row15] fastener_axis_inset_mm {fastener_axis} mm outside the F1 "
            f"sandwich band [{ib_min:.2f},{ib_max:.2f}] mm — the F1 head counterbore "
            f"(Ø{float(c['screw_head_cb_dia_mm'])}) there would run OFF the border "
            f"ring (over the lip inner edge / past the outline)")

    # ROW 16 — F1 head counterbore stays BLIND in the base under the rebate (CHUNK 1,
    # cfg-only). The Ø screw_head_cb_dia counterbore is cut UP from the base bottom
    # by screw_counterbore mm; below the rebate the residual web is
    # base_thk - pb_poly_thickness - screw_counterbore and must stay >= 8.0 mm so the
    # counterbore never breaks into the polycarb rebate. 19.05 - 6.35 - 4.0 = 8.7 ✓.
    base_thk_r16 = stack.PANEL_BASE_THICKNESS_MM
    web_under_cb = base_thk_r16 - poly_thk - cb
    if web_under_cb < 8.0 - 1e-6:
        errs.append(
            f"[row16] F1 counterbore web {web_under_cb:.2f} mm "
            f"(= base_thk {base_thk_r16} - poly {poly_thk} - counterbore {cb}) "
            f"< 8.0 mm — the F1 head counterbore would break into the polycarb "
            f"rebate; shorten the counterbore or thin the polycarb")

    # ROW 5 — lip = wall_thk - groove_w >= 10.
    lip = wall_thk - groove_w
    if lip < 10.0 - 1e-6:
        errs.append(
            f"[row5] outer lip {lip:.2f} mm (= {wall_thk} - {groove_w}) < 10 mm "
            f"(too thin to conceal the panels_base border)")

    # ROW 6 — pb_poly < PANEL_BASE thickness (panel_rebate_z LOUD).
    try:
        stack.panel_rebate_z(n, poly_thickness_mm=poly_thk)
    except ValueError as ex:
        errs.append(f"[row6] {ex}")

    # ROW 7 — fastener xy keep-outs. A REAL re-assert when the full geometry
    # context (placement + width/height/seam) is supplied: rebuild the exact
    # keep-out inputs place_fasteners uses and re-run _keepouts_ok per point, so a
    # HAND-EDITED xy (bypassing place_fasteners) is caught here. Without the
    # geometry context row 7 stays deferred (keeps existing placement-only callers
    # working — per-point re-assert then lives inside place_fasteners).
    row7 = "deferred (supply placement + width_mm/height_mm/seam to re-assert)"
    if (placement is not None and width_mm is not None and height_mm is not None
            and seam is not None):
        seam_polyline = [tuple(pt) for pt in seam["polyline_mm"]]
        dowel_axes = dowels.dowel_axes(width_mm, height_mm, seam)
        led_pts, _panel_entries = _scaled_leds_and_panels(width_mm, height_mm)
        cavity_poly = walls.offset_polygon_inward(
            outline.outline_polygon_mm(width_mm, height_mm),
            stack.OUTER_WALL_THICKNESS_MM)
        for h in ("A", "B"):
            for f in placement.get(h, []):
                x, y = f["xy_mm"]
                ok, why = _keepouts_ok((x, y), seam_polyline, dowel_axes[h],
                                       led_pts, cavity_poly, c)
                if not ok:
                    errs.append(
                        f"[row7] fastener ({x:.1f},{y:.1f}) in half {h} violates "
                        f"the {why} keep-out")
        row7 = "re-asserted (per-point keep-outs)"

    # ROW 8 — dowel blind depth <= back_thk - 6.
    try:
        dowels.dowel_pocket_depth_mm()            # default = max legal (loud if thin)
    except ValueError as ex:
        errs.append(f"[row8] {ex}")

    # ROW 10 — wood cost <= budget (deferred to T11 unless a cost is supplied).
    row10 = "deferred to T11 cost module"
    if wood_cost_usd is not None:
        if float(wood_cost_usd) > float(wood_budget_usd) + 1e-6:
            errs.append(
                f"[row10] wood cost ${float(wood_cost_usd):.2f} > budget "
                f"${float(wood_budget_usd):.2f}")
        row10 = f"${float(wood_cost_usd):.2f} <= ${float(wood_budget_usd):.2f}"

    # ROW 11 — explicit-insert full-stack solidity gate. With explicit GT insert
    # points, the layer-n (LIP) screw path runs through the panels_base BORDER RING
    # that seats in the groove (its clearance holes, panels_base._cut_border_screw_
    # holes); if panels_base is DISABLED there is no solid stack behind the
    # lip-layer screw. So explicit inserts REQUIRE panels_base_enabled=True.
    # Deferred (reported) when has_explicit_inserts is None.
    if has_explicit_inserts is None:
        row11 = "deferred (pass has_explicit_inserts=)"
    elif has_explicit_inserts:
        if not panels_base_enabled:
            errs.append(
                "[row11] explicit insert points require panels_base_enabled=True "
                "(the layer-n screw path is the panels_base border ring)")
        row11 = "explicit inserts -> panels_base required (present)"
    else:
        row11 = "no explicit inserts (auto placement)"

    # ROW 12 — TIER-2 base-screw engagement into the panels_base insert. Mirror of
    # row 1 but against the SHORTER base stack (back + (n-1) seat layers): the base
    # screw threads a distance e2 into the insert; require 0.6*insert_len <= e2 <=
    # insert_len (the insert bore). On breach name the n-inch base screw needed.
    #
    # ROWS 12/13 are the NEW two-tier (Tier-2) checks. They ENFORCE only when the
    # caller opts in (validate_tier2=True); left None they compute + REPORT but do
    # not raise (the row-10/11 deferred pattern), so Tier-1-only callers/tests are
    # untouched. Chunk 2/3 pass validate_tier2=True once the base screw length is
    # matched to n (recommended_screw_length_mm(2, n) = base_screw_stack_mm(n)+6.35).
    # The F2 rear counterbore is its OWN key (base_screw_counterbore_mm 6.35), NOT the
    # F1 head cb — the two tiers have different heads (F1 BHCS cb 4.0, F2 SHCS cb 6.35).
    base_screw_len = float(c["base_screw_length_mm"])
    base_cb = float(c["base_screw_counterbore_mm"])
    e2 = stack.base_screw_engagement_mm(n, base_screw_len, base_cb)
    base_thk = stack.PANEL_BASE_THICKNESS_MM
    base_axis = float(c["base_axis_inset_mm"])
    rebate_w = float(c["pb_rebate_width_mm"])
    web_under_min = float(c["base_web_under_rebate_min_mm"])
    b_min, b_max = base_insert_band_bounds_mm(c)
    rec_base_len = stack.recommended_screw_length_mm(2, n)   # base_screw_stack_mm(n)+6.35
    row12_errs = []
    row13_errs = []
    if e2 < lo - 1e-6:
        row12_errs.append(
            f"[row12] base engagement {e2:.2f} mm < 0.6*insert_len {lo:.2f} mm for "
            f"n={n} (the {base_screw_len:.1f} mm base screw only reaches the seat "
            f"stack); needs base_screw_stack_mm(n)+6.35 = {rec_base_len:.1f} mm "
            f"(= (0.75*{n}+0.25)\")")
    if e2 > insert_len + 1e-6:
        row12_errs.append(
            f"[row12] base engagement {e2:.2f} mm > insert pocket {insert_len:.2f} "
            f"mm (base screw bottoms out / punches the panels_base face); needs "
            f"base_screw_stack_mm(n)+6.35 = {rec_base_len:.1f} mm (= (0.75*{n}+0.25)\")")

    # ROW 13 — insert-in-BASE solidity. The Tier-2 insert is a BLIND pocket in the
    # panels_base (thickness == the groove depth == PANEL_BASE_THICKNESS = 19.05):
    #   (a) full web:  insert_len + 1 <= base_thk - base_web_under_rebate_min (4.0)
    #       (2026-07-17: was a literal 8.0; a 13.7 pocket in 3/4" stock leaves a 5.35
    #       web, hidden under the top design — the design's own 4.0 precedent; the
    #       insert carries no drill-breakthrough load, depth-stop drill per shop note)
    #   (b) under the rebate ledge: when the base axis sits under the rebate
    #       (base_axis_inset + insert_od/2 > wall_thk - pb_rebate_width), the web
    #       left below the rebate floor must be >= base_web_under_rebate_min:
    #           base_thk - (insert_len+1) - pb_poly_thickness >= base_web_under_rebate_min
    #   (c) the base axis inset must lie in the base insert band.
    if insert_len + 1.0 > base_thk - web_under_min + 1e-6:
        row13_errs.append(
            f"[row13] insert_len+1 ({insert_len + 1.0:.1f}) > base_thk - "
            f"base_web_under_rebate_min ({base_thk - web_under_min:.1f}); the blind "
            f"insert leaves too thin a web in the panels_base (base_thk {base_thk}, "
            f"insert_len {insert_len}, web_min {web_under_min})")
    if base_axis + insert_od / 2.0 > wall_thk - rebate_w + 1e-6:
        web_under = base_thk - (insert_len + 1.0) - poly_thk
        if web_under < web_under_min - 1e-6:
            row13_errs.append(
                f"[row13] base axis under the rebate ledge (inset {base_axis} + "
                f"od/2 {insert_od / 2.0:.2f} > wall_thk-rebate "
                f"{wall_thk - rebate_w:.2f}): web under rebate {web_under:.2f} mm "
                f"< min {web_under_min} mm (thin poly rebate ledge over the insert)")
    if not (b_min - 1e-6 <= base_axis <= b_max + 1e-6):
        row13_errs.append(
            f"[row13] base_axis_inset {base_axis} mm outside the base insert band "
            f"[{b_min:.2f},{b_max:.2f}] mm — no solid base border behind it")

    if validate_tier2:
        errs.extend(row12_errs)
        errs.extend(row13_errs)
        row12 = (f"base engagement {e2:.2f} mm in [{lo:.2f},{insert_len:.2f}]"
                 if not row12_errs else "; ".join(row12_errs))
        row13 = (f"base axis {base_axis} mm in base band [{b_min:.2f},{b_max:.2f}]"
                 if not row13_errs else "; ".join(row13_errs))
    else:
        row12 = "deferred (pass validate_tier2=True to enforce)"
        row13 = "deferred (pass validate_tier2=True to enforce)"

    # ROW 13 (per-point) — the LOUD guard: when a `base_placement` is supplied WITH
    # the geometry context (width/height), EVERY base point must sit in the base
    # insert band (its inset from the outline in [b_min, b_max]), so a hand-edited
    # off-band base xy (bypassing place_base_fasteners) is caught here. R1 nodes sit
    # at inset ~24.9, well inside [24.45, 31.75], so this passes at defaults; it's the
    # guard for a stray point. Always enforced when the context is present (mirrors
    # row 7's per-point re-assert; independent of validate_tier2, which is cfg-only).
    if (base_placement is not None and width_mm is not None
            and height_mm is not None):
        op13 = outline.outline_polygon_mm(width_mm, height_mm)
        for h in ("A", "B"):
            for bf in base_placement.get(h, []):
                bx, by = bf["xy_mm"]
                d13 = outline.min_distance_to_boundary((bx, by), op13)
                if not (b_min - 1e-6 <= d13 <= b_max + 1e-6):
                    errs.append(
                        f"[row13_points] base fastener ({bx:.1f},{by:.1f}) in half "
                        f"{h} inset {d13:.2f} mm outside the base insert band "
                        f"[{b_min:.2f},{b_max:.2f}] mm — no solid base border behind it")
        row13_points = "re-asserted (per-point base insert band)"
    else:
        row13_points = "deferred (supply base_placement + width_mm/height_mm)"

    # ROW 14 — TIER-1 <-> TIER-2 separation. When BOTH a tier-1 `placement` and a
    # tier-2 `base_placement` are supplied, every base point must be >= 2*insert_od
    # from every tier-1 point (per half) so the two rings never collide. Deferred
    # (reported) when either is absent (the row-7/row-11 deferred pattern).
    if placement is not None and base_placement is not None:
        sep14 = 2.0 * insert_od
        for h in ("A", "B"):
            t1 = [f["xy_mm"] for f in placement.get(h, [])]
            for bf in base_placement.get(h, []):
                bx, by = bf["xy_mm"]
                for (tx, ty) in t1:
                    d = math.hypot(bx - tx, by - ty)
                    if d < sep14 - 1e-6:
                        errs.append(
                            f"[row14] tier-2 base ({bx:.1f},{by:.1f}) is {d:.1f} mm "
                            f"< 2*insert_od ({sep14:.1f} mm) from tier-1 "
                            f"({tx:.1f},{ty:.1f}) in half {h}")
        row14 = "re-asserted (tier1<->tier2 separation)"
    else:
        row14 = "deferred (supply both placement and base_placement to re-assert)"

    if errs:
        raise ValueError(
            "validate_fastener_configs FAILED (n=%d): " % n + " | ".join(errs))

    return {
        "n": n,
        # CHUNK 1: engagement is now the F1 v2 SANDWICH engagement (n-INDEPENDENT).
        "engagement_mm": round(e, 3),
        "engagement_bounds_mm": (round(lo, 3), round(pocket, 3)),
        "sandwich_stack_mm": round(stack.sandwich_screw_stack_mm(), 3),  # 25.4
        "clearance_mm": clear,
        "insert_od_mm": insert_od,
        "groove_band_mm": band,
        "lip_mm": round(lip, 3),
        "boss_required": False,      # CHUNK 1: F1 never crosses the walls -> no boss
        "boss_deficit_mm": 0.0,
        "row4": "retired — F1 no longer crosses the walls",
        "row7": row7,
        "row10": row10,
        "row11": row11,
        "base_engagement_mm": round(e2, 3),
        "base_screw_stack_mm": round(stack.base_screw_stack_mm(n), 3),
        "base_screw_counterbore_mm": base_cb,
        "row12": row12,
        "row13": row13,
        "row13_points": row13_points,
        "row14": row14,
        "row15": (f"fastener_axis_inset_mm {fastener_axis} mm in F1 sandwich band "
                  f"[{ib_min:.2f},{ib_max:.2f}]"),
        "row16": (f"F1 counterbore web {web_under_cb:.2f} mm >= 8.0 "
                  f"(base_thk {base_thk_r16} - poly {poly_thk} - cb {cb})"),
        "tier1_band": (round(ib_min, 3), round(ib_max, 3)),
        "fastener_axis_inset_mm": fastener_axis,
    }
