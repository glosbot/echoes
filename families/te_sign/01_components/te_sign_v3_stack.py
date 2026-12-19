"""
TE Sign - shared layer-stack math (phase 2).

Single source of truth for the physical layer stack: imperial stock sizes,
mm conversions, and the z-span of every layer. z = 0 at the BACK of the
fixture (the back panel's rear face); +z toward the viewer.

Pure Python on purpose - no adsk imports - so the stack math is testable
outside Fusion. All values are millimeters unless the name says otherwise.

Layer stack (back-to-front), at defaults (polycarb 3/4"):

    00 back panel      3/4" plywood        z   0.00 ->  19.05
    02 internal ribs   2x2 rods            z  19.05 ->  57.15   (random subset of trace)
    01 outer wall      2x6 boards on edge  z  19.05 -> 158.75
    05 front panel     B48 polycarb 3/4"   z 158.75 -> 177.80    (ON the walls, semi-transparent)
    04 top design      3/4" plywood cut    z 177.80 -> 196.85    (GLUED ON the polycarb)
    06 latch guides    markers straddling the wall top / front sandwich (8 around the side)

--------------------------------------------------------------------------- #
 v3 "PANELIZED" REDESIGN — WALL-GROOVE JOINT + FLUSH OPTIMIZATION
--------------------------------------------------------------------------- #

(design intent intent.md, phase 3):
the diffusion plane is repanelized and RECESSED into the wall so everything meets
at ONE coplanar surface (the wall top). At the LAYERED-wall defaults (n=5, 3/4"
layers, 2026-07-17) the flush plane is z = 114.3; the numbers below are that case
(all n-dependent — see the functions):

    00 back panel (2 pcs)  3/4" plywood      z   0.00 -> 19.05
    02 internal ribs (OFF) 2x2 rods          z  19.05 -> 57.15  (optional; default off)
    01 outer wall          5 x 3/4" layers    z  19.05 -> 114.3  (INNER-TOP GROOVE)
       └ emergent groove: depth (in z) = WALL_LAYER_THICKNESS_MM = 3/4"
         (19.05), the last wall layer is an outer LIP ring only; the
         panels_base drops onto layer n-1's top.
    ── panels_base         3/4" plywood      z  95.25 -> 114.3  (FLUSH in the groove)
       └ thickness == groove depth (19.05); top = 114.3 (== wall top);
         bottom = 114.3 - PANEL_BASE_THICKNESS_MM = 95.25.
    ── polycarb panels     thin (1/4")       z 107.95 -> 114.3  (in the panel_base rebate)
       └ rebate depth in the panel_base = PANEL_POLY_THICKNESS_MM (< base thk);
         poly top = 114.3 (FLUSH); poly bottom = 114.3 - PANEL_POLY_THICKNESS_MM.
    04 top design          full-trace cut    z 114.3 -> 133.35 (FLAT on the coplanar top; 3/4" default, tunable 3/4"..1.5")

    Result: wall top, panels_base top, and every polycarb panel top are COPLANAR
    at the flush plane (114.3 at n=5) — the full-trace opaque top design lands
    perfectly flat over that single plane with no step. `assert_flush()` validates
    this loudly.

    NOTE the v2 constants above (FRONT_PANEL_*, the ON-the-walls polycarb) are
    KEPT unchanged — te_sign_v3_front_panel and other code still import them. v3 is
    ADDITIVE (new constants + helpers); nothing old is removed.

Ground-truth stock:
    back panel   3/4" plywood panel      (actual 19.05 mm)
    outer wall   2x6 boards on edge      (actual 1-1/2" x 5-1/2" = 38.1 x 139.7 mm)
    ribs         2x2 rods                (actual 1-1/2" sq = 38.1 x 38.1 mm)
    front panel  B48 polycarbonate 3/4"  (19.05 mm, semi-transparent)
    top design   3/4" plywood            (19.05 mm opaque silhouette cut)

DECIDED:
  - Ribs are 2x2 lumber attached to the back panel (they do NOT reach the
    diffusion plane; the earlier full-height blackout idea is dropped). Until
    the designer-JSON pipeline delivers a deliberate selection, a seeded RANDOM
    sparse subset of the trace edges is generated.
  - The SECOND OUTLINE layer was REMOVED ("2nd outline is not needed"): the
    polycarb sits directly on top of the outer walls, and the opaque design
    cut is a 3/4" panel glued on top of the polycarb. When the front panel is
    disabled, the top design sits directly on the walls (top_design_z0_mm).
  - The polycarb + opaque sandwich is fastened to the walls with strong side
    LATCHES; 8 positions around the perimeter get guide markers.

Design intent: intent.md (phase-2 layer stack).
"""

MM_PER_IN = 25.4


def inches_to_mm(inches):
    return float(inches) * MM_PER_IN


# --- Stock dimensions (ACTUAL sizes, not nominal) ----------------------------

BACK_PANEL_THICKNESS_MM = inches_to_mm(0.75)      # 19.05 - 3/4" plywood panel
OUTER_WALL_THICKNESS_MM = inches_to_mm(1.5)       # 38.1  - 2x6 actual thickness (1-1/2")
# Phase 2: the outer wall is SPLIT into two independent walls,
# one per seam half. Along the SILHOUETTE each half keeps the full 38.1 mm; along
# the SEAM each half is HALF thickness so half-A + half-B butt to a full 38.1 mm
# centered on the seam and stay hidden under the top-design strip that covers it.
SEAM_WALL_THICKNESS_MM = OUTER_WALL_THICKNESS_MM / 2.0  # 19.05 - half of the 2x6, at the seam

# --------------------------------------------------------------------------- #
#  V3 LAYERED WALL — replaces the fixed 2x6
#  OUTER_WALL_HEIGHT_MM model. The outer wall is a STACK of `n` flat plywood
#  layers (each WALL_LAYER_THICKNESS_MM thick) rather than one 5-1/2" board on
#  edge. The wall top (== the flush plane) is now n-DEPENDENT, so every z-plane
#  that used to be a fixed constant (FLUSH_TOP_Z_MM, OUTER_WALL_Z1_MM,
#  WALL_GROOVE_Z0/Z1, PANEL_BASE_Z0/Z1, ...) is a FUNCTION of n. Those old fixed
#  constants are RETIRED (module __getattr__ raises loudly on any stale access —
#  P0 no silent fallback: a stale numeric plane must never leak into geometry).
# --------------------------------------------------------------------------- #
# THE ONE CONSTANT THAT OWNS THE WHOLE WALL Z-STACK. Specified as 3/4" Baltic
# birch plywood (the all-wood-to-3/4" redesign) -> 19.05 mm nominal. NB
# real Baltic birch is METRIC (18 mm or 24 mm sheets), not a true imperial inch:
# 3/4" NOMINAL Baltic = 18.0 mm ACTUAL. If the yard delivers 18 mm stock, set THIS
# ONE CONSTANT to 18.0 and every wall z-plane, groove, panels_base seat, and
# fastener engagement follows automatically (they are all derived from it) — but
# re-derive buyable screw stock then (at 18: base stack L(5)=97.4, no stock length
# gives full engagement with cb 6.35; nearest legal is 3-3/4", e2 10.55 — flag it).
# At the current 19.05 the buyable-stock hardware in te_sign_v3_fasteners holds.
WALL_LAYER_THICKNESS_MM = 19.05                   # "3/4\" Baltic birch plywood"
WALL_LAYER_COUNT_DEFAULT = 5                      # n default (schema range 1..6)
WALL_LAYER_COUNT_MIN = 1
WALL_LAYER_COUNT_MAX = 6

RIB_STOCK_MM = inches_to_mm(1.5)                  # 38.1  - 2x2 rod, on the back panel
# v3.1: the opaque top design was 1", tunable via the schema.
# 2026-07-17 all-wood-to-3/4": default drops to 3/4" (19.05) BIRCH plywood; range
# floor follows to 3/4" (MAX 1.5" kept). This module constant is the DEFAULT; the
# top-design component + model pass a live thickness param and use top_design_z1_mm(thk).
TOP_DESIGN_THICKNESS_MM = inches_to_mm(0.75)      # 19.05 - 3/4" birch plywood opaque silhouette cut (2026-07-17)
TOP_DESIGN_THICKNESS_MIN_MM = inches_to_mm(0.75)  # 19.05 - 3/4" (range floor, 2026-07-17)
TOP_DESIGN_THICKNESS_MAX_MM = inches_to_mm(1.5)   # 38.1  - 1.5" (v3.1 range ceil)
FRONT_PANEL_THICKNESS_MM = inches_to_mm(0.75)     # 19.05 - B48 polycarbonate, 3/4"

# --- Z spans (back-to-front, contiguous) --------------------------------------

BACK_PANEL_Z0_MM = 0.0
BACK_PANEL_Z1_MM = BACK_PANEL_Z0_MM + BACK_PANEL_THICKNESS_MM        # 19.05

# The outer wall (layered) STANDS ON the back panel top. z0 is fixed; z1 is
# n-dependent (see wall_z1_mm below). WALL_Z0 is the canonical module-level name
# calls out for the layer stack base.
OUTER_WALL_Z0_MM = BACK_PANEL_Z1_MM                                  # 19.05
WALL_Z0 = OUTER_WALL_Z0_MM                                           # 19.05 (canonical name)

# Ribs stand on the back panel like the wall (stub reference; geometry TBD).
RIBS_Z0_MM = BACK_PANEL_Z1_MM                                        # 19.05
RIBS_Z1_MM = RIBS_Z0_MM + RIB_STOCK_MM                               # 57.15


# --------------------------------------------------------------------------- #
#  V3 LAYERED-WALL Z FUNCTIONS (n = wall_layer_count, 1..6)
# --------------------------------------------------------------------------- #
def _validate_wall_layer_count(n):
    """Coerce + validate n (wall_layer_count). Loud on non-int / out of range
    (P0 no silent fallback). n==1 is legal geometry but the fastener stack needs
    n>=2 (validated separately in te_sign_v3_fasteners)."""
    if isinstance(n, bool) or not isinstance(n, int):
        # accept a float that is an exact integer (schema may pass 5.0)
        if isinstance(n, float) and float(n).is_integer():
            n = int(n)
        else:
            raise ValueError(
                f"wall_layer_count must be an integer, got {n!r}")
    if not (WALL_LAYER_COUNT_MIN <= n <= WALL_LAYER_COUNT_MAX):
        raise ValueError(
            f"wall_layer_count {n} out of range "
            f"[{WALL_LAYER_COUNT_MIN}, {WALL_LAYER_COUNT_MAX}]")
    return n


def wall_stack_height_mm(n):
    """Total height (mm) of the layered wall = n * WALL_LAYER_THICKNESS_MM."""
    n = _validate_wall_layer_count(n)
    return n * WALL_LAYER_THICKNESS_MM


def wall_z1_mm(n):
    """Wall TOP z (mm) for n layers = WALL_Z0 + n * layer thickness.
    n=5 -> 19.05 + 5*19.05 = 114.3."""
    return WALL_Z0 + wall_stack_height_mm(n)


def flush_top_z_mm(n):
    """The single coplanar FLUSH plane (mm): wall top == panels_base top ==
    polycarb top == top-design bottom. Equals wall_z1_mm(n). n=5 -> 114.3."""
    return wall_z1_mm(n)


def wall_layer_z_span_mm(i, n):
    """(z0, z1) of layer i (1-based, 1..n) of the layered wall. Layer 1 sits on
    the back panel (z0=WALL_Z0); layer n's top is the flush plane. Loud on a
    layer index out of [1, n]."""
    n = _validate_wall_layer_count(n)
    if not (1 <= int(i) <= n):
        raise ValueError(f"wall layer index {i} out of [1, {n}]")
    i = int(i)
    z0 = WALL_Z0 + (i - 1) * WALL_LAYER_THICKNESS_MM
    return (z0, z0 + WALL_LAYER_THICKNESS_MM)


def wall_groove_z0_mm(n):
    """Bottom z (mm) of the EMERGENT groove the panels_base drops into: the TOP
    of layer n-1 (layers 1..n-1 are the full ring + seam ribbon; layer n is the
    OUTER LIP ring only, so the panels_base seats flush on layer n-1's top). This
    equals wall_z1_mm(n-1) = WALL_Z0 + (n-1)*thickness. n=5 -> 95.25.

    The groove DEPTH == WALL_LAYER_THICKNESS_MM (one layer) by construction, so
    the panels_base (thickness == one layer) fills it exactly and seats flush.
    Loud if n < 2 (a single-layer wall has no layer n-1 to seat on)."""
    n = _validate_wall_layer_count(n)
    if n < 2:
        raise ValueError(
            f"wall_groove_z0_mm needs n>=2 (n={n} has no lip layer above a seat "
            f"layer); the panels_base groove is emergent from >=2 wall layers")
    return WALL_Z0 + (n - 1) * WALL_LAYER_THICKNESS_MM


def front_panel_z1_mm(thickness_mm, n):
    """Front face z of the (legacy v2) diffusion panel for a given thickness (mm),
    sitting on the wall top for n layers. n-dependent now."""
    t = float(thickness_mm)
    if t <= 0.0:
        raise ValueError(f"Front panel thickness must be positive, got {t} mm")
    return flush_top_z_mm(n) + t


def top_design_z0_mm(front_panel_thickness_mm=None, n=WALL_LAYER_COUNT_DEFAULT):
    """Bottom z of the opaque design cut (v2 path): on the polycarb when the
    front panel is present (pass its thickness), else directly on the wall top
    for n layers (pass None)."""
    if front_panel_thickness_mm is None:
        return flush_top_z_mm(n)
    return front_panel_z1_mm(front_panel_thickness_mm, n)


# --------------------------------------------------------------------------- #
#  v3 PANELIZED stack — LAYERED wall + flush optimization (n-parameterized)
# --------------------------------------------------------------------------- #
#
# Everything coplanar at the WALL TOP (z = flush_top_z_mm(n); n=5 -> 114.3). The
# panels_base (1" ply) is recessed FLUSH into the EMERGENT groove (the last wall
# layer is an outer LIP ring only, so the base drops onto layer n-1's top); the
# polycarb panels sit FLUSH in the panels_base's rebate; the full-trace top design
# sits FLAT on the coplanar top surface. All millimeters, all n-DEPENDENT.
#
# The old FIXED z-plane constants (FLUSH_TOP_Z_MM, OUTER_WALL_Z1_MM,
# WALL_GROOVE_Z0/Z1, PANEL_BASE_Z0/Z1, PANEL_POLY_Z0/Z1, TOP_DESIGN_Z0/Z1,
# TOTAL_DEPTH_MM, FRONT_PANEL_Z0_MM, OUTER_WALL_HEIGHT_MM, WALL_GROOVE_DEPTH_MM)
# are RETIRED via module __getattr__ (bottom of file): any stale access raises
# loudly and names the n-parameterized replacement, so no stale plane can leak
# silently into geometry (P0 no silent fallback / the stack-flush risk).

# --- Physical thicknesses (n-INDEPENDENT — still valid constants) -------------
# panels_base: plywood CNC lattice (strips + perimeter border ring), recessed
# flush into the emergent groove. Its thickness == ONE wall layer so it fills the
# groove (== one lip-layer's worth of depth) exactly and seats flush.
PANEL_BASE_THICKNESS_MM = WALL_LAYER_THICKNESS_MM                  # 19.05 (== one wall layer)

# Polycarb panels: THIN (default 1/4" = 6.35 mm) so the rebate in the panels_base
# (rebate depth == polycarb thickness) does NOT cut through the base, and the
# panel top can seat FLUSH with the base top.
PANEL_POLY_THICKNESS_MM = inches_to_mm(0.25)                       # 6.35  (1/4")


def total_depth(n=WALL_LAYER_COUNT_DEFAULT, top_thickness_mm=None):
    """v3 whole-fixture depth (mm): back-panel rear face (z=0) to top-design front
    face, for n wall layers + a top-design thickness. n=5, 3/4" top -> 133.35."""
    return top_design_z1_mm(thickness_mm=top_thickness_mm, n=n) - BACK_PANEL_Z0_MM


def wall_groove_z_span_mm(n):
    """(z0, z1) of the EMERGENT panels_base groove for n wall layers: z1 is the
    flush plane (wall top), z0 is the top of layer n-1 (one layer down). Depth ==
    WALL_LAYER_THICKNESS_MM by construction. n=5 -> (95.25, 114.3)."""
    return (wall_groove_z0_mm(n), flush_top_z_mm(n))


def panel_base_z_span_mm(n, base_thickness_mm=None):
    """(z0, z1) of the panels_base recessed flush in the groove for n wall layers.
    Top is the flush plane; bottom = top - thickness (default one wall layer).
    Loud on non-positive thickness."""
    t = PANEL_BASE_THICKNESS_MM if base_thickness_mm is None else float(base_thickness_mm)
    if t <= 0.0:
        raise ValueError(f"panels_base thickness must be positive, got {t} mm")
    z1 = flush_top_z_mm(n)
    return (z1 - t, z1)


def panel_rebate_z(n, poly_thickness_mm=None, base_thickness_mm=None):
    """(z0, z1) of the polycarb rebate cut into the panels_base top for n wall
    layers: a pocket of depth == polycarb thickness, cut DOWN from the flush top
    plane, so the panel seats with its top flush.

    The rebate depth is DRIVEN by pb_poly_thickness_mm (the caller passes the live
    polycarb thickness). Loud if the rebate depth is not strictly less than the
    panels_base thickness (it must not cut through the base — the flush rule)."""
    poly = PANEL_POLY_THICKNESS_MM if poly_thickness_mm is None else float(poly_thickness_mm)
    base = PANEL_BASE_THICKNESS_MM if base_thickness_mm is None else float(base_thickness_mm)
    if poly <= 0.0:
        raise ValueError(f"polycarb thickness must be positive, got {poly} mm")
    if poly >= base:
        raise ValueError(
            f"polycarb thickness {poly} mm must be < panels_base thickness {base} mm "
            f"(rebate = polycarb thickness must not cut through the base — flush rule)")
    z1 = flush_top_z_mm(n)
    return (z1 - poly, z1)


def top_design_v3_z0_mm(n=WALL_LAYER_COUNT_DEFAULT):
    """v3 bottom z of the full-trace opaque top design: the coplanar flush plane
    for n wall layers, sitting FLAT on the wall top / recessed panels_base / flush
    polycarb. n=5 -> 114.3."""
    return flush_top_z_mm(n)


def top_design_thickness_mm(thickness_mm=None):
    """Resolve + validate the top-design thickness (mm). Default 3/4" (19.05); the
    range is 3/4"..1.5" (19.05..38.1). Loud on out-of-range (no silent clamp)."""
    t = TOP_DESIGN_THICKNESS_MM if thickness_mm is None else float(thickness_mm)
    lo, hi = TOP_DESIGN_THICKNESS_MIN_MM, TOP_DESIGN_THICKNESS_MAX_MM
    # Small tolerance so 25.4/38.1 exactly are accepted despite float noise.
    if t < lo - 1e-6 or t > hi + 1e-6:
        raise ValueError(
            f"top design thickness {t} mm out of range [{lo}, {hi}] mm "
            f"(3/4\"..1.5\"); adjust top_design_thickness_mm")
    return t


def top_design_z1_mm(thickness_mm=None, z0_mm=None, n=WALL_LAYER_COUNT_DEFAULT):
    """Front-face z of the top design for a given thickness (mm) and z0 (default
    the v3 flush plane for n wall layers). z1 = z0 + validated thickness.
    n=5, 3/4" top -> 114.3 + 19.05 = 133.35."""
    z0 = flush_top_z_mm(n) if z0_mm is None else float(z0_mm)
    return z0 + top_design_thickness_mm(thickness_mm)


# --------------------------------------------------------------------------- #
#  FASTENER helpers — invisible back-screw + threaded-insert stack (cross-validation)
# --------------------------------------------------------------------------- #
def screw_stack_mm(n):
    """LEGACY full-stack F1 v1 path, RETIRED (still pure + tested; not deleted).

    The through-travel (mm) the v1 F1 back screw crossed before reaching the
    threaded insert in the top design: back panel (BACK_PANEL_THICKNESS_MM) + n
    wall layers. Equals wall_z1_mm(n) measured from the back face (z=0).
    n=5 -> 19.05 + 5*19.05 = 114.3.

    F1 v2 (CHUNK 1) fastens ONLY the top sandwich from the base bottom up (see
    sandwich_screw_stack_mm / sandwich_screw_engagement_mm); the screw no longer
    crosses the back panel or the walls. This helper is kept for the retired-path
    tests and the recommended_screw_length_mm doc math."""
    return BACK_PANEL_THICKNESS_MM + wall_stack_height_mm(n)


def screw_engagement_mm(n, screw_length_mm, counterbore_mm=0.0):
    """LEGACY full-stack F1 v1 path, RETIRED (still pure + tested; not deleted).

    Length (mm) of v1 F1 screw thread that ended up INSIDE the top-design insert
    when the screw was driven the full back->front stack: the screw head recesses
    `counterbore_mm` into the back face, the insert mouth is recessed
    `counterbore_mm` into the top-design back face, so the effective reach past the
    stack is screw_length + counterbore - screw_stack(n). n=5, 6" screw, cb=6.35 ->
    12.7.

    F1 v2 (CHUNK 1) uses sandwich_screw_engagement_mm instead (the sandwich stack
    is n-INDEPENDENT). Loud on non-positive screw length / negative counterbore.
    Returns the (signed) engagement."""
    sl = float(screw_length_mm)
    cb = float(counterbore_mm)
    if sl <= 0.0:
        raise ValueError(f"screw length must be positive, got {sl} mm")
    if cb < 0.0:
        raise ValueError(f"counterbore must be >= 0, got {cb} mm")
    return sl + cb - screw_stack_mm(n)


# --------------------------------------------------------------------------- #
#  F1 v2 (CHUNK 1) — TOP-SANDWICH fastener, driven from the BASE BOTTOM UP.
# --------------------------------------------------------------------------- #
#  The CHUNK 1 fix: F1 fastens ONLY the top sandwich (panels_base + polycarb +
#  top design) as a self-contained unit — the screw is driven from the base
#  BOTTOM face UP into the top-design insert, NOT through the back panel/walls.
#  The travel it must cross before reaching the insert is just the panels_base
#  thickness: the polycarb sits in the base's rebate (it adds NO extra travel),
#  and the insert is set in the top design directly above the base top. This is
#  n-INDEPENDENT (the sandwich height does not depend on the wall layer count).
def sandwich_screw_stack_mm():
    """The through-travel (mm) an F1 v2 sandwich screw crosses before it reaches
    the top-design insert: the panels_base thickness only (== PANEL_BASE_THICKNESS_MM
    = 19.05). The polycarb sits in the base rebate and adds no travel; the insert is
    in the top design directly above the base top. n-INDEPENDENT by construction."""
    return PANEL_BASE_THICKNESS_MM


def sandwich_screw_engagement_mm(screw_length_mm, counterbore_mm=0.0):
    """Length (mm) of F1 v2 sandwich-screw thread that ends up INSIDE the top-design
    insert: e = screw_length + counterbore - sandwich_screw_stack_mm().

    The screw head recesses `counterbore_mm` into the base bottom face (a blind
    counterbore under the rebate), so the effective reach past the 19.05 mm sandwich
    stack is screw_length + counterbore - 19.05. With the 1" BHCS (25.4) and
    cb 4.0 -> 25.4 + 4.0 - 19.05 = 10.35 (in the [7.62, 12.7] pocket band). n-INDEPENDENT.

    Mirrors screw_engagement_mm's validation style. Loud on non-positive screw
    length / negative counterbore. Returns the (signed) engagement; the config
    validator (te_sign_v3_fasteners.validate_fastener_configs row 1) enforces the
    0.6*insert_len <= e <= pocket bounds."""
    sl = float(screw_length_mm)
    cb = float(counterbore_mm)
    if sl <= 0.0:
        raise ValueError(f"sandwich screw length must be positive, got {sl} mm")
    if cb < 0.0:
        raise ValueError(f"counterbore must be >= 0, got {cb} mm")
    return sl + cb - sandwich_screw_stack_mm()


# --------------------------------------------------------------------------- #
#  TWO-TIER FASTENING — TIER-2 base screws (invisible, into the panels_base)
# --------------------------------------------------------------------------- #
#  Tier-1 (screw_stack_mm / screw_engagement_mm above) drives a back screw the
#  full stack into a threaded insert in the TOP DESIGN. Tier-2 is a SHORTER base
#  screw that stops at the panels_base BOTTOM (== the groove floor) and threads
#  into an insert set in the panels_base BORDER RING. Its through-travel is only
#  the back panel + the (n-1) SEAT layers — layer n is the outer lip ring, above
#  the groove floor, so the base screw never crosses it.
def base_screw_stack_mm(n):
    """The through-travel (mm) a TIER-2 base screw crosses before it reaches the
    insert in the panels_base: back panel (BACK_PANEL_THICKNESS_MM) + (n-1) SEAT
    wall layers. Stops at the base BOTTOM (== the groove floor == wall_z1_mm(n-1)).
    n=5 -> 19.05 + 4*19.05 = 95.25. Loud via _validate_wall_layer_count (n in 1..6);
    a caller wanting a real base screw needs n>=2 (the fastener validator enforces)."""
    n = _validate_wall_layer_count(n)
    return BACK_PANEL_THICKNESS_MM + (n - 1) * WALL_LAYER_THICKNESS_MM


def base_screw_engagement_mm(n, screw_length_mm, counterbore_mm=0.0):
    """Length (mm) of TIER-2 base-screw thread that ends up INSIDE the panels_base
    insert — mirrors screw_engagement_mm but against the SHORTER base stack:
    screw_length + counterbore - base_screw_stack_mm(n).
    n=5, 4" screw (101.6), cb=6.35 -> 101.6 + 6.35 - 95.25 = 12.7.

    Loud on non-positive screw length / negative counterbore. Returns the (signed)
    engagement; the config validator (row 12) enforces the pocket bounds."""
    sl = float(screw_length_mm)
    cb = float(counterbore_mm)
    if sl <= 0.0:
        raise ValueError(f"base screw length must be positive, got {sl} mm")
    if cb < 0.0:
        raise ValueError(f"counterbore must be >= 0, got {cb} mm")
    return sl + cb - base_screw_stack_mm(n)


def recommended_screw_length_mm(tier, n):
    """Off-the-shelf screw length (mm) for a tier at n wall layers (doc helper):

    Tier-1 / F1 (into the top-design insert): a CONSTANT 1" (25.4 mm) BUTTON-HEAD
    cap screw, n-INDEPENDENT — CHUNK 1 retargeted F1 to fasten ONLY the top sandwich
    (panels_base + polycarb + top design) from the base bottom up, so the sandwich
    stack (now 19.05 mm at 3/4" stock) and thus the screw length no longer scale
    with n. With cb 4.0 this gives engagement 25.4 + 4.0 - 19.05 = 10.35 mm (in the
    [7.62, 12.7] pocket band; see sandwich_screw_engagement_mm).

    Tier-2 / F2 (into the panels_base border ring) = base_screw_stack_mm(n) + 6.35
    (= 19.05*n + 6.35 = (0.75n+0.25)"): the base screw crosses the back panel +
    (n-1) seat layers + full insert 12.7 - base cb 6.35, so it scales with n. n=5 ->
    F2 = 95.25 + 6.35 = 101.6 = 4"; e2 = 12.7 exactly at every n. Written against
    base_screw_stack_mm so it survives a future 18-mm-Baltic switch. Buyable table
    n=2..6: 1.75"/2.5"/3.25"/4"/4.75". Loud on n out of range / an unknown tier."""
    n = _validate_wall_layer_count(n)
    if tier == 1:
        return MM_PER_IN * 1.0           # 25.4 (1" BHCS) — n-INDEPENDENT sandwich screw
    if tier == 2:
        return base_screw_stack_mm(n) + 6.35   # 19.05*n + 6.35 (= insert 12.7 - base cb 6.35); n=5 -> 101.6 (4")
    raise ValueError(f"recommended_screw_length_mm: tier must be 1 or 2, got {tier!r}")


def assert_flush(n, panel_base_thickness_mm=None, poly_thickness_mm=None, tol_mm=1e-6):
    """Loud validator of the FLUSH OPTIMIZATION for n wall layers: panels_base top
    == polycarb top == wall top == flush_top_z_mm(n), within tol. Raises with the
    offending numbers otherwise. Returns the flush plane z on success.

    NB `n` is REQUIRED now — the flush plane is n-dependent (the layered wall);
    there is no fixed default plane. Callers must pass wall_layer_count."""
    flush = flush_top_z_mm(n)
    base = PANEL_BASE_THICKNESS_MM if panel_base_thickness_mm is None else float(panel_base_thickness_mm)
    poly = PANEL_POLY_THICKNESS_MM if poly_thickness_mm is None else float(poly_thickness_mm)
    _, base_top = panel_base_z_span_mm(n, base)
    _, poly_top = panel_rebate_z(n, poly, base)      # also enforces poly < base
    wall_top = wall_z1_mm(n)
    errs = []
    if abs(base_top - flush) > tol_mm:
        errs.append(f"panels_base top {base_top} != flush plane {flush}")
    if abs(poly_top - flush) > tol_mm:
        errs.append(f"polycarb top {poly_top} != flush plane {flush}")
    if abs(wall_top - flush) > tol_mm:
        errs.append(f"wall top {wall_top} != flush plane {flush}")
    if errs:
        raise ValueError("assert_flush FAILED (n=%d): " % n + "; ".join(errs))
    return flush


def sign_size_mm(width_feet, width_inches, height_feet, height_inches):
    """Feet+inches GT size -> (width_mm, height_mm). Same math as the phase-1
    map component; validated loudly (no silent fallback)."""
    width_feet = int(width_feet)
    width_inches = float(width_inches)
    height_feet = int(height_feet)
    height_inches = float(height_inches)
    if not (0.0 <= width_inches < 12.0) or not (0.0 <= height_inches < 12.0):
        raise ValueError(
            f"Inches must be in [0, 12): got width={width_inches}, height={height_inches}")
    width_mm = (width_feet * 12 + width_inches) * MM_PER_IN
    height_mm = (height_feet * 12 + height_inches) * MM_PER_IN
    if width_mm <= 0 or height_mm <= 0:
        raise ValueError(f"Sign size must be positive: width={width_mm}mm, height={height_mm}mm")
    return width_mm, height_mm


# --------------------------------------------------------------------------- #
#  RETIRED fixed z-plane constants — LOUD on any stale access (PEP 562).
# --------------------------------------------------------------------------- #
#  The v3 layered wall makes the wall top / flush plane / groove / panels_base /
#  polycarb / top-design z-planes ALL n-DEPENDENT. The old FIXED constants encoded
#  the retired single-height 2x6 wall (z1=158.75). Reading any of them now would
#  silently inject a stale plane into geometry (violating P0 no-silent-fallback and
#  the stack-flush risk), so we make each raise loudly and name the
#  n-parameterized function the caller must migrate to. This surfaces the migration
#  at the exact call site (T4-T8 layer rewrites) rather than as a wrong build.
_RETIRED_STACK_ATTRS = {
    "FLUSH_TOP_Z_MM": "flush_top_z_mm(n)",
    "OUTER_WALL_Z1_MM": "wall_z1_mm(n)",
    "OUTER_WALL_HEIGHT_MM": "wall_stack_height_mm(n)  (or WALL_LAYER_THICKNESS_MM per layer)",
    "WALL_GROOVE_DEPTH_MM": "WALL_LAYER_THICKNESS_MM  (groove depth == one wall layer)",
    "WALL_GROOVE_Z0_MM": "wall_groove_z0_mm(n)",
    "WALL_GROOVE_Z1_MM": "flush_top_z_mm(n)  (groove top == flush plane)",
    "PANEL_BASE_Z0_MM": "panel_base_z_span_mm(n)[0]",
    "PANEL_BASE_Z1_MM": "flush_top_z_mm(n)",
    "PANEL_POLY_Z0_MM": "panel_rebate_z(n, poly_thickness_mm)[0]",
    "PANEL_POLY_Z1_MM": "flush_top_z_mm(n)",
    "TOP_DESIGN_Z0_MM": "top_design_v3_z0_mm(n)",
    "TOP_DESIGN_Z1_MM": "top_design_z1_mm(thickness_mm, n=n)",
    "TOTAL_DEPTH_MM": "total_depth(n, top_thickness_mm)",
    "FRONT_PANEL_Z0_MM": "flush_top_z_mm(n)",
}


def __getattr__(name):
    """PEP 562 module-level hook: raise loudly on any RETIRED fixed z-plane
    constant, naming its n-parameterized replacement. (No silent fallback.)"""
    if name in _RETIRED_STACK_ATTRS:
        raise AttributeError(
            f"te_sign_v3_stack.{name} was RETIRED by the v3 LAYERED wall — the "
            f"wall top / flush plane is now n-DEPENDENT (n = wall_layer_count). "
            f"Use {_RETIRED_STACK_ATTRS[name]} instead. "
            f"(A stale fixed z-plane must never leak into geometry — P0.)")
    raise AttributeError(f"module 'te_sign_v3_stack' has no attribute {name!r}")
