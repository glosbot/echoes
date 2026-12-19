"""
TE Sign v3 — OFFLINE CNC EXPORT pipeline (system python, shapely + ezdxf + reportlab).

Design decision: the CNC deliverable is
SIMPLE — clean per-physical-part outline files. The CNC SHOP does CAM / kerf /
cutter-compensation / format conversion; we only give FINISHED-EDGE outlines
(the 0.5 mm fit clearances are already baked in — the shop must NOT offset again).

This module reproduces, in 2D (shapely), the SAME footprints the Fusion
components build (single source: te_sign_v3_seams / te_sign_v3_strokes / te_sign_v3_panels
/ te_sign_v3_stack), for the chosen GLOBAL `seam_mode` (one of te_sign_v3_seams.SEAM_MODES:
jagged / vertical / horizontal), and emits into an output directory:

  - DXF per PHYSICAL part (R2000, mm, $INSUNITS=4, closed LWPOLYLINEs only) on a
    `CUT` layer (through profile). Holder parts additionally carry a `POCKET`
    layer (the rebate-ledge footprint = came floor minus the raised land, "depth
    6.35 mm"). NO engrave layer (engraving was declined).
  - a 1:1 PDF drawing per part (reportlab): outline + overall bbox dims +
    material/thickness note.
  - a manifest CSV.
  - nesting-suggestion SVGs — EVERY material on ONE stock size, 4x8 ft
    (1219.2 x 2438.4 mm): polycarb panels, plywood (back panel + panels_base),
    birch-veneer plywood (top design), and the Baltic-birch wall boards (ALL
    cut-groups sharing sheets) all via the TRUE-SHAPE packer (real outlines,
    rotation incl. a min-width fallback so the two wide halves fit the 4x8 short
    side, exact no-overlap/in-bounds verify). Labeled "layout suggestion — shop
    re-nests".
  - a README.txt.

Parts (physical pieces, per fixture):
  back panel:   BP_A, BP_B                       + back_brace_##   (3/4" plywood)
  panels_base:  panels_base_A, panels_base_B     + pb_splice_##    (1" plywood)  [POCKET]
  top design:   top_design_A, top_design_B                         (1" plywood)
  polycarb:     P01 .. P11                                         (1/4" polycarb)
  outer wall:   wall_L{i}_{group|half_nn} (silhouette, all layers; SEAT band 38.1
                on L1..n-1, LIP band ~12.6 on Ln) + wall_L{i}_seam_{A|B} (jagged
                one-sided ribbon per half, SEAT layers only)       (1" Baltic birch)
                                                                    [DRILL]

Cost (te_sign_v3_cost): wood sheets used x ESTIMATE sheet price -> a $200 TOTAL
budget verdict (LOUD on breach); polycarb $0 + a transport-size WARNING.

NO adsk import (Fusion's embedded python is untouched); pure geometry + 2D
booleans mirroring the component math. `te_sign_v3` imports adsk, so a minimal adsk
STUB is injected at import time ONLY for the module-level GT constants (no Fusion
API is ever called). Deterministic; loud on any degenerate result (P0: no silent
fallback).
"""
import csv
import math
import os
import sys
import types

# Free-text contact line printed on the CNC cover page / README / handover index.
# Empty by default (nothing is printed); set the TE_SIGN_CONTACT environment
# variable, or assign `te_sign_v3_cnc_export.CONTACT`, to add one.
CONTACT = os.environ.get("TE_SIGN_CONTACT", "")

# --------------------------------------------------------------------------- #
#  adsk stub so the pure `te_sign_v3` GT-constants module imports offline.
#  (te_sign_v3.py does `import adsk.core` at module scope; we never CALL adsk.)
# --------------------------------------------------------------------------- #
class _StubModule(types.ModuleType):
    def __getattr__(self, name):
        return object


def _ensure_adsk_stub():
    for m in ("adsk", "adsk.core", "adsk.fusion"):
        sys.modules.setdefault(m, _StubModule(m))
    sys.modules["adsk"].core = sys.modules["adsk.core"]
    sys.modules["adsk"].fusion = sys.modules["adsk.fusion"]


_COMPONENTS_DIR = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "01_components"))
if _COMPONENTS_DIR not in sys.path:
    sys.path.insert(0, _COMPONENTS_DIR)

_ensure_adsk_stub()

import te_sign_v3                              # noqa: E402  GT_SEGMENTS_SVG, GT_BBOX_SVG
import te_sign_v3_seams as seams              # noqa: E402  the ONE shared seam source
import te_sign_v3_strokes as strokes          # noqa: E402  strip/disc primitives
import te_sign_v3_outline as outline          # noqa: E402  silhouette
import te_sign_v3_stack as stack              # noqa: E402  thicknesses / z-spans
import te_sign_v3_panels as panels            # noqa: E402  sheet constants + fits_sheet
import te_sign_v3_walls as walls              # noqa: E402  layered-wall footprints/boards
import te_sign_v3_dowels as dowels            # noqa: E402  dowel axes (DRILL marks)
import te_sign_v3_fasteners as fasteners      # noqa: E402  insert/screw axes (DRILL marks)
import te_sign_v3_cost as cost                # noqa: E402  wood-cost + budget verdict

from shapely.geometry import Polygon, MultiPolygon  # noqa: E402
from shapely.ops import unary_union         # noqa: E402


MM_PER_IN = 25.4

# --------------------------------------------------------------------------- #
#  STOCK SHEETS — ONE stock size for the WHOLE package: 4x8 ft
#  (1219.2 x 2438.4 mm), for EVERY material. Polycarb, plywood
#  (back panel + panels_base), birch-veneer plywood (top design), and the
#  Baltic-birch wall boards all cut from the same 4x8 sheet, so the package is
#  buildable from a single stock size.
#
#  The DESIGN is UNCHANGED — geometry / outlines / stack are untouched. The seam
#  still splits every layer into halves; each part fits the 4x8 sheet WITH
#  ROTATION (the true-shape packer rotates each part; the two widest halves
#  BP_A / top_design_A need the min-width orientation, added by
#  _rotation_set_deg's fallback). panels.PLYWOOD_SHEET_MM (5x10) is intentionally
#  NOT imported here anymore — it stays 5x10 for the untouched seam / build-book
#  DESIGN semantics ("halves_fit_5x10"); the CNC pipeline no longer consumes it.
SHEET_4X8_MM = (1219.2, 2438.4)                  # 4x8 ft (48" x 96") — the ONE stock

POLYCARB_SHEET_MM = panels.POLYCARB_SHEET_MM     # 1219.2 x 2438.4 (4x8) — panels source
PLYWOOD_SHEET_MM = SHEET_4X8_MM                  # 4x8 (was 5x10)
BB_SHEET_MM = SHEET_4X8_MM                       # 4x8 (48" x 96")


def sheet_dual_label(sheet_mm):
    """DUAL-UNIT sheet label 'WxH ft (w.w x h.h mm)' for shop-facing text (README,
    material schedule, nesting/sheet-image titles, manifest 'sheet' column). Every
    stock sheet is 4x8 now, so this reads '4x8 ft (1219.2 x 2438.4 mm)'. Feet
    derive from mm (1 ft == 304.8 mm) so any override sheet self-labels."""
    sw, sh = float(sheet_mm[0]), float(sheet_mm[1])
    return f"{sw / 304.8:g}x{sh / 304.8:g} ft ({sw:.1f} x {sh:.1f} mm)"

# Wall layer count (single source: te_sign_v3_stack default) — the number of
# stacked 3/4" Baltic-birch layers per half. Each layer is its own set of boards.
WALL_LAYER_COUNT_DEFAULT = 5
WALL_LAYER_THICKNESS_MM = stack.WALL_LAYER_THICKNESS_MM   # 19.05 (3/4")
WALL_THICKNESS_MM = stack.OUTER_WALL_THICKNESS_MM         # 38.1 (full ring width)
SEAM_WALL_THICKNESS_MM = stack.SEAM_WALL_THICKNESS_MM     # 19.05 (seam ribbon width)

# Material / thickness catalogue (as-built, matching te_sign_v3_stack). Sheet-name
# strings carry BOTH units (ft + mm) — every material is now the 4x8 stock.
MAT_PLY_BACK = ("plywood", stack.BACK_PANEL_THICKNESS_MM, '3/4"',
                f"{sheet_dual_label(PLYWOOD_SHEET_MM)} ply", PLYWOOD_SHEET_MM)
MAT_PLY_HOLDER = ("plywood", stack.PANEL_BASE_THICKNESS_MM, '3/4"',
                  f"{sheet_dual_label(PLYWOOD_SHEET_MM)} ply", PLYWOOD_SHEET_MM)
# Top design is 3/4" BIRCH-veneer plywood on 4x8 (2026-07-17, was 5x10) — its OWN
# priced material key ("birch_ply"), distinct from the generic "plywood" stock.
MAT_PLY_TOP = ("birch_ply", stack.TOP_DESIGN_THICKNESS_MM, '3/4"',
               f"{sheet_dual_label(PLYWOOD_SHEET_MM)} birch", PLYWOOD_SHEET_MM)
MAT_POLY = ("polycarb", stack.PANEL_POLY_THICKNESS_MM, '1/4"',
            f"{sheet_dual_label(POLYCARB_SHEET_MM)} poly", POLYCARB_SHEET_MM)
# The layered wall boards: 3/4" Baltic birch, 4x8 sheet. Material string
# "baltic_birch" is what te_sign_v3_cost.SHEET_COSTS_USD prices.
MAT_BB_WALL = ("baltic_birch", WALL_LAYER_THICKNESS_MM, '3/4"',
               f"{sheet_dual_label(BB_SHEET_MM)} BB", BB_SHEET_MM)

POCKET_DEPTH_MM = stack.PANEL_POLY_THICKNESS_MM  # 6.35 — the rebate-ledge depth

# DRILL-mark kinds (single source). Tier-1: dowel (registration), insert (top-
# design knife-thread bore), screw (Tier-1 back-screw clearance hole). Tier-2
# (two-tier base fastening): screw2 (base-screw clearance hole down the seat wall
# layers + back panel) and insert2 (base insert bore in the panels_base border
# ring). write_dxf validates every mark kind against this set (loud on an unknown
# kind) and renders Tier-2 marks with a rotated (X) cross so they read distinctly.
DRILL_KINDS = ("dowel", "insert", "screw", "screw2", "insert2")
DRILL_KINDS_TIER2 = frozenset({"screw2", "insert2"})

# --------------------------------------------------------------------------- #
#  Hardware finished-hole diameters (single source: te_sign_v3_dowels /
#  te_sign_v3_fasteners — NOT invented here). Each DRILL mark kind maps to the
#  REAL hole the shop drills at that axis:
#    dowel   -> 1/4" registration dowel THROUGH hole (DOWEL_DIAMETER_MM = 6.35)
#    screw   -> Tier-1 1/4"-20 back-screw CLEARANCE hole, THROUGH
#               (screw_clearance_mm = 7.5, the finished clearance bore — NOT the
#               6.35 mm shank; the shop drills the clearance dia)
#    screw2  -> Tier-2 base-screw clearance hole, THROUGH (same 7.5 mm clearance)
#    insert  -> Tier-1 knife-thread insert bore, BLIND (insert_od_mm = 12.7 OD,
#               depth = insert_length_mm = 12.7)
#    insert2 -> Tier-2 base insert bore, BLIND (same 12.7 OD x 12.7 deep)
#  So distinct DRILL layers collapse to three: D6.35 thru, D7.5 thru, D12.7 blind.
DOWEL_DRILL_DIA_MM = dowels.DOWEL_DIAMETER_MM                          # 6.35
SCREW_DRILL_DIA_MM = fasteners.FASTENER_DEFAULTS["screw_clearance_mm"]  # 7.5
INSERT_DRILL_DIA_MM = fasteners.FASTENER_DEFAULTS["insert_od_mm"]       # 12.7
INSERT_DRILL_DEPTH_MM = fasteners.FASTENER_DEFAULTS["insert_length_mm"]  # 12.7

# Per-kind finished-hole spec: dia (mm), through?, blind depth (mm|None).
DRILL_SPECS = {
    "dowel":   {"dia_mm": DOWEL_DRILL_DIA_MM,  "through": True,  "depth_mm": None},
    "insert":  {"dia_mm": INSERT_DRILL_DIA_MM, "through": False,
                "depth_mm": INSERT_DRILL_DEPTH_MM},
    "screw":   {"dia_mm": SCREW_DRILL_DIA_MM,  "through": True,  "depth_mm": None},
    "screw2":  {"dia_mm": SCREW_DRILL_DIA_MM,  "through": True,  "depth_mm": None},
    "insert2": {"dia_mm": INSERT_DRILL_DIA_MM, "through": False,
                "depth_mm": INSERT_DRILL_DEPTH_MM},
}
assert set(DRILL_SPECS) == set(DRILL_KINDS), "DRILL_SPECS must cover DRILL_KINDS"

# --------------------------------------------------------------------------- #
#  Layer names (depth encoded in the name) + ACI colors. The CNC shop maps
#  operations by layer name / color; these are the hardened names shipped to the
#  shop (CNC format research).
CUT_LAYER = "CUT_THROUGH"        # ACI 1 (red)   — the through profile
REF_LAYER = "REF_NO_CUT"         # ACI 8 (grey)  — calibration/label/grain (never cut)
CUT_ACI, POCKET_ACI, DRILL_ACI, REF_ACI = 1, 5, 3, 8


def _fmt_dim(v):
    """Compact mm number for a layer name (6.35 -> '6.35', 12.7 -> '12.7',
    100 -> '100')."""
    return f"{float(v):g}"


POCKET_LAYER = f"POCKET_D{_fmt_dim(POCKET_DEPTH_MM)}"   # POCKET_D6.35 (blue)


def drill_layer_name(kind):
    """DRILL layer name for a mark kind — depth in the name (P0: loud on an
    unknown kind). `DRILL_D<dia>_THRU` (through) or `DRILL_D<dia>_D<depth>`
    (blind), dia/depth from the REAL hardware spec in DRILL_SPECS."""
    if kind not in DRILL_SPECS:
        raise ValueError(
            f"drill_layer_name: unknown DRILL mark kind {kind!r}; expected one "
            f"of {tuple(DRILL_SPECS)}")
    spec = DRILL_SPECS[kind]
    dia = _fmt_dim(spec["dia_mm"])
    if spec["through"]:
        return f"DRILL_D{dia}_THRU"
    return f"DRILL_D{dia}_D{_fmt_dim(spec['depth_mm'])}"


# The distinct DRILL layer names (for the legend / README / tests).
DRILL_LAYERS = tuple(dict.fromkeys(drill_layer_name(k) for k in DRILL_KINDS))

# SVG stroke colors matching the DXF ACI layer colors (red/blue/green/grey).
SVG_STROKE = {
    "cut": "#ff0000", "pocket": "#0000ff", "drill": "#00b000", "ref": "#808080",
}

# REF-layer calibration/label block geometry (mm). The 100 mm square lets the
# shop verify import scale; it is placed CLEAR of the part (to the right, with a
# gap) so it never touches the cut geometry.
REF_SQUARE_MM = 100.0
REF_GAP_MM = 60.0        # gap from the part bbox to the REF block
REF_TEXT_H_MM = 26.0     # part-ID text height
REF_CAPTION_H_MM = 15.0  # caption / grain-label text height
GRAIN_ARROW_LEN_MM = 160.0
GRAIN_ARROW_HEAD_MM = 26.0

# Panels-base defaults (mirror te_sign_v3_panels_base.get_defaults()).
PB_STRIP_WIDTH_IN = 1.5
PB_BORDER_WIDTH_MM = 20.0        # narrower groove -> wider lip (17.6 mm) so the
                                 # lip-centered dowel registers every layer
PB_FIT_CLEARANCE_MM = 0.5
PB_REBATE_WIDTH_IN = 0.375
PB_POLY_THICKNESS_MM = stack.PANEL_POLY_THICKNESS_MM
PB_SPLICE_SPAN_MM = 300.0
PB_SPLICE_THICKNESS_MM = 19.05

# Back-panel splice defaults (mirror te_sign_v3_back_panel.get_defaults()).
BACK_BRACE_COUNT = 4
BACK_BRACE_WIDTH_MM = 160.0
BACK_BRACE_THICKNESS_MM = 19.05
BACK_BRACE_INSET_MM = 40.0

# Top design effective strip width (mirror te_sign_v3_top_design coverage raise):
#   effective = max(top_strip_width_in, pb_strip_width_in + 2*coverage_margin_in)
TOP_STRIP_WIDTH_IN = 1.75
TOP_COVERAGE_MARGIN_IN = 0.25

# Panel seat clearance (mirror te_sign_v3_front_panel default).
PANEL_SEAT_CLEARANCE_MM = 0.5

# Sliver cleanup thresholds (mirror te_sign_v3_front_panel _build_panels).
SLIVER_FRAC = 0.01
SLIVER_ABS_MM3 = 500.0   # 2D: mm^2 * thickness; we compare areas conservatively


# --------------------------------------------------------------------------- #
#  Small helpers
# --------------------------------------------------------------------------- #
def _poly_from(coords):
    p = Polygon([(float(x), float(y)) for x, y in coords])
    if not p.is_valid:
        p = p.buffer(0)
    return p


def _disc_poly(cx, cy, r, n=48):
    return Polygon([(cx + r * math.cos(2 * math.pi * i / n),
                     cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)])


def _explode(geom):
    if geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if geom.geom_type in ("MultiPolygon", "GeometryCollection"):
        return [g for g in geom.geoms if g.geom_type == "Polygon" and not g.is_empty]
    return []


def _largest_lump(geom, drop_below_mm2=1.0):
    parts = [g for g in _explode(geom) if g.area > drop_below_mm2]
    if not parts:
        raise ValueError("as-built part vanished (no lump above the sliver floor)")
    parts.sort(key=lambda g: g.area, reverse=True)
    return parts[0], parts[1:]


def _bbox_wh(geom):
    x0, y0, x1, y1 = geom.bounds
    return (x1 - x0, y1 - y0)


def _fits_sheet(w, h, sheet_mm, margin=1e-6):
    sw, sh = sheet_mm
    return ((w <= sw + margin and h <= sh + margin) or
            (w <= sh + margin and h <= sw + margin))


# --------------------------------------------------------------------------- #
#  Shared 2D footprints (mirror the Fusion components), in mm (origin BL, Y up)
# --------------------------------------------------------------------------- #
class _Footprints:
    """All the 2D footprints the parts derive from, for one sign size + the
    panels_base came params. Single-source with the components via te_sign_v3_strokes
    (strip quads + discs) and te_sign_v3_seams (the shared seam)."""

    def __init__(self, width_mm, height_mm,
                 pb_strip_width_in=PB_STRIP_WIDTH_IN,
                 pb_border_width_mm=PB_BORDER_WIDTH_MM,
                 pb_fit_clearance_mm=PB_FIT_CLEARANCE_MM,
                 pb_rebate_width_in=PB_REBATE_WIDTH_IN):
        self.w = float(width_mm)
        self.h = float(height_mm)
        self.outline_poly = outline.outline_polygon_mm(self.w, self.h)
        self.sil = _poly_from(self.outline_poly)

        self.strip_w = pb_strip_width_in * MM_PER_IN
        self.border_w = float(pb_border_width_mm)
        self.fit_clear = float(pb_fit_clearance_mm)
        self.rebate_w = pb_rebate_width_in * MM_PER_IN
        self.land_w = self.strip_w - 2.0 * self.rebate_w
        if self.land_w <= 0.0:
            raise ValueError(
                f"came center land <= 0 (strip {self.strip_w:.2f} - 2*rebate "
                f"{self.rebate_w:.2f}); reduce rebate width")
        self.land_half = self.land_w / 2.0
        self.wall_thk = stack.OUTER_WALL_THICKNESS_MM             # 38.1

        self.orig_ids = seams.load_panel_base_orig_ids()

        # Cavity = outline inset by the wall thickness (internal strips clip here).
        self.cavity = self.sil.buffer(-self.wall_thk)

        # Border-ring insets (mirror te_sign_v3_panels_base).
        self.border_outer_inset = self.wall_thk - self.border_w   # ring OUTER edge
        self.border_inner_inset = self.wall_thk                   # ring INNER == wall inner face

        # Groove / wall-lip band (wall material present at the panel z-span top).
        self.groove_w = self.border_w + self.fit_clear
        self.lip_w = self.wall_thk - self.groove_w
        if self.lip_w <= 0.0:
            raise ValueError(
                f"wall outer lip <= 0 (border {self.border_w} + clearance "
                f"{self.fit_clear} >= wall thk {self.wall_thk})")

        self._holder_floor = None
        self._holder_land = None

    # ---- holder came floor (full-width strips + border ring + floor discs) ----
    def holder_floor(self):
        if self._holder_floor is not None:
            return self._holder_floor
        st = strokes.subset_strokes_mm(self.w, self.h, self.strip_w, self.orig_ids)
        quads = [_poly_from(q) for q in st["strips"]]
        discs = [_disc_poly(cx, cy, r) for (cx, cy, r) in st["discs"]]
        internal = unary_union(quads + discs).intersection(self.cavity)
        border_ring = (self.sil.buffer(-self.border_outer_inset)
                       .difference(self.sil.buffer(-self.border_inner_inset)))
        floor = unary_union([internal, border_ring]).intersection(self.sil)
        self._holder_floor = floor
        return floor

    # ---- holder raised land (land-width strips + border land + land discs) ----
    def holder_land(self):
        if self._holder_land is not None:
            return self._holder_land
        st = strokes.subset_strokes_mm(self.w, self.h, self.land_w, self.orig_ids)
        quads = [_poly_from(q) for q in st["strips"]]
        discs = [_disc_poly(cx, cy, self.land_half) for (cx, cy, _r) in st["discs"]]
        internal = unary_union(quads + discs).intersection(self.cavity)
        # Border land: [border_outer_inset, wall_thk - rebate] (raised, flush top).
        border_land = (self.sil.buffer(-self.border_outer_inset)
                       .difference(self.sil.buffer(-(self.wall_thk - self.rebate_w))))
        land = unary_union([internal, border_land]).intersection(self.sil)
        self._holder_land = land
        return land

    # ---- POCKET (rebate ledge) = came floor MINUS the raised land -------------
    def holder_pocket(self):
        return self.holder_floor().difference(self.holder_land())

    # ---- wall lip band (wall material that cuts perimeter panels) -------------
    def wall_lip(self):
        return self.sil.difference(self.sil.buffer(-self.lip_w))

    # ---- top design full-trace stroked footprint (opaque cut, clipped) --------
    def top_footprint(self, effective_strip_w_mm):
        st = strokes.top_design_strokes_mm(self.w, self.h, effective_strip_w_mm)
        quads = [_poly_from(q) for q in st["strips"]]
        discs = [_disc_poly(cx, cy, r) for (cx, cy, r) in st["discs"]]
        # Perimeter border strip: outline minus (outline inset by strip width).
        border = self.sil.difference(self.sil.buffer(-effective_strip_w_mm))
        body = unary_union(quads + discs + [border])
        return body.intersection(self.sil)


# --------------------------------------------------------------------------- #
#  Part model
# --------------------------------------------------------------------------- #
class Part:
    """One physical CNC part."""
    __slots__ = ("part_id", "material", "thickness_mm", "thickness_label",
                 "sheet_name", "sheet_mm", "cut_poly", "pocket_poly", "qty",
                 "layer_kind", "source", "group", "sheet_index", "drill_marks")

    def __init__(self, part_id, mat_tuple, cut_poly, pocket_poly=None, qty=1,
                 layer_kind="", source="", group="", drill_marks=None):
        material, thickness_mm, thickness_label, sheet_name, sheet_mm = mat_tuple
        self.part_id = part_id
        self.material = material
        self.thickness_mm = thickness_mm
        self.thickness_label = thickness_label
        self.sheet_name = sheet_name
        self.sheet_mm = sheet_mm
        self.cut_poly = cut_poly
        self.pocket_poly = pocket_poly
        self.qty = qty
        self.layer_kind = layer_kind
        # For non-panel parts this stays "" (parity-passing, not tracked). For
        # polycarb panels it is "asbuilt" (loaded from the committed Fusion
        # extract) or "approx" (2D fallback when the extract is absent).
        self.source = source
        # Cut-GROUP (wall boards nest one group per nest run). "" = not grouped
        # (non-wall parts nest by material only); "default" for ungrouped walls.
        self.group = group
        # Filled in by the nesting pass (which sheet this part landed on, 1-based).
        self.sheet_index = None
        # DRILL-layer marks (dowel / insert / screw axes) that pass through this
        # part: a list of (x_mm, y_mm, kind) in the part's own mm coords.
        self.drill_marks = list(drill_marks or [])

    @property
    def bbox_wh(self):
        return _bbox_wh(self.cut_poly)

    @property
    def area_mm2(self):
        return self.cut_poly.area

    @property
    def dxf_filename(self):
        return f"{self.part_id}.dxf"


# --------------------------------------------------------------------------- #
#  Seam-half assignment (A/B) mirroring te_sign_v3_seams / the components
# --------------------------------------------------------------------------- #
def _split_sil_by_seam(fp, seam):
    """Return {"A": Polygon, "B": Polygon} — the two silhouette halves from the
    seam result (te_sign_v3_seams already assigns A/B deterministically)."""
    poly_A = _poly_from(seam["poly_A_mm"])
    poly_B = _poly_from(seam["poly_B_mm"])
    return {"A": poly_A, "B": poly_B}


def _clip_to_half(geom, half_poly):
    """Intersect a footprint with one seam half."""
    return geom.intersection(half_poly)


# --------------------------------------------------------------------------- #
#  Build the full part list for a seam mode
# --------------------------------------------------------------------------- #
def build_parts(seam_mode, width_mm=None, height_mm=None,
                top_thickness_mm=None):
    """Build the physical-part list for one GLOBAL seam mode. Returns
    (parts, meta). `meta` carries the seam + areas for validation/manifest."""
    if seam_mode not in seams.SEAM_MODES:
        raise ValueError(
            f"unknown seam_mode {seam_mode!r}; expected {seams.SEAM_MODES}")
    if width_mm is None or height_mm is None:
        width_mm, height_mm = seams.DEFAULT_SIGN_WH_MM

    fp = _Footprints(width_mm, height_mm)
    seam = seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
    halves = _split_sil_by_seam(fp, seam)

    parts = []

    # ---- material / thickness for the top (tunable) -----------------------
    # 2026-07-17: the top design is 3/4" BIRCH-veneer ply — material key
    # "birch_ply" (priced separately in te_sign_v3_cost), mirroring MAT_PLY_TOP.
    # The tuple is built LIVE here (not the module constant) because the top
    # thickness is tunable.
    top_thk = stack.top_design_thickness_mm(top_thickness_mm)
    mat_top = ("birch_ply", top_thk,
               '3/4"' if abs(top_thk - stack.TOP_DESIGN_THICKNESS_MM) < 1e-6
               else f'{top_thk/MM_PER_IN:.3g}"',
               f"{sheet_dual_label(PLYWOOD_SHEET_MM)} birch", PLYWOOD_SHEET_MM)

    # ---- TIER-2 base fastener marks (two-tier fastening) ------------------
    # The base screw threads DOWN the back panel + seat wall layers into a blind
    # insert in the panels_base border ring. One axis is BOTH the base-screw
    # clearance hole (screw2, on the back panel + seat wall boards) AND the base
    # insert bore (insert2, on the panels_base border piece). Resolve n from the
    # same walls block the wall boards use so the placement is coaxial everywhere.
    _wall_n = stack._validate_wall_layer_count(_resolve_wall_layer_count(fp, seam, halves))
    _base_marks = _base_fastener_marks(fp, seam, _wall_n)

    def _marks_in_half(xy_list, kind, side):
        """(x, y, kind) marks from xy_list that fall in seam half `side`."""
        hp = halves[side].buffer(1e-6)
        return [(x, y, kind) for (x, y) in xy_list if hp.contains(_pt(x, y))]

    # ===================== BACK PANEL (BP_A / BP_B) ========================
    for side in ("A", "B"):
        cut = halves[side]
        bp_marks = _marks_in_half(_base_marks["screw2"], "screw2", side)
        parts.append(Part(f"BP_{side}", MAT_PLY_BACK, cut, layer_kind="back",
                          drill_marks=bp_marks))

    # back braces (rear splice plates crossing the seam), silhouette-clipped.
    braces = _back_braces(fp, seam, seam_mode)
    for i, poly in enumerate(braces, start=1):
        parts.append(Part(f"back_brace_{i:02d}", MAT_PLY_BACK, poly,
                          layer_kind="back_brace"))

    # ===================== PANELS_BASE (holder A / B) =====================
    floor = fp.holder_floor()
    pocket = fp.holder_pocket()
    for side in ("A", "B"):
        cut = _clip_to_half(floor, halves[side])
        cut, _ = _largest_lump(cut) if cut.geom_type != "Polygon" else (cut, [])
        pk = _clip_to_half(pocket, halves[side])
        # TIER-2 insert2 marks: the base insert seats in the panels_base border ring
        # of THIS half (the border ring is part of the holder floor cut).
        pb_marks = _marks_in_half(_base_marks["insert2"], "insert2", side)
        parts.append(Part(f"panels_base_{side}", MAT_PLY_HOLDER, cut,
                          pocket_poly=pk, layer_kind="holder",
                          drill_marks=pb_marks))

    # holder underside splices (jagged: at cut nodes; straight: at strip crossings).
    splices = _pb_splices(fp, seam, seam_mode)
    for i, poly in enumerate(splices, start=1):
        parts.append(Part(f"pb_splice_{i:02d}", MAT_PLY_HOLDER, poly,
                          layer_kind="holder_splice"))

    # ===================== TOP DESIGN (top_design A / B) ==================
    eff_w_in = max(TOP_STRIP_WIDTH_IN, PB_STRIP_WIDTH_IN + 2.0 * TOP_COVERAGE_MARGIN_IN)
    eff_w_mm = eff_w_in * MM_PER_IN
    top_fp = fp.top_footprint(eff_w_mm)
    for side in ("A", "B"):
        cut = _clip_to_half(top_fp, halves[side])
        cut, _ = _largest_lump(cut) if cut.geom_type != "Polygon" else (cut, [])
        parts.append(Part(f"top_design_{side}", mat_top, cut, layer_kind="top"))

    # ===================== POLYCARB PANELS (P01..P11) ====================
    panel_parts, tiling_area = _polycarb_panels(fp)
    parts.extend(panel_parts)

    # ===================== LAYERED WALL BOARDS (Baltic birch) =============
    wall_parts, wall_meta = _build_wall_boards(fp, seam, halves)
    parts.extend(wall_parts)

    meta = {
        "seam_mode": seam_mode,
        "seam": seam,
        "halves": halves,
        "silhouette_area_mm2": fp.sil.area,
        "panel_tiling_area_mm2": tiling_area,
        "top_effective_strip_w_mm": eff_w_mm,
        "footprints": fp,
        "walls": wall_meta,
    }
    return parts, meta


# --------------------------------------------------------------------------- #
#  Back braces (mirror te_sign_v3_back_panel._build_braces footprint)
# --------------------------------------------------------------------------- #
def _seam_x_at_y(seam_full, y):
    ys = [p[1] for p in seam_full]
    if y < min(ys) - 1e-6 or y > max(ys) + 1e-6:
        return None
    for k in range(len(seam_full) - 1):
        (ax, ay), (bx, by) = seam_full[k], seam_full[k + 1]
        lo, hi = (ay, by) if ay <= by else (by, ay)
        if lo - 1e-6 <= y <= hi + 1e-6 and abs(by - ay) > 1e-9:
            t = (y - ay) / (by - ay)
            return ax + t * (bx - ax)
    return seam_full[0][0] if abs(y - seam_full[0][1]) < abs(y - seam_full[-1][1]) else seam_full[-1][0]


def _seam_y_at_x(seam_full, x):
    xs = [p[0] for p in seam_full]
    if x < min(xs) - 1e-6 or x > max(xs) + 1e-6:
        return None
    for k in range(len(seam_full) - 1):
        (ax, ay), (bx, by) = seam_full[k], seam_full[k + 1]
        lo, hi = (ax, bx) if ax <= bx else (bx, ax)
        if lo - 1e-6 <= x <= hi + 1e-6 and abs(bx - ax) > 1e-9:
            t = (x - ax) / (bx - ax)
            return ay + t * (by - ay)
    return seam_full[0][1] if abs(x - seam_full[0][0]) < abs(x - seam_full[-1][0]) else seam_full[-1][1]


def _back_braces(fp, seam, seam_mode,
                 count=BACK_BRACE_COUNT, brace_w=BACK_BRACE_WIDTH_MM,
                 inset_mm=BACK_BRACE_INSET_MM):
    """Rear splice plates crossing the seam, silhouette-clipped (inset). Mirrors
    te_sign_v3_back_panel._build_braces 2D footprint (keep-largest-lump per plate)."""
    seam_full = [tuple(p) for p in seam["path_full_mm"]]
    ee = seam["entry_exit_mm"]
    clip = fp.sil.buffer(-inset_mm)
    half_w = brace_w / 2.0
    default_span = 1900.0 if seam_mode == "horizontal" else 400.0
    half_span = default_span / 2.0
    edge_margin = max(2.0 * inset_mm, 120.0)

    out = []
    if seam_mode == "horizontal":
        exs = sorted(p[0] for p in ee)
        xmin, xmax = exs[0] + edge_margin, exs[-1] - edge_margin
        span_x = max(xmax - xmin, 0.0)
        for k in range(count):
            xc = xmin + span_x * (k + 0.5) / count
            yc = _seam_y_at_x(seam_full, xc)
            if yc is None:
                continue
            corners = [(xc - half_w, yc - half_span), (xc + half_w, yc - half_span),
                       (xc + half_w, yc + half_span), (xc - half_w, yc + half_span)]
            g = _poly_from(corners).intersection(clip)
            parts = [p for p in _explode(g) if p.area > 1.0]
            if parts:
                out.append(max(parts, key=lambda p: p.area))
    else:
        eys = sorted(p[1] for p in ee)
        ymin, ymax = eys[0] + edge_margin, eys[-1] - edge_margin
        span_y = max(ymax - ymin, 0.0)
        for k in range(count):
            yc = ymin + span_y * (k + 0.5) / count
            xc = _seam_x_at_y(seam_full, yc)
            if xc is None:
                continue
            corners = [(xc - half_span, yc - half_w), (xc + half_span, yc - half_w),
                       (xc + half_span, yc + half_w), (xc - half_span, yc + half_w)]
            g = _poly_from(corners).intersection(clip)
            parts = [p for p in _explode(g) if p.area > 1.0]
            if parts:
                out.append(max(parts, key=lambda p: p.area))
    return out


# --------------------------------------------------------------------------- #
#  Holder underside splices (mirror te_sign_v3_panels_base._build_underside_splices)
# --------------------------------------------------------------------------- #
def _bridging_strip_at(pt, seg_mm, half_strip):
    best, bestd = None, float("inf")
    for (a, b) in seg_mm:
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy)
        if L <= 1e-9:
            continue
        t = max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / (L * L)))
        fx, fy = a[0] + t * dx, a[1] + t * dy
        d = math.hypot(pt[0] - fx, pt[1] - fy)
        if d < bestd:
            bestd = d
            best = (a, b, (dx / L, dy / L))
    if best is None or bestd > half_strip + 1e-6:
        return None
    return best


def _seg_intersect(p1, p2, p3, p4, eps=1e-9):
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


def _seam_strip_crossings(seam_full, seg_mm, max_count):
    crossings = []
    for si in range(len(seam_full) - 1):
        s0, s1 = seam_full[si], seam_full[si + 1]
        for (a, b) in seg_mm:
            pt = _seg_intersect(s0, s1, a, b)
            if pt is None:
                continue
            if not any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < 1.0 for q in crossings):
                crossings.append(pt)
    if not crossings or len(crossings) <= max_count:
        return crossings
    p0 = seam_full[0]
    crossings.sort(key=lambda p: math.hypot(p[0] - p0[0], p[1] - p0[1]))
    keep = []
    for i in range(max_count):
        idx = round(i * (len(crossings) - 1) / (max_count - 1)) if max_count > 1 else 0
        keep.append(crossings[idx])
    out = []
    for p in keep:
        if not any(math.hypot(p[0] - q[0], p[1] - q[1]) < 1.0 for q in out):
            out.append(p)
    return out


def _pb_splices(fp, seam, seam_mode, splice_span=PB_SPLICE_SPAN_MM,
                splice_count=4):
    """Underside splice plates bridging the seam, in the OPAQUE holder shadow.
    Mirrors te_sign_v3_panels_base._build_underside_splices footprint: a plate runs
    ALONG the bridged came strip (width == strip width), intersected with the
    shadow (adjacent strips + node discs) and cavity-clipped. Returns polygons."""
    # Came strip centerlines (mm) — the arranged holder sub-edges.
    import te_sign_v3_trace_graph as tg
    selected_edges, selected_nodes = tg.select_arranged_edges(
        te_sign_v3.GT_SEGMENTS_SVG, [i for i in fp.orig_ids], tg.WELD_TOL_SVG)
    to_mm = strokes.svg_to_mm_factory(fp.w, fp.h)
    seg_mm = [(to_mm(a), to_mm(b)) for (a, b, _o) in selected_edges]
    join_nodes = [to_mm(nd["pt"]) for nd in selected_nodes if nd["degree"] >= 2]

    seam_full = [tuple(p) for p in seam["path_full_mm"]]
    cut_pts = [tuple(p) for p in seam["cut_node_pts_mm"]]
    if not cut_pts:
        cut_pts = _seam_strip_crossings(seam_full, seg_mm, splice_count)

    half_strip = fp.strip_w / 2.0
    half_w = half_strip
    half_len = splice_span / 2.0
    cavity = fp.cavity     # wall inner face clip

    out = []
    for (cx, cy) in cut_pts:
        bridge = _bridging_strip_at((cx, cy), seg_mm, half_strip)
        if bridge is None:
            continue
        (sa, sb, (ux, uy)) = bridge
        nx, ny = -uy, ux
        corners = [
            (cx + ux * half_len + nx * half_w, cy + uy * half_len + ny * half_w),
            (cx - ux * half_len + nx * half_w, cy - uy * half_len + ny * half_w),
            (cx - ux * half_len - nx * half_w, cy - uy * half_len - ny * half_w),
            (cx + ux * half_len - nx * half_w, cy + uy * half_len - ny * half_w),
        ]
        plate = _poly_from(corners)

        # Shadow = adjacent strips (full width) + node discs (half_strip) within reach.
        reach = half_len + fp.strip_w
        shadow_parts = []
        for (a, b) in seg_mm:
            dx, dy = b[0] - a[0], b[1] - a[1]
            L = math.hypot(dx, dy)
            if L <= 1e-9:
                continue
            t = max(0.0, min(1.0, ((cx - a[0]) * dx + (cy - a[1]) * dy) / (L * L)))
            fx, fy = a[0] + t * dx, a[1] + t * dy
            if math.hypot(cx - fx, cy - fy) > reach:
                continue
            q = strokes.strip_corners_mm(a, b, half_strip, half_strip, half_strip)
            if q:
                shadow_parts.append(_poly_from(q))
        for (jx, jy) in join_nodes:
            if math.hypot(cx - jx, cy - jy) > reach:
                continue
            shadow_parts.append(_disc_poly(jx, jy, half_strip))
        if not shadow_parts:
            continue
        shadow = unary_union(shadow_parts)
        clipped = plate.intersection(shadow).intersection(cavity)
        lumps = [p for p in _explode(clipped) if p.area > 1.0]
        if lumps:
            out.append(max(lumps, key=lambda p: p.area))
    return out


# --------------------------------------------------------------------------- #
#  Polycarb panels (mirror te_sign_v3_front_panel cut-to-fit, in 2D)
# --------------------------------------------------------------------------- #
def _load_panels_json():
    import json
    path = os.path.normpath(os.path.join(
        _COMPONENTS_DIR, "..", "00_gt", "te_sign_v3_ribs_panels.json"))
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    out = []
    for k, entry in enumerate(data.get("panels", [])):
        poly = entry["polygon_mm"]
        pts = [(float(p[0]), float(p[1])) for p in poly]
        if len(pts) >= 2 and pts[0] == pts[-1]:
            pts = pts[:-1]
        pid = str(entry.get("id") or f"P{k + 1}")
        out.append({"id": pid, "polygon_mm": pts})
    return out


def _canonical_pid(pid):
    """P1 -> P01, P11 -> P11 (zero-padded 2 digits for filenames)."""
    if pid and pid[0] in ("P", "p") and pid[1:].isdigit():
        return f"P{int(pid[1:]):02d}"
    return pid


# As-built panel extract committed by the main session from Fusion. Maps the
# canonical panel id (P01..P11 <-> panel_P1..panel_P11) to the TRUE cut-to-fit
# bottom-face outer-loop polygon (mm, origin bottom-left, Y up). See
# `load_asbuilt_panels()` for the schema.
PANELS_ASBUILT_FILENAME = "te_sign_v3_panels_asbuilt.json"

CNC_WARN_PANELS_MISSING = (
    "CNC_WARN: panels_asbuilt.json missing — using approximate panel shapes "
    "(parity will drift)")


def _panels_asbuilt_path():
    return os.path.normpath(os.path.join(
        _COMPONENTS_DIR, "..", "00_gt", PANELS_ASBUILT_FILENAME))


def load_asbuilt_panels():
    """Load the committed as-built panel polygons, if present.

    Returns a dict {canonical_pid (P0N): [(x_mm, y_mm), ...]} of outer-loop
    vertices (mm, origin BL, Y up; closing vertex dropped), or None when the
    file is absent. The JSON on disk is keyed `panel_P<N>` (matching the Fusion
    body names); we canonicalize the id to `P0N` for the exporter. Loud (raises)
    on a malformed / degenerate polygon — no silent fallback (P0)."""
    path = _panels_asbuilt_path()
    if not os.path.isfile(path):
        return None
    import json
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    out = {}
    for key, poly in data.items():
        # Accept "panel_P7", "P7", "P07" — map all to the canonical "P07".
        raw_id = key[len("panel_"):] if key.startswith("panel_") else key
        pid = _canonical_pid(raw_id)
        pts = [(float(p[0]), float(p[1])) for p in poly]
        if len(pts) >= 2 and pts[0] == pts[-1]:
            pts = pts[:-1]
        if len(pts) < 3:
            raise ValueError(
                f"as-built panel {key!r} has < 3 distinct vertices "
                f"({len(pts)}); the extract is degenerate")
        out[pid] = pts
    if not out:
        raise ValueError(
            f"{PANELS_ASBUILT_FILENAME} present but empty — no panel polygons")
    return out


def _polycarb_panels(fp):
    """Polycarb panel CUT profiles.

    PREFERRED: the TRUE as-built bottom-face polygons committed by the main
    session (`00_gt/te_sign_v3_panels_asbuilt.json`), which ARE the ground-truth
    cut-to-fit shapes (Fusion-verified prismatic). Panels are seam-independent
    (cut by holder + wall, not the seam) so the extract is size-invariant.

    FALLBACK (file absent): the 2D approximation — full face polygon inset by
    seat clearance MINUS the raised holder land + wall lip, largest lump kept
    (mirrors te_sign_v3_front_panel._build_panels). This drifts 2-12% SMALLER than
    the as-built panel, so we print a LOUD warning (P0: no silent fallback) and
    tag the part `source="approx"`.

    Returns (parts, tiling_area). `tiling_area` is Σ raw face areas from the
    ribs_panels tiling (unchanged; the silhouette self-check consumes it)."""
    asbuilt = load_asbuilt_panels()
    if asbuilt is None:
        print(CNC_WARN_PANELS_MISSING)

    land = fp.holder_land()
    lip = fp.wall_lip()
    subtract = unary_union([land, lip])
    seat = PANEL_SEAT_CLEARANCE_MM

    parts = []
    tiling_area = 0.0
    for entry in _load_panels_json():
        raw = _poly_from(entry["polygon_mm"])
        tiling_area += raw.area
        pid = _canonical_pid(entry["id"])
        if asbuilt is not None and pid in asbuilt:
            cut = _poly_from(asbuilt[pid])
            if not cut.is_valid or cut.is_empty or cut.area <= 1.0:
                raise ValueError(
                    f"as-built panel {pid} polygon invalid/degenerate "
                    f"(area {cut.area:.3f} mm^2)")
            parts.append(Part(pid, MAT_POLY, cut, layer_kind="panel",
                              source="asbuilt"))
        else:
            if asbuilt is not None:
                # File present but this specific panel is missing — loud, no
                # silent per-panel fallback.
                raise ValueError(
                    f"{PANELS_ASBUILT_FILENAME} present but missing panel {pid}; "
                    f"the extract must cover all P01..P11")
            inset = raw.buffer(-seat)
            ab = inset.difference(subtract)
            largest, offcuts = _largest_lump(ab)
            parts.append(Part(pid, MAT_POLY, largest, layer_kind="panel",
                              source="approx"))
    return parts, tiling_area


# --------------------------------------------------------------------------- #
#  LAYERED-WALL boards (T11): per-layer per-half Baltic-birch boards.
#
#  A "board" is ONE edge of the wall ring (silhouette edge or the seam edge),
#  cross-section `wall_thk` (or SEAM_WALL_THICKNESS for the seam board), extruded
#  INWARD from the silhouette. The board list mirrors the T10 panel-designer walls
#  block (one board per OUTLINE_MM edge, assigned to a half by its midpoint seam
#  side, plus one seam board per half). If the GT JSON carries a v5 `walls` block
#  (from the panel designer), its boards + cut-groups drive the enumeration; otherwise we
#  derive the SAME boards geometrically (all group "default"). Every layer 1..n
#  gets its own copy of each board (they are physically separate boards to cut).
# --------------------------------------------------------------------------- #
def _seam_side(pt, half_polys):
    """'A' or 'B' — which seam half a point falls in (by containment; nearest on a
    tie / a point on the seam)."""
    from shapely.geometry import Point
    P = Point(pt)
    if half_polys["A"].contains(P):
        return "A"
    if half_polys["B"].contains(P):
        return "B"
    # On the seam line: pick the nearer half centroid.
    dA = half_polys["A"].distance(P)
    dB = half_polys["B"].distance(P)
    return "A" if dA <= dB else "B"


def _walls_block_from_json():
    """The v5 `walls` block from the GT JSON, or None (v4 file / no walls). Shape
    (T10): {layer_count, boards:[{id,half,kind,endpoints_mm,group}], groups, dowel}.
    Tolerates absence — the caller then DERIVES the boards geometrically."""
    import json
    path = os.path.normpath(os.path.join(
        _COMPONENTS_DIR, "..", "00_gt", "te_sign_v3_ribs_panels.json"))
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("walls")


def _resolve_wall_layer_count(fp, seam, halves):
    """The wall layer count n the boards build at: from the GT v5 `walls` block when
    present (its `layer_count`), else the stack default. Single source for n so the
    Tier-2 base marks on the back panel / panels_base use the SAME n as the wall
    boards (which resolve it inside _enumerate_wall_boards)."""
    block = _walls_block_from_json()
    if block and block.get("boards"):
        return int(block.get("layer_count", WALL_LAYER_COUNT_DEFAULT))
    return WALL_LAYER_COUNT_DEFAULT


def _enumerate_wall_boards(fp, seam, halves):
    """The list of wall EDGE boards (before layering), each:
      {id, half, kind, endpoints_mm:[(x,y),(x,y)], group}

    Prefers the GT JSON v5 `walls` block (designer cut-groups); else derives the
    same boards from the silhouette outline + seam (all group 'default'). BOTH seam
    boards (half A + half B) are kept — they are the two one-sided jagged ribbons that
    butt at the seam, physically DIFFERENT parts (the Fusion outer_wall builds a slab
    per half). layer_count comes from the block when present, else the stack default."""
    block = _walls_block_from_json()
    boards = []
    if block and block.get("boards"):
        layer_count = int(block.get("layer_count", WALL_LAYER_COUNT_DEFAULT))
        groups = {g["id"]: g.get("label", g["id"])
                  for g in block.get("groups", [])}
        # The walls-block endpoints are in the GT/json space (the sign
        # size); scale them to THIS build's size (fp.w, fp.h) exactly like the panel
        # / LED loaders do via json_gt_mm — the GT is the 95% design, so a full-size
        # build scales the (topological) grouping up. Without this the boards land
        # ~92 mm off the build outline (silhouette-clip hid it before groups).
        jw, jh = seams.load_custom_seam()["json_gt_mm"]
        sx, sy = fp.w / float(jw), fp.h / float(jh)
        for b in block["boards"]:
            ep = b["endpoints_mm"]
            boards.append({
                "id": str(b["id"]),
                "half": str(b["half"]),
                "kind": str(b.get("kind", "silhouette")),
                "endpoints_mm": [(float(ep[0][0]) * sx, float(ep[0][1]) * sy),
                                 (float(ep[1][0]) * sx, float(ep[1][1]) * sy)],
                "group": str(b.get("group", "default")) or "default",
            })
        source = "walls_block"
    else:
        layer_count = WALL_LAYER_COUNT_DEFAULT
        groups = {}
        ol = outline.outline_polygon_mm(fp.w, fp.h)
        ai = bi = 0
        for i in range(len(ol)):
            a = ol[i]
            b = ol[(i + 1) % len(ol)]
            if math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-6:
                continue
            mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            half = _seam_side(mid, halves)
            if half == "A":
                ai += 1
                idx = ai
            else:
                bi += 1
                idx = bi
            boards.append({
                "id": f"W{half}{idx}", "half": half, "kind": "silhouette",
                "endpoints_mm": [(a[0], a[1]), (b[0], b[1])],
                "group": "default",
            })
        seam_line = seam["polyline_mm"]
        s0 = (float(seam_line[0][0]), float(seam_line[0][1]))
        s1 = (float(seam_line[-1][0]), float(seam_line[-1][1]))
        for h in ("A", "B"):
            boards.append({
                "id": f"Wseam{h}", "half": h, "kind": "seam",
                "endpoints_mm": [s0, s1], "group": "default",
            })
        source = "derived"

    # Both seam boards (half A + half B) are kept — they are the two one-sided
    # jagged ribbons that butt at the seam (NOT deduped; they are distinct parts).
    return boards, layer_count, groups, source


def _board_rect_poly(fp, endpoints_mm, width_mm):
    """A board's 2D CUT rectangle: the edge (a->b) offset INWARD (toward the sign
    interior) by `width_mm`, clipped to the silhouette so the outer edge follows
    the true outline. Returns a shapely Polygon. Loud on a degenerate edge."""
    (ax, ay), (bx, by) = endpoints_mm
    dx, dy = bx - ax, by - ay
    L = math.hypot(dx, dy)
    if L <= 1e-6:
        raise ValueError(f"wall board edge degenerate (len {L:.4g} mm)")
    ux, uy = dx / L, dy / L
    # Two inward normal candidates; pick the one pointing at the silhouette centroid.
    cx, cy = fp.sil.centroid.x, fp.sil.centroid.y
    mx, my = (ax + bx) / 2.0, (ay + by) / 2.0
    n1 = (-uy, ux)
    to_c = (cx - mx, cy - my)
    if n1[0] * to_c[0] + n1[1] * to_c[1] < 0.0:
        nx, ny = (uy, -ux)
    else:
        nx, ny = n1
    corners = [
        (ax, ay), (bx, by),
        (bx + nx * width_mm, by + ny * width_mm),
        (ax + nx * width_mm, ay + ny * width_mm),
    ]
    rect = _poly_from(corners)
    clipped = rect.intersection(fp.sil)
    lump, _ = _largest_lump(clipped) if clipped.geom_type != "Polygon" else (clipped, [])
    return lump


def _wall_dowel_marks_by_piece(fp, seam, width_mm=None):
    """{piece_id: [(x,y), ...]} — the <=3 dowel axes of each physical wall CUT PIECE
    (start/mid/end), from te_sign_v3_dowels.board_dowel_axes. A dowel belongs to
    exactly ONE piece, so a board gets ONLY its own piece's dowels (never a
    neighbour's by containment) — this is what enforces the '<=3 alignments per
    cut' rule on the cut files. Silhouette dowels ride the LIP centerline (this
    build's groove), so they land inside BOTH the seat and lip bands."""
    out = {}
    for b in dowels.board_dowel_axes(fp.w, fp.h, seam, wall_thk=width_mm,
                                     groove_w=fp.groove_w):
        out[b["piece_id"]] = [(float(x), float(y)) for (x, y) in b["axes_mm"]]
    return out


def _base_fastener_marks(fp, seam, n, width_mm=None):
    """TIER-2 base fastener drill marks (x, y, kind). The base screw threads DOWN
    the back panel + (n-1) SEAT wall layers into a blind insert in the panels_base
    border ring, so one axis is BOTH the base-screw clearance hole (kind "screw2",
    on the seat boards + the back panel) AND the base insert bore (kind "insert2",
    on the panels_base border piece). Placement is coaxial with Tier-1 (the SAME
    Tier-1 placement is fed into place_base_fasteners) — the determinism trap the
    Fusion consumers use. Returns {"screw2": [(x,y)...], "insert2": [(x,y)...]}."""
    out = {"screw2": [], "insert2": []}
    try:
        tier1 = fasteners.place_fasteners(fp.w, fp.h, seam, n, wall_thk=width_mm)
        tier2 = fasteners.place_base_fasteners(
            fp.w, fp.h, seam, n, tier1_placement=tier1)
        for h in ("A", "B"):
            for f in tier2.get(h, []):
                x, y = f["xy_mm"]
                out["screw2"].append((float(x), float(y)))
                out["insert2"].append((float(x), float(y)))
    except ValueError as ex:
        # A keep-out-tight config can fail to seat the base fasteners; the boards
        # still cut (dowels register them). Loud note, no silent drop.
        print(f"  CNC_WARN: base (Tier-2) fastener placement skipped for DRILL "
              f"marks ({ex})")
    return out


def _group_strip_polys(fp, ebs, band_width_mm, g):
    """The strip footprint polygon(s) of one silhouette cut-group at a given band
    width, via the miter-exact partition strip (adjacent groups share the exact
    inner miter vertex, so a contiguous run is ONE connected polygon). Returns a
    list of shapely polygons sorted largest-first (>1 => non-contiguous group).
    Loud (P0) on empty geometry."""
    strips = walls.wall_group_strip_polygons_mm(
        fp.outline_poly, [eb["endpoints_mm"] for eb in ebs], band_width_mm)
    polys = [p for p in (_poly_from(s) for s in strips)
             if not p.is_empty and p.area > 1.0]
    if not polys:
        raise ValueError(
            f"wall cut-group {g!r} produced EMPTY geometry from "
            f"{len(ebs)} edge(s) at band {band_width_mm:.2f} mm — degenerate grouping")
    polys.sort(key=lambda p: p.area, reverse=True)
    return polys


def _build_wall_boards(fp, seam, halves):
    """The full per-layer wall Part list. Returns (parts, meta).

    The wall is n laminated 1" layers per half: layers 1..n-1 are SEAT layers (full
    wall band `WALL_THICKNESS_MM` = 38.1 + a one-sided jagged seam RIBBON per half),
    layer n is the LIP layer (narrow band ~12.6 mm, NO seam ribbon). Single source
    for the per-layer band + ribbon presence: te_sign_v3_walls.layer_specs (the SAME
    specs the Fusion outer_wall builds from). So a group's silhouette board is cut at
    the SEAT band on layers 1..n-1 and at the LIP band on layer n (NOT one shared
    footprint), and seam ribbon boards exist ONLY on the seat layers.

    Emission regimes, decided per silhouette board by its cut-`group` field:

    * NAMED group (group != "default"): every edge in the group is fused into ONE
      board per layer via the miter-exact partition strip
      (te_sign_v3_walls.wall_group_strip_polygons_mm) at that layer's band, so a
      whole silhouette run cuts as a single physical board `wall_L{i}_{groupid}`. A
      non-contiguous group is NOT silently welded: each disjoint run is cut as its
      own board `{g}_p{k}` with a LOUD warning (P0 no-silent-fallback, never drop
      metal).

    * "default" (ungrouped): one Part per edge per layer
      (`wall_L{i}_{half}_{idx:02d}`), at that layer's band width.

    SEAM boards: each transport HALF gets its OWN one-sided jagged ribbon board on
    each SEAT layer (the lip layer has none): 2 x (n-1) boards `wall_L{i}_seam_{half}`
    built from the real ribbon polygon (te_sign_v3_walls.seam_ribbon_polygon_mm),
    NOT a straight chord.

    DRILL marks: EVERY silhouette board (seat AND lip) carries its piece's <=3
    dowels + any fastener axes it contains. The dowel axes ride the LIP centerline
    (~8.8 mm inset), INSIDE both the seat (38.1 mm) and lip (~17.6 mm) bands, so one
    dowel registers every layer incl. the top lip layer (wall_L{n}_A/B). Seam boards
    (seat layers only) carry the seam-ribbon dowels."""
    edge_boards, layer_count, groups, source = _enumerate_wall_boards(fp, seam, halves)
    n = stack._validate_wall_layer_count(layer_count)
    # CHUNK 1 (design intent 13 §4; te_sign_v3_outer_wall "DROP F1 from the wall"):
    # F1 (Tier-1) fastens ONLY the top sandwich and NEVER crosses the walls, so wall
    # boards carry NO F1 insert/screw hole. The wall drill marks are therefore ONLY
    # the <=3 registration dowels per board (all layers) + the Tier-2 base-screw
    # clearance holes ("screw2") on the SEAT layers. This matches the Fusion
    # outer_wall component, which cuts no F1 in the wall.
    base_marks = _base_fastener_marks(fp, seam, n)             # {"screw2","insert2"}
    piece_dowels = _wall_dowel_marks_by_piece(fp, seam)        # {piece_id: [(x,y)]}
    all_dowel_xy = [xy for lst in piece_dowels.values() for xy in lst]

    # Per-layer band + ribbon presence — the SINGLE source the Fusion outer_wall
    # uses (seat band == full 38.1; lip band == the narrow lip; lip layer has no
    # ribbon). fp.groove_w mirrors te_sign_v3_panels_base (border + fit clearance).
    specs = walls.layer_specs(n, groove_w=fp.groove_w)
    spec_by_layer = {s["layer"]: s for s in specs}
    seat_band = WALL_THICKNESS_MM
    lip_band = spec_by_layer[n]["band_width_mm"]

    def _base_screw_marks(poly, is_lip):
        """TIER-2 base-screw axes (kind "screw2") a SEAT board contains. The base
        screw only passes through the SEAT layers (1..n-1) into the panels_base
        insert — the LIP layer (layer n) is skipped (its inner face is the groove;
        the base ring rides a DEEPER inset with no lip material). So lip boards get
        NO screw2 marks (mirrors the Fusion outer_wall spec['has_ribbon'] skip)."""
        if is_lip:
            return []
        return [(x, y, "screw2") for (x, y) in base_marks["screw2"]
                if poly.buffer(1e-6).contains(_pt(x, y))]

    def _silhouette_marks(group, poly, is_lip):
        """Drill marks for a silhouette (group / default edge) board on one layer.
        BOTH seat and lip boards carry their piece's <=3 dowels: the dowel axes ride
        the LIP centerline (~8.8 mm inset), INSIDE the ~17.6 mm lip band AND the
        38.1 mm seat band, so one dowel registers every layer incl. the top lip
        layer (wall_L{n}_A/B). Named-group boards get their piece's dowels; default
        edge boards get the dowels their polygon contains. Plus Tier-2 base-screw
        axes (SEAT layers only). NO Tier-1 (F1) axes — walls carry no F1 (CHUNK 1)."""
        if group != "default":
            dax = piece_dowels.get(group, [])                  # named group == piece
        else:                                                   # default edge board
            dax = [xy for xy in all_dowel_xy
                   if poly.buffer(1e-6).contains(_pt(xy[0], xy[1]))][:3]
        return ([(x, y, "dowel") for (x, y) in dax]
                + _base_screw_marks(poly, is_lip))

    def _seam_marks(half, poly):
        """Drill marks for a seam ribbon board (SEAT layers only): that half's <=3
        seam dowels (on the ribbon midline) + any Tier-2 base-screw axes the ribbon
        contains (seam boards exist only on seat layers, so is_lip is always False
        here). NO Tier-1 (F1) axes — walls carry no F1 (CHUNK 1)."""
        dax = [(x, y, "dowel")
               for (x, y) in (piece_dowels.get(f"seam_{half}") or [])[:3]]
        return dax + _base_screw_marks(poly, is_lip=False)

    # Split the silhouette edge boards into ungrouped ("default") and NAMED cut-
    # groups (first-seen order for deterministic emission); seam boards kept apart.
    sil_boards = [eb for eb in edge_boards if eb["kind"] != "seam"]
    seam_boards = [eb for eb in edge_boards if eb["kind"] == "seam"]

    default_ebs = []
    named_order = []
    named_ebs = {}
    for eb in sil_boards:
        g = eb.get("group", "default") or "default"
        if g == "default":
            default_ebs.append(eb)
        else:
            if g not in named_ebs:
                named_ebs[g] = []
                named_order.append(g)
            named_ebs[g].append(eb)

    # ---- per-BAND silhouette footprints (seat band + lip band) --------------
    # Each entry: {"pid_base", "group", "seat_poly", "lip_poly"} — the group/edge
    # cut at the full seat band and at the narrow lip band (the two only differ in
    # inner-loop offset; the outer loop is the shared outline).
    board_geo = []

    # ungrouped edges — one board per edge, per band.
    per_half_idx = {"A": 0, "B": 0}
    for eb in default_ebs:
        seat_poly = _board_rect_poly(fp, eb["endpoints_mm"], seat_band)
        lip_poly = _board_rect_poly(fp, eb["endpoints_mm"], lip_band)
        half = eb["half"]
        per_half_idx[half] = per_half_idx.get(half, 0) + 1
        idx = per_half_idx[half]
        pid_base = f"{half}_{idx:02d}"
        board_geo.append({"pid_base": pid_base, "group": "default",
                          "seat_poly": seat_poly, "lip_poly": lip_poly})

    # named silhouette groups — fuse each group's edges into ONE board per band.
    for g in named_order:
        ebs = named_ebs[g]
        seat_polys = _group_strip_polys(fp, ebs, seat_band, g)
        lip_polys = _group_strip_polys(fp, ebs, lip_band, g)
        if len(seat_polys) > 1:
            # non-contiguous group: KEEP every run (never drop metal, P0), each cut
            # as its own board {g}_p{k}; LOUD warn so the user can regroup. The lip
            # strip splits into the SAME number of runs (same edge topology).
            areas = ", ".join(f"{p.area:.1f}" for p in seat_polys)
            print("  " + "!" * 68)
            print(f"  CNC_WARN: wall cut-group {g!r} is NON-CONTIGUOUS -- its "
                  f"{len(ebs)} edges form {len(seat_polys)} separate runs; cutting "
                  f"each as {g}_p1..{g}_p{len(seat_polys)} (seat area(s) {areas} "
                  f"mm^2). Regroup into contiguous runs to make it one board.")
            print("  " + "!" * 68)
            if len(lip_polys) != len(seat_polys):
                raise ValueError(
                    f"wall cut-group {g!r}: seat band split into {len(seat_polys)} "
                    f"runs but lip band into {len(lip_polys)} — inconsistent "
                    f"partition (degenerate lip band {lip_band:.2f} mm)")
            for k, (sp, lp) in enumerate(zip(seat_polys, lip_polys), 1):
                board_geo.append({"pid_base": f"{g}_p{k}", "group": g,
                                  "seat_poly": sp, "lip_poly": lp})
        else:
            board_geo.append({"pid_base": g, "group": g,
                              "seat_poly": seat_polys[0], "lip_poly": lip_polys[0]})

    # ---- SEAM ribbon boards (per half; SEAT layers only) --------------------
    # Each transport half's one-sided jagged half-thickness ribbon (the real
    # polyline, NOT a chord), built via walls.seam_ribbon_polygon_mm toward that
    # half's interior — the SAME reference the Fusion outer_wall uses.
    seam_geo = []
    for eb in sorted(seam_boards, key=lambda b: b["half"]):
        half = eb["half"]
        half_poly = halves[half]
        toward = outline.interior_point_mm(
            [(float(x), float(y)) for x, y in seam[f"poly_{half}_mm"]],
            clearance_mm=WALL_THICKNESS_MM)
        ribbon = walls.seam_ribbon_polygon_mm(seam, toward)
        rib_poly = _poly_from(ribbon).intersection(fp.sil)
        rib_poly, _ = (_largest_lump(rib_poly)
                       if rib_poly.geom_type != "Polygon" else (rib_poly, []))
        if rib_poly.is_empty or rib_poly.area <= 1.0:
            raise ValueError(
                f"seam ribbon board (half {half}) produced empty/degenerate "
                f"geometry (area {rib_poly.area:.3f} mm^2)")
        seam_geo.append({"half": half, "poly": rib_poly})

    # GROUP-MAJOR assembly order: each cut-group's whole vertical
    # stack together, bottom->top (G..._L1..Ln), named groups first (sorted), then
    # the default silhouette pieces, then the seam ribbons — so the shop laminates
    # one stack at a time. Seam ribbons exist only on seat layers (1..n-1).
    ordered_bg = (sorted((bg for bg in board_geo if bg["group"] != "default"),
                         key=lambda b: b["pid_base"]) +
                  [bg for bg in board_geo if bg["group"] == "default"])
    parts = []
    for bg in ordered_bg:
        for i in range(1, n + 1):
            is_lip = spec_by_layer[i]["kind"] == "lip"
            poly = bg["lip_poly"] if is_lip else bg["seat_poly"]
            marks = _silhouette_marks(bg["group"], poly, is_lip)
            pid = f"wall_L{i}_{bg['pid_base']}"
            parts.append(Part(pid, MAT_BB_WALL, poly,
                              layer_kind="wall", group=bg["group"],
                              drill_marks=marks))
    for sg in seam_geo:
        for i in range(1, n + 1):
            if spec_by_layer[i]["kind"] == "lip":
                continue                        # lip layer has NO seam ribbon
            marks = _seam_marks(sg["half"], sg["poly"])
            pid = f"wall_L{i}_seam_{sg['half']}"
            parts.append(Part(pid, MAT_BB_WALL, sg["poly"],
                              layer_kind="wall", group="default",
                              drill_marks=marks))

    n_seat = sum(1 for s in specs if s["kind"] == "seat")
    meta = {
        "layer_count": n,
        "edge_board_count": len(edge_boards),
        "group_count": len(named_order),
        "wall_part_count": len(parts),
        "group_board_count": len(board_geo) * n,
        "seam_board_count": len(seam_geo) * n_seat,
        "seat_layer_count": n_seat,
        "lip_band_mm": lip_band,
        "seat_band_mm": seat_band,
        "groups": groups,
        "walls_source": source,
    }
    return parts, meta


def _pt(x, y):
    from shapely.geometry import Point
    return Point(x, y)


# --------------------------------------------------------------------------- #
#  Shared REF-layer geometry (calibration square + part-ID + grain arrow)
#
#  GRAIN CONVENTION (stated here + in the README): for a wood part the grain
#  arrow points along the part's LONGER bbox axis. The shop orients the piece so
#  this arrow lies along the stock's grain (the sheet's long axis) — the usual
#  rule for long routed strips. Polycarb parts get NO arrow (isotropic). The REF
#  block sits CLEAR of the part (to the right of its bbox, with REF_GAP_MM) so it
#  never collides with cut geometry, and is drawn ONLY on the grey REF_NO_CUT
#  layer — reference, never cut.
# --------------------------------------------------------------------------- #
def _is_wood(part):
    return part.material in ("plywood", "baltic_birch")


def _grain_arrow_pts(x0, y0, along, length=GRAIN_ARROW_LEN_MM,
                     head=GRAIN_ARROW_HEAD_MM):
    """Shaft endpoints + triangular head polygon for a grain arrow starting at
    (x0, y0), pointing +X ('X') or +Y ('Y'). Model space (y-up)."""
    if along == "X":
        p1 = (x0 + length, y0)
        head_pts = [(p1[0], p1[1]), (p1[0] - head, p1[1] + head * 0.5),
                    (p1[0] - head, p1[1] - head * 0.5)]
    else:
        p1 = (x0, y0 + length)
        head_pts = [(p1[0], p1[1]), (p1[0] - head * 0.5, p1[1] - head),
                    (p1[0] + head * 0.5, p1[1] - head)]
    return (x0, y0), p1, head_pts


def _ref_layout(part):
    """REF-layer primitives (model space, y-up), placed clear of the part bbox.
    Returns a dict: square (4 corners), texts [(string, (x,y), height)], arrow
    (None for polycarb, else {'shaft':(p0,p1),'head':[pts]} ) + its bounds."""
    x0, y0, x1, y1 = part.cut_poly.bounds
    bx = x1 + REF_GAP_MM               # REF square left edge (clear of the part)
    by = y0                            # square bottom aligned to part bottom
    s = REF_SQUARE_MM
    square = [(bx, by), (bx + s, by), (bx + s, by + s), (bx, by + s)]

    texts = [
        (part.part_id, (bx, by + s + 12.0), REF_TEXT_H_MM),
        (f"REF {int(s)}mm SQ - DO NOT CUT", (bx, by + s + 12.0 + REF_TEXT_H_MM + 6.0),
         REF_CAPTION_H_MM),
    ]

    arrow = None
    minx, miny = bx, by
    maxx, maxy = bx + s, by + s + 12.0 + REF_TEXT_H_MM + 6.0 + REF_CAPTION_H_MM
    if _is_wood(part):
        wp, hp = (x1 - x0), (y1 - y0)
        along = "X" if wp >= hp else "Y"
        ax0, ay0 = bx, by - 45.0
        p0, p1, head = _grain_arrow_pts(ax0, ay0, along)
        arrow = {"shaft": (p0, p1), "head": head, "along": along}
        texts.append(("GRAIN (part long axis)", (bx, by - 45.0 - REF_CAPTION_H_MM - 8.0),
                      REF_CAPTION_H_MM))
        # widen bounds for the arrow + its label
        minx = min(minx, p0[0], p1[0], min(p[0] for p in head))
        maxx = max(maxx, p0[0], p1[0], max(p[0] for p in head))
        miny = min(miny, by - 45.0 - REF_CAPTION_H_MM - 8.0)
        maxy = max(maxy, p0[1], p1[1], max(p[1] for p in head))
    return {"square": square, "texts": texts, "arrow": arrow,
            "bounds": (minx, miny, maxx, maxy)}


# --------------------------------------------------------------------------- #
#  DXF writer (ezdxf, R2000, mm, $INSUNITS=4, closed LWPOLYLINEs)
#
#  Hardened layer schema (depth encoded in the name; ACI color kept):
#    CUT_THROUGH   (ACI 1 red)  — the through profile.
#    POCKET_D6.35  (ACI 5 blue) — the rebate ledge (depth from POCKET_DEPTH_MM).
#    DRILL_D<dia>_THRU / _D<depth> (ACI 3 green) — FULL CIRCLES at finished dia,
#                  one distinct layer per (dia, through/blind) via DRILL_SPECS.
#    REF_NO_CUT    (ACI 8 grey) — 100 mm calibration square + part-ID + grain
#                  arrow; reference only, DO NOT CUT.
# --------------------------------------------------------------------------- #
def _ring_coords(ring):
    """Closed-loop coords WITHOUT the duplicated closing vertex (ezdxf 'closed'
    flag re-closes it)."""
    cs = list(ring.coords)
    if len(cs) >= 2 and cs[0] == cs[-1]:
        cs = cs[:-1]
    return [(float(x), float(y)) for x, y in cs]


def write_dxf(part, out_dir):
    import ezdxf
    doc = ezdxf.new("R2000")
    doc.header["$INSUNITS"] = 4         # millimeters
    msp = doc.modelspace()
    doc.layers.add(CUT_LAYER, color=CUT_ACI)
    # CUT_THROUGH: exterior + any interior holes (each a closed polyline).
    poly = part.cut_poly
    if poly.is_empty or poly.area <= 1.0:
        raise ValueError(
            f"write_dxf: part {part.part_id!r} has empty/degenerate cut "
            f"geometry (area {poly.area:.3f} mm^2)")
    for ring in [poly.exterior] + list(poly.interiors):
        msp.add_lwpolyline(_ring_coords(ring), close=True,
                           dxfattribs={"layer": CUT_LAYER})
    if part.pocket_poly is not None and not part.pocket_poly.is_empty:
        doc.layers.add(POCKET_LAYER, color=POCKET_ACI)
        for g in _explode(part.pocket_poly):
            for ring in [g.exterior] + list(g.interiors):
                cs = _ring_coords(ring)
                if len(cs) >= 3:
                    msp.add_lwpolyline(cs, close=True,
                                       dxfattribs={"layer": POCKET_LAYER})
    # DRILL: FULL CIRCLES at finished diameter (the shop reads hole size from the
    # circle) on a per-(dia, through/blind) layer, plus an optional center cross
    # (upright + for Tier-1, rotated X for Tier-2) on the SAME layer. Loud on an
    # unknown kind (P0).
    _seen_drill_layers = set()
    for (mx, my, kind) in part.drill_marks:
        if kind not in DRILL_SPECS:
            raise ValueError(
                f"write_dxf: unknown DRILL mark kind {kind!r} on part "
                f"{part.part_id!r}; expected one of {tuple(DRILL_SPECS)}")
        layer = drill_layer_name(kind)
        if layer not in _seen_drill_layers:
            doc.layers.add(layer, color=DRILL_ACI)
            _seen_drill_layers.add(layer)
        rad = float(DRILL_SPECS[kind]["dia_mm"]) / 2.0
        msp.add_circle((float(mx), float(my)), rad, dxfattribs={"layer": layer})
        r = min(rad, 3.0)
        if kind in DRILL_KINDS_TIER2:                     # rotated (X) center mark
            msp.add_line((mx - r, my - r), (mx + r, my + r),
                         dxfattribs={"layer": layer})
            msp.add_line((mx - r, my + r), (mx + r, my - r),
                         dxfattribs={"layer": layer})
        else:                                             # upright (+) center mark
            msp.add_line((mx - r, my), (mx + r, my), dxfattribs={"layer": layer})
            msp.add_line((mx, my - r), (mx, my + r), dxfattribs={"layer": layer})
    # REF_NO_CUT: calibration square + part-ID text + grain arrow, placed clear.
    doc.layers.add(REF_LAYER, color=REF_ACI)
    ref = _ref_layout(part)
    msp.add_lwpolyline(ref["square"], close=True, dxfattribs={"layer": REF_LAYER})
    for (txt, (tx, ty), th) in ref["texts"]:
        msp.add_text(txt, height=th, dxfattribs={"layer": REF_LAYER}
                     ).set_placement((float(tx), float(ty)))
    if ref["arrow"] is not None:
        (p0, p1) = ref["arrow"]["shaft"]
        msp.add_line(p0, p1, dxfattribs={"layer": REF_LAYER})
        msp.add_lwpolyline(ref["arrow"]["head"], close=True,
                           dxfattribs={"layer": REF_LAYER})
    path = os.path.join(out_dir, part.dxf_filename)
    doc.saveas(path)
    return path


# --------------------------------------------------------------------------- #
#  Per-piece SVG writer (mm-true: 1 user unit == 1 mm, width/height in mm ==
#  the viewBox numbers, so a converter that ignores units still maps 1:1 and the
#  Inkscape 90/96-dpi trap is dodged  see CNC format notes).
#
#  The canvas encloses the part bbox AND the REF block (a 100 mm part-scale square
#  cannot fit inside a smaller part), so W/H are the part-plus-REF extent in mm;
#  the 1 unit == 1 mm invariant is what matters and is preserved. Model space is
#  y-up; SVG is y-down, so Y is flipped to read upright. Cut/pocket/drill are
#  hairline strokes, NO fill (a fill reads as engrave on many CNC front-ends);
#  stroke colors match the DXF ACI layer colors.
# --------------------------------------------------------------------------- #
def _svg_path_d(rings, fx, fy):
    """An SVG path 'd' from shapely rings (exterior + holes), each a closed
    subpath, mapped through fx/fy (model -> svg pixel = mm)."""
    subs = []
    for ring in rings:
        cs = _ring_coords(ring)
        if len(cs) < 3:
            continue
        d = f"M {fx(cs[0][0]):.3f} {fy(cs[0][1]):.3f} " + " ".join(
            f"L {fx(x):.3f} {fy(y):.3f}" for (x, y) in cs[1:]) + " Z"
        subs.append(d)
    return " ".join(subs)


def write_svg(part, out_dir):
    """One deterministic mm-true SVG per physical piece. Loud (raises) on empty /
    degenerate geometry (P0). Returns the written path."""
    poly = part.cut_poly
    if poly.is_empty or poly.area <= 1.0:
        raise ValueError(
            f"write_svg: part {part.part_id!r} has empty/degenerate cut "
            f"geometry (area {poly.area:.3f} mm^2)")
    px0, py0, px1, py1 = poly.bounds
    ref = _ref_layout(part)
    rx0, ry0, rx1, ry1 = ref["bounds"]

    m = 15.0                                   # outer margin (mm)
    minx = min(px0, rx0)
    miny = min(py0, ry0)
    maxx = max(px1, rx1)
    maxy = max(py1, ry1)
    W = (maxx - minx) + 2 * m
    H = (maxy - miny) + 2 * m
    if W <= 0 or H <= 0:
        raise ValueError(f"write_svg: part {part.part_id!r} degenerate canvas "
                         f"({W:.2f}x{H:.2f} mm)")

    def fx(x):
        return (x - minx) + m

    def fy(y):                                 # flip Y (model y-up -> svg y-down)
        return (maxy - y) + m

    hair = 'stroke-width="0.1" fill="none" vector-effect="non-scaling-stroke"'
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:g}mm" '
        f'height="{H:g}mm" viewBox="0 0 {W:g} {H:g}">',
        f'<!-- TE Sign v3 CNC per-piece SVG: 1 user unit = 1 mm. part '
        f'{part.part_id}, material {part.material} {part.thickness_label}. '
        f'GRAIN arrow (wood) = part long axis; align to stock grain. -->',
    ]
    # CUT_THROUGH profile (red hairline path, no fill).
    lines.append(f'<path class="cut" d="{_svg_path_d([poly.exterior] + list(poly.interiors), fx, fy)}" '
                 f'stroke="{SVG_STROKE["cut"]}" {hair}/>')
    # POCKET (blue).
    if part.pocket_poly is not None and not part.pocket_poly.is_empty:
        for g in _explode(part.pocket_poly):
            d = _svg_path_d([g.exterior] + list(g.interiors), fx, fy)
            if d:
                lines.append(f'<path class="pocket" d="{d}" '
                             f'stroke="{SVG_STROKE["pocket"]}" {hair}/>')
    # DRILL: full circles at finished diameter (green).
    for (mx, my, kind) in part.drill_marks:
        if kind not in DRILL_SPECS:
            raise ValueError(
                f"write_svg: unknown DRILL mark kind {kind!r} on part "
                f"{part.part_id!r}; expected one of {tuple(DRILL_SPECS)}")
        rad = float(DRILL_SPECS[kind]["dia_mm"]) / 2.0
        lines.append(f'<circle class="drill" cx="{fx(mx):.3f}" cy="{fy(my):.3f}" '
                     f'r="{rad:.3f}" stroke="{SVG_STROKE["drill"]}" {hair}/>')
    # REF_NO_CUT: calibration square (grey rect), part-ID + caption, grain arrow.
    sq = ref["square"]
    sxs = [fx(p[0]) for p in sq]
    sys_ = [fy(p[1]) for p in sq]
    lines.append(
        f'<rect class="ref-square" x="{min(sxs):.3f}" y="{min(sys_):.3f}" '
        f'width="{REF_SQUARE_MM:g}" height="{REF_SQUARE_MM:g}" '
        f'stroke="{SVG_STROKE["ref"]}" fill="none" stroke-width="0.3"/>')
    for (txt, (tx, ty), th) in ref["texts"]:
        lines.append(
            f'<text class="ref-label" x="{fx(tx):.3f}" y="{fy(ty):.3f}" '
            f'font-family="sans-serif" font-size="{th:g}" '
            f'fill="{SVG_STROKE["ref"]}">{_svg_escape(txt)}</text>')
    if ref["arrow"] is not None:
        (p0, p1) = ref["arrow"]["shaft"]
        lines.append(
            f'<line class="grain" x1="{fx(p0[0]):.3f}" y1="{fy(p0[1]):.3f}" '
            f'x2="{fx(p1[0]):.3f}" y2="{fy(p1[1]):.3f}" '
            f'stroke="{SVG_STROKE["ref"]}" stroke-width="0.4"/>')
        hpts = " ".join(f"{fx(x):.3f},{fy(y):.3f}" for (x, y) in ref["arrow"]["head"])
        lines.append(f'<polygon class="grain-head" points="{hpts}" '
                     f'fill="{SVG_STROKE["ref"]}" stroke="none"/>')
    lines.append("</svg>")
    path = os.path.join(out_dir, f"{part.part_id}.svg")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def _svg_escape(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


# --------------------------------------------------------------------------- #
#  1:1 PDF drawing per part (reportlab)
# --------------------------------------------------------------------------- #
def _draw_part_sheet(c, part, MM):
    """Draw ONE 1:1 part sheet (outline + pocket + drill circles + title block)
    on the reportlab canvas `c`. The caller sets the page size to match and calls
    showPage() afterward. Returns (page_w_pts, page_h_pts)."""
    poly = part.cut_poly
    x0, y0, x1, y1 = poly.bounds
    w = x1 - x0
    h = y1 - y0
    margin_mm = 60.0
    page_w = (w + 2 * margin_mm) * MM
    page_h = (h + 2 * margin_mm) * MM

    def X(x):
        return (x - x0 + margin_mm) * MM

    def Y(y):
        return (y - y0 + margin_mm) * MM

    # CUT outline (1:1, red).
    c.setLineWidth(0.5)
    c.setStrokeColorRGB(1, 0, 0)
    for ring in [poly.exterior] + list(poly.interiors):
        cs = _ring_coords(ring)
        p = c.beginPath()
        p.moveTo(X(cs[0][0]), Y(cs[0][1]))
        for (px, py) in cs[1:]:
            p.lineTo(X(px), Y(py))
        p.close()
        c.drawPath(p, stroke=1, fill=0)

    # POCKET (dashed, blue) if present.
    if part.pocket_poly is not None and not part.pocket_poly.is_empty:
        c.setStrokeColorRGB(0, 0, 1)
        c.setDash(3, 3)
        c.setLineWidth(0.3)
        for g in _explode(part.pocket_poly):
            for ring in [g.exterior] + list(g.interiors):
                cs = _ring_coords(ring)
                if len(cs) < 3:
                    continue
                p = c.beginPath()
                p.moveTo(X(cs[0][0]), Y(cs[0][1]))
                for (px, py) in cs[1:]:
                    p.lineTo(X(px), Y(py))
                p.close()
                c.drawPath(p, stroke=1, fill=0)
        c.setDash()

    # DRILL circles at finished diameter (green).
    if part.drill_marks:
        c.setStrokeColorRGB(0, 0.7, 0)
        c.setLineWidth(0.3)
        for (mx, my, kind) in part.drill_marks:
            rad = float(DRILL_SPECS[kind]["dia_mm"]) / 2.0
            c.circle(X(mx), Y(my), rad * MM, stroke=1, fill=0)

    # Title block / notes.
    c.setStrokeColorRGB(0, 0, 0)
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(10 * MM, page_h - 12 * MM, f"TE Sign v3 — {part.part_id}")
    c.setFont("Helvetica", 8)
    lines = [
        f"material: {part.material}  {part.thickness_label} ({part.thickness_mm:.2f} mm)",
        f"sheet: {part.sheet_name}",
        f"overall: {w:.1f} x {h:.1f} mm",
        f"area: {poly.area/1e6:.4f} m^2",
        "1:1 scale — FINISHED EDGE (fit clearances included; do NOT offset)",
    ]
    if part.pocket_poly is not None and not part.pocket_poly.is_empty:
        lines.append(f"POCKET (dashed, blue): rebate ledge, depth "
                     f"{POCKET_DEPTH_MM:.2f} mm from top face")
    if part.drill_marks:
        lines.append(f"DRILL (green circles): {len(part.drill_marks)} hole(s) at "
                     f"finished diameter")
    for i, ln in enumerate(lines):
        c.drawString(10 * MM, page_h - (17 + 4 * i) * MM, ln)
    return page_w, page_h


def write_pdf(part, out_dir):
    from reportlab.pdfgen import canvas
    from reportlab.lib.units import mm as MM

    poly = part.cut_poly
    x0, y0, x1, y1 = poly.bounds
    margin_mm = 60.0
    page_w = (x1 - x0 + 2 * margin_mm) * MM
    page_h = (y1 - y0 + 2 * margin_mm) * MM
    path = os.path.join(out_dir, f"{part.part_id}.pdf")
    c = canvas.Canvas(path, pagesize=(page_w, page_h))
    _draw_part_sheet(c, part, MM)
    c.showPage()
    c.save()
    return path


# --------------------------------------------------------------------------- #
#  Combined part-pack PDF: cover/README + layer legend + material schedule +
#  every 1:1 part sheet (for quoting; DXF stays authoritative).
# --------------------------------------------------------------------------- #
def _pdf_text_block(c, MM, page_w_pts, page_h_pts, title, body_lines,
                    body_font=9, lead_mm=5.0):
    """Simple text page: bold title + wrapped body lines."""
    c.setPageSize((page_w_pts, page_h_pts))
    c.setFillColorRGB(0, 0, 0)
    c.setStrokeColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(20 * MM, page_h_pts - 25 * MM, title)
    c.setFont("Helvetica", body_font)
    y = page_h_pts - 38 * MM
    for ln in body_lines:
        c.drawString(20 * MM, y, ln)
        y -= lead_mm * MM
    c.showPage()


def write_part_pack_pdf(parts, out_dir, seam_mode, materials_summary):
    """One combined PDF: cover/README page, layer-legend page, material-schedule
    page, then all 1:1 part sheets. Returns the written path."""
    from reportlab.pdfgen import canvas
    from reportlab.lib.units import mm as MM
    from reportlab.lib.pagesizes import letter

    path = os.path.join(out_dir, "TE_Sign_v3_part_pack.pdf")
    pw, ph = letter
    c = canvas.Canvas(path, pagesize=(pw, ph))

    # --- cover / README key block ---
    cover = [
        f"seam mode: {seam_mode}",
        "",
        "UNITS: MM. Scale 1:1.",
        "Finished-edge outlines with fit clearance already included —",
        "apply your own cutter compensation, do NOT add offsets.",
        "Pocket/blind depths measured from the TOP face.",
        "Verify the 100 mm REF_NO_CUT square on import.",
        "DXF is authoritative; SVG/PDF are visual references.",
        "",
    ]
    if CONTACT:
        cover.append(f"Contact: {CONTACT}")
    _pdf_text_block(c, MM, pw, ph, "TE SIGN v3 — CNC PART PACK", cover,
                    body_font=11, lead_mm=6.5)

    # --- layer legend ---
    legend = ["Layer -> operation -> depth -> color (CAM maps by layer name/color):",
              "",
              f"  {CUT_LAYER:<18} through profile        through   red (ACI 1)",
              f"  {POCKET_LAYER:<18} rebate ledge           "
              f"{POCKET_DEPTH_MM:g} mm from top  blue (ACI 5)"]
    for kind in DRILL_KINDS:
        spec = DRILL_SPECS[kind]
        depth = "through" if spec["through"] else f"{spec['depth_mm']:g} mm blind"
        legend.append(f"  {drill_layer_name(kind):<18} {kind:<8} hole "
                      f"D{spec['dia_mm']:g} mm  {depth:<14} green (ACI 3)")
    legend += ["",
               f"  {REF_LAYER:<18} 100 mm cal. square + part-ID + grain arrow  "
               f"grey (ACI 8) — DO NOT CUT",
               "",
               "Drills are FULL CIRCLES at finished diameter (read the hole size",
               "directly). Tier-1 marks carry a '+' center mark, Tier-2 an 'X'."]
    _pdf_text_block(c, MM, pw, ph, "LAYER LEGEND", legend, body_font=10, lead_mm=6.0)

    # --- material schedule ---
    sched = ["material            thickness   sheet                              "
             "pieces  sheets",
             "-" * 82]
    for row in materials_summary:
        sched.append(
            f"{row['material']:<19} {row['thickness_label']:<11} "
            f"{row['sheet_name']:<34} {row['piece_count']:<7} {row['sheet_count']}")
    sched += ["",
              "Sheet counts are the LAYOUT SUGGESTION (nesting/*.svg); the shop",
              "re-nests to its own stock and respects the grain arrows."]
    _pdf_text_block(c, MM, pw, ph, "MATERIAL SCHEDULE", sched, body_font=10,
                    lead_mm=6.0)

    # --- 1:1 part sheets (page size set BEFORE the draw, then showPage) ---
    for part in parts:
        poly = part.cut_poly
        x0, y0, x1, y1 = poly.bounds
        margin_mm = 60.0
        c.setPageSize(((x1 - x0 + 2 * margin_mm) * MM, (y1 - y0 + 2 * margin_mm) * MM))
        _draw_part_sheet(c, part, MM)
        c.showPage()
    c.save()
    return path


# --------------------------------------------------------------------------- #
#  Manifest CSV
# --------------------------------------------------------------------------- #
def write_manifest(parts, out_dir):
    """Manifest CSV. Extended (2026-07-17 CNC handover) with grain (Y/N + axis),
    pocket (Y/N), and drill_count columns for the shop. Existing columns keep
    their order/meaning for backward compatibility; new columns are appended."""
    path = os.path.join(out_dir, "manifest.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        wcsv = csv.writer(f)
        wcsv.writerow(["part_id", "material", "thickness_mm", "sheet",
                       "bbox_w_mm", "bbox_h_mm", "area_mm2", "qty",
                       "group", "sheet_index", "panels_source", "dxf_filename",
                       "grain", "grain_axis", "pocket", "drill_count"])
        for p in parts:
            bw, bh = p.bbox_wh
            wood = _is_wood(p)
            grain = "Y" if wood else "N"
            grain_axis = ("X (part long)" if bw >= bh else "Y (part long)") if wood else ""
            has_pocket = ("Y" if (p.pocket_poly is not None
                                  and not p.pocket_poly.is_empty) else "N")
            wcsv.writerow([p.part_id, p.material, f"{p.thickness_mm:.2f}",
                           p.sheet_name, f"{bw:.2f}", f"{bh:.2f}",
                           f"{p.area_mm2:.1f}", p.qty,
                           p.group or "", "" if p.sheet_index is None else p.sheet_index,
                           p.source, p.dxf_filename,
                           grain, grain_axis, has_pocket, len(p.drill_marks)])
    return path


# --------------------------------------------------------------------------- #
#  Nesting SVG (greedy bbox pack, 90-deg rotation allowed)
# --------------------------------------------------------------------------- #
def _greedy_pack(items, sheet_mm, gap=10.0):
    """items: list of (id, w, h). Greedy shelf pack allowing 90-deg rotation.
    Returns list of sheets, each a list of (id, x, y, w, h) placements. Raises if
    any single item cannot fit the sheet in either orientation."""
    sw, sh = sheet_mm
    for (pid, w, h) in items:
        if not _fits_sheet(w, h, sheet_mm):
            raise ValueError(
                f"nesting: part {pid} ({w:.1f}x{h:.1f}) does not fit sheet "
                f"{sw:.1f}x{sh:.1f} in either orientation")
    # Sort largest-first (by max dim then area).
    order = sorted(items, key=lambda it: (max(it[1], it[2]), it[1] * it[2]),
                   reverse=True)
    sheets = []

    def new_sheet():
        return {"shelves": [], "y": gap, "placements": []}

    def orient(w, h):
        # Prefer the orientation with the smaller height (better shelf packing),
        # but keep within the sheet width.
        cand = []
        if w <= sw and h <= sh:
            cand.append((w, h))
        if h <= sw and w <= sh:
            cand.append((h, w))
        return cand

    cur = new_sheet()
    sheets.append(cur)
    for (pid, w, h) in order:
        placed = False
        for target in sheets:
            for (pw, ph) in orient(w, h):
                # try existing shelves
                for shelf in target["shelves"]:
                    if shelf["h"] >= ph - 1e-9 and shelf["x"] + pw <= sw + 1e-9:
                        x = shelf["x"]
                        y = shelf["y"]
                        shelf["x"] += pw + gap
                        target["placements"].append((pid, x, y, pw, ph))
                        placed = True
                        break
                if placed:
                    break
                # new shelf on this sheet
                shelf_y = (target["shelves"][-1]["y"] + target["shelves"][-1]["h"] + gap
                           if target["shelves"] else gap)
                if shelf_y + ph <= sh + 1e-9 and pw <= sw + 1e-9:
                    shelf = {"x": gap, "y": shelf_y, "h": ph}
                    x, y = shelf["x"], shelf["y"]
                    shelf["x"] += pw + gap
                    target["shelves"].append(shelf)
                    target["placements"].append((pid, x, y, pw, ph))
                    placed = True
                    break
            if placed:
                break
        if not placed:
            cur = new_sheet()
            sheets.append(cur)
            for (pw, ph) in orient(w, h):
                shelf = {"x": gap, "y": gap, "h": ph}
                x, y = shelf["x"], shelf["y"]
                shelf["x"] += pw + gap
                cur["shelves"].append(shelf)
                cur["placements"].append((pid, x, y, pw, ph))
                placed = True
                break
    return [s["placements"] for s in sheets]


# --------------------------------------------------------------------------- #
#  TRUE-SHAPE packer (raster bottom-left-fill, FFT cross-correlation, numpy).
#
#  Packs each part's REAL cut polygon (not its bbox) onto sheets. This is the
#  packer the long thin wall strips need: a wall run's bbox is ~25x its actual
#  area, so bbox packing burns a sheet per board while true-shape interlocks
#  five identical strips in the same footprint.
#
#  Guarantees (verified again exactly, see _verify_true_shape_nest):
#    * >= `gap` mm clearance between any two parts on a sheet: the feasibility
#      mask is the part buffered by gap + cell_diag/2 and the occupancy grid is
#      each placed part buffered by cell_diag/2, both rasterized by cell-CENTER
#      containment — so any two parts closer than `gap` share a detected cell.
#    * every part fully inside the sheet with an `edge_margin` border.
#  Deterministic: fixed ordering (area desc, then max dim desc, then part_id),
#  fixed rotation set, numpy FFT, bottom-left (min y, then x) placement.
# --------------------------------------------------------------------------- #
def _mrr_long_edge_angle_deg(poly):
    """Angle (deg) of the LONGEST edge of the minimum rotated rectangle, mod 90.
    Rotating the part by -angle axis-aligns its dominant direction (what a long
    diagonal strip needs to lie flat on the sheet)."""
    mrr = poly.minimum_rotated_rectangle
    if mrr.geom_type != "Polygon":
        return 0.0
    cs = list(mrr.exterior.coords)
    ang, best_len = 0.0, -1.0
    for k in range(len(cs) - 1):
        (x0, y0), (x1, y1) = cs[k], cs[k + 1]
        L = math.hypot(x1 - x0, y1 - y0)
        if L > best_len:
            best_len = L
            ang = math.degrees(math.atan2(y1 - y0, x1 - x0))
    return ang % 90.0


def _min_width_angle_deg(poly):
    """Deterministic rotation (deg, [0, 360)) that makes the part's rotated
    bounding box as NARROW as possible along X (its minimum caliper width).

    The minimum-width orientation is flush with a convex-hull edge (rotating-
    calipers theorem), so we test every hull edge aligned to X and to Y and keep
    the rotation giving the smallest X-extent. Exact + cheap (a handful of
    candidates). This is the orientation the two widest halves (BP_A /
    top_design_A, ~127 deg) need to fit the 4x8 short side — the axis + MRR-long-
    edge candidate set does NOT include it (their min-AREA rectangle is wider than
    the sheet-minus-margin, but their min-WIDTH rectangle fits)."""
    hull = poly.convex_hull
    if hull.geom_type != "Polygon":
        return 0.0
    cs = list(hull.exterior.coords)
    best_ang, best_w = 0.0, float("inf")
    for k in range(len(cs) - 1):
        (x0, y0), (x1, y1) = cs[k], cs[k + 1]
        edge = math.degrees(math.atan2(y1 - y0, x1 - x0))
        for a in (round((-edge) % 360.0, 2), round((90.0 - edge) % 360.0, 2)):
            w, _h = _bbox_wh(_norm_rotated(poly, a))
            if w < best_w - 1e-9:
                best_w, best_ang = w, a
    return round(best_ang, 2)


def _fits_sheet_at(poly, ang, sheet_mm, edge_margin):
    """Does `poly` rotated by `ang` fit inside the sheet with an edge margin, in
    the placed orientation (X along sheet width, Y along sheet height)? Mirrors
    the fit test the true-shape packer applies per rotation."""
    w, h = _bbox_wh(_norm_rotated(poly, ang))
    usable_w = float(sheet_mm[0]) - 2.0 * float(edge_margin)
    usable_h = float(sheet_mm[1]) - 2.0 * float(edge_margin)
    return w <= usable_w + 1e-6 and h <= usable_h + 1e-6


def _rotation_set_deg(poly, sheet_mm=None, edge_margin=None):
    """Deterministic candidate rotations: the four axis rotations plus the four
    that axis-align the part's minimum-rotated-rectangle long edge.

    FALLBACK (P0, no silent drop): when `sheet_mm` is given and NONE of those base
    candidates fit the sheet (minus `edge_margin`), append the MIN-WIDTH
    orientation (+/- a tiny offset for raster slack) — the narrowest the part can
    be made, which the axis / MRR-long-edge set does not include. That is what
    lets the two wide halves (BP_A / top_design_A) fit the 4x8 short side. Parts
    that already fit keep the EXACT same candidate set (so existing polycarb /
    Baltic-birch nests are byte-for-byte unchanged) — the fallback is skipped."""
    a = round(_mrr_long_edge_angle_deg(poly), 2)
    cand = [0.0, 90.0, 180.0, 270.0]
    if a > 0.01:
        cand += [(-a) % 360.0, (90.0 - a) % 360.0,
                 (180.0 - a) % 360.0, (270.0 - a) % 360.0]
    out = []
    for c in cand:
        c = round(c % 360.0, 2)
        if c not in out:
            out.append(c)
    if sheet_mm is None:
        return out
    em = 0.0 if edge_margin is None else edge_margin
    if any(_fits_sheet_at(poly, c, sheet_mm, em) for c in out):
        return out
    # No base candidate fits the sheet — add the min-width orientation (+ tiny
    # deterministic offsets so the raster bottom-left fill has a little slack).
    mw = _min_width_angle_deg(poly)
    for off in (0.0, 0.5, -0.5):
        c = round((mw + off) % 360.0, 2)
        if c not in out:
            out.append(c)
    return out


def _norm_rotated(poly, ang_deg):
    """Rotate about the origin, then translate so bounds-min == (0, 0)."""
    from shapely import affinity
    r = affinity.rotate(poly, ang_deg, origin=(0, 0)) if ang_deg else poly
    x0, y0, _x1, _y1 = r.bounds
    return affinity.translate(r, -x0, -y0)


def _fft_xcorr2(occ, mask):
    """Full 2D cross-correlation counts: C[u, v] = sum occ[u-(my-1)+j, v-(mx-1)+i]
    * mask[j, i]. Zero (< 0.5) == the mask fits with no occupied-cell overlap."""
    import numpy as np
    s0 = occ.shape[0] + mask.shape[0] - 1
    s1 = occ.shape[1] + mask.shape[1] - 1
    FA = np.fft.rfft2(occ, (s0, s1))
    FB = np.fft.rfft2(mask[::-1, ::-1], (s0, s1))
    return np.fft.irfft2(FA * FB, (s0, s1))


def _raster_cells(poly, xs, ys):
    """Bool [len(ys), len(xs)]: which cell CENTERS fall inside `poly`."""
    import numpy as np
    import shapely as _sh
    XX, YY = np.meshgrid(xs, ys)
    return _sh.contains_xy(poly, XX.ravel(), YY.ravel()).reshape(XX.shape)


def _true_shape_pack(items, sheet_mm, gap=10.0, grid_mm=5.0, edge_margin=None):
    """items: list of (part_id, shapely Polygon) — TRUE cut outlines, any coords.
    Returns a list of sheets, each a list of placements
        (part_id, x, y, w, h, placed_polygon)
    where (x, y, w, h) is the placed part's bbox (origin + size, sheet coords) —
    the same leading fields _greedy_pack emits — and `placed_polygon` is the
    actual translated/rotated shapely outline. Raises LOUD if a part cannot fit
    an empty sheet at any candidate rotation (P0: no silent drop)."""
    import numpy as np

    sw, sh = float(sheet_mm[0]), float(sheet_mm[1])
    g = float(grid_mm)
    if edge_margin is None:
        edge_margin = gap
    cell_diag = g * math.sqrt(2.0)
    mask_buf = gap + cell_diag / 2.0        # feasibility mask buffer
    occ_buf = cell_diag / 2.0               # occupancy buffer
    pad = int(math.ceil(mask_buf / g)) + 1
    nx = int(math.floor(sw / g))
    ny = int(math.floor(sh / g))
    # sheet cell centers
    cx = (np.arange(nx) + 0.5) * g
    cy = (np.arange(ny) + 0.5) * g

    order = sorted(items,
                   key=lambda it: (-it[1].area, -max(_bbox_wh(it[1])), it[0]))

    # per-part rotated geometry + feasibility mask, cached by (wkb, angle)
    geo_cache = {}

    def rotated_and_mask(poly, ang):
        key = (poly.wkb, ang)
        if key in geo_cache:
            return geo_cache[key]
        rp = _norm_rotated(poly, ang)
        w, h = _bbox_wh(rp)
        buf = rp.buffer(mask_buf, quad_segs=16)
        mx = pad + int(math.ceil((w + mask_buf) / g)) + 1
        my = pad + int(math.ceil((h + mask_buf) / g)) + 1
        mxs = (np.arange(mx) - pad + 0.5) * g
        mys = (np.arange(my) - pad + 0.5) * g
        mask = _raster_cells(buf, mxs, mys).astype(np.float32)
        geo_cache[key] = (rp, w, h, mask)
        return geo_cache[key]

    sheets = []      # each: {"occ": ndarray, "placements": [...]}

    def try_place_on(sheet, poly, angles):
        """Best bottom-left placement of `poly` on `sheet` over `angles`.
        Returns (iy, ix, ang, rp, w, h) or None."""
        best = None
        for ai, ang in enumerate(angles):
            rp, w, h, mask = rotated_and_mask(poly, ang)
            ix_lo = int(math.ceil(edge_margin / g))
            ix_hi = int(math.floor((sw - w - edge_margin) / g))
            iy_lo = int(math.ceil(edge_margin / g))
            iy_hi = int(math.floor((sh - h - edge_margin) / g))
            if ix_hi < ix_lo or iy_hi < iy_lo:
                continue                      # doesn't fit this rotation at all
            my, mx = mask.shape
            C = _fft_xcorr2(sheet["occ"], mask)
            # placement (iy, ix) -> C index (iy - pad + my - 1, ix - pad + mx - 1)
            u0 = iy_lo - pad + my - 1
            v0 = ix_lo - pad + mx - 1
            win = C[u0:u0 + (iy_hi - iy_lo + 1), v0:v0 + (ix_hi - ix_lo + 1)]
            feas = win < 0.5
            if not feas.any():
                continue
            flat = int(np.argmax(feas))       # first True in row-major = min(y, x)
            dy, dx = divmod(flat, feas.shape[1])
            cand = (iy_lo + dy, ix_lo + dx, ai, ang, rp, w, h)
            if best is None or cand[:3] < best[:3]:
                best = cand
        if best is None:
            return None
        iy, ix, _ai, ang, rp, w, h = best
        return (iy, ix, ang, rp, w, h)

    for (pid, poly) in order:
        angles = _rotation_set_deg(poly, sheet_mm=sheet_mm,
                                   edge_margin=edge_margin)
        placed = None
        for sheet in sheets:
            placed = try_place_on(sheet, poly, angles)
            if placed is not None:
                break
        if placed is None:
            sheet = {"occ": np.zeros((ny, nx), dtype=np.float32),
                     "placements": []}
            placed = try_place_on(sheet, poly, angles)
            if placed is None:
                w, h = _bbox_wh(poly)
                raise ValueError(
                    f"true-shape nesting: part {pid} ({w:.1f}x{h:.1f} mm) does "
                    f"not fit an EMPTY {sw:.1f}x{sh:.1f} mm sheet at any "
                    f"rotation (edge margin {edge_margin} mm)")
            sheets.append(sheet)
        iy, ix, ang, rp, w, h = placed
        from shapely import affinity
        X, Y = ix * g, iy * g
        placed_poly = affinity.translate(rp, X, Y)
        # occupancy update: cells whose center is inside placed.buffer(occ_buf)
        pb = placed_poly.buffer(occ_buf, quad_segs=16)
        bx0, by0, bx1, by1 = pb.bounds
        i0 = max(0, int(math.floor(bx0 / g - 0.5)))
        i1 = min(nx, int(math.ceil(bx1 / g + 0.5)))
        j0 = max(0, int(math.floor(by0 / g - 0.5)))
        j1 = min(ny, int(math.ceil(by1 / g + 0.5)))
        sub = _raster_cells(pb, cx[i0:i1], cy[j0:j1])
        occ = sheet["occ"]
        occ[j0:j1, i0:i1] = np.maximum(occ[j0:j1, i0:i1],
                                       sub.astype(np.float32))
        # 7th field `ang` (rotation in degrees applied about the origin before
        # translation) is carried for the placement JSON; consumers that use the
        # first 6 fields are unaffected.
        sheet["placements"].append((pid, X, Y, w, h, placed_poly, ang))

    result = [s["placements"] for s in sheets]
    _verify_true_shape_nest(result, sheet_mm, gap=gap, edge_margin=edge_margin)
    return result


def _verify_true_shape_nest(sheets, sheet_mm, gap=10.0, edge_margin=10.0,
                            tol=0.25):
    """EXACT post-check of a true-shape nest (P0: verify, loud on violation):
    every part inside the sheet (with edge margin, small tolerance) and every
    pair on a sheet >= gap - tol apart (tol absorbs the buffer's arc chords)."""
    sw, sh = float(sheet_mm[0]), float(sheet_mm[1])
    for si, placements in enumerate(sheets, start=1):
        polys = [(pl[0], pl[5]) for pl in placements]
        for pid, pp in polys:
            x0, y0, x1, y1 = pp.bounds
            if (x0 < edge_margin - tol or y0 < edge_margin - tol or
                    x1 > sw - edge_margin + tol or y1 > sh - edge_margin + tol):
                raise ValueError(
                    f"nest verify: sheet {si} part {pid} crosses the sheet "
                    f"boundary (bounds {x0:.2f},{y0:.2f}..{x1:.2f},{y1:.2f} vs "
                    f"sheet {sw:.1f}x{sh:.1f}, margin {edge_margin})")
        for a in range(len(polys)):
            for b in range(a + 1, len(polys)):
                d = polys[a][1].distance(polys[b][1])
                if d < gap - tol:
                    raise ValueError(
                        f"nest verify: sheet {si} parts {polys[a][0]} and "
                        f"{polys[b][0]} are {d:.3f} mm apart (< gap {gap} mm)")


def _write_sheet_svg(path, placements, sheet_mm, title):
    """Render one nesting sheet SVG."""
    sw, sh = sheet_mm
    scale = 0.25   # px per mm
    W = sw * scale + 40
    Hh = sh * scale + 60
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{Hh:.0f}" '
        f'viewBox="0 0 {W:.0f} {Hh:.0f}">',
        f'<rect x="20" y="40" width="{sw*scale:.1f}" height="{sh*scale:.1f}" '
        f'fill="none" stroke="#333" stroke-width="1"/>',
        f'<text x="20" y="24" font-family="sans-serif" font-size="14">{title}</text>',
    ]
    for pl in placements:
        pid, x, y, w, h = pl[0], pl[1], pl[2], pl[3], pl[4]
        px = 20 + x * scale
        py = 40 + y * scale
        if len(pl) >= 6 and pl[5] is not None:
            # TRUE-SHAPE placement: draw the real outline (exterior + holes).
            pp = pl[5]
            for ring in [pp.exterior] + list(pp.interiors):
                pts = " ".join(f"{20 + rx*scale:.1f},{40 + ry*scale:.1f}"
                               for (rx, ry) in ring.coords)
                lines.append(
                    f'<polygon points="{pts}" fill="#8ecae6" '
                    f'fill-opacity="0.5" stroke="#023047" stroke-width="0.8"/>')
        else:
            lines.append(
                f'<rect x="{px:.1f}" y="{py:.1f}" width="{w*scale:.1f}" '
                f'height="{h*scale:.1f}" fill="#8ecae6" fill-opacity="0.5" '
                f'stroke="#023047" stroke-width="0.8"/>')
        lines.append(
            f'<text x="{px + w*scale/2:.1f}" y="{py + h*scale/2:.1f}" '
            f'font-family="sans-serif" font-size="9" text-anchor="middle">{pid}</text>')
    lines.append("</svg>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def write_nesting_svgs(parts, out_dir, material, sheet_mm, prefix,
                       by_group=False, true_shape=False):
    """Nesting SVGs for one material.

    `true_shape=True` packs each part's REAL `cut_poly` outline via
    `_true_shape_pack` (rotation + interlocking, exact no-overlap / in-bounds
    verification); otherwise the greedy bbox shelf pack (`_greedy_pack`).

    `by_group=True` adds a GROUP dimension: one INDEPENDENT nest run per cut-group
    (so a group never shares a sheet with another group). Cut-GROUPS still exist
    as distinct boards without it — they just SHARE sheets, which is what the
    Baltic-birch walls now do (nest-together saves sheets; the manifest's `group`
    column still ties every board to its cut-group). Each part's `sheet_index`
    is stamped GLOBALLY (1-based across the whole material) so the manifest ties
    a part to its sheet.

    Returns (paths, sheets). When `by_group`, `sheets` is {group_id: [ ... per-sheet
    placements ... ]}; otherwise it is the flat [ ... per-sheet placements ... ]."""
    mat_parts = [p for p in parts if p.material == material]
    by_id = {p.part_id: p for p in mat_parts}

    def stamp(placements_lists, global_offset):
        """Assign each placed part its GLOBAL 1-based sheet index."""
        for k, placements in enumerate(placements_lists):
            si = global_offset + k + 1
            for (pid, *_rest) in placements:
                if pid in by_id:
                    by_id[pid].sheet_index = si
        return global_offset + len(placements_lists)

    def pack(ps):
        if true_shape:
            return _true_shape_pack([(p.part_id, p.cut_poly) for p in ps],
                                    sheet_mm)
        return _greedy_pack([(p.part_id, *p.bbox_wh) for p in ps], sheet_mm)

    paths = []
    if not by_group:
        sheets = pack(mat_parts)
        stamp(sheets, 0)
        for si, placements in enumerate(sheets, start=1):
            path = os.path.join(out_dir, f"{prefix}_sheet{si:02d}.svg")
            _write_sheet_svg(path, placements, sheet_mm,
                             f'{material} — sheet {si} of {len(sheets)} — '
                             f'{sheet_dual_label(sheet_mm)} — '
                             f'LAYOUT SUGGESTION — shop re-nests to stock; respect grain arrows')
            paths.append(path)
        return paths, sheets

    # Group dimension: one nest run per cut-group, deterministic group order.
    groups = {}
    for p in mat_parts:
        groups.setdefault(p.group or "default", []).append(p)
    out_sheets = {}
    global_offset = 0
    total_sheets = 0
    packed = {}
    for gid in sorted(groups):
        gsheets = pack(groups[gid])
        packed[gid] = gsheets
        total_sheets += len(gsheets)
        out_sheets[gid] = gsheets
    for gid in sorted(packed):
        gsheets = packed[gid]
        global_offset = stamp(gsheets, global_offset)
        for si, placements in enumerate(gsheets, start=1):
            path = os.path.join(out_dir,
                                f"{prefix}_{gid}_sheet{si:02d}.svg")
            _write_sheet_svg(path, placements, sheet_mm,
                             f'{material} — group "{gid}" sheet {si} of '
                             f'{len(gsheets)} — {sheet_dual_label(sheet_mm)} '
                             f'— LAYOUT SUGGESTION — shop re-nests to stock; respect grain arrows')
            paths.append(path)
    return paths, out_sheets


# --------------------------------------------------------------------------- #
#  Material schedule + placement JSON
# --------------------------------------------------------------------------- #
def _material_thickness_folder(part):
    """DXF subfolder name `<material>_<thickness>mm` (e.g. baltic_birch_19.05mm)."""
    return f"{part.material}_{_fmt_dim(part.thickness_mm)}mm"


def build_materials_summary(parts, nesting_sheets):
    """Per-material schedule rows: material, thickness, sheet, piece_count,
    sheet_count. Sheet count comes from the nesting result (the LAYOUT
    SUGGESTION). Deterministic material order."""
    rows = []
    seen = {}
    order = []
    for p in parts:
        key = (p.material, p.thickness_mm)
        if key not in seen:
            seen[key] = {"material": p.material,
                         "thickness_label": p.thickness_label,
                         "thickness_mm": p.thickness_mm,
                         "sheet_name": p.sheet_name, "piece_count": 0}
            order.append(key)
        seen[key]["piece_count"] += 1
    # sheet counts: nesting_sheets is per-material (flat list of per-sheet
    # placements). A material with two thicknesses (plywood) shares one nest run;
    # attribute the whole run's sheet count to that material's rows.
    sheet_count_by_material = {}
    for material, sheets in nesting_sheets.items():
        sheet_count_by_material[material] = (
            len(sheets) if isinstance(sheets, list)
            else sum(len(v) for v in sheets.values()))
    for key in order:
        row = seen[key]
        row["sheet_count"] = sheet_count_by_material.get(row["material"], "n/a")
        rows.append(row)
    return rows


def _greedy_rotation_deg(part, w, h):
    """0 or 90 for a bbox (greedy) placement, by matching to the part's bbox."""
    ow, oh = part.bbox_wh
    d0 = abs(w - ow) + abs(h - oh)
    d90 = abs(w - oh) + abs(h - ow)
    return 0.0 if d0 <= d90 else 90.0


def write_placements_json(nesting_sheets, parts, out_dir,
                          sheet_mm_by_material=None):
    """Write `nesting_placements.json` from the packers' ACTUAL placed transforms
    (consumed by the Fusion layout agent to lay each piece flat on its sheet).

    Schema:
      {"materials": {material: {"sheet_mm": [W, H], "thickness_mm": t,
                                "sheets": [[{part_id,x,y,w,h,rotation_deg}, ...]]}},
       "placements": [ {part_id, material, thickness_mm, sheet_index (1-based),
                        x, y, w, h, rotation_deg}, ... ]}
    (x, y) is the placed part's bbox MIN corner in sheet mm coords; rotation_deg
    is the CCW rotation about the origin the packer applied before translation.
    To reproduce a piece: rotate its cut_poly by rotation_deg about (0,0),
    translate so bounds-min == (0,0), then translate by (x, y)."""
    import json
    by_id = {p.part_id: p for p in parts}
    default_sheet_mm = {"polycarb": POLYCARB_SHEET_MM, "plywood": PLYWOOD_SHEET_MM,
                        "birch_ply": PLYWOOD_SHEET_MM, "baltic_birch": BB_SHEET_MM}
    sheet_mm_by_material = sheet_mm_by_material or default_sheet_mm

    materials = {}
    flat = []
    for material, sheets in nesting_sheets.items():
        if not isinstance(sheets, list):
            # by_group dict -> flatten to a single ordered sheet list.
            flat_sheets = []
            for gid in sorted(sheets):
                flat_sheets.extend(sheets[gid])
            sheets = flat_sheets
        sm = sheet_mm_by_material.get(material)
        thk = None
        mat_sheets = []
        for si, placements in enumerate(sheets, start=1):
            sheet_entries = []
            for pl in placements:
                pid, x, y, w, h = pl[0], pl[1], pl[2], pl[3], pl[4]
                part = by_id.get(pid)
                if part is None:
                    raise ValueError(
                        f"placement JSON: placed part {pid!r} not in the part "
                        f"list (material {material})")
                if thk is None:
                    thk = part.thickness_mm
                if len(pl) >= 7 and pl[6] is not None:      # true-shape ang
                    rot = round(float(pl[6]) % 360.0, 3)
                else:                                        # greedy bbox 0/90
                    rot = _greedy_rotation_deg(part, w, h)
                entry = {"part_id": pid, "x": round(float(x), 4),
                         "y": round(float(y), 4), "w": round(float(w), 4),
                         "h": round(float(h), 4), "rotation_deg": rot}
                sheet_entries.append(entry)
                flat.append({**entry, "material": material,
                             "thickness_mm": part.thickness_mm,
                             "sheet_index": si})
            mat_sheets.append(sheet_entries)
        materials[material] = {
            "sheet_mm": [round(float(sm[0]), 4), round(float(sm[1]), 4)]
            if sm else None,
            "thickness_mm": thk,
            "sheet_count": len(mat_sheets),
            "sheets": mat_sheets,
        }
    doc = {"units": "mm", "materials": materials, "placements": flat}
    path = os.path.join(out_dir, "nesting_placements.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
    return path


# --------------------------------------------------------------------------- #
#  README
# --------------------------------------------------------------------------- #
README_HEAD = """TE Sign v3 — CNC cut package
============================================================

READ THIS FIRST
  UNITS: MM. Scale 1:1.
  Finished-edge outlines with fit clearance already included — apply your own cutter compensation, do NOT add offsets.
  Pocket/blind depths measured from the TOP face.
  Verify the 100 mm REF_NO_CUT square on import.
  DXF is authoritative; SVG/PDF are visual references.

PACKAGE STRUCTURE
  dxf/<material>_<thickness>/*.dxf   per-piece cut files (AUTHORITATIVE), foldered
                                     by material + thickness.
  svg/<material>/*.svg               per-piece mm-true visual references (1 unit =
                                     1 mm; hairline strokes, no fill).
  pdf/*.pdf                          per-piece 1:1 drawings, PLUS
  pdf/TE_Sign_v3_part_pack.pdf       combined pack: cover/README + layer legend +
                                     material schedule + every 1:1 part sheet.
  nesting/*.svg                      LAYOUT SUGGESTION per sheet (shop re-nests to
                                     stock; respect the grain arrows).
  manifest.csv                       one row per piece (see columns below).
  nesting_placements.json            packer transforms (for the Fusion layout agent).
  README.txt                         this file.
"""

README_LAYERS = """LAYERS (CAM maps by layer name / color)
  CUT_THROUGH    (red / ACI 1)   the through-cut profile (closed polylines).
  POCKET_D6.35   (blue / ACI 5)  rebate-ledge footprint the polycarb rests on;
                                 depth 6.35 mm from the TOP face (holder parts
                                 panels_base_A / panels_base_B only). Everything
                                 else is a through cut. (The "6.35" is derived
                                 from the pocket depth, so name + depth agree.)
  DRILL_D<dia>_THRU / _D<depth>  (green / ACI 3)  FULL CIRCLES at the finished
                                 hole diameter (read the size directly), one
                                 distinct layer per (dia, through/blind). A center
                                 mark is added on the same layer: '+' for Tier-1,
                                 'X' for Tier-2. Distinct layers:
                                   DRILL_D6.35_THRU  1/4" dowel registration hole
                                   DRILL_D7.5_THRU   1/4"-20 screw clearance hole
                                                     (Tier-1 screw + Tier-2 screw2)
                                   DRILL_D12.7_D12.7 knife-thread insert bore,
                                                     12.7 mm x 12.7 mm blind
                                                     (Tier-1 insert + Tier-2 insert2)
  REF_NO_CUT     (grey / ACI 8)  REFERENCE ONLY, DO NOT CUT: a 100 mm calibration
                                 square (verify import scale), the part-ID text,
                                 and — for wood parts — a GRAIN arrow. The grain
                                 arrow points along the part's LONGER bbox axis;
                                 orient the piece so it lies along the stock grain
                                 (the sheet's long axis).
"""

README_TAIL = """NESTING / GRAIN
  Per-part files beat pre-nested sheets — the shop re-nests to its own stock and
  hold-down rules. The nesting/*.svg sheets are a LAYOUT SUGGESTION only (they
  prove the sheet counts). Respect the per-part grain arrows when re-nesting wood.

WOOD COST
  Sheet prices are ESTIMATES (te_sign_v3_cost.SHEET_COSTS_USD) — confirm with
  your supplier before ordering. The Baltic-birch wall sheet count is the MATERIAL SCHEDULE row
  above (its true-shape nest, accepted — single-sheet was not pursued).
"""


def _readme_contact():
    """The optional CONTACT block of the README ('' when no contact is set)."""
    if not CONTACT:
        return ""
    return "\nCONTACT\n  " + CONTACT + "\n"


def _readme_material_schedule(materials_summary):
    if not materials_summary:
        return ""
    lines = ["MATERIAL SCHEDULE",
             "  material            thickness   sheet                              "
             "pieces  sheets"]
    for row in materials_summary:
        lines.append(
            f"  {row['material']:<19} {row['thickness_label']:<11} "
            f"{row['sheet_name']:<34} {row['piece_count']:<7} {row['sheet_count']}")
    return "\n".join(lines) + "\n"


def write_readme(out_dir, seam_mode, materials_summary=None):
    path = os.path.join(out_dir, "README.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"seam mode: {seam_mode}\n\n")
        f.write(README_HEAD)
        f.write("\n")
        f.write(README_LAYERS)
        f.write("\n")
        f.write(_readme_material_schedule(materials_summary))
        f.write("\n")
        f.write(README_TAIL)
        f.write(_readme_contact())
    return path


# --------------------------------------------------------------------------- #
#  Top-level export
# --------------------------------------------------------------------------- #
def export(seam_mode, out_dir, width_mm=None, height_mm=None,
           top_thickness_mm=None, write_pdfs=True, write_svgs=True):
    """Run the full export for one seam mode into `out_dir`, emitting the shop
    HANDOVER PACKAGE (2026-07-17):

      out_dir/
        dxf/<material>_<thickness>/*.dxf   per-piece cut files (authoritative)
        svg/<material>/*.svg               per-piece mm-true visual references
        pdf/*.pdf  + pdf/TE_Sign_v3_part_pack.pdf  1:1 drawings + combined pack
        nesting/*.svg                      LAYOUT SUGGESTION per sheet
        manifest.csv, nesting_placements.json, README.txt

    Returns a summary dict (parts, file paths, areas). Loud on any degenerate
    result (P0)."""
    os.makedirs(out_dir, exist_ok=True)
    dxf_root = os.path.join(out_dir, "dxf")
    svg_root = os.path.join(out_dir, "svg")
    pdf_root = os.path.join(out_dir, "pdf")
    nest_root = os.path.join(out_dir, "nesting")
    for d in (dxf_root, svg_root, pdf_root, nest_root):
        os.makedirs(d, exist_ok=True)

    parts, meta = build_parts(seam_mode, width_mm, height_mm, top_thickness_mm)

    # Panel source accounting (asbuilt vs approx) + Σ panel cut area.
    panel_parts = [p for p in parts if p.layer_kind == "panel"]
    panel_sources = sorted({p.source for p in panel_parts})
    panels_source = panel_sources[0] if len(panel_sources) == 1 else "mixed"
    panel_cut_area_mm2 = sum(p.area_mm2 for p in panel_parts)
    print(f"  panels_source: {panels_source} "
          f"(P01..P{len(panel_parts):02d}); "
          f"Sigma panel CUT area = {panel_cut_area_mm2/1e6:.4f} m^2")
    meta["panels_source"] = panels_source
    meta["panel_cut_area_mm2"] = panel_cut_area_mm2

    # ---- per-piece DXF, foldered by material + thickness ----
    dxf_paths = []
    for p in parts:
        sub = os.path.join(dxf_root, _material_thickness_folder(p))
        os.makedirs(sub, exist_ok=True)
        dxf_paths.append(write_dxf(p, sub))

    # ---- per-piece SVG, foldered by material ----
    svg_paths = []
    if write_svgs:
        for p in parts:
            sub = os.path.join(svg_root, p.material)
            os.makedirs(sub, exist_ok=True)
            svg_paths.append(write_svg(p, sub))

    # Nesting BEFORE the manifest so `sheet_index` is stamped on the parts.
    # EVERY material uses the TRUE-SHAPE packer now (real outlines, rotation incl.
    # the min-width fallback, exact no-overlap verify) on the ONE 4x8 stock. The
    # plywood + birch-ply halves moved off 5x10 onto 4x8: their
    # AABB does not fit 4x8 in either axis, so they MUST be nested at a real
    # rotation — the bbox greedy pack (AABB-only) would raise. BP_A / top_design_A
    # ride the min-width orientation (_rotation_set_deg fallback) to fit the short
    # side.
    poly_svgs, poly_sheets = write_nesting_svgs(
        parts, nest_root, "polycarb", POLYCARB_SHEET_MM, "nest_polycarb",
        true_shape=True)
    ply_svgs, ply_sheets = write_nesting_svgs(
        parts, nest_root, "plywood", PLYWOOD_SHEET_MM, "nest_plywood",
        true_shape=True)
    # Top design: 3/4" BIRCH-veneer plywood (2026-07-17), its OWN material key on
    # the same 4x8 sheet stock — nested separately from the generic plywood so its
    # sheet count is priced at the birch sheet rate; true-shape like the rest.
    birch_svgs, birch_sheets = write_nesting_svgs(
        parts, nest_root, "birch_ply", PLYWOOD_SHEET_MM, "nest_birch_ply",
        true_shape=True)
    # Baltic-birch wall boards: ALL cut-groups nest TOGETHER on shared 4x8
    # sheets (nest-together, optimization). The cut-groups remain
    # distinct physical boards; the manifest `group` column still maps them.
    bb_svgs, bb_sheets = write_nesting_svgs(
        parts, nest_root, "baltic_birch", BB_SHEET_MM, "nest_baltic_birch",
        true_shape=True)

    nesting_sheets = {"polycarb": poly_sheets, "plywood": ply_sheets,
                      "birch_ply": birch_sheets, "baltic_birch": bb_sheets}

    materials_summary = build_materials_summary(parts, nesting_sheets)

    # ---- per-part PDFs + combined pack ----
    pdf_paths = []
    part_pack = None
    if write_pdfs:
        pdf_paths = [write_pdf(p, pdf_root) for p in parts]
        part_pack = write_part_pack_pdf(parts, pdf_root, seam_mode,
                                        materials_summary)

    # ---- top-level manifest / placements / README ----
    manifest = write_manifest(parts, out_dir)
    placements = write_placements_json(nesting_sheets, parts, out_dir)
    readme = write_readme(out_dir, seam_mode, materials_summary)

    # ---- WOOD COST + budget verdict (T11 cost module) ----
    _wm = meta["walls"]
    print(f"  wall boards: {_wm['wall_part_count']} parts "
          f"({_wm['group_board_count']} group boards "
          f"[{_wm['seat_band_mm']:.1f} mm seat / {_wm['lip_band_mm']:.1f} mm lip band] "
          f"+ {_wm['seam_board_count']} seam ribbons on {_wm['seat_layer_count']} "
          f"seat layers; source {_wm['walls_source']})")
    cost_rep = cost.cost_report(parts, nesting_sheets)
    meta["cost"] = cost_rep
    meta["materials_summary"] = materials_summary

    return {
        "seam_mode": seam_mode,
        "out_dir": out_dir,
        "parts": parts,
        "meta": meta,
        "dxf_paths": dxf_paths,
        "svg_paths": svg_paths,
        "pdf_paths": pdf_paths,
        "part_pack_pdf": part_pack,
        "manifest": manifest,
        "placements_json": placements,
        "nesting": {"polycarb": poly_svgs, "plywood": ply_svgs,
                    "birch_ply": birch_svgs, "baltic_birch": bb_svgs},
        "nesting_sheets": nesting_sheets,
        "cost": cost_rep,
        "readme": readme,
    }


API_SUMMARY = """te_sign_v3_cnc_export public API:
  build_parts(seam_mode, width_mm=None, height_mm=None, top_thickness_mm=None)
      -> (parts, meta)   physical Part list + seam/area/walls/cost metadata.
  export(seam_mode, out_dir, ...) -> summary dict
      writes DXF+PDF per part, manifest.csv, nesting SVGs, README.txt, runs the
      wood-cost report (te_sign_v3_cost) + prints one COST:{...} line.
  Part: .part_id .material .thickness_mm .sheet_name .sheet_mm .cut_poly
        .pocket_poly .group .sheet_index .drill_marks .bbox_wh .area_mm2
        .dxf_filename
  write_dxf(CUT/POCKET/DRILL) / write_pdf / write_manifest — individual writers.
  write_nesting_svgs(..., by_group=False, true_shape=False) — true_shape packs the
      real cut outlines (_true_shape_pack: raster bottom-left-fill + FFT overlap
      test, rotation set incl. min-rotated-rect alignment + a min-WIDTH fallback
      when no base rotation fits the sheet, >=10 mm gap, exact no-overlap/in-bounds
      verify). EVERY material exports with it now (polycarb, plywood, birch-ply,
      Baltic birch); the wall boards nest ALL TOGETHER (cut-groups share sheets).
  SHEET_4X8_MM = POLYCARB/PLYWOOD/BB_SHEET_MM (4x8, the ONE stock size) —
      sheet_dual_label() formats it '4x8 ft (1219.2 x 2438.4 mm)'.
  SEAM_MODES = te_sign_v3_seams.SEAM_MODES (custom / jagged / vertical / horizontal).
"""
