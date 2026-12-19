"""
TE Sign v3 — OFFLINE build-book ADDENDUMS (system python, shapely + ezdxf + reportlab).

Design brief (final layout): numbered SINGLE-PAGE machining
exports for import into Vectric VCarve Pro. Each ADDENDUM = ONE machining operation
set for ONE physical piece (ONE physical cut), drawn in the shared GLOBAL sign mm
frame (the SAME frame as the existing per-part DXFs from te_sign_v3_cnc_export) so
that multiple addendums imported into ONE VCarve job land mutually ALIGNED. Each
addendum ships as BOTH a DXF (authoritative, mm) AND a 1:1 PDF (visual reference).

SIMPLICITY RULE (hard): a cut file contains ONLY the geometry named below. NO LED
path traces, NO text labels, NO part-IDs, NO calibration squares, NO grain arrows,
NO TEXT entities of any kind. The DXF is pure geometry.

The back panel is TWO completely separate pieces, split on the GLOBAL seam exactly
like te_sign_v3_cnc_export (`_split_sil_by_seam` at production size, handover-default
seam_mode). The FINAL registry is exactly THREE addendums — ONE file per physical
cut. The rear F2 HEAD counterbores are DROPPED entirely (they are done by hand),
so there is no back-face / pre-mirrored page and no mirroring at all:

  01 BP_A_front            — EVERYTHING for half A's FRONT-face job on ONE page:
                             one Ø6.35 full circle per LED routed to half A on layer
                             POCKET_D1.5 (ACI 5) + the 1/4" BLIND dowel registration
                             pockets Ø6.35 (DRILL_D6.35_D<depth>, ACI 3; depth = the
                             component's guarded blind formula; 12 of them) + the F2
                             screw clearance circles Ø7.5 (DRILL_D7.5_THRU, ACI 3; 4
                             of them) + the BP_A profile (A-half outline incl. its
                             seam edge) as ONE closed LWPOLYLINE on CUT_THROUGH
                             (ACI 1). Nothing else.
  02 BP_B_front            — as 01 for half B (LEDs + 12 dowel + 4 F2 + profile).
  03 back_braces_profile   — the 4 back-brace splice-plate outlines, CUT_THROUGH
                             (ACI 1), global frame. Nothing else.
  04 walls_sheet_1         — the layered Baltic-birch WALL boards nested onto the
  05 walls_sheet_2           4x8 sheets, ONE walls_sheet page per nested sheet (SHEET-
  06 walls_sheet_3           FRAME coords, origin bottom-left of the sheet — a
                             DELIBERATE departure from the global-frame back-panel pages
                             above, because a nested cut sheet is machined in its own
                             sheet datum). The nest keeps a 1.5" (38.1 mm) edge margin
                             on every sheet edge (a spoilboard-screw
                             border OUTSIDE the cutting area) and a 1" (25.4 mm) part-
                             to-part gap. Under that 1" gap the 38 long wall strips
                             honestly need 3 sheets (2 sheets are unreachable at any
                             raster grid), so the wall package ships 3 nested sheets;
                             the walls_sheet page COUNT is DERIVED from the accepted
                             golden nest, not hardcoded. It is the accepted arrangement
                             (re-run of te_sign_v3_cnc_export._true_shape_pack; a
                             fidelity gate HALTS if it drifts). Layers: CUT_THROUGH
                             (ACI 1) closed outlines, DRILL_D6.35_THRU + DRILL_D7.5_THRU
                             (ACI 3) drill circles. The 9-sharp-corner lip-seat
                             interference is fixed by a computed CORNER-RELIEF pass in
                             the DXF outline ONLY (see _relief_outline). Zero TEXT, zero
                             Ø12.7 anything (walls carry NO F1 — CHUNK 1). Pages 04+
                             ship as one DXF per sheet + SINGLE-PAGE PDFs (
                             2026-07-22 split — one semantic file per page, NO multi-
                             page docs): 00_cover_notes; sheet{n}_LABELED per nested
                             sheet (WITH big S-I-L marker labels); map_seats_lips +
                             map_seams (the 2 ASSEMBLY-MAP pages); step_L1..step_L5
                             (the 5 picture per-layer step pages); xref_table (completed-
                             stack note + label<->id table); sheet{n}_CLEAN per nested
                             sheet (NO labels). For the 3-sheet nest that is 15 files.
                             Every wall board carries a human label S-I-L (side-piece-
                             layer) AND a 3-digit code SIL, e.g. A-2-1 (121); the labels
                             + maps are PDF-only and never touch the DXF (geometry is
                             unchanged).

Pages 01-03 are in the GLOBAL mm frame (each half sits at its global position —
intentional, so multiple addendums align when imported into one VCarve job). Pages
04/05 are in SHEET-FRAME coords (origin bottom-left of the physical 4x8 sheet).

Single source with the existing exporter: the seam/halves come from
te_sign_v3_cnc_export._Footprints + _split_sil_by_seam; the F2 fastener xy come from
the SAME code path (te_sign_v3_cnc_export._base_fastener_marks -> fasteners.place_base
_fasteners), so the addendum xy MATCH the shop package. The LED positions come from
te_sign_v3_back_panel.load_led_positions_mm() (all LEDs from the GT JSON; the count is
DERIVED, never hardcoded). The LED dip Ø/depth come from the back-panel schema
defaults; the dowel Ø/depth come from te_sign_v3_dowels (guarded blind formula).

Deterministic; loud on any degenerate result (P0: no silent fallback). No adsk API is
ever called — te_sign_v3_cnc_export injects the adsk STUB at import; we add the driver ops
so te_sign_v3_back_panel (which imports design_ops at module scope) loads offline too.
"""
import argparse
import json
import math
import os
import sys

# --------------------------------------------------------------------------- #
#  Path wiring + offline imports. te_sign_v3_cnc_export injects the adsk stub and
#  puts 01_components on sys.path; we additionally add the driver ops dir so
#  te_sign_v3_back_panel (imports design_ops at module scope) loads offline.
# --------------------------------------------------------------------------- #
_HERE = os.path.dirname(os.path.abspath(__file__))
# Shared driver ops live at <repo>/driver/ops (family dir -> ../../driver/ops).
_OPS_DIR = os.path.normpath(os.path.join(_HERE, "..", "..", "..", "driver", "ops"))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import te_sign_v3_cnc_export as ex          # noqa: E402  seam/halves/fastener path + adsk stub

if _OPS_DIR not in sys.path:
    sys.path.insert(0, _OPS_DIR)

import te_sign_v3_back_panel as back_panel  # noqa: E402  load_led_positions_mm + dip defaults

from shapely.geometry import Point           # noqa: E402


# --------------------------------------------------------------------------- #
#  Defaults — production sign size + handover seam mode (single source with
#  te_sign_v3_make_handover) so the addendums land in the SAME global frame as the
#  shipped shop package.
# --------------------------------------------------------------------------- #
PRODUCTION_SIGN_W_MM = 1972.6272776144997
PRODUCTION_SIGN_H_MM = 2509.520076
DEFAULT_SEAM_MODE = "custom"                  # te_sign_v3_make_handover default

# LED dip finished-hole spec — from the back-panel schema defaults (single source,
# never hardcoded here beyond mirroring the schema key names). Ø6.35 mm, 1.5 mm deep.
_BP_DEFAULTS = back_panel.TeSignV3BackPanel.get_defaults()
LED_DIP_DIA_MM = float(_BP_DEFAULTS["led_dip_diameter_mm"])     # 6.35
LED_DIP_DEPTH_MM = float(_BP_DEFAULTS["led_dip_depth_mm"])      # 1.5
LED_DIP_RADIUS_MM = LED_DIP_DIA_MM / 2.0                        # 3.175

# F2 base-screw clearance — the SAME finished clearance bore the exporter drills.
FAST_DIA_MM = ex.SCREW_DRILL_DIA_MM                             # 7.5
FAST_RADIUS_MM = FAST_DIA_MM / 2.0                             # 3.75

# Layer schema (depth in the name; ACI kept, mirroring te_sign_v3_cnc_export).
#   POCKET_D1.5     ACI 5 (blue)  — LED dip pockets (Ø6.35, 1.5 mm deep).
#   DRILL_D7.5_THRU ACI 3 (green) — F2 screw clearance holes, through.
#   CUT_THROUGH     ACI 1 (red)   — the half profile (one closed loop).
# LED-only back-panel sheets: the layer names the OPERATION and
# the depth — one VCarve selection = one Pocket toolpath @ 1.5 mm. The dips are
# emitted as CIRCLE vectors at the finished Ø6.35 on this POCKET layer (never a
# DRILL layer): VCarve pockets each closed circle to depth.
POCKET_LED_LAYER = f"POCKET_D{ex._fmt_dim(LED_DIP_DEPTH_MM)}_LED"  # POCKET_D1.5_LED
POCKET_LED_ACI = ex.POCKET_ACI                                 # 5
DRILL_FAST_LAYER = ex.drill_layer_name("screw2")               # DRILL_D7.5_THRU
DRILL_FAST_ACI = ex.DRILL_ACI                                 # 3
CUT_LAYER = ex.CUT_LAYER                                       # CUT_THROUGH
CUT_ACI = ex.CUT_ACI                                          # 1
# VCarve two-profile workflow: the nested LID sheets (06-09) split
# CUT_THROUGH by OPERATION — an INSIDE profile pass for the window/cutout interiors
# and an OUTSIDE profile pass that releases each part — so each is one layer
# selection in VCarve. Classified SEMANTICALLY per placed part (its exterior ring vs
# its interior rings), never by nesting parity of the assembled sheet: a small part
# nested INSIDE another part's window (sheet 06 does this with pb_splice plates)
# must still cut as an OUTER release loop. Polycarb sheets (10/11) stay plain
# CUT_THROUGH: all their loops are release cuts (gated below — a polycarb part with
# an interior loop is a hard error).
CUT_OUTER_LAYER = f"{ex.CUT_LAYER}_OUTER"                      # CUT_THROUGH_OUTER
CUT_OUTER_ACI = ex.CUT_ACI                                     # 1 (red)
CUT_INNER_LAYER = f"{ex.CUT_LAYER}_INNER"                      # CUT_THROUGH_INNER
CUT_INNER_ACI = 30                                             # orange

# --- dowel pockets, back braces ----------------------------------------------
# 01/02 Dowel BLIND registration pockets (front / LED-mount face), emitted on the
# BP_<half>_front page beside the LED pockets and F2 clearance holes. Ø + depth are
# SINGLE-SOURCED from te_sign_v3_dowels (the component's own guarded path the back
# panel calls): DOWEL_DIAMETER_MM, and depth = dowel_pocket_depth_mm() =
# back_thk - rear margin (guarded BLIND formula — never hand-typed). Blind-hole
# layer convention DRILL_D<dia>_D<depth>, ACI 3 (green), mirroring the exporter.
# The groove handed to back_panel_pockets is pb_border + pb_fit from the SAME
# fastener defaults the back panel reads (te_sign_v3_back_panel.build dowel block).
DOWEL_DIA_MM = float(ex.dowels.DOWEL_DIAMETER_MM)             # 6.35
DOWEL_RADIUS_MM = float(ex.dowels.DOWEL_RADIUS_MM)           # 3.175
DOWEL_POCKET_DEPTH_MM = float(ex.dowels.dowel_pocket_depth_mm())  # 13.05 (guarded)
DOWEL_LAYER = f"DRILL_D{ex._fmt_dim(DOWEL_DIA_MM)}_D{ex._fmt_dim(DOWEL_POCKET_DEPTH_MM)}"
DOWEL_ACI = ex.DRILL_ACI                                      # 3

_FAST_DEFAULTS = ex.fasteners.get_defaults()
DOWEL_GROOVE_W_MM = (float(_FAST_DEFAULTS["pb_border_width_mm"])
                     + float(_FAST_DEFAULTS["pb_fit_clearance_mm"]))  # 20.5

# 03 Back braces (splice plates) — through-cut outlines only, CUT_THROUGH ACI 1.
BRACE_CUT_LAYER = ex.CUT_LAYER                                 # CUT_THROUGH
BRACE_CUT_ACI = ex.CUT_ACI                                    # 1

# PDF colors (RGB 0..1) — outline hairline black, pockets blue, drills green.
_RGB_OUTLINE = (0, 0, 0)
_RGB_POCKET = (0, 0, 1)
_RGB_DRILL = (0, 0.7, 0)
_RGB_CUT_INNER = (0.9, 0.45, 0.0)   # orange — CUT_THROUGH_INNER (matches ACI 30)

PDF_MARGIN_MM = 40.0

# --- Wall cut sheets (pages 04/05) -------------------------------------------
# The layered Baltic-birch wall boards nested onto 2x 4x8 sheets, in SHEET-FRAME
# coords. Single source for the sheet size + nest params with the shipped exporter.
BB_SHEET_MM = ex.BB_SHEET_MM                    # (1219.2, 2438.4) — 4x8 ft
# PART-TO-PART GAP — Design directive (rev 2, 2-sheet fit): 0.5" (12.7 mm)
# between parts = exactly TWO 1/4"-bit passes. Each neighbouring edge gets its own
# full-width finishing pass and the two swaths meet exactly — no standing sliver, no
# tangent grazing of the neighbour's edge. This is the tightest SAFE gap for the
# 6.35 mm bit and it packs the 38 wall boards onto 2 sheets (19+19, packer-verified);
# the earlier 1" gap (screwable waste strips) honestly needed 3 sheets. DELIBERATE.
NEST_GAP_MM = 12.7
# WALL-SHEET EDGE MARGIN — Design directive (rev 2): 1" (25.4 mm) untouched
# border on EVERY sheet edge so the stock screws down to the spoilboard outside the
# cutting area. Workholding = border screws + toolpath tabs on the long lip strips
# (no inter-part waste strips at the 0.5" gap).
WALL_SHEET_EDGE_MARGIN_MM = 25.4
# 5.0 mm raster grid. A finer grid does not buy a 2-sheet fit under the 1" gap (all of
# 5.0 / 2.5 / 1.5 mm land on 3 sheets), so keep the fast 5.0 mm default.
NEST_GRID_MM = 5.0
WALL_MATERIAL = "baltic_birch"

# Wall DXF layers (sheet frame): the through profile + the TWO drill diameters walls
# carry post-CHUNK-1 (dowel Ø6.35 THRU, screw2 Ø7.5 THRU). NO Ø12.7 (F1 dropped).
DRILL_DOWEL_LAYER = ex.drill_layer_name("dowel")   # DRILL_D6.35_THRU
DRILL_DOWEL_ACI = ex.DRILL_ACI                     # 3
# DRILL_FAST_LAYER (DRILL_D7.5_THRU, ACI 3) is defined above (screw2 clearance).

# Wall drill mark kind -> (radius_mm, layer, aci). ONLY dowel + screw2 are valid on a
# wall board now (CHUNK 1: walls carry no F1 insert/screw). Loud on anything else.
WALL_DRILL_SPEC = {
    "dowel":  (DOWEL_RADIUS_MM, DRILL_DOWEL_LAYER, DRILL_DOWEL_ACI),   # 3.175 / D6.35
    "screw2": (FAST_RADIUS_MM,  DRILL_FAST_LAYER,  DRILL_FAST_ACI),    # 3.75  / D7.5
}

# Corner-relief (load-bearing D4M lip-seat fix). The lip boards' INNER edge mates
# the panels_base border with 0.5 mm clearance; a 1/4" bit leaves an r3.175 fillet in
# a concave (re-entrant) corner, so a sharp mating corner will not seat. We audit
# every CONCAVE vertex of every wall outline and, where its corner angle < 125 deg
# (and both adjacent edges are long enough to hold the relief), insert a tangent
# dogbone that overcuts one bit-radius past the theoretical corner into the WASTE,
# drawn as a single bulged arc so the outline stays ONE closed LWPOLYLINE. The
# Fusion solid intentionally keeps sharp corners — this relief is a DELIBERATE
# cut-file-only deviation. Relieved vertices are EXCLUDED from outline-identity
# checks. Seam-ribbon corners legitimately do not trigger (their re-entrant corners
# are >=125 deg or sit on edges too short to hold a relief).
RELIEF_ANGLE_MAX_DEG = 125.0
RELIEF_BIT_DIA_MM = ex.MM_PER_IN * 0.25            # 1/4" cutter = 6.35 mm
RELIEF_RADIUS_MM = RELIEF_BIT_DIA_MM / 2.0         # 3.175
RELIEF_MIN_EDGE_MM = 2.0 * RELIEF_RADIUS_MM        # 6.35 — edge must hold the relief

# The wall PDFs for pages 04+05. Per-part ids + the assembly maps live in the PDFs
# ONLY, never the DXF. (SPLIT): ship ONE single-page PDF per page with
# a SEMANTIC filename (no multi-page docs). The content of each file is identical to
# the page it replaces in the old ASSEMBLY/CLEAN docs:
#   00 cover_notes         — cover / job-setup notes.
#   sheet{n}_LABELED       — one nested sheet WITH big S-I-L marker labels.
#   map_seats_lips         — ASSEMBLY MAP 1/2 (seat footprints + L5 lip bands).
#   map_seams              — ASSEMBLY MAP 2/2 (seam ribbons).
#   map_placements         — THE where-each-stack-goes map (wildcard S-I-* per stack).
#   step_L{1..5}           — the 5 picture-style per-layer step pages.
#   xref_table             — completed-stack note + the label<->id<->sheet table.
#   sheet{n}_CLEAN         — one nested sheet with NO labels (outlines + holes).
_WALLS_PDF_PREFIX = "TE_Sign_v3_walls"
WALLS_COVER_PDF_FILENAME = f"{_WALLS_PDF_PREFIX}_00_cover_notes.pdf"
WALLS_MAP_SEATS_PDF_FILENAME = f"{_WALLS_PDF_PREFIX}_map_seats_lips.pdf"
WALLS_MAP_SEAMS_PDF_FILENAME = f"{_WALLS_PDF_PREFIX}_map_seams.pdf"
# The definitive "where does each stack go" page: the sign
# silhouette with the seam + both halves washed distinctly, and all 8 STACK locations
# labeled with WILDCARD notation (layer digit -> '*'): 6 perimeter runs at their run
# centroids + the 2 seam ribbons (A-4-*/B-4-*) with anti-collision leader lines.
WALLS_MAP_PLACEMENTS_PDF_FILENAME = f"{_WALLS_PDF_PREFIX}_map_placements.pdf"
WALLS_XREF_PDF_FILENAME = f"{_WALLS_PDF_PREFIX}_xref_table.pdf"


def walls_sheet_labeled_pdf_filename(n):
    return f"{_WALLS_PDF_PREFIX}_sheet{int(n)}_LABELED.pdf"


def walls_sheet_clean_pdf_filename(n):
    return f"{_WALLS_PDF_PREFIX}_sheet{int(n)}_CLEAN.pdf"


def walls_step_pdf_filename(layer):
    return f"{_WALLS_PDF_PREFIX}_step_L{int(layer)}.pdf"


# Superseded combined / legacy PDFs — removed from the out dir on regen so no stale
# multi-page file ever lingers beside the single-page files that replace them.
WALLS_ASSEMBLY_PDF_FILENAME = "TE_Sign_v3_addendum_04_05_walls_ASSEMBLY.pdf"
WALLS_CLEAN_PDF_FILENAME = "TE_Sign_v3_addendum_04_05_walls_CLEAN.pdf"
WALLS_LEGACY_PDF_FILENAME = "TE_Sign_v3_addendum_04_05_walls_nested.pdf"
WALLS_STALE_PDF_FILENAMES = (
    WALLS_ASSEMBLY_PDF_FILENAME,
    WALLS_CLEAN_PDF_FILENAME,
    WALLS_LEGACY_PDF_FILENAME,
)

# The golden nest fixture (committed) — the fidelity gate asserts the
# re-run nest matches it EXACTLY (P0: HALT LOUDLY, never silently re-nest).
_GOLDEN_NEST_PATH = os.path.normpath(
    os.path.join(_HERE, "..", "05_tests", "te_sign_v3_walls_nest_golden.json"))


# --------------------------------------------------------------------------- #
#  LID cut sheets (pages 06+) — the three remaining "lid" layers: panels_base
#  (holder A/B + underside splices), top_design (A/B), and the polycarb panels.
#  single-setup, NO back-face ops: each lid cut file is a
#  FRONT/TOP setup only — the panels_base bottom blind bores (F1 counterbores + T2
#  insert pockets) and the top_design T1 back pockets are HAND-DRILLED later,
#  transfer-spotted through the coaxial front-side Ø7.5 through-holes, so NONE of
#  them appear here (a DELIBERATE cut-file-only omission, documented).
#
#  The lid halves are TOO WIDE for the 4x8 short side in their global orientation,
#  so — unlike the global-frame BP pages 01-03 — the lid parts are NESTED onto 4x8
#  sheets (SHEET FRAME, origin bottom-left) with the SAME true-shape packer + the
#  min-width rotation fallback the shipped exporter uses. Each nested sheet ships as
#  one DXF + one 1:1 single-page PDF.
# --------------------------------------------------------------------------- #
# panels_base FRONT/TOP setup layers: the part profiles split by operation
# (CUT_THROUGH_OUTER release loops / CUT_THROUGH_INNER window cutouts) + the
# polycarb rebate POCKET (POCKET_D6.35_POLYCARB_SEAT, depth 6.35 mm — the rebate-ledge
# footprint, came floor minus the raised center land). NO drills (F1 hand-drilled). Single-source
# the pocket depth + colour from the shipped exporter.
#
# VCarve ergonomics: the pocket layer name carries the OPERATION as
# well as the depth, so the CAM operator's whole workflow is "select all vectors on
# POCKET_D6.35_POLYCARB_SEAT -> Pocket toolpath @ 6.35 mm" with no vector triage. ALL
# pocket vectors (region boundaries AND their island / raised-land loops) live on this
# ONE layer: VCarve auto-detects the islands from the even-odd nesting of the
# selection, which the emitter gates below (every island strictly inside exactly one
# boundary, no boundary overlapping another).
POCKET_REBATE_LAYER = f"{ex.POCKET_LAYER}_POLYCARB_SEAT"   # POCKET_D6.35_POLYCARB_SEAT
POCKET_REBATE_ACI = ex.POCKET_ACI              # 5 (blue)
POCKET_REBATE_DEPTH_MM = ex.POCKET_DEPTH_MM    # 6.35 (rebate-ledge depth == poly thk)
# Pocket-vector hygiene budgets (P0 gates, not tuning knobs):
#  * a vertex is dropped only when it is collinear within this perpendicular deviation
#    AND its foot lands strictly BETWEEN its neighbours (so a needle/reversal spike is
#    never silently collapsed);
#  * the emitted rings must reproduce the source rebate region's area to this budget.
POCKET_SIMPLIFY_TOL_MM = 0.005
POCKET_AREA_PARITY_TOL_MM2 = 0.5
# CUT_THROUGH needle-spike removal (pb sheets 06/07 ONLY): the
# source window rings carry zero-width out-and-back needles (a vertex collinear with
# its neighbours but far BEYOND the chord). They enclose no area, but VCarve traces
# them as real toolpath moves (13-42 mm dead excursions into the part). Removed at
# the EXPORT layer only (Fusion untouched), under hard (P0) gates:
#  * a candidate vertex must hug its chord within CUT_DESPIKE_DEV_TOL_MM and stick
#    out past it by at least CUT_DESPIKE_MIN_LEN_MM (shorter kinks are left alone —
#    they are geometry, not needles);
#  * a candidate whose enclosed triangle exceeds CUT_DESPIKE_AREA_TOL_MM2 is NOT a
#    zero-area needle -> hard error, never removed;
#  * per ring, total area change <= CUT_DESPIKE_AREA_TOL_MM2 and max boundary
#    deviation (cleaned vs original ring) <= CUT_DESPIKE_HAUSDORFF_TOL_MM.
CUT_DESPIKE_DEV_TOL_MM = 0.02
CUT_DESPIKE_MIN_LEN_MM = 0.1
CUT_DESPIKE_AREA_TOL_MM2 = 0.01
CUT_DESPIKE_HAUSDORFF_TOL_MM = 0.01
# F1 (Tier-1 clearance) DROPPED from the cut files (the holes are no longer
# needed in the CNC file): the 6-per-half Ø7.5 through-bores are HAND-
# DRILLED like the other back-face bores. Placement single source stays
# te_sign_v3_fasteners.place_fasteners (== hole_schedule F1) for the hand-drill
# schedule — the addendum simply no longer emits circles on sheets 06/07.

# Lid + polycarb nests reuse the WALL nesting contract: 0.5"
# (12.7 mm) part gap, 1" (25.4 mm) spoilboard-screw edge margin, 5.0 mm raster grid,
# the SAME deterministic ex._true_shape_pack + a committed golden + HALT-on-drift
# gate. One 4x8 stock size for every material.
LID_SHEET_MM = ex.SHEET_4X8_MM                 # (1219.2, 2438.4)
LID_NEST_GAP_MM = NEST_GAP_MM                  # 12.7
LID_NEST_EDGE_MARGIN_MM = WALL_SHEET_EDGE_MARGIN_MM   # 25.4
LID_NEST_GRID_MM = NEST_GRID_MM                # 5.0

# The four big lid halves that MUST each fit ONE 4x8 sheet (with the edge margin) at
# some deterministic packer rotation. Rule: STOP + report if any does NOT
# — never silently split / scale / hand-rotate a half.
LID_BIG_HALVES = ("panels_base_A", "panels_base_B", "top_design_A", "top_design_B")

# Polycarb DXF-only corner rounding: round every polycarb panel's
# CONVEX outline corners with fillet radius r >= the rebate's r3.175 internal fillet
# (the radius a 1/4" bit leaves in the pocket's concave corners) so each panel drops
# into the pocket's rounded corners. r = 3.7 mm (> 3.175, a clearance margin).
# Implemented as a morphological OPENING (erode r then dilate r, round joins), which
# rounds convex corners to r and leaves straight edges untouched. This is a
# DELIBERATE cut-file-only deviation from the Fusion solid (like the wall dogbones);
# the rounded corners are EXCLUDED from outline-identity checks.
POLYCARB_CORNER_RADIUS_MM = 3.7
POLYCARB_MATERIAL = "polycarb"

# The lid nest golden fixtures (committed in 05_tests/). pb/td are
# deterministic packer nests with fidelity gates (P0: HALT on drift). The polycarb
# fixture is DIFFERENT since 2026-07-29: it pins the hand-packed SINGLE-sheet
# arrangement (a hand-packed layout replaces the packer for polycarb) — per-piece rigid
# transforms fitted from a reference PDF of that layout (max residual
# Hausdorff 0.0195 mm, no mirror). The transforms are DATA, not packer output; OUR
# rounded GT outlines stay authoritative. NOTE: the 12.7/25.4 wood-nest contract
# does NOT govern this sheet (measured: min piece gap 26.7 mm, min edge margin
# 15.8 mm — reported, gated only against overlap/out-of-sheet).
_PB_GOLDEN_PATH = os.path.normpath(
    os.path.join(_HERE, "..", "05_tests", "te_sign_v3_pb_nest_golden.json"))
_TD_GOLDEN_PATH = os.path.normpath(
    os.path.join(_HERE, "..", "05_tests", "te_sign_v3_td_nest_golden.json"))
_POLYCARB_PACKED_GOLDEN_PATH = os.path.normpath(
    os.path.join(_HERE, "..", "05_tests", "te_sign_v3_polycarb_packed_golden.json"))
# Hard (P0) gates on the pinned packing: pieces must not overlap and must stay on
# the sheet; gaps thinner than the 1/4" bit are WARNED (shared-edge cut).
POLYCARB_PACKED_OVERLAP_EPS_MM2 = 0.01
POLYCARB_PACKED_THIN_GAP_MM = 6.35

# The polycarb PLACEMENT map — a labeled reference page (NOT a cut
# file): the sign silhouette with every polycarb panel's global footprint filled +
# labeled with its GT panel id (P01..P11), so the shop knows where each nested piece
# lives on the sign. PDF-only; never touches a DXF.
POLYCARB_PLACEMENT_PDF_FILENAME = "TE_Sign_v3_polycarb_placement_map.pdf"

# The per-side polycarb ASSEMBLY maps (side -> panels ->
# placements) — one labeled reference page per sign side (NOT cut files): the page
# IS one side; on it, every polycarb panel that side needs, each drawn AT its
# placement in the half, labeled "Pnn - Sn" (the SAME GT panel id the cut sheets
# 10/11 nest and the placement map label — ONE id scheme), plus an id -> cut-sheet
# legend. Side assignment is GEOMETRIC vs the SAME seam split panels_base A/B uses;
# a panel overlapping BOTH halves by more than the straddle budget is NEVER silently
# assigned — it is flagged, printed loudly, and drawn on BOTH pages with a SEAM tag.
def polycarb_assembly_map_pdf_filename(side):
    return f"TE_Sign_v3_polycarb_assembly_map_side_{side}.pdf"


# LED-path wiring maps: one reference page per side — that
# side's back-panel half, every LED as a NUMBERED dot in STRAND ORDER (the wiring
# order followed when screwing LEDs onto the CNC-cut back panels), solid
# polylines for in-panel strip runs, dashed lines for panel-to-panel wire jumps,
# panels lightly outlined + labeled with their P-ids (the same id scheme as the
# polycarb pages). Generated ENTIRELY from the GT strand data
# (back_panel.load_led_strands_mm — per_panel order IS the wiring order), so a
# routing re-plan in the HTML tool regenerates these with zero code changes.
def led_path_pdf_filename(side):
    return f"TE_Sign_v3_led_path_side_{side}.pdf"


POLYCARB_SIDE_STRADDLE_EPS_MM2 = 1.0


# --------------------------------------------------------------------------- #
#  Ordered addendum REGISTRY. Each entry is one physical cut / one cut sheet.
#  `kind` selects the geometry: "front" (LED POCKET circles + dowel DRILL circles +
#  F2 DRILL circles + the CUT profile loop — the whole front-face job on one page),
#  "braces_profile" (the 4 brace outlines), or "walls_sheet" (one nested 4x8 sheet
#  of wall boards, sheet frame — `sheet_index` selects which sheet).
#
#  The 3 fixed pages come first (num 1..3); the walls_sheet pages follow, ONE per
#  nested sheet, numbered 3+i. The wall-sheet COUNT is DERIVED from the accepted
#  golden nest (not hardcoded) so a 2- or 3-sheet nest both produce the right pages
#  with NO silent drop (P0). Under the 1" gap / 1.5" edge margin the golden nest is 3
#  sheets, so REGISTRY has 6 entries (walls_sheet_1..3, num 4..6).
# --------------------------------------------------------------------------- #
# `export_enabled` marks which registry pages the default export writes. DISABLED
# pages stay fully buildable in code (kept in the design for possible
# later use) and are logged loudly at export time, never silently dropped:
#   * 03 back braces — already cut;
#   * 06/07 panels_base — not being cut now (incl. the polycarb-seat pocket layer).
# 01/02 back panels RE-ENABLED 2026-07-29 as NEW LED-only cut sheets (no
# fasteners, no dowels): the half PROFILE (CUT_THROUGH_OUTER — BP halves carry no
# interior windows, asserted at build) + the LED dip pockets (POCKET_D1.5_LED,
# Ø6.35 circles, 1.5 mm deep, 40 A / 34 B from the GT single source) and NOTHING
# else — the dowel registration pockets and F2 clearance holes of the old
# (already-cut) fronts are GONE from these pages.
_BASE_REGISTRY = (
    {"num": 1, "half": "A",  "kind": "front",          "slug": "backpanel_A",
     "export_enabled": True},
    {"num": 2, "half": "B",  "kind": "front",          "slug": "backpanel_B",
     "export_enabled": True},
    {"num": 3, "half": None, "kind": "braces_profile", "slug": "back_braces_profile",
     "export_enabled": False},
)


def _read_golden_sheet_count():
    """The accepted nest's sheet count, read from the golden fixture. Loud (P0) if the
    fixture is missing so REGISTRY can never silently fall back to a wrong page set."""
    if not os.path.isfile(_GOLDEN_NEST_PATH):
        raise ValueError(
            f"wall nest golden fixture missing at {_GOLDEN_NEST_PATH} — cannot derive "
            f"the wall-sheet registry (hard error, P0)")
    with open(_GOLDEN_NEST_PATH, "r", encoding="utf-8") as f:
        return int(json.load(f)["sheet_count"])


def _wall_sheet_specs(sheet_count):
    """Ordered walls_sheet registry entries for `sheet_count` nested sheets. Sheet i is
    numbered 3+i with slug walls_sheet_<i> (1-based)."""
    return tuple(
        {"num": 3 + i, "half": None, "kind": "walls_sheet",
         "slug": f"walls_sheet_{i}", "sheet_index": i, "export_enabled": True}
        for i in range(1, int(sheet_count) + 1))


def _read_golden(path, what):
    """A committed nest golden fixture (dict). Loud (P0) if missing so the REGISTRY
    can never silently fall back to a wrong page set."""
    if not os.path.isfile(path):
        raise ValueError(
            f"{what} nest golden fixture missing at {path} — cannot derive the "
            f"registry (hard error, P0)")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _lid_sheet_specs(start_num):
    """Ordered `nested_sheet` registry entries for the panels_base, top_design, and
    polycarb nests, numbered consecutively from `start_num`. Each PB / TD sheet's slug
    NAMES the big half it carries (panels_base_A/B, top_design_A/B); polycarb sheets
    are polycarb_sheet_<i>. The sheet counts + the sheet->big-half mapping are DERIVED
    from the committed goldens (never hardcoded), so a nest change is caught by the
    fidelity gate and the pages never silently drift (P0)."""
    specs = []
    num = int(start_num)
    for nest, golden_path, big_prefix in (
            ("pb", _PB_GOLDEN_PATH, "panels_base"),
            ("td", _TD_GOLDEN_PATH, "top_design")):
        golden = _read_golden(golden_path, nest)
        big_of = {}
        for pl in golden["placements"]:
            if pl["part_id"].startswith(big_prefix + "_"):
                si = int(pl["sheet_index"])
                if si in big_of:
                    raise ValueError(
                        f"{nest} golden sheet {si} carries >1 big half "
                        f"({big_of[si]!r} + {pl['part_id']!r}) — a nested lid sheet "
                        f"must hold exactly one big half (hard error, P0)")
                big_of[si] = pl["part_id"]
        for si in range(1, int(golden["sheet_count"]) + 1):
            if si not in big_of:
                raise ValueError(
                    f"{nest} golden sheet {si} carries NO big half — cannot slug the "
                    f"nested-sheet page (hard error, P0)")
            specs.append({"num": num, "half": None, "kind": "nested_sheet",
                          "slug": big_of[si], "nest": nest, "sheet_index": si,
                          # panels_base is NOT being cut now —
                          # kept in code for later, excluded from the export set.
                          "export_enabled": (nest != "pb")})
            num += 1
    # polycarb: ONE packed sheet since 2026-07-29 (pinned hand-packed arrangement).
    pg = _read_golden(_POLYCARB_PACKED_GOLDEN_PATH, "polycarb_packed")
    if int(pg["sheet_count"]) != 1:
        raise ValueError(
            f"polycarb packed golden says {pg['sheet_count']} sheets — the pinned "
            f"Hand packing is exactly ONE 4x8 sheet (hard error, P0)")
    specs.append({"num": num, "half": None, "kind": "nested_sheet",
                  "slug": "polycarb_hand_packed", "nest": "polycarb",
                  "sheet_index": 1, "export_enabled": True})
    num += 1
    return tuple(specs)


WALL_SHEET_COUNT = _read_golden_sheet_count()
_WALL_SPECS = _wall_sheet_specs(WALL_SHEET_COUNT)
# Lid + polycarb page numbers are PINNED at 06+ (the numbers are
# stable identifiers — 08/09 top_design, 10/11 polycarb — and must NOT shift if the
# wall nest ever drops to one sheet). Guard against a collision instead.
if 3 + WALL_SHEET_COUNT >= 6:
    raise ValueError(
        f"wall sheet count {WALL_SHEET_COUNT} collides with the pinned lid page "
        f"numbering (06+) — restructure the registry numbering (hard error, P0)")
_LID_SPECS = _lid_sheet_specs(6)
REGISTRY = _BASE_REGISTRY + _WALL_SPECS + _LID_SPECS
ADDENDUM_KINDS = ("front", "braces_profile", "walls_sheet", "nested_sheet")


class Addendum:
    """One single-page machining export (one physical piece, one operation set).

    Geometry is in the GLOBAL mm frame. `circles` is a list of
    (cx, cy, radius_mm, layer, aci); `profile` is the CUT loop (shapely Polygon)
    or None. `page_bbox` is the half polygon's bbox (front pages) or the braces'
    combined bbox (braces page)."""

    __slots__ = ("num", "half", "kind", "slug", "circles", "profile", "page_bbox",
                 "loops", "boards", "sheet_index", "placed_parts", "nest",
                 "export_enabled")

    def __init__(self, num, half, kind, slug, circles, profile, page_bbox,
                 loops=None, boards=None, sheet_index=None, placed_parts=None,
                 nest=None, export_enabled=True):
        self.num = num
        self.half = half
        self.kind = kind
        self.slug = slug
        self.circles = list(circles)
        self.profile = profile
        self.page_bbox = page_bbox
        # Extra closed loops on their OWN (layer, aci): the brace outlines (03,
        # CUT_THROUGH). Each item is (shapely Polygon, layer, aci). `profile` stays
        # the single CUT_THROUGH half loop for the BP_<half>_front pages.
        self.loops = [] if loops is None else list(loops)
        # Wall-sheet pages (04/05): the nested board layouts on this sheet, in SHEET
        # FRAME. Each board is a dict {part_id, outline (list of (x, y, bulge) for one
        # closed relieved LWPOLYLINE), circles (list of (cx, cy, r, layer, aci)),
        # reliefs (list of relief-audit dicts)}.
        self.boards = [] if boards is None else list(boards)
        self.sheet_index = sheet_index
        # Nested LID / POLYCARB sheet pages (06+): the placed parts on this 4x8
        # sheet, in SHEET FRAME. Each item is a dict {part_id,
        # cut_outer_loops (the part's ONE exterior release ring), cut_inner_loops
        # (its window/cutout interior rings) — pb/td emit them on
        # CUT_THROUGH_OUTER / CUT_THROUGH_INNER, polycarb on plain CUT_THROUGH —
        # plus cut_loops = outer + inner (the combined audit/consumer view),
        # cut_despike (needle-spike audit, pb only),
        # pocket_boundaries / pocket_islands (the unioned rebate region's exterior
        # rings and their island / raised-land rings, panels_base only) plus
        # pocket_loops = boundaries + islands in DXF emission order — ALL of them on
        # the single POCKET_D6.35_POLYCARB_SEAT layer,
        # circles (always [] since 2026-07-26 — the F1 Ø7.5 clearance bores are
        # hand-drilled, no drills on any lid sheet)}. `nest` names which nest
        # ("pb"/"td"/"polycarb") the sheet belongs to.
        self.placed_parts = [] if placed_parts is None else list(placed_parts)
        self.nest = nest
        # False = kept in code / buildable, but EXCLUDED from the default export
        # set — export() logs the exclusion loudly.
        self.export_enabled = bool(export_enabled)

    @property
    def stem(self):
        # Rule: "addendum" is gone from every filename. Wall sheets are
        # named by sheet (no page number); everything else is TE_Sign_v3_<NN>_<slug>
        # with the pinned page number (08/09 top_design, 10/11 polycarb).
        if self.kind == "walls_sheet":
            return f"TE_Sign_v3_walls_sheet{self.sheet_index}"
        return f"TE_Sign_v3_{self.num:02d}_{self.slug}"

    @property
    def dxf_filename(self):
        return f"{self.stem}.dxf"

    @property
    def pdf_filename(self):
        return f"{self.stem}.pdf"


# --------------------------------------------------------------------------- #
#  Routing helpers (mirror te_sign_v3_cnc_export._marks_in_half's containment, but
#  STRICT exactly-one assignment — a point in both halves or neither is a hard
#  error, so "every LED routes to exactly one half" is enforced, not assumed).
# --------------------------------------------------------------------------- #
def _route_exactly_one(points, halves, what, eps=1e-6):
    """Assign each (x, y) to exactly one seam half by containment. Returns
    {"A": [...], "B": [...]}. Raises loudly (P0) if any point lands in BOTH halves
    or NEITHER (an ambiguous split that would silently drop/duplicate a feature)."""
    hbufs = {s: halves[s].buffer(eps) for s in ("A", "B")}
    out = {"A": [], "B": []}
    bad = []
    for (x, y) in points:
        p = Point(x, y)
        ina = hbufs["A"].contains(p)
        inb = hbufs["B"].contains(p)
        if ina and not inb:
            out["A"].append((float(x), float(y)))
        elif inb and not ina:
            out["B"].append((float(x), float(y)))
        else:
            bad.append((float(x), float(y), bool(ina), bool(inb)))
    if bad:
        raise ValueError(
            f"{what}: {len(bad)} point(s) do NOT route to exactly one seam half "
            f"(both/neither); e.g. {bad[0]} — the A/B split is ambiguous")
    return out


def _validate_profile(half_poly, side):
    """The half outline must be a single, valid, closed Polygon (one loop, no
    holes) to become ONE closed LWPOLYLINE on CUT_THROUGH. Loud on anything else."""
    if half_poly.geom_type != "Polygon":
        raise ValueError(
            f"BP_{side} profile is a {half_poly.geom_type}, not a single Polygon; "
            f"cannot emit one closed CUT loop")
    if not half_poly.is_valid:
        raise ValueError(f"BP_{side} profile polygon is not shapely-valid")
    if half_poly.is_empty or half_poly.area <= 1.0:
        raise ValueError(
            f"BP_{side} profile polygon is empty/degenerate (area "
            f"{half_poly.area:.3f} mm^2)")
    if list(half_poly.interiors):
        raise ValueError(
            f"BP_{side} profile polygon has {len(list(half_poly.interiors))} "
            f"interior ring(s); the back-panel half must be one closed loop")


def _assert_centers_inside(circles, half_poly, side):
    """Every circle center must be STRICTLY inside the half polygon (P0)."""
    for (cx, cy, rad, layer, _aci) in circles:
        if not half_poly.contains(Point(cx, cy)):
            raise ValueError(
                f"BP_{side}: {layer} circle center ({cx:.2f}, {cy:.2f}) is NOT "
                f"strictly inside the half polygon")


def _validate_closed_loop(poly, label):
    """A geometry destined for ONE closed LWPOLYLINE (a brace outline) must be a
    single, valid, non-degenerate Polygon with no holes. Loud (P0) on anything
    else."""
    if poly.geom_type != "Polygon":
        raise ValueError(
            f"{label}: geometry is a {poly.geom_type}, not a single Polygon")
    if not poly.is_valid:
        raise ValueError(f"{label}: polygon is not shapely-valid")
    if poly.is_empty or poly.area <= 1.0:
        raise ValueError(
            f"{label}: polygon empty/degenerate (area {poly.area:.3f} mm^2)")
    if list(poly.interiors):
        raise ValueError(
            f"{label}: polygon has {len(list(poly.interiors))} interior ring(s); "
            f"must be one closed loop")


# --------------------------------------------------------------------------- #
#  Corner-relief pass (D4M lip-seat fix) — DXF outline ONLY.
# --------------------------------------------------------------------------- #
def _ccw_ring_coords(poly):
    """The exterior ring of a Polygon as CCW (x, y) coords with NO duplicate
    closing vertex."""
    from shapely.geometry.polygon import orient
    poly = orient(poly, 1.0)                      # CCW exterior
    cs = list(poly.exterior.coords)
    if len(cs) >= 2 and cs[0] == cs[-1]:
        cs = cs[:-1]
    return [(float(x), float(y)) for (x, y) in cs], poly


def _circle_through_3(p1, p2, p3):
    """Center + radius of the circle through 3 points, or None if collinear."""
    ax, ay = p1
    bx, by = p2
    cx, cy = p3
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    a2 = ax * ax + ay * ay
    b2 = bx * bx + by * by
    c2 = cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    import math as _m
    return (ux, uy), _m.hypot(ax - ux, ay - uy)


def _relief_outline(poly):
    """Audit a wall-board outline for sharp CONCAVE (re-entrant) corners and insert
    a tangent dogbone relief at each, returning (coords, reliefs):

      coords  — list of (x, y, bulge) for ONE closed LWPOLYLINE (bulge != 0 only on
                the leading vertex of a relief arc; ezdxf re-closes the loop).
      reliefs — list of dicts {vertex, angle_deg, apex, radius_mm, interference_mm}
                for every relieved corner (empty when the board needs none).

    A vertex qualifies when it is concave (re-entrant, tool leaves a fillet) AND its
    corner angle < RELIEF_ANGLE_MAX_DEG AND both adjacent edges are long enough to
    hold the relief. The relief is a single arc from a tangent point on each edge,
    bulging one bit-radius PAST the theoretical corner into the WASTE (verified
    outside the original polygon), so a sharp mating corner seats. Loud (P0) if a
    relief would fall inside the material (a sign the waste direction was mis-read)."""
    import math
    from shapely.geometry import Point
    cs, cpoly = _ccw_ring_coords(poly)
    n = len(cs)
    out = []
    reliefs = []
    for i in range(n):
        p = cs[(i - 1) % n]
        v = cs[i]
        q = cs[(i + 1) % n]
        ax, ay = p[0] - v[0], p[1] - v[1]
        bx, by = q[0] - v[0], q[1] - v[1]
        la = math.hypot(ax, ay)
        lb = math.hypot(bx, by)
        if la < 1e-9 or lb < 1e-9:
            out.append((v[0], v[1], 0.0))
            continue
        uax, uay = ax / la, ay / la
        ubx, uby = bx / lb, by / lb
        dot = max(-1.0, min(1.0, uax * ubx + uay * uby))
        ang = math.degrees(math.acos(dot))
        cross = ax * by - ay * bx        # > 0 => concave (re-entrant) for a CCW ring
        concave = cross > 0.0
        if (not concave) or ang >= RELIEF_ANGLE_MAX_DEG \
                or la < RELIEF_MIN_EDGE_MM or lb < RELIEF_MIN_EDGE_MM:
            out.append((v[0], v[1], 0.0))
            continue
        # tangent points a bit-radius back along each edge (clamped so the relief
        # never overruns the adjacent edges).
        t = min(RELIEF_RADIUS_MM, 0.45 * la, 0.45 * lb)
        va = (v[0] + uax * t, v[1] + uay * t)
        vb = (v[0] + ubx * t, v[1] + uby * t)
        # waste-side bisector: the corner-opening bisector, flipped to point OUT of
        # the material (verified against the original polygon).
        mxx, myy = uax + ubx, uay + uby
        mm = math.hypot(mxx, myy)
        if mm < 1e-9:
            out.append((v[0], v[1], 0.0))
            continue
        wdir = (mxx / mm, myy / mm)
        if cpoly.contains(Point(v[0] + wdir[0] * 0.5, v[1] + wdir[1] * 0.5)):
            wdir = (-wdir[0], -wdir[1])
        apex = (v[0] + wdir[0] * RELIEF_RADIUS_MM, v[1] + wdir[1] * RELIEF_RADIUS_MM)
        if cpoly.contains(Point(*apex)):
            raise ValueError(
                f"corner relief at ({v[0]:.2f},{v[1]:.2f}) fell INSIDE the material "
                f"— waste direction mis-read (hard error, P0)")
        circ = _circle_through_3(va, apex, vb)
        if circ is None:
            out.append((v[0], v[1], 0.0))
            continue
        (ccx, ccy), rad = circ
        a1 = math.atan2(va[1] - ccy, va[0] - ccx)
        a2 = math.atan2(vb[1] - ccy, vb[0] - ccx)
        aa = math.atan2(apex[1] - ccy, apex[0] - ccx)

        def _norm(t):
            return (t + 2.0 * math.pi) % (2.0 * math.pi)

        sweep_ccw = _norm(a2 - a1)
        if _norm(aa - a1) <= sweep_ccw:              # apex on the CCW arc
            sweep, sign = sweep_ccw, 1.0
        else:
            sweep, sign = 2.0 * math.pi - sweep_ccw, -1.0
        bulge = sign * math.tan(sweep / 4.0)
        # interference the relief resolves = the fillet a round bit leaves at the
        # sharp corner (apex-to-arc gap along the bisector).
        interference = RELIEF_RADIUS_MM * (1.0 / math.sin(math.radians(ang) / 2.0) - 1.0)
        out.append((va[0], va[1], bulge))
        out.append((vb[0], vb[1], 0.0))
        reliefs.append({"vertex": (v[0], v[1]), "angle_deg": ang, "apex": apex,
                        "radius_mm": rad, "interference_mm": interference})
    return out, reliefs


# --------------------------------------------------------------------------- #
#  Wall-board nest reuse (the shipped arrangement) + fidelity gate.
# --------------------------------------------------------------------------- #
def _load_golden_nest():
    """The golden nest fixture (in 05_tests/, is committed)."""
    if not os.path.isfile(_GOLDEN_NEST_PATH):
        raise ValueError(
            f"wall nest golden fixture missing at {_GOLDEN_NEST_PATH} — cannot run "
            f"the fidelity gate (hard error, P0)")
    with open(_GOLDEN_NEST_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


# The walls CUT SET is a SUBSET of the design (revised
# 2026-07-29; the interim "keep the seams" correction is REVERSED — latest wins):
#  * ALL drill circles dropped (fastener and dowel holes are not cut on the wall
#    boards) — wall sheets ship pure CUT_THROUGH outlines, ZERO circles;
#  * the SEAM RIBBONS dropped (piece index 4 is not cut) — "index 4"
#    is the S-I-L PIECE INDEX 4 = the seam_A/seam_B GROUP (all its layers,
#    wall_L1..4_seam_*), NOT layer L4: the perimeter stacks keep their full
#    L1-L4 seat layers (dropping the L4 SEAT layer would leave 3-high walls —
#    physically wrong). A prior in-tree edit filtered `layer not in (4, 5)`
#    against its own "(the seams)" comment; corrected here to the group rule.
#  * the L5 lip layer dropped ("the L5 layer also") — L5 is the TOP layer of the
#    5-layer wall stack: the NARROWER lip band whose inner edge forms the seat
#    lip the panels_base border rests on. Cut later.
# Cut set = 24 boards (G1-G6 x L1-L4). The Fusion design and the assembly maps
# keep ALL 38 boards (EXPORT-set decision, not a geometry change); the exclusion
# is applied at nest time, logged loudly, and the walls golden was re-captured
# for this 24-board cut set (deliberate, design-directed).
def _wall_board_in_cut_set(part_id):
    layer, gkey = _parse_wall_part_id(part_id)
    return layer != 5 and not gkey.startswith("seam_")


def _nest_wall_boards(wall_parts):
    """Re-run the exporter's OWN true-shape packer on the (part_id, cut_poly) items
    with the EXACT params the shipped nest used, then HALT LOUDLY (P0) unless the
    result matches the golden fixture bit-for-bit (same part->sheet, xy <= 1e-3,
    same rotation). Never silently re-nests. Returns the packer's sheet list."""
    items = [(p.part_id, p.cut_poly) for p in wall_parts]
    sheets = ex._true_shape_pack(items, BB_SHEET_MM, gap=NEST_GAP_MM,
                                 grid_mm=NEST_GRID_MM,
                                 edge_margin=WALL_SHEET_EDGE_MARGIN_MM)
    golden = _load_golden_nest()
    gmap = {e["part_id"]: e for e in golden["placements"]}
    if len(golden["placements"]) != sum(len(s) for s in sheets):
        raise ValueError(
            f"wall nest fidelity gate: re-run placed "
            f"{sum(len(s) for s in sheets)} boards but the golden fixture has "
            f"{len(golden['placements'])} (hard error, P0)")
    for si, placements in enumerate(sheets, start=1):
        for pl in placements:
            pid, X, Y, _w, _h, _poly, ang = pl
            g = gmap.get(pid)
            if g is None:
                raise ValueError(
                    f"wall nest fidelity gate: board {pid!r} not in the golden "
                    f"fixture (hard error, P0)")
            if int(g["sheet_index"]) != si:
                raise ValueError(
                    f"wall nest fidelity gate: board {pid!r} nested to sheet {si} "
                    f"but the golden fixture says sheet {g['sheet_index']} — the "
                    f"nest drifted (hard error, P0)")
            if abs(float(g["x"]) - X) > 1e-3 or abs(float(g["y"]) - Y) > 1e-3:
                raise ValueError(
                    f"wall nest fidelity gate: board {pid!r} placed at "
                    f"({X:.4f},{Y:.4f}) but the golden fixture says "
                    f"({g['x']},{g['y']}) — the nest drifted (hard error, P0)")
            if abs((float(g["rotation_deg"]) % 360.0) - (round(ang % 360.0, 3))) > 1e-3:
                raise ValueError(
                    f"wall nest fidelity gate: board {pid!r} rotation {ang % 360.0} "
                    f"!= golden {g['rotation_deg']} — the nest drifted "
                    f"(hard error, P0)")
    return sheets


def _transform_marks(cut_poly, drill_marks, ang, X, Y):
    """Transform a board's drill marks with the packer's ACTUAL affine (rotate about
    the origin by `ang`, then the same translate that lands the polygon at (X, Y)).
    Returns [(cx, cy, r, layer, aci), ...]. Loud (P0) on a drill kind that is not a
    valid wall kind post-CHUNK-1 (only dowel + screw2)."""
    from shapely import affinity
    from shapely.geometry import Point
    rot = affinity.rotate(cut_poly, ang, origin=(0, 0))
    rbx0, rby0 = rot.bounds[0], rot.bounds[1]
    dx, dy = X - rbx0, Y - rby0
    out = []
    for (mx, my, kind) in drill_marks:
        if kind not in WALL_DRILL_SPEC:
            raise ValueError(
                f"wall board carries a {kind!r} drill mark — walls may carry ONLY "
                f"{tuple(WALL_DRILL_SPEC)} post-CHUNK-1 (hard error, P0)")
        rad, layer, aci = WALL_DRILL_SPEC[kind]
        pt = affinity.rotate(Point(mx, my), ang, origin=(0, 0))
        pt = affinity.translate(pt, dx, dy)
        out.append((pt.x, pt.y, rad, layer, aci))
    return out


def _build_wall_assembly_map(wall_parts, seam_mode, width_mm, height_mm):
    """The GLOBAL-frame (pre-nest) footprints of every wall board, grouped for the
    ASSEMBLY MAP pages so the reader can see where each marker-labeled cut-sheet board goes
    on the sign. Each perimeter group Gk carries its SHARED seat footprint (L1-L4) +
    its narrower L5 lip footprint; the two seam ribbons (seam_A / seam_B) carry their
    own (L1-L4) footprint. Returns a dict with the silhouette, the seam polyline, the
    seam halves, and the grouped footprints. Loud (P0) if a wall id is not
    wall_L<n>_<group>, if a group's L1-L4 seat boards do NOT actually share a footprint
    (the 'share' claim must hold, not be assumed), or an expected board is missing."""
    import re
    fp = ex._Footprints(width_mm, height_mm)
    seam = ex.seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
    halves = ex._split_sil_by_seam(fp, seam)

    grouped = {}                       # group_key -> {layer_int: part}
    for p in wall_parts:
        m = re.match(r"^wall_L(\d+)_(.+)$", p.part_id)
        if not m:
            raise ValueError(
                f"wall board id {p.part_id!r} is not wall_L<n>_<group> — cannot build "
                f"the assembly map (hard error, P0)")
        grouped.setdefault(m.group(2), {})[int(m.group(1))] = p

    def _share_footprint(ref, other, gkey, la, lb):
        # topological share, with an area-symmetric-difference tolerance for fp noise.
        if ref.symmetric_difference(other).area > 1e-3:
            raise ValueError(
                f"group {gkey}: seat layers L{la} and L{lb} do NOT share a footprint "
                f"(sym-diff area {ref.symmetric_difference(other).area:.4f} mm^2) — the "
                f"'L1-L4 share a footprint' claim fails (hard error, P0)")

    def _dowels_of(part):
        # the GLOBAL-frame (pre-nest) dowel registration marks on a wall board — the
        # dots the picture step pages draw. Marks are already in the sign frame (part
        # cut_poly + drill_marks share the global datum before the packer moves them).
        return [(float(mx), float(my)) for (mx, my, kind) in part.drill_marks
                if kind == "dowel"]

    perim = []
    seam_ribbons = {}
    all_dowels = []
    for gkey in sorted(grouped):
        layers = grouped[gkey]
        if gkey.startswith("seam_"):
            side = gkey.split("_", 1)[1]           # "A" or "B"
            seat_layers = sorted(layers)
            ref = layers[seat_layers[0]].cut_poly
            for L in seat_layers[1:]:
                _share_footprint(ref, layers[L].cut_poly, gkey, seat_layers[0], L)
            dowels = _dowels_of(layers[seat_layers[0]])
            all_dowels += dowels
            seam_ribbons[side] = {"poly": ref, "count": len(seat_layers),
                                  "layers": seat_layers, "dowels": dowels}
            continue
        seat_layers = sorted(L for L in layers if L <= 4)
        if not seat_layers:
            raise ValueError(f"group {gkey}: no seat layers L1-L4 (hard error, P0)")
        ref = layers[seat_layers[0]].cut_poly
        for L in seat_layers[1:]:
            _share_footprint(ref, layers[L].cut_poly, gkey, seat_layers[0], L)
        lip = layers.get(5)
        dowels = _dowels_of(layers[seat_layers[0]])
        all_dowels += dowels
        perim.append({"group": gkey, "seat_poly": ref,
                      "seat_layers": seat_layers,
                      "lip_poly": (lip.cut_poly if lip is not None else None),
                      "dowels": dowels})
    if not perim:
        raise ValueError("assembly map has zero perimeter groups (hard error, P0)")
    if set(seam_ribbons) != {"A", "B"}:
        raise ValueError(
            f"assembly map expected seam ribbons A and B, got "
            f"{sorted(seam_ribbons)} (hard error, P0)")
    return {"silhouette": fp.sil, "seam_polyline": list(seam["polyline_mm"]),
            "halves": halves, "groups": perim, "seam_ribbons": seam_ribbons,
            "all_dowels": all_dowels,
            "sign_wh_mm": (float(width_mm), float(height_mm))}


# --------------------------------------------------------------------------- #
#  WALL-BOARD LABEL SCHEME — the SINGLE source of truth for
#  every human/marker label, used by the sheet pages, the assembly maps, the picture
#  step pages, the cross-reference table, and the tests. Labels are PDF-ONLY; the DXF
#  geometry + internal part identity never change.
#
#  Each wall board gets a human label `S-I-L` AND a 3-digit code `SIL`:
#    S = side  : A or B          (numeric S: A=1, B=2)
#    I = index : the piece's rank within its side, 1..4 (single digit — asserted)
#    L = layer : 1..5 (lip = 5; lip boards exist only for the silhouette groups)
#
#  INDEX CONVENTION (derived from geometry, not assumed):
#    The seam meets the silhouette perimeter at two anchors — a START anchor
#    (seam_polyline[0], the (627.7, 674.5) node) and an END anchor (seam_polyline[-1]).
#    These two anchors split the perimeter into two arcs, one per side. EACH side's
#    pieces are indexed along that side's own arc STARTING AT THE SHARED SEAM-START
#    ANCHOR and proceeding toward the seam-END anchor: the piece adjacent to the start
#    anchor is index 1. The seam ribbon of a side takes the LAST index of that side's
#    series (it rides the seam, not the perimeter). With the committed v5 GT this
#    yields side A = G1,G2,G3,seam_A (1..4) and side B = G6,G5,G4,seam_B (1..4). Note:
#    departing the shared anchor, side A's arc runs CLOCKWISE and side B's runs
#    COUNTER-CLOCKWISE (the two sides mirror about the seam), so "clockwise from the
#    start anchor" holds literally for A and by mirror symmetry for B.
# --------------------------------------------------------------------------- #
SIDE_NUM = {"A": 1, "B": 2}
MAX_PIECE_INDEX = 4          # <=4 pieces per side -> single-digit I -> 3-digit SIL


def wall_piece_label(side, index, layer):
    """PURE label formatter (the single source). Given a board's side (A/B), its
    1-based piece index within the side, and its layer 1..5, return
    {side, side_num, index, layer, human ('A-2-1'), code ('121')}. Loud (P0) on any
    out-of-range input so the 3-digit code can never silently break."""
    if side not in SIDE_NUM:
        raise ValueError(f"wall label side must be 'A' or 'B', got {side!r}")
    index = int(index)
    layer = int(layer)
    if not (1 <= index <= MAX_PIECE_INDEX):
        raise ValueError(
            f"wall label index must be 1..{MAX_PIECE_INDEX} (single digit so the "
            f"3-digit code holds), got {index}")
    if not (1 <= layer <= 5):
        raise ValueError(f"wall label layer must be 1..5, got {layer}")
    snum = SIDE_NUM[side]
    return {"side": side, "side_num": snum, "index": index, "layer": layer,
            "human": f"{side}-{index}-{layer}", "code": f"{snum}{index}{layer}"}


def _group_side_of(seat_poly, halves):
    """The side (A/B) a perimeter group's seat footprint lies in, by area majority
    (a footprint sits almost entirely in one half; the majority is unambiguous)."""
    a = halves["A"].buffer(1e-6).intersection(seat_poly).area
    b = halves["B"].buffer(1e-6).intersection(seat_poly).area
    return "A" if a >= b else "B"


def derive_group_index(assembly_map):
    """Derive {group_key: (side, index)} for all perimeter groups + the two seam
    ribbons from the assembly-map geometry, per the INDEX CONVENTION above. Pure /
    deterministic (no randomness, no dict-ordering dependence). Loud (P0) if a side
    ends up with more than MAX_PIECE_INDEX pieces (which would break the 3-digit code)
    or if a seam ribbon's side has no perimeter pieces to anchor its last index."""
    from shapely.geometry import Point
    from shapely.geometry.polygon import orient
    sil = orient(assembly_map["silhouette"], 1.0)      # CCW exterior, deterministic
    halves = assembly_map["halves"]
    seam = assembly_map["seam_polyline"]

    ring = list(sil.exterior.coords)
    if ring and ring[0] == ring[-1]:
        ring = ring[:-1]
    n = len(ring)
    a0 = tuple(seam[0])                                 # seam START anchor
    a1 = tuple(seam[-1])                                # seam END anchor

    def _nearest(pt):
        return min(range(n),
                   key=lambda i: (ring[i][0] - pt[0]) ** 2 + (ring[i][1] - pt[1]) ** 2)

    i0, i1 = _nearest(a0), _nearest(a1)
    if i0 == i1:
        raise ValueError(
            "seam start/end anchors map to the SAME perimeter vertex — cannot split "
            "the silhouette into two side arcs (hard error, P0)")

    def _arc(step):                                     # ordered vertex indices, a0->a1
        out, i = [], i0
        while True:
            out.append(i)
            if i == i1:
                break
            i = (i + step) % n
        return out

    def _arc_side(a):
        mid = Point(*ring[a[len(a) // 2]])
        if halves["A"].buffer(1e-6).contains(mid):
            return "A"
        if halves["B"].buffer(1e-6).contains(mid):
            return "B"
        return "A" if halves["A"].distance(mid) <= halves["B"].distance(mid) else "B"

    arc_fwd, arc_bwd = _arc(+1), _arc(-1)
    side_arc = {_arc_side(arc_fwd): arc_fwd, _arc_side(arc_bwd): arc_bwd}
    if set(side_arc) != {"A", "B"}:
        raise ValueError(
            f"the two silhouette arcs did not resolve to distinct sides A/B "
            f"(got {sorted(side_arc)}) — index derivation is ambiguous (hard error, P0)")

    out = {}
    for side in ("A", "B"):
        arc = side_arc[side]
        groups = [g for g in assembly_map["groups"]
                  if _group_side_of(g["seat_poly"], halves) == side]
        pos = {}
        for g in groups:
            seat = g["seat_poly"].buffer(1.0)
            p = next((k for k, vi in enumerate(arc) if seat.contains(Point(*ring[vi]))),
                     None)
            if p is None:
                raise ValueError(
                    f"group {g['group']!r} (side {side}) has no vertex on its side arc "
                    f"— cannot order it (hard error, P0)")
            pos[g["group"]] = p
        ordered = sorted(pos, key=lambda k: pos[k])
        for j, gk in enumerate(ordered, start=1):
            out[gk] = (side, j)
        seam_key = f"seam_{side}"
        seam_idx = len(ordered) + 1                     # seam ribbon = LAST index
        if not ordered:
            raise ValueError(
                f"side {side} has no perimeter pieces to anchor {seam_key}'s last "
                f"index (hard error, P0)")
        out[seam_key] = (side, seam_idx)
        if seam_idx > MAX_PIECE_INDEX:
            raise ValueError(
                f"side {side} has {seam_idx} pieces (> {MAX_PIECE_INDEX}); the "
                f"single-digit index / 3-digit code would break (hard error, P0)")
    return out


def _parse_wall_part_id(part_id):
    """(layer_int, group_key) from a wall board id `wall_L<n>_<group>`. Loud (P0)."""
    import re
    m = re.match(r"^wall_L(\d+)_(.+)$", part_id)
    if not m:
        raise ValueError(
            f"wall board id {part_id!r} is not wall_L<n>_<group> (hard error, P0)")
    return int(m.group(1)), m.group(2)


def build_wall_label_map(assembly_map, part_ids):
    """The full {part_id: label-dict} for every wall board, from the derived group
    index + the pure `wall_piece_label`. Also returns the {group_key: (side, index)}
    map (for the assembly-map + picture pages). Loud (P0) if a board's group is unknown or
    if the 38 boards do not yield 38 UNIQUE 3-digit codes (a collision would make a
    marker label ambiguous)."""
    group_index = derive_group_index(assembly_map)
    label_of = {}
    seen_codes = {}
    for pid in part_ids:
        layer, gkey = _parse_wall_part_id(pid)
        if gkey not in group_index:
            raise ValueError(
                f"wall board {pid!r} group {gkey!r} has no derived index "
                f"(hard error, P0)")
        side, index = group_index[gkey]
        lab = wall_piece_label(side, index, layer)
        if lab["code"] in seen_codes:
            raise ValueError(
                f"wall label code {lab['code']} collides: {pid!r} and "
                f"{seen_codes[lab['code']]!r} (hard error, P0)")
        seen_codes[lab["code"]] = pid
        label_of[pid] = lab
    return label_of, group_index


def build_wall_sheets(seam_mode=DEFAULT_SEAM_MODE,
                      width_mm=PRODUCTION_SIGN_W_MM,
                      height_mm=PRODUCTION_SIGN_H_MM):
    """Build the per-sheet wall-board layouts (pages 04/05), in SHEET FRAME. Returns
    ({sheet_index: [board dict, ...]}, wall_meta, assembly_map). Each board dict
    carries its relieved outline (list of (x, y, bulge)), transformed drill circles,
    and relief audit. `assembly_map` holds the GLOBAL-frame (pre-nest) footprints for
    the ASSEMBLY MAP pages. Loud (P0) on any degenerate result, a nest drift (fidelity
    gate), a transformed hole NOT strictly inside its outline, or a pair of boards
    closer than the nest gap in the sheet frame."""
    parts, _meta = ex.build_parts(seam_mode, width_mm, height_mm)
    wall_parts_all = [p for p in parts if p.material == WALL_MATERIAL]
    if not wall_parts_all:
        raise ValueError("zero Baltic-birch wall boards built (hard error, P0)")
    # latest wins: the CUT SET drops the seam ribbons (index-4
    # pieces, all layers), the L5 lip layer, and every drill circle. The full
    # board set still feeds the assembly maps below.
    cut_parts = [p for p in wall_parts_all if _wall_board_in_cut_set(p.part_id)]
    excluded = sorted(p.part_id for p in wall_parts_all if p not in cut_parts)
    excluded_seam = [pid for pid in excluded
                     if _parse_wall_part_id(pid)[1].startswith("seam_")]
    excluded_l5 = [pid for pid in excluded if _parse_wall_part_id(pid)[0] == 5]
    if not cut_parts:
        raise ValueError("wall cut set is EMPTY after the seam/L5 exclusion (P0)")
    print(f"WALL CUT SET: {len(cut_parts)} of {len(wall_parts_all)} boards "
          f"(EXCLUDED {len(excluded_seam)} seam ribbons [index 4] + "
          f"{len(excluded_l5)} L5 lip boards — NOT CUT NOW); "
          f"ZERO drill circles emitted")
    by_id = {p.part_id: p for p in cut_parts}
    sheets = _nest_wall_boards(cut_parts)

    sheet_layouts = {}
    total_reliefs = 0
    relieved_boards = {}
    max_interference = 0.0
    min_edge_margin = float("inf")
    for si, placements in enumerate(sheets, start=1):
        boards = []
        placed_polys = []
        for pl in placements:
            pid, X, Y, _w, _h, placed_poly, ang = pl
            # NO drill circles (fastener and dowel holes are not cut on the
            # wall boards) — the boards ship as pure outlines. The
            # design's drill marks stay in te_sign_v3_walls; _transform_marks is
            # kept for a later re-enable.
            circles = []
            # relief runs on the SHEET-FRAME placed outline (rigid transform -> the
            # concavity audit is frame-independent; this is what gets drawn).
            outline_coords, reliefs = _relief_outline(placed_poly)
            if reliefs:
                relieved_boards[pid] = len(reliefs)
                total_reliefs += len(reliefs)
                max_interference = max(max_interference,
                                       max(r["interference_mm"] for r in reliefs))
            # 2" spoilboard-screw border: every board vertex >= edge margin from every
            # sheet edge (P0 — defends the 2026-07-22 directive in this module, not
            # only via the exporter's internal nest verify). Relief dogbones only cut
            # further INTO the waste (toward the board center), never toward an edge, so
            # the placed_poly bounds are the governing extent.
            bx0, by0, bx1, by1 = placed_poly.bounds
            edge_clear = min(bx0, by0,
                             float(BB_SHEET_MM[0]) - bx1,
                             float(BB_SHEET_MM[1]) - by1)
            min_edge_margin = min(min_edge_margin, edge_clear)
            if edge_clear < WALL_SHEET_EDGE_MARGIN_MM - 0.25:
                raise ValueError(
                    f"wall sheet {si}: board {pid} sits {edge_clear:.3f} mm from a "
                    f"sheet edge (< 2\" margin {WALL_SHEET_EDGE_MARGIN_MM} mm) — the "
                    f"spoilboard-screw border is violated (hard error, P0)")
            boards.append({"part_id": pid, "outline": outline_coords,
                           "circles": circles, "reliefs": reliefs})
            placed_polys.append((pid, placed_poly))
        # pairwise part clearance >= gap in the sheet frame (P0).
        for a in range(len(placed_polys)):
            for b in range(a + 1, len(placed_polys)):
                d = placed_polys[a][1].distance(placed_polys[b][1])
                if d < NEST_GAP_MM - 0.25:
                    raise ValueError(
                        f"wall sheet {si}: boards {placed_polys[a][0]} and "
                        f"{placed_polys[b][0]} are {d:.3f} mm apart (< gap "
                        f"{NEST_GAP_MM} mm) (hard error, P0)")
        sheet_layouts[si] = boards

    wall_meta = {
        "sheet_count": len(sheets),
        "board_counts": {si: len(sheet_layouts[si]) for si in sheet_layouts},
        "board_total": sum(len(v) for v in sheet_layouts.values()),
        # deliberate zeros (all wall drills removed from the cut
        # files) — kept as explicit keys so consumers see the removal, not a KeyError.
        "dowel_total": 0,
        "screw2_total": 0,
        "circle_total": 0,
        # the boards excluded from the cut set (NOT CUT NOW — still in the design
        # and on the assembly maps).
        "excluded_seam_boards": excluded_seam,
        "excluded_l5_boards": excluded_l5,
        "relief_total": total_reliefs,
        "relieved_boards": relieved_boards,
        "max_interference_mm": max_interference,
        "edge_margin_mm": WALL_SHEET_EDGE_MARGIN_MM,
        "min_edge_margin_mm": (None if min_edge_margin == float("inf")
                               else min_edge_margin),
        "nest_grid_mm": NEST_GRID_MM,
    }
    # the assembly maps describe the FULL wall design (all 38 boards, L5 included)
    # — the maps must stay truthful for assembly even though the L5 lip boards are
    # not cut now (they are marked NOT CUT — LATER on the placements map).
    assembly_map = _build_wall_assembly_map(
        wall_parts_all, seam_mode, width_mm, height_mm)
    return sheet_layouts, wall_meta, assembly_map


# --------------------------------------------------------------------------- #
#  LID + POLYCARB nested cut sheets (pages 06+) — panels_base (holder + splices),
#  top_design, and the polycarb panels, nested onto 4x8 sheets in SHEET FRAME.
# --------------------------------------------------------------------------- #
def round_polycarb_outline(poly, r=POLYCARB_CORNER_RADIUS_MM):
    """Round a polycarb panel's CONVEX outline corners to fillet radius `r` via a
    morphological OPENING (erode `r` then dilate `r`, round joins). Straight edges are
    untouched; only convex corners round (to `r`), so the panel drops into the rebate
    pocket's r3.175 internal corners. Loud (P0) if the result is not a single valid
    non-degenerate Polygon (a too-thin panel would fragment under the erosion — never
    silently drop metal). DELIBERATE cut-file-only deviation from the Fusion solid."""
    opened = poly.buffer(-float(r), join_style=1).buffer(float(r), join_style=1)
    if (opened.geom_type != "Polygon" or not opened.is_valid or opened.is_empty
            or opened.area <= 1.0):
        raise ValueError(
            f"polycarb corner-round produced a {opened.geom_type} (area "
            f"{opened.area:.1f} mm^2) — a panel is too thin for r{r} rounding; "
            f"cannot round without dropping metal (hard error, P0)")
    return opened


def _fits_4x8_at_some_rotation(poly):
    """True iff `poly` fits ONE 4x8 sheet (minus the edge margin) at one of the
    deterministic packer rotations (axis / MRR-long-edge / min-width fallback)."""
    angles = ex._rotation_set_deg(poly, sheet_mm=LID_SHEET_MM,
                                  edge_margin=LID_NEST_EDGE_MARGIN_MM)
    return any(ex._fits_sheet_at(poly, a, LID_SHEET_MM, LID_NEST_EDGE_MARGIN_MM)
               for a in angles)


def _nest_and_gate(items, golden_path, label):
    """Re-run the exporter's OWN true-shape packer on `items` with the EXACT lid nest
    params, then HALT LOUDLY (P0) unless the result matches the committed golden
    bit-for-bit (same part->sheet, xy <= 1e-3, same rotation). Never silently
    re-nests. Returns the packer's sheet list."""
    sheets = ex._true_shape_pack(items, LID_SHEET_MM, gap=LID_NEST_GAP_MM,
                                 grid_mm=LID_NEST_GRID_MM,
                                 edge_margin=LID_NEST_EDGE_MARGIN_MM)
    golden = _read_golden(golden_path, label)
    gmap = {e["part_id"]: e for e in golden["placements"]}
    placed = sum(len(s) for s in sheets)
    if placed != len(golden["placements"]):
        raise ValueError(
            f"{label} nest fidelity gate: re-run placed {placed} parts but the golden "
            f"fixture has {len(golden['placements'])} (hard error, P0)")
    for si, placements in enumerate(sheets, start=1):
        for pl in placements:
            pid, X, Y, _w, _h, _poly, ang = pl
            g = gmap.get(pid)
            if g is None:
                raise ValueError(
                    f"{label} nest fidelity gate: part {pid!r} not in the golden "
                    f"fixture (hard error, P0)")
            if int(g["sheet_index"]) != si:
                raise ValueError(
                    f"{label} nest fidelity gate: part {pid!r} nested to sheet {si} "
                    f"but the golden says sheet {g['sheet_index']} — nest drift "
                    f"(hard error, P0)")
            if abs(float(g["x"]) - X) > 1e-3 or abs(float(g["y"]) - Y) > 1e-3:
                raise ValueError(
                    f"{label} nest fidelity gate: part {pid!r} placed at "
                    f"({X:.4f},{Y:.4f}) but the golden says ({g['x']},{g['y']}) — "
                    f"nest drift (hard error, P0)")
            if abs((float(g["rotation_deg"]) % 360.0)
                   - (round(ang % 360.0, 3))) > 1e-3:
                raise ValueError(
                    f"{label} nest fidelity gate: part {pid!r} rotation "
                    f"{ang % 360.0} != golden {g['rotation_deg']} — nest drift "
                    f"(hard error, P0)")
    return sheets


def _placement_xf(packed_poly, ang, X, Y):
    """The packer's ACTUAL affine for a placement: rotate about the origin by `ang`,
    then translate so the rotated bounds-min lands at (X, Y) — the SAME transform
    ex._true_shape_pack applied to `packed_poly`. Returns a function mapping any
    shapely geometry through it (so a part's profile, rebate pocket, and hole centers
    all move together, staying registered)."""
    from shapely import affinity
    rot = affinity.rotate(packed_poly, ang, origin=(0, 0))
    dx, dy = X - rot.bounds[0], Y - rot.bounds[1]

    def xf(geom):
        return affinity.translate(affinity.rotate(geom, ang, origin=(0, 0)), dx, dy)

    return xf


def _poly_cut_loops(poly, pid):
    """The closed CUT rings of a placed part outline: exterior + any window interiors,
    each as an (x, y) coord list (no duplicate closing vertex). Loud (P0) unless it is
    a single valid Polygon (the largest-lump build guarantees this)."""
    if poly.geom_type != "Polygon" or not poly.is_valid or poly.is_empty:
        raise ValueError(
            f"lid part {pid!r} placed outline is a {poly.geom_type} (valid="
            f"{poly.is_valid}, empty={poly.is_empty}) — expected one closed Polygon "
            f"(hard error, P0)")
    return [ex._ring_coords(r) for r in [poly.exterior] + list(poly.interiors)]


def _drop_collinear(coords, tol_mm=POCKET_SIMPLIFY_TOL_MM):
    """`coords` (a closed ring WITHOUT the duplicate closing vertex) with redundant
    collinear vertices removed. A vertex goes only when BOTH hold: its perpendicular
    deviation from the chord joining its neighbours is <= tol_mm, AND its foot on that
    chord lies strictly between them (0 < t < 1). The second test is what keeps a
    needle / reversal spike — which is also "collinear" — from being silently
    collapsed: a spike is a geometry defect we must SEE, not quietly erase."""
    pts = [(float(x), float(y)) for (x, y) in coords]
    changed = True
    while changed and len(pts) > 3:
        changed = False
        i = 0
        while i < len(pts) and len(pts) > 3:
            a = pts[i - 1]
            b = pts[i]
            c = pts[(i + 1) % len(pts)]
            ax, ay = c[0] - a[0], c[1] - a[1]
            seg2 = ax * ax + ay * ay
            if seg2 <= 1e-18:
                i += 1
                continue
            t = ((b[0] - a[0]) * ax + (b[1] - a[1]) * ay) / seg2
            dev = abs((b[0] - a[0]) * ay - (b[1] - a[1]) * ax) / math.sqrt(seg2)
            if dev <= tol_mm and 0.0 < t < 1.0:
                del pts[i]
                changed = True
            else:
                i += 1
    return pts


def _shoelace_area(pts):
    """Absolute enclosed area of a closed ring given WITHOUT the closing vertex."""
    s = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return abs(s) / 2.0


def _despike_cut_ring(coords, pid, ring_idx):
    """`coords` (closed CUT_THROUGH ring, no duplicate closing vertex) with zero-width
    needle spikes removed, plus the per-spike audit records. A vertex b (neighbours
    a, c) is a needle only when ALL hold: its perpendicular deviation from the LINE
    a-c is <= CUT_DESPIKE_DEV_TOL_MM, its chord foot lies OUTSIDE [a, c] (the ring
    reverses on itself — the exact case _drop_collinear refuses to touch), and it
    protrudes past the a-c segment by >= CUT_DESPIKE_MIN_LEN_MM (micro-kinks stay:
    they are geometry, not needles). Loud (P0) if a candidate's enclosed triangle
    exceeds CUT_DESPIKE_AREA_TOL_MM2 (then it is NOT a zero-area needle and removing
    it would move the cut), and, ring-wide after removal, if the enclosed area
    changed by > CUT_DESPIKE_AREA_TOL_MM2 or the cleaned boundary strays more than
    CUT_DESPIKE_HAUSDORFF_TOL_MM from the original ring. Returns (pts, records);
    records empty <=> ring returned unchanged."""
    pts = [(float(x), float(y)) for (x, y) in coords]
    records = []
    changed = True
    while changed and len(pts) > 3:
        changed = False
        for i in range(len(pts)):
            a = pts[i - 1]
            b = pts[i]
            c = pts[(i + 1) % len(pts)]
            ax, ay = c[0] - a[0], c[1] - a[1]
            seg2 = ax * ax + ay * ay
            la = math.hypot(b[0] - a[0], b[1] - a[1])
            lc = math.hypot(b[0] - c[0], b[1] - c[1])
            if seg2 <= 1e-18:
                # a == c: a pure out-and-back needle (zero chord).
                protrusion, dev = max(la, lc), 0.0
                if protrusion < CUT_DESPIKE_MIN_LEN_MM:
                    continue
            else:
                seg = math.sqrt(seg2)
                t = ((b[0] - a[0]) * ax + (b[1] - a[1]) * ay) / seg2
                dev = abs((b[0] - a[0]) * ay - (b[1] - a[1]) * ax) / seg
                if not (dev <= CUT_DESPIKE_DEV_TOL_MM and not (0.0 < t < 1.0)):
                    continue
                protrusion = min(la, lc)      # distance from b to the a-c segment
                if protrusion < CUT_DESPIKE_MIN_LEN_MM:
                    continue                   # micro-kink, not a needle — keep it
            tri = abs((b[0] - a[0]) * (c[1] - a[1])
                      - (b[1] - a[1]) * (c[0] - a[0])) / 2.0
            if tri > CUT_DESPIKE_AREA_TOL_MM2:
                raise ValueError(
                    f"lid part {pid!r} cut ring[{ring_idx}] vertex #{i}: needle-spike "
                    f"candidate ({protrusion:.3f} mm past its chord, dev {dev:.6f} mm) "
                    f"encloses {tri:.6f} mm^2 > {CUT_DESPIKE_AREA_TOL_MM2} — NOT a "
                    f"zero-area needle, refusing to remove real geometry (P0)")
            records.append({"vertex": (b[0], b[1]), "spike_len_mm": protrusion,
                            "dev_mm": dev, "tri_area_mm2": tri})
            del pts[i]
            changed = True
            break                              # restart the scan on the mutated ring
    if not records:
        return pts, records

    # Ring-wide fidelity gates (P0): the cleanup must not move the cut.
    from shapely.geometry import LineString, Point as _Pt
    d_area = abs(_shoelace_area(pts) - _shoelace_area(coords))
    old_ls = LineString(list(coords) + [tuple(coords[0])])
    dmax = 0.0
    n = len(pts)
    for i in range(n):                        # densified cleaned ring -> original
        p, q = pts[i], pts[(i + 1) % n]
        steps = max(1, int(math.hypot(q[0] - p[0], q[1] - p[1]) / 5.0))
        for k in range(steps + 1):
            u = k / steps
            d = old_ls.distance(_Pt(p[0] + u * (q[0] - p[0]),
                                    p[1] + u * (q[1] - p[1])))
            if d > dmax:
                dmax = d
    if d_area > CUT_DESPIKE_AREA_TOL_MM2 or dmax > CUT_DESPIKE_HAUSDORFF_TOL_MM:
        raise ValueError(
            f"lid part {pid!r} cut ring[{ring_idx}]: despiking changed the enclosed "
            f"area by {d_area:.6f} mm^2 (budget {CUT_DESPIKE_AREA_TOL_MM2}) / moved "
            f"the boundary {dmax:.6f} mm (budget {CUT_DESPIKE_HAUSDORFF_TOL_MM}) — "
            f"refusing to emit a moved cut (P0)")
    lens = ", ".join(f"{r['spike_len_mm']:.1f}" for r in records)
    print(f"DESPIKE {pid} cut ring[{ring_idx}]: removed {len(records)} needle "
          f"spike(s) [{lens} mm], area delta {d_area:.6f} mm^2, "
          f"max boundary dev {dmax:.6f} mm")
    return pts, records


def _pocket_cut_loops(pocket_geom, pid):
    """VCarve-ready POCKET vectors for one placed rebate pocket, as
    (boundary_loops, island_loops) — each a list of (x, y) coord lists, closed, no
    duplicate closing vertex.

    The placed rebate floor is GEOMETRICALLY UNIONED into minimal regions first, so
    what lands in the DXF is one closed loop per real edge: no fragment-per-came-
    segment rectangles, no duplicate or overlapping loops. Each unioned region then
    contributes its exterior ring as a POCKET BOUNDARY and each of its interior rings
    as an ISLAND (the raised centre land VCarve must leave standing). Redundant
    collinear vertices are dropped within POCKET_SIMPLIFY_TOL_MM.

    Loud (P0) via _gate_pocket_loops on anything VCarve would choke on: a
    self-intersecting ring, an island not strictly inside exactly one boundary, two
    overlapping boundaries, or an area drift past POCKET_AREA_PARITY_TOL_MM2.
    Returns ([], []) for a part with no pocket."""
    from shapely.ops import unary_union
    lumps = ex._explode(pocket_geom)
    if not lumps:
        return [], []
    merged = unary_union(lumps)
    regions = ex._explode(merged)
    if not regions:
        raise ValueError(
            f"lid part {pid!r}: unioning the rebate pocket produced no polygon "
            f"(geom {merged.geom_type}) — refusing to emit an empty pocket (P0)")

    boundaries, islands = [], []
    for g in regions:
        if not g.is_valid:
            raise ValueError(
                f"lid part {pid!r}: unioned rebate region is invalid "
                f"({shapely_explain(g)}) — refusing to emit it (P0)")
        ext = _drop_collinear(ex._ring_coords(g.exterior))
        if len(ext) < 3:
            raise ValueError(
                f"lid part {pid!r}: a unioned rebate region collapsed to "
                f"{len(ext)} vertices (P0)")
        boundaries.append(ext)
        for ring in g.interiors:
            isl = _drop_collinear(ex._ring_coords(ring))
            if len(isl) >= 3:
                islands.append(isl)
    _gate_pocket_loops(boundaries, islands, merged, pid)
    return boundaries, islands


def shapely_explain(g):
    """One-line reason a shapely geometry is invalid (best-effort, for error text)."""
    try:
        from shapely.validation import explain_validity
        return explain_validity(g)
    except Exception:                       # pragma: no cover - diagnostics only
        return "invalid"


def _gate_pocket_loops(boundaries, islands, source_geom, pid):
    """P0 gate on the emitted POCKET vectors — everything VCarve needs to turn ONE
    layer selection into ONE correct Pocket toolpath:
      1. every ring is a simple (non-self-intersecting) closed polygon;
      2. no boundary overlaps another boundary (they are disjoint regions);
      3. every island lies strictly inside EXACTLY one boundary (island parity), and
         no island overlaps another island;
      4. the even-odd region the rings describe reproduces `source_geom`'s area to
         POCKET_AREA_PARITY_TOL_MM2 (geometry fidelity: the cleanup must not move
         the pocket)."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    def _poly(cs, what, i):
        p = Polygon(cs)
        if not p.is_valid or p.is_empty:
            raise ValueError(
                f"lid part {pid!r}: POCKET {what} ring #{i} is not a simple closed "
                f"polygon ({shapely_explain(p)}) — refusing to emit it (P0)")
        return p

    bp = [_poly(cs, "boundary", i) for i, cs in enumerate(boundaries)]
    ip = [_poly(cs, "island", i) for i, cs in enumerate(islands)]

    for i in range(len(bp)):
        for j in range(i + 1, len(bp)):
            ov = bp[i].intersection(bp[j]).area
            if ov > 1e-6:
                raise ValueError(
                    f"lid part {pid!r}: POCKET boundary rings #{i} and #{j} overlap "
                    f"by {ov:.4f} mm^2 — VCarve would nest them wrong (P0)")
    for i in range(len(ip)):
        for j in range(i + 1, len(ip)):
            ov = ip[i].intersection(ip[j]).area
            if ov > 1e-6:
                raise ValueError(
                    f"lid part {pid!r}: POCKET island rings #{i} and #{j} overlap by "
                    f"{ov:.4f} mm^2 (P0)")
    for i, isl in enumerate(ip):
        hosts = [j for j, b in enumerate(bp) if b.contains(isl)]
        if len(hosts) != 1:
            raise ValueError(
                f"lid part {pid!r}: POCKET island ring #{i} sits inside "
                f"{len(hosts)} boundary rings (expected exactly 1) — island parity "
                f"breach, VCarve cannot auto-detect it (P0)")

    net = unary_union(bp)
    if ip:
        net = net.difference(unary_union(ip))
    drift = abs(net.area - source_geom.area)
    if drift > POCKET_AREA_PARITY_TOL_MM2:
        raise ValueError(
            f"lid part {pid!r}: emitted POCKET rings enclose {net.area:.4f} mm^2 but "
            f"the source rebate region is {source_geom.area:.4f} mm^2 "
            f"(drift {drift:.4f} mm^2 > {POCKET_AREA_PARITY_TOL_MM2}) — refusing to "
            f"emit a moved pocket (P0)")


def _pocket_cut_coincidence(placed_part, tol_mm=0.001, min_share_mm=0.05):
    """Where an emitted POCKET ring runs ON TOP of a CUT_THROUGH ring of the SAME
    placed part (the rebate legitimately reaches the window/profile edges, and
    geometry fidelity wins over selection comfort — we never offset a pocket loop
    away from the real edge). Returns one record per coincident POCKET ring so the
    shop guide can warn: at these edges, CLICK-selecting picks an ambiguous vector —
    use "select all vectors on layer" instead."""
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    cut = [LineString(cs + [cs[0]]) for cs in placed_part["cut_loops"] if len(cs) >= 3]
    if not cut:
        return []
    cu = unary_union(cut).buffer(tol_mm)
    out = []
    rings = ([("boundary", cs) for cs in placed_part["pocket_boundaries"]]
             + [("island", cs) for cs in placed_part["pocket_islands"]])
    for i, (kind, cs) in enumerate(rings):
        ls = LineString(cs + [cs[0]])
        shared = ls.intersection(cu).length
        if shared > min_share_mm:
            out.append({"part_id": placed_part["part_id"], "ring_index": i,
                        "kind": kind, "shared_mm": round(shared, 3),
                        "ring_length_mm": round(ls.length, 3),
                        "shared_pct": round(100.0 * shared / ls.length, 2)})
    return out


def _build_placed_lid_part(part, packed_poly, ang, X, Y,
                           despike_cut=False):
    """One placed lid part's DXF/PDF payload in SHEET FRAME. Transforms the part's
    profile and its rebate POCKET (panels_base only) through the packer's affine.
    The cut rings are classified SEMANTICALLY: the part's exterior ring ->
    cut_outer_loops (release cut), its interior rings -> cut_inner_loops (window
    cutouts) — per PART, so a part nested inside another part's window still
    classifies as OUTER. NO drill circles (F1 is hand-drilled).
    With `despike_cut` (the pb nest, sheets 06/07 ONLY) the cut rings additionally
    get the gated zero-width needle-spike removal (_despike_cut_ring). Returns the
    placed_part dict."""
    xf = _placement_xf(packed_poly, ang, X, Y)
    placed_profile = xf(packed_poly)
    # Rotating an intricate holder outline (7 interiors) can nudge one vertex into a
    # sub-nanometer self-intersection. buffer(0) is numerical hygiene, NOT a P0
    # fallback — it must recover a SINGLE Polygon with the SAME area + interior count
    # (loud if the cleanup materially changes topology).
    if not placed_profile.is_valid:
        pre_area = placed_profile.area
        pre_interiors = (len(list(placed_profile.interiors))
                         if placed_profile.geom_type == "Polygon" else -1)
        cleaned = placed_profile.buffer(0)
        if (cleaned.geom_type != "Polygon" or not cleaned.is_valid
                or abs(cleaned.area - pre_area) > 1e-3
                or len(list(cleaned.interiors)) != pre_interiors):
            raise ValueError(
                f"lid part {part.part_id!r}: cleaning the rotated profile changed its "
                f"topology (geom {cleaned.geom_type}, area {cleaned.area:.4f} vs "
                f"{pre_area:.4f}) — refusing to emit a distorted cut loop (P0)")
        placed_profile = cleaned
    cut_loops = _poly_cut_loops(placed_profile, part.part_id)

    cut_despike = []
    if despike_cut:
        despiked = []
        for k, coords in enumerate(cut_loops):
            pts, recs = _despike_cut_ring(coords, part.part_id, k)
            despiked.append(pts)
            for r in recs:
                cut_despike.append(dict(r, ring_index=k))
        cut_loops = despiked

    pocket_boundaries, pocket_islands = [], []
    if part.pocket_poly is not None and not part.pocket_poly.is_empty:
        pocket_boundaries, pocket_islands = _pocket_cut_loops(
            xf(part.pocket_poly), part.part_id)

    # `pocket_loops` is the emission ORDER for the single POCKET layer: boundaries
    # first, then the islands they host (the two split lists stay available for the
    # parity gates, the PDF weighting, and the coincidence audit). _poly_cut_loops
    # returns [exterior] + interiors, so the OUTER/INNER split is positional — the
    # part's own ring roles, independent of how the packer nested it on the sheet.
    return {"part_id": part.part_id,
            "cut_outer_loops": cut_loops[:1],
            "cut_inner_loops": cut_loops[1:],
            "cut_loops": cut_loops,
            "cut_despike": cut_despike,
            "pocket_boundaries": pocket_boundaries,
            "pocket_islands": pocket_islands,
            "pocket_loops": pocket_boundaries + pocket_islands,
            "circles": []}


def build_lid_sheets(seam_mode=DEFAULT_SEAM_MODE,
                     width_mm=PRODUCTION_SIGN_W_MM,
                     height_mm=PRODUCTION_SIGN_H_MM):
    """Build the nested LID + POLYCARB sheet layouts (pages 06+), in SHEET FRAME.
    Returns ({nest: {sheet_index: [placed_part dict, ...]}}, lid_meta). Three
    deterministic nests, each fidelity-gated against its committed golden (P0: HALT on
    drift): panels_base (holder A/B + the underside splices), top_design (A/B), and the
    polycarb panels (outlines corner-rounded to r3.7). NO drills on any lid sheet —
    the F1 Ø7.5 clearance bores are hand-drilled. Loud (P0) if any
    big lid half does NOT fit one 4x8 sheet, if a polycarb round drops metal, or if a
    polycarb part carries an interior cutout (they must be pure release loops)."""
    parts, _meta = ex.build_parts(seam_mode, width_mm, height_mm)
    by = {p.part_id: p for p in parts}

    # STOP + report: each big lid half MUST fit one 4x8 sheet at a
    # deterministic packer rotation. Never silently split / scale / hand-rotate.
    for pid in LID_BIG_HALVES:
        if pid not in by:
            raise ValueError(
                f"expected lid half {pid!r} in the part list (hard error, P0)")
        if not _fits_4x8_at_some_rotation(by[pid].cut_poly):
            w, h = by[pid].bbox_wh
            raise ValueError(
                f"lid half {pid} ({w:.1f}x{h:.1f} mm) does NOT fit a 4x8 sheet "
                f"({LID_SHEET_MM[0]:.1f}x{LID_SHEET_MM[1]:.1f}) with the "
                f"{LID_NEST_EDGE_MARGIN_MM} mm edge margin at any packer rotation — "
                f"STOP (P0: do not split/scale a half; report it)")

    # (F1 clearance circles were dropped 2026-07-26 — hand-drilled; the fasteners /
    # hole_schedule single source still owns their xy for the hand-drill schedule.)
    fp = ex._Footprints(width_mm, height_mm)

    layouts = {}
    packed_by = {}     # nest -> {pid: packed_poly}

    # ---- panels_base nest: holder A/B + the underside splice plates -------------
    splice_ids = sorted(p.part_id for p in parts
                        if p.part_id.startswith("pb_splice_"))
    pb_items = ([("panels_base_A", by["panels_base_A"].cut_poly),
                 ("panels_base_B", by["panels_base_B"].cut_poly)]
                + [(pid, by[pid].cut_poly) for pid in splice_ids])
    packed_by["pb"] = {pid: poly for (pid, poly) in pb_items}
    pb_sheets = _nest_and_gate(pb_items, _PB_GOLDEN_PATH, "pb")

    # ---- top_design nest: top_design A/B (profile + window interiors, NO drills) --
    td_items = [("top_design_A", by["top_design_A"].cut_poly),
                ("top_design_B", by["top_design_B"].cut_poly)]
    packed_by["td"] = {pid: poly for (pid, poly) in td_items}
    td_sheets = _nest_and_gate(td_items, _TD_GOLDEN_PATH, "td")

    # ---- polycarb nest: every panel piece, corner-rounded to r3.7 -----------------
    poly_parts = [p for p in parts if p.material == POLYCARB_MATERIAL]
    if not poly_parts:
        raise ValueError("zero polycarb panels built (hard error, P0)")
    poly_round = {}
    poly_round_audit = {}
    for p in poly_parts:
        rp = round_polycarb_outline(p.cut_poly)
        poly_round[p.part_id] = rp
        # rounding must actually remove convex-corner material (not pass a sharp
        # corner through) AND leave an r-open shape (no convex corner sharper than r).
        area_removed = p.cut_poly.area - rp.area
        reopen_diff = rp.buffer(-POLYCARB_CORNER_RADIUS_MM, join_style=1).buffer(
            POLYCARB_CORNER_RADIUS_MM, join_style=1).symmetric_difference(rp).area
        poly_round_audit[p.part_id] = {"area_removed_mm2": area_removed,
                                       "reopen_diff_mm2": reopen_diff}
    poly_items = [(p.part_id, poly_round[p.part_id]) for p in poly_parts]
    packed_by["polycarb"] = dict(poly_items)
    # Rule: the polycarb pieces ship on ONE sheet in the hand-packed
    # arrangement. The per-piece transforms are pinned DATA from the golden (fitted
    # off the reference PDF), applied to OUR rounded outlines — no packer involved.
    # placed = translate(rotate(outline, rotation_deg, origin=(0,0)), dx, dy);
    # converted below to the packer's (X, Y, ang) convention _placement_xf expects
    # (rotate about origin, then bounds-min lands at (X, Y)).
    from shapely import affinity as _aff
    packed = _read_golden(_POLYCARB_PACKED_GOLDEN_PATH, "polycarb_packed")
    gp = {e["part_id"]: e for e in packed["placements"]}
    if sorted(gp) != sorted(pid for pid, _ in poly_items):
        raise ValueError(
            f"polycarb packed golden ids {sorted(gp)} != built panel ids "
            f"{sorted(pid for pid, _ in poly_items)} (hard error, P0)")
    placements = []
    placed_geoms = {}
    for pid, outline in poly_items:
        e = gp[pid]
        ang = float(e["rotation_deg"])
        rot = _aff.rotate(outline, ang, origin=(0, 0))
        placed = _aff.translate(rot, float(e["dx"]), float(e["dy"]))
        X = rot.bounds[0] + float(e["dx"])
        Y = rot.bounds[1] + float(e["dy"])
        w = placed.bounds[2] - placed.bounds[0]
        h = placed.bounds[3] - placed.bounds[1]
        placed_geoms[pid] = placed
        placements.append((pid, X, Y, w, h, None, ang))
    # P0 gates on the pinned packing: on-sheet + pairwise no-overlap. The wood-nest
    # gap/margin contract does NOT govern this sheet — measure and report instead.
    sw, sh = LID_SHEET_MM
    min_edge = float("inf")
    for pid, g in placed_geoms.items():
        b = g.bounds
        edge = min(b[0], b[1], float(sw) - b[2], float(sh) - b[3])
        min_edge = min(min_edge, edge)
        if edge < 0.0:
            raise ValueError(
                f"polycarb packed piece {pid} exceeds the 4x8 sheet by "
                f"{-edge:.3f} mm (hard error, P0)")
    min_gap, min_gap_pair = float("inf"), None
    thin_gaps = []
    pids_sorted = sorted(placed_geoms)
    for i in range(len(pids_sorted)):
        for j in range(i + 1, len(pids_sorted)):
            a_, b_ = placed_geoms[pids_sorted[i]], placed_geoms[pids_sorted[j]]
            ov = a_.intersection(b_).area
            if ov > POLYCARB_PACKED_OVERLAP_EPS_MM2:
                raise ValueError(
                    f"polycarb packed pieces {pids_sorted[i]}/{pids_sorted[j]} "
                    f"OVERLAP by {ov:.3f} mm^2 (hard error, P0)")
            d = a_.distance(b_)
            if d < min_gap:
                min_gap, min_gap_pair = d, (pids_sorted[i], pids_sorted[j])
            if d < POLYCARB_PACKED_THIN_GAP_MM:
                thin_gaps.append((pids_sorted[i], pids_sorted[j], round(d, 3)))
    polycarb_packed_audit = {
        "min_gap_mm": round(min_gap, 3),
        "min_gap_pair": list(min_gap_pair),
        "min_edge_margin_mm": round(min_edge, 3),
        "thin_gaps_lt_bit": thin_gaps,
    }
    print(f"POLYCARB PACKED (hand-packed, pinned): 1 sheet, {len(placements)} pieces; "
          f"min piece gap {min_gap:.2f} mm {min_gap_pair}, min edge margin "
          f"{min_edge:.2f} mm"
          + (f"; WARNING thin gaps < {POLYCARB_PACKED_THIN_GAP_MM} mm: "
             f"{thin_gaps} (shared-edge cut!)" if thin_gaps else
             "; no gap under the 1/4\" bit"))
    poly_sheets = [placements]

    # ---- assemble placed-part payloads per nest, SHEET FRAME --------------------
    pocket_depth_seen = set()

    def _lay(nest, sheets):
        out = {}
        for si, placements in enumerate(sheets, start=1):
            placed = []
            for pl in placements:
                pid, X, Y, _w, _h, _poly, ang = pl
                part = by[pid]
                # Needle-spike removal is scoped to the pb nest (sheets 06/07) —
                # td/polycarb rings ship untouched (diagnosed clean 2026-07-26).
                pp = _build_placed_lid_part(part, packed_by[nest][pid], ang, X, Y,
                                            despike_cut=(nest == "pb"))
                if nest == "polycarb" and pp["cut_inner_loops"]:
                    raise ValueError(
                        f"polycarb part {pid!r} carries "
                        f"{len(pp['cut_inner_loops'])} interior cutout loop(s) — "
                        f"sheets 10/11 assume pure release cuts on one CUT_THROUGH "
                        f"layer; the assumption broke, STOP (P0)")
                placed.append(pp)
            out[si] = placed
        return out

    layouts["pb"] = _lay("pb", pb_sheets)
    layouts["td"] = _lay("td", td_sheets)
    layouts["polycarb"] = _lay("polycarb", poly_sheets)

    pocket_ring_counts = {}
    pocket_coincidence = []
    cut_despike = {}
    for si, si_parts in layouts["pb"].items():
        for pp in si_parts:
            if pp["cut_despike"]:
                cut_despike[pp["part_id"]] = {"sheet_index": si,
                                              "spikes": pp["cut_despike"]}
            if pp["pocket_loops"]:
                pocket_depth_seen.add(POCKET_REBATE_DEPTH_MM)
                pocket_ring_counts[pp["part_id"]] = {
                    "sheet_index": si,
                    "boundaries": len(pp["pocket_boundaries"]),
                    "islands": len(pp["pocket_islands"]),
                }
                pocket_coincidence.extend(_pocket_cut_coincidence(pp))

    # polycarb global-frame footprints for the PLACEMENT map (where each piece lives).
    poly_map = {"silhouette": fp.sil,
                "panels": [{"id": p.part_id, "poly": p.cut_poly} for p in poly_parts],
                "sign_wh_mm": (float(width_mm), float(height_mm))}

    # ---- per-panel SIDE assignment for the side ASSEMBLY maps ---------------------
    # Geometric, against the SAME seam split panels_base A/B derive from. A panel
    # overlapping BOTH halves past the straddle budget is flagged (never silently
    # assigned); one with no meaningful overlap at all is a hard error (P0). The GT
    # panel JSON carries NO side field (id + polygon only, checked 2026-07-26), so
    # geometry is the single source of side truth.
    seam = ex.seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
    halves = ex._split_sil_by_seam(fp, seam)
    polycarb_sides = {"A": [], "B": [], "straddle": []}
    for p in sorted(poly_parts, key=lambda q: q.part_id):
        a_mm2 = p.cut_poly.intersection(halves["A"]).area
        b_mm2 = p.cut_poly.intersection(halves["B"]).area
        if max(a_mm2, b_mm2) <= POLYCARB_SIDE_STRADDLE_EPS_MM2:
            raise ValueError(
                f"polycarb panel {p.part_id!r} overlaps NEITHER seam half "
                f"(A {a_mm2:.3f} / B {b_mm2:.3f} mm^2) — cannot side-assign it for "
                f"the assembly maps (hard error, P0)")
        if min(a_mm2, b_mm2) > POLYCARB_SIDE_STRADDLE_EPS_MM2:
            polycarb_sides["straddle"].append(p.part_id)
            print(f"POLYCARB SEAM-STRADDLE: panel {p.part_id} overlaps BOTH halves "
                  f"(A {a_mm2:.1f} mm^2 / B {b_mm2:.1f} mm^2) — drawn on BOTH side "
                  f"pages with a SEAM flag; side assignment needs a design call")
        elif a_mm2 >= b_mm2:
            polycarb_sides["A"].append(p.part_id)
        else:
            polycarb_sides["B"].append(p.part_id)
    print(f"POLYCARB SIDES: A={len(polycarb_sides['A'])} {polycarb_sides['A']}  "
          f"B={len(polycarb_sides['B'])} {polycarb_sides['B']}  "
          f"straddle={len(polycarb_sides['straddle'])} "
          f"{polycarb_sides['straddle']}")

    # panel id -> cut sheet (S1/S2), straight from the gated nest placements.
    polycarb_sheet_of = {}
    for si, placements in enumerate(poly_sheets, start=1):
        for pl in placements:
            polycarb_sheet_of[pl[0]] = si

    lid_meta = {
        "pb_sheet_count": len(pb_sheets),
        "td_sheet_count": len(td_sheets),
        "polycarb_sheet_count": len(poly_sheets),
        "splice_count": len(splice_ids),
        # F1 dropped from the cut files 2026-07-26 (hand-drilled) — kept as explicit
        # zeros so downstream consumers see the deliberate removal, not a KeyError.
        "f1_per_half": 0,
        "f1_total": 0,
        "pocket_depth_mm": POCKET_REBATE_DEPTH_MM,
        "pocket_layer": POCKET_REBATE_LAYER,
        # per-part boundary/island ring counts + the edges where a POCKET ring runs
        # ON a CUT_THROUGH ring (unavoidable: the rebate reaches those edges). The
        # shop guide turns this into "don't click there — select the layer".
        "pocket_ring_counts": pocket_ring_counts,
        "pocket_coincidence": pocket_coincidence,
        # zero-width CUT_THROUGH needle spikes removed at the export layer (pb
        # sheets 06/07 only), with per-spike length / dev / enclosed-area audit.
        "cut_despike": cut_despike,
        "polycarb_piece_count": len(poly_parts),
        "polycarb_corner_radius_mm": POLYCARB_CORNER_RADIUS_MM,
        "polycarb_round_audit": poly_round_audit,
        "polycarb_map": poly_map,
        # side ASSEMBLY maps: geometric side-of-seam per panel + panel -> cut sheet
        # (all pieces on the ONE packed sheet since 2026-07-29).
        "polycarb_sides": polycarb_sides,
        "polycarb_sheet_of": polycarb_sheet_of,
        # hand-packing audit (the wood-nest contract does not govern this sheet).
        "polycarb_packed_audit": polycarb_packed_audit,
        "nest_gap_mm": LID_NEST_GAP_MM,
        "edge_margin_mm": LID_NEST_EDGE_MARGIN_MM,
        "grid_mm": LID_NEST_GRID_MM,
    }
    return layouts, lid_meta


# The GT json the string plan lives in. The per_panel/pucks LOADERS live in the
# LOCKED component te_sign_v3_back_panel (untouchable); the string-plan reader
# therefore reads the GT json directly from this module (same file, same mm
# space) — deliberate and documented, NOT a fork of the single source.
_GT_JSON_PATH = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..", "00_gt", "te_sign_v3_ribs_panels.json"))

# jump endpoints vs string_order endpoints: both are the SAME designer floats
# rounded to 0.1 mm at export, so they must agree to well under the rounding
# quantum. Half a quantum catches any real mismatch (a wrong LED is many mm off).
_STRING_ENDPOINT_TOL_MM = 0.05


def _norm_pid(raw):
    """'P1' -> 'P01' (the polycarb-map id scheme); non-Pnn ids pass through."""
    raw = str(raw).strip()
    return f"P{int(raw[1:]):02d}" if raw[1:].isdigit() else raw


def load_led_string_plan(path=None):
    """The MANUAL WIRING PLAN from the GT (designer string-planner export,
    additive `leds.string_plan` / `string_order` / `string_puck_order` blocks,
    installed 2026-07-29): each seam side is ONE continuous string; inside a
    panel the string follows that panel's per_panel strand (forward for
    entry='start', reversed for entry='end'); between panels it hops with a wire
    jump. Returns, per side:
        {"segments": [{"id": "P09", "reversed": False, "points": [(x, y), ...]},
                      ...],                       # traversal order == wiring order
         "jumps": [{"from_id", "to_id", "from", "to", "len_mm"}, ...],
         "entry_panel", "term_panel", "led_count",
         "run_mm", "jump_mm", "total_mm"}
    Every claim in the plan is CROSS-CHECKED against the GT's own geometry
    (hard errors, P0 — never a silently wrong shop document):
      * all three string blocks present, both sides;
      * string_order covers led_count LEDs per side and A+B == every GT LED;
      * each in-panel run is EXACTLY that panel's per_panel strand, forward or
        reversed per the entry field (coordinate identity);
      * jumps: one per panel transition, panels matching the plan order, both
        endpoints matching the adjacent runs' end/start LEDs (<= 0.05 mm)."""
    import json as _json
    with open(path or _GT_JSON_PATH, "r", encoding="utf-8") as f:
        gt = _json.load(f)
    leds = gt.get("leds") or {}
    plan, order = leds.get("string_plan"), leds.get("string_order")
    if not plan or not order:
        raise ValueError(
            "GT carries no string plan (leds.string_plan/string_order) — plan "
            "the wiring in the panel designer and install the export (hard error, P0)")
    strands = {_norm_pid(s["panel"]): s["points"]
               for s in back_panel.load_led_strands_mm(path)}
    n_total = 0
    out = {}
    for side in ("A", "B"):
        if side not in plan or side not in order:
            raise ValueError(f"string plan is missing side {side} (P0)")
        p, o = plan[side], order[side]
        if len(o) != int(p["led_count"]):
            raise ValueError(
                f"side {side}: string_order carries {len(o)} LEDs but the plan "
                f"says led_count={p['led_count']} (P0)")
        # group the resolved order into consecutive same-panel runs.
        segments = []
        for e in o:
            pid = _norm_pid(e["panel"])
            pt = (float(e["x_mm"]), float(e["y_mm"]))
            if segments and segments[-1]["id"] == pid:
                segments[-1]["points"].append(pt)
            else:
                segments.append({"id": pid, "points": [pt]})
        plan_seq = [( _norm_pid(s["panel_id"]), s["entry"]) for s in p["order"]]
        if [s["id"] for s in segments] != [pid for (pid, _e) in plan_seq]:
            raise ValueError(
                f"side {side}: string_order panel sequence "
                f"{[s['id'] for s in segments]} != plan order "
                f"{[pid for (pid, _e) in plan_seq]} (P0)")
        # each run must BE that panel's per_panel strand, forward or reversed.
        for seg, (_pid, entry) in zip(segments, plan_seq):
            want = strands.get(seg["id"])
            if want is None:
                raise ValueError(f"side {side}: {seg['id']} has no per_panel "
                                 f"strand in the GT (P0)")
            want = list(want) if entry == "start" else list(reversed(want))
            got = seg["points"]
            if len(got) != len(want) or any(
                    abs(gx - wx) > _STRING_ENDPOINT_TOL_MM
                    or abs(gy - wy) > _STRING_ENDPOINT_TOL_MM
                    for (gx, gy), (wx, wy) in zip(got, want)):
                raise ValueError(
                    f"side {side}: {seg['id']} run does not match its per_panel "
                    f"strand ({entry!r} traversal) — the plan and the GT "
                    f"geometry disagree (P0)")
            seg["reversed"] = (entry == "end")
        # jumps: one per transition, panels + both endpoints cross-checked.
        jumps_raw = p.get("jumps") or []
        if len(jumps_raw) != len(segments) - 1:
            raise ValueError(
                f"side {side}: {len(jumps_raw)} jumps for {len(segments)} "
                f"panel runs (expected {len(segments) - 1}) (P0)")
        jumps = []
        for k, j in enumerate(jumps_raw):
            fid, tid = _norm_pid(j["from_panel"]), _norm_pid(j["to_panel"])
            frm = (float(j["from_mm"][0]), float(j["from_mm"][1]))
            to = (float(j["to_mm"][0]), float(j["to_mm"][1]))
            a_end = segments[k]["points"][-1]
            b_start = segments[k + 1]["points"][0]
            if fid != segments[k]["id"] or tid != segments[k + 1]["id"] \
                    or abs(frm[0] - a_end[0]) > _STRING_ENDPOINT_TOL_MM \
                    or abs(frm[1] - a_end[1]) > _STRING_ENDPOINT_TOL_MM \
                    or abs(to[0] - b_start[0]) > _STRING_ENDPOINT_TOL_MM \
                    or abs(to[1] - b_start[1]) > _STRING_ENDPOINT_TOL_MM:
                raise ValueError(
                    f"side {side} jump {k + 1} ({fid}->{tid}) does not connect "
                    f"the adjacent runs' exit/entry LEDs (P0)")
            jumps.append({"from_id": fid, "to_id": tid, "from": frm, "to": to,
                          "len_mm": float(j["len_mm"])})
        out[side] = {
            "segments": segments,
            "jumps": jumps,
            "entry_panel": _norm_pid(p["entry_panel"]),
            "term_panel": _norm_pid(p["term_panel"]),
            "led_count": int(p["led_count"]),
            "run_mm": float(p["run_mm"]),
            "jump_mm": float(p["jump_mm"]),
            "total_mm": float(p["total_mm"]),
        }
        n_total += len(o)
    n_pos = len(back_panel.load_led_positions_mm(path))
    if n_total != n_pos:
        raise ValueError(
            f"string plan covers {n_total} LEDs but the GT has {n_pos} "
            f"positions — refusing to draw an incomplete wiring map (P0)")
    return out


def _build_led_paths(halves):
    """Per-side ordered LED wiring paths from THE STRING PLAN in the GT
    (load_led_string_plan — validated against the per_panel geometry). Adds the
    seam-half containment check the plan itself cannot express: every LED of a
    side's string must sit inside THAT side's seam half (hard error, P0)."""
    from shapely.geometry import Point
    paths = load_led_string_plan()
    for side in ("A", "B"):
        hp = halves[side].buffer(1e-6)
        for seg in paths[side]["segments"]:
            for (x, y) in seg["points"]:
                if not hp.contains(Point(x, y)):
                    raise ValueError(
                        f"string side {side} panel {seg['id']} LED "
                        f"({x:.1f},{y:.1f}) is not inside seam half {side} — "
                        f"the wiring plan crosses the seam (hard error, P0)")
    return paths


# --------------------------------------------------------------------------- #
#  Build the ordered addendum list for one global frame
# --------------------------------------------------------------------------- #
def build_addendums(seam_mode=DEFAULT_SEAM_MODE,
                    width_mm=PRODUCTION_SIGN_W_MM,
                    height_mm=PRODUCTION_SIGN_H_MM):
    """Build the 3 ordered Addendum objects + a counts/meta dict, in the GLOBAL
    mm frame. Raises loudly (P0) on any sanity breach: zero LEDs, a feature that
    does not route to exactly one half, a per-half fastener count != 4, a dowel
    routed total != the axes-source count, a center not strictly inside its half, a
    brace count != 4, or a non-closed/invalid loop."""
    fp = ex._Footprints(width_mm, height_mm)
    seam = ex.seams.get_seam_polyline(seam_mode, sign_wh_mm=(width_mm, height_mm))
    halves = ex._split_sil_by_seam(fp, seam)

    for side in ("A", "B"):
        _validate_profile(halves[side], side)

    # ---- LEDs (all of them; count DERIVED from the GT JSON, never hardcoded) ----
    leds = back_panel.load_led_positions_mm()
    if not leds:
        raise ValueError("zero LEDs loaded — nothing to pocket (hard error, P0)")
    led_by_half = _route_exactly_one(leds, halves, "LED positions")
    routed_total = len(led_by_half["A"]) + len(led_by_half["B"])
    if routed_total != len(leds):
        raise ValueError(
            f"LED routing lost/gained points: routed {routed_total} != loaded "
            f"{len(leds)}")

    # ---- F2 base fasteners — the SAME code path the exporter uses so xy MATCH ----
    n = ex.stack._validate_wall_layer_count(
        ex._resolve_wall_layer_count(fp, seam, halves))
    base_marks = ex._base_fastener_marks(fp, seam, n)
    if not base_marks["screw2"]:
        raise ValueError(
            "zero F2 base fasteners placed — the two-tier fastening path produced "
            "no screw2 axes (hard error, P0)")
    fast_by_half = _route_exactly_one(
        base_marks["screw2"], halves, "F2 base fasteners")
    for side in ("A", "B"):
        if len(fast_by_half[side]) != 4:
            raise ValueError(
                f"BP_{side}: expected 4 F2 fasteners, got "
                f"{len(fast_by_half[side])}")

    # ---- Dowel BLIND registration pockets (front / LED-mount face) -------------
    # SINGLE source with the Fusion back panel: the SAME groove (pb_border + fit
    # from the fastener defaults) and the SAME dowels.back_panel_pockets path, so
    # the pocket xy + depth MATCH the component's cuts. Every axis routes to exactly
    # one half (P0) and the routed total == the axes-source count.
    pockets = ex.dowels.back_panel_pockets(
        width_mm, height_mm, seam, groove_w=DOWEL_GROOVE_W_MM)
    dowel_depth = float(pockets["A"]["depth_mm"])
    if abs(dowel_depth - DOWEL_POCKET_DEPTH_MM) > 1e-9:
        raise ValueError(
            f"dowel pocket depth drift: back_panel_pockets says {dowel_depth} but "
            f"DOWEL_POCKET_DEPTH_MM={DOWEL_POCKET_DEPTH_MM} (single-source breach)")
    dowel_axes_all = [tuple(p) for h in ("A", "B") for p in pockets[h]["holes_mm"]]
    if not dowel_axes_all:
        raise ValueError("zero dowel pocket axes — nothing to route (hard error, P0)")
    dowel_by_half = _route_exactly_one(dowel_axes_all, halves, "dowel pocket axes")
    dowel_routed = len(dowel_by_half["A"]) + len(dowel_by_half["B"])
    if dowel_routed != len(dowel_axes_all):
        raise ValueError(
            f"dowel routing lost/gained axes: routed {dowel_routed} != source "
            f"{len(dowel_axes_all)}")

    # ---- Back braces (splice plates) — through-cut outlines, global frame ------
    braces = ex._back_braces(fp, seam, seam_mode)
    if len(braces) != ex.BACK_BRACE_COUNT:
        raise ValueError(
            f"expected {ex.BACK_BRACE_COUNT} back braces, got {len(braces)} "
            f"(hard error, P0)")
    for i, b in enumerate(braces, start=1):
        _validate_closed_loop(b, f"back_brace_{i:02d}")

    # ---- Wall cut sheets (pages 04+) — nested 4x8 sheets, SHEET FRAME ------------
    wall_sheet_layouts, wall_meta, wall_assembly_map = build_wall_sheets(
        seam_mode, width_mm, height_mm)
    # Every produced nested sheet MUST have exactly one walls_sheet registry page and
    # vice versa (P0: no sheet silently dropped, no empty page emitted). REGISTRY's
    # wall page count is derived from the golden; the fidelity gate guarantees the
    # runtime nest matches the golden, so these sets must be identical.
    produced_sheets = set(wall_sheet_layouts)
    registry_sheets = {spec["sheet_index"] for spec in REGISTRY
                       if spec["kind"] == "walls_sheet"}
    if produced_sheets != registry_sheets:
        raise ValueError(
            f"wall sheet mismatch: nest produced sheets {sorted(produced_sheets)} but "
            f"the registry has wall pages for {sorted(registry_sheets)} — re-capture "
            f"the golden / registry after a nest change (hard error, P0)")

    # ---- Wall-board LABELS — PDF-only S-I-L / SIL scheme -------
    # Derived ONCE from the assembly-map geometry; annotate each board dict with its
    # label and expose the full map + group index in meta for the PDFs + tests.
    wall_part_ids = [b["part_id"] for boards in wall_sheet_layouts.values()
                     for b in boards]
    wall_label_map, wall_group_index = build_wall_label_map(
        wall_assembly_map, wall_part_ids)
    for boards in wall_sheet_layouts.values():
        for b in boards:
            b["label"] = wall_label_map[b["part_id"]]
    wall_assembly_map["group_index"] = wall_group_index

    # ---- LID + POLYCARB cut sheets (pages 06+) — nested 4x8 sheets, SHEET FRAME --
    lid_layouts, lid_meta = build_lid_sheets(seam_mode, width_mm, height_mm)
    # Every produced nested lid/polycarb sheet MUST have exactly one nested_sheet
    # registry page and vice versa (P0: no sheet silently dropped / no empty page).
    produced_lid = {(spec_nest, si)
                    for spec_nest, sheets in lid_layouts.items()
                    for si in sheets}
    registry_lid = {(spec["nest"], spec["sheet_index"]) for spec in REGISTRY
                    if spec["kind"] == "nested_sheet"}
    if produced_lid != registry_lid:
        raise ValueError(
            f"lid sheet mismatch: nest produced {sorted(produced_lid)} but the "
            f"registry has nested pages for {sorted(registry_lid)} — re-capture the "
            f"lid goldens / registry after a nest change (hard error, P0)")

    # ---- assemble the addendums in registry order ----
    addendums = []
    for spec in REGISTRY:
        side = spec["half"]
        kind = spec["kind"]
        circles = []
        profile = None
        loops = []
        boards = []
        placed_parts = []
        nest = spec.get("nest")
        sheet_index = spec.get("sheet_index")
        if kind == "front":
            # (no fasteners, no dowels): the back-panel sheets
            # carry the half PROFILE (CUT_THROUGH_OUTER) + the LED dip pockets
            # (POCKET_D1.5_LED) and NOTHING else. The dowel registration pockets
            # and F2 clearance holes stay validated above (design truth) but are
            # NOT emitted — those features exist on the already-cut old fronts.
            half_poly = halves[side]
            if list(half_poly.interiors):
                raise ValueError(
                    f"backpanel_{side}: the half profile unexpectedly carries "
                    f"{len(list(half_poly.interiors))} interior ring(s) — the "
                    f"LED-only sheet assumes a windowless outline (P0)")
            page_bbox = half_poly.bounds
            circles = [(x, y, LED_DIP_RADIUS_MM, POCKET_LED_LAYER, POCKET_LED_ACI)
                       for (x, y) in led_by_half[side]]
            profile = half_poly
            _assert_centers_inside(circles, half_poly, side)
        elif kind == "braces_profile":
            loops = [(b, BRACE_CUT_LAYER, BRACE_CUT_ACI) for b in braces]
            page_bbox = (min(b.bounds[0] for b in braces),
                         min(b.bounds[1] for b in braces),
                         max(b.bounds[2] for b in braces),
                         max(b.bounds[3] for b in braces))
        elif kind == "walls_sheet":
            boards = wall_sheet_layouts[sheet_index]
            # sheet frame: origin bottom-left of the physical 4x8 sheet.
            page_bbox = (0.0, 0.0, float(BB_SHEET_MM[0]), float(BB_SHEET_MM[1]))
        elif kind == "nested_sheet":
            placed_parts = lid_layouts[nest][sheet_index]
            # sheet frame: origin bottom-left of the physical 4x8 sheet.
            page_bbox = (0.0, 0.0, float(LID_SHEET_MM[0]), float(LID_SHEET_MM[1]))
        else:
            raise ValueError(f"unknown addendum kind {kind!r}")
        addendums.append(Addendum(spec["num"], side, kind, spec["slug"],
                                  circles, profile, page_bbox, loops,
                                  boards=boards, sheet_index=sheet_index,
                                  placed_parts=placed_parts, nest=nest,
                                  export_enabled=spec.get("export_enabled", True)))

    counts = {
        "led_A": len(led_by_half["A"]), "led_B": len(led_by_half["B"]),
        "fast_A": len(fast_by_half["A"]), "fast_B": len(fast_by_half["B"]),
        "dowel_A": len(dowel_by_half["A"]), "dowel_B": len(dowel_by_half["B"]),
        "brace": len(braces),
        "wall_board_total": wall_meta["board_total"],
        "wall_dowel": wall_meta["dowel_total"],
        "wall_screw2": wall_meta["screw2_total"],
        "wall_circle_total": wall_meta["circle_total"],
        "wall_relief_total": wall_meta["relief_total"],
        # lid + polycarb (pages 06+)
        "pb_sheets": lid_meta["pb_sheet_count"],
        "td_sheets": lid_meta["td_sheet_count"],
        "polycarb_sheets": lid_meta["polycarb_sheet_count"],
        "pb_splice": lid_meta["splice_count"],
        "pb_f1": lid_meta["f1_total"],
        "polycarb_pieces": lid_meta["polycarb_piece_count"],
    }
    # LED wiring paths for the per-side Assembly maps (the string plan,
    # installed in the GT 2026-07-29) — pure GT data, regenerates automatically
    # after a routing re-plan.
    led_paths = _build_led_paths(halves)
    for _s in ("A", "B"):
        _p = led_paths[_s]
        print(f"LED STRING {_s}: {_p['led_count']} LEDs, "
              f"{' -> '.join(seg['id'] for seg in _p['segments'])} "
              f"(entry {_p['entry_panel']}, term {_p['term_panel']}); "
              f"{len(_p['jumps'])} jumps; run {_p['run_mm']:.1f} + jumps "
              f"{_p['jump_mm']:.1f} = {_p['total_mm']:.1f} mm")

    meta = {
        "seam_mode": seam_mode,
        "width_mm": width_mm,
        "height_mm": height_mm,
        "led_total": len(leds),
        "led_paths": led_paths,
        "dowel_pocket_depth_mm": dowel_depth,
        "dowel_total": len(dowel_axes_all),
        "halves": halves,
        "counts": counts,
        "walls": wall_meta,
        "walls_assembly_map": wall_assembly_map,
        "walls_label_map": wall_label_map,
        "walls_group_index": wall_group_index,
        "lids": lid_meta,
    }
    return addendums, meta


# --------------------------------------------------------------------------- #
#  DXF writer — pure geometry, R2000, mm, $INSUNITS=4, closed LWPOLYLINE. NO TEXT.
# --------------------------------------------------------------------------- #
def write_dxf(addendum, out_dir, led_only=False):
    import ezdxf

    doc = ezdxf.new("R2000")
    doc.header["$INSUNITS"] = 4              # millimeters
    msp = doc.modelspace()

    # Wall cut sheets (04/05): one relieved closed LWPOLYLINE per board on CUT_THROUGH
    # + the transformed drill circles on DRILL_D6.35_THRU / DRILL_D7.5_THRU. SHEET
    # frame. NO TEXT (ids live in the PDF only), NO Ø12.7 (walls carry no F1).
    if addendum.kind == "walls_sheet":
        doc.layers.add(CUT_LAYER, color=CUT_ACI)
        seen = set()
        for board in addendum.boards:
            # `outline` is (x, y, bulge); ezdxf 'xyseb' -> (x, y, start_w, end_w, bulge).
            pts = [(x, y, 0.0, 0.0, b) for (x, y, b) in board["outline"]]
            msp.add_lwpolyline(pts, format="xyseb", close=True,
                               dxfattribs={"layer": CUT_LAYER})
            for (cx, cy, rad, layer, aci) in board["circles"]:
                if led_only and layer != POCKET_LED_LAYER:
                    continue
                if layer not in seen:
                    doc.layers.add(layer, color=aci)
                    seen.add(layer)
                msp.add_circle((float(cx), float(cy)), float(rad),
                               dxfattribs={"layer": layer})
        path = os.path.join(out_dir, addendum.dxf_filename)
        doc.saveas(path)
        return path

    # LID / POLYCARB cut sheets (06+): per placed part — pb/td split the profile by
    # operation (part exterior release loops on CUT_THROUGH_OUTER, window/cutout
    # interiors on CUT_THROUGH_INNER); polycarb keeps everything on plain
    # CUT_THROUGH (pure release cuts, gated at build time); the rebate POCKET rings
    # (boundaries first, then their islands) on POCKET_D6.35_POLYCARB_SEAT
    # (panels_base only). One layer per OPERATION, so a VCarve "select all vectors
    # on layer" is a complete toolpath selection. SHEET frame. NO TEXT; NO drills
    # of any kind (F1 + back-face bores are hand-drilled).
    if addendum.kind == "nested_sheet":
        seen = set()

        def _emit(coords_list, layer, aci):
            for coords in coords_list:
                if len(coords) >= 3:
                    if layer not in seen:
                        doc.layers.add(layer, color=aci)
                        seen.add(layer)
                    msp.add_lwpolyline(coords, close=True,
                                       dxfattribs={"layer": layer})

        for pp in addendum.placed_parts:
            if addendum.nest == "polycarb":
                _emit(pp["cut_loops"], CUT_LAYER, CUT_ACI)
            else:
                _emit(pp["cut_outer_loops"], CUT_OUTER_LAYER, CUT_OUTER_ACI)
                _emit(pp["cut_inner_loops"], CUT_INNER_LAYER, CUT_INNER_ACI)
            _emit(pp["pocket_loops"], POCKET_REBATE_LAYER, POCKET_REBATE_ACI)
        path = os.path.join(out_dir, addendum.dxf_filename)
        doc.saveas(path)
        return path

    # CUT profile (back-panel pages only): ONE closed LWPOLYLINE on
    # CUT_THROUGH_OUTER — a pure release cut (the halves carry no interior
    # windows, asserted at build), consistent with the 08/09 layer scheme.
    if addendum.profile is not None:
        doc.layers.add(CUT_OUTER_LAYER, color=CUT_OUTER_ACI)
        msp.add_lwpolyline(ex._ring_coords(addendum.profile.exterior), close=True,
                           dxfattribs={"layer": CUT_OUTER_LAYER})

    # Extra closed loops on their OWN layer: the 4 brace CUT_THROUGH outlines (03).
    # One LWPOLYLINE each.
    for (poly, layer, aci) in addendum.loops:
        if layer not in doc.layers:
            doc.layers.add(layer, color=aci)
        msp.add_lwpolyline(ex._ring_coords(poly.exterior), close=True,
                           dxfattribs={"layer": layer})

    # Circles (POCKET for LED dips, DRILL for fasteners/dowels) at finished diameter.
    seen = set()
    for (cx, cy, rad, layer, aci) in addendum.circles:
        if led_only and layer != POCKET_LED_LAYER:
            continue
        if layer not in seen:
            doc.layers.add(layer, color=aci)
            seen.add(layer)
        msp.add_circle((float(cx), float(cy)), float(rad),
                       dxfattribs={"layer": layer})

    path = os.path.join(out_dir, addendum.dxf_filename)
    doc.saveas(path)
    return path


# --------------------------------------------------------------------------- #
#  1:1 PDF writer — MediaBox = the page bbox + margin; outline hairline black,
#  pockets blue, drills green; ONE small title line in the margin OUTSIDE the part
#  bbox. Nothing else.
# --------------------------------------------------------------------------- #
def write_pdf(addendum, out_dir, led_only=False):
    from reportlab.pdfgen import canvas
    from reportlab.lib.units import mm as MM

    if addendum.kind == "walls_sheet":
        raise ValueError(
            "write_pdf is not for wall-sheet pages — pages 04/05 ship as the ASSEMBLY "
            "+ CLEAN PDFs via write_walls_pdfs (hard error, P0)")
    if addendum.kind == "nested_sheet":
        raise ValueError(
            "write_pdf is not for nested lid/polycarb sheet pages — pages 06+ ship "
            "via write_lid_pdfs (hard error, P0)")

    x0, y0, x1, y1 = addendum.page_bbox
    w = x1 - x0
    h = y1 - y0
    page_w = (w + 2 * PDF_MARGIN_MM) * MM
    page_h = (h + 2 * PDF_MARGIN_MM) * MM

    def X(x):
        return (x - x0 + PDF_MARGIN_MM) * MM

    def Y(y):
        return (y - y0 + PDF_MARGIN_MM) * MM

    path = os.path.join(out_dir, addendum.pdf_filename)
    c = canvas.Canvas(path, pagesize=(page_w, page_h))

    # CUT profile (black hairline).
    if addendum.profile is not None:
        c.setStrokeColorRGB(*_RGB_OUTLINE)
        c.setLineWidth(0.5)
        cs = ex._ring_coords(addendum.profile.exterior)
        p = c.beginPath()
        p.moveTo(X(cs[0][0]), Y(cs[0][1]))
        for (px, py) in cs[1:]:
            p.lineTo(X(px), Y(py))
        p.close()
        c.drawPath(p, stroke=1, fill=0)

    # Extra loops — brace outlines black hairline.
    for (poly, layer, _aci) in addendum.loops:
        c.setStrokeColorRGB(*_RGB_OUTLINE)
        c.setLineWidth(0.5)
        cs = ex._ring_coords(poly.exterior)
        p = c.beginPath()
        p.moveTo(X(cs[0][0]), Y(cs[0][1]))
        for (px, py) in cs[1:]:
            p.lineTo(X(px), Y(py))
        p.close()
        c.drawPath(p, stroke=1, fill=0)

    # Circles — pockets blue, drills green (by layer).
    for (cx, cy, rad, layer, _aci) in addendum.circles:
        if led_only and layer != POCKET_LED_LAYER:
            continue
        if layer == POCKET_LED_LAYER:
            c.setStrokeColorRGB(*_RGB_POCKET)
        else:
            c.setStrokeColorRGB(*_RGB_DRILL)
        c.setLineWidth(0.3)
        c.circle(X(cx), Y(cy), rad * MM, stroke=1, fill=0)

    # ONE small title line in the bottom margin (OUTSIDE the part bbox, which
    # starts at Y == PDF_MARGIN_MM). Visual reference only — never in the DXF.
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica", 8)
    c.drawString(PDF_MARGIN_MM * MM, (PDF_MARGIN_MM * 0.45) * MM,
                 f"TE Sign v3 {addendum.num:02d} - {addendum.slug} "
                 f"(1:1 mm, global frame)")

    c.showPage()
    c.save()
    return path


# --------------------------------------------------------------------------- #
#  Wall PDFs (pages 04+) — SINGLE-PAGE files, one semantic file per page (
#  2026-07-22 split): cover/notes, one LABELED + one CLEAN page per nested sheet, the
#  2 ASSEMBLY-MAP pages, the 5 picture step pages, and the xref table. Ids + maps live in
#  the PDFs ONLY, NEVER the DXF.
# --------------------------------------------------------------------------- #
def _expand_bulge_coords(coords, nseg=18):
    """Expand an (x, y, bulge) LWPOLYLINE coord list to a flat (x, y) polyline,
    sampling each bulged segment as a circular arc (reportlab has no bulge). Uses
    ezdxf's authoritative bulge->arc conversion so the arc direction is exact."""
    import math
    from ezdxf.math import bulge_to_arc
    n = len(coords)
    out = []
    for i in range(n):
        x0, y0, b = coords[i]
        x1, y1, _ = coords[(i + 1) % n]
        out.append((x0, y0))
        if abs(b) < 1e-12:
            continue
        center, a0, a1, _r = bulge_to_arc((x0, y0), (x1, y1), b)
        cx, cy = center.x, center.y
        r = math.hypot(x0 - cx, y0 - cy)
        # bulge > 0 => CCW from a0 to a1; bulge < 0 => CW.
        if b > 0:
            while a1 < a0:
                a1 += 2.0 * math.pi
        else:
            while a1 > a0:
                a1 -= 2.0 * math.pi
        for k in range(1, nseg):
            a = a0 + (a1 - a0) * k / nseg
            out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return out


def _walls_cover_notes(sheet_count):
    """Cover / job-setup notes, with the nested-sheet count woven in (2 or 3 sheets)."""
    return [
        f"WALL CUT SHEETS: the layered Baltic-birch WALL boards, nested onto "
        f"{sheet_count}x 4x8 sheets",
        "(1219.2 x 2438.4 mm). One single-page PDF per sheet (LABELED + CLEAN).",
        "",
        "JOB SETUP: sheet is 48\" x 96\" (mm). Datum = BOTTOM-LEFT corner of the sheet;",
        "all coordinates are in this SHEET frame (a departure from the global-frame BP",
        "pages 01-03). One toolpath template per sheet; recalculate all after import.",
        "",
        "EDGE MARGIN: every board is held >= 1.5\" (38.1 mm) off ALL FOUR sheet edges.",
        "That border carries NO cuts - screw the stock to the spoilboard in that zone.",
        f"With the 1\" part gap the 38 boards need {sheet_count} sheets (honest yield).",
        "",
        "PART GAP: neighbouring parts are >= 1\" (25.4 mm) apart. The 1/4\" bit's two",
        "facing passes leave a ~12.7 mm SOLID waste strip between parts - keep it as",
        "screw-down workholding; do not close the gap up.",
        "",
        "NOTE (back panel, pages 01/02): the BP halves are wider than the usable width",
        "and CANNOT take a 1.5\" screw border on 4x8 stock - clamp those with tabs /",
        "edge screws in their waste zones instead. This border applies to WALL sheets.",
        "",
        "GRAIN: non-binding for wall boards. They laminate into a stack and only their",
        "routed edges show, so the nest optimizes YIELD (no grain restriction).",
        "",
        "CORNER RELIEF: the DXF outlines carry computed dogbone reliefs at the sharp",
        "concave corners (bit-radius overcut into the waste) so the lip boards' inner",
        "edge seats against the panels_base with 0.5 mm clearance. The Fusion solid",
        "keeps sharp corners on purpose - relief is a deliberate CUT-FILE-ONLY change.",
        "",
        "LONG LIP BOARDS: the 17.6 mm-wide lip boards are long and slender - use tabs /",
        "onion-skin hold-down so they do not shift as the cut completes.",
        "",
        "DRILLS: Ø6.35 circles = registration dowel THROUGH holes (drill with the 1/4\"",
        "bit). Ø7.5 circles = Tier-2 base-screw clearance (pocket / helical). NO Ø12.7",
        "holes anywhere - the walls carry no F1 insert (CHUNK 1).",
        "",
        "SEAMS: seam_A and seam_B ribbons are NEAR-MIRRORS but NOT identical - read the",
        "S-I-L label on each before cutting; do not assume one is the other flipped.",
        "",
        "LABELS: every board is labeled S-I-L (side-piece-layer) + a 3-digit code SIL,",
        "e.g. A-2-1 (121) = side A, piece 2, layer 1. See the picture step pages (one per",
        "layer) and the cross-reference table for the full label <-> internal id map.",
    ]


# Assembly-map colors + the stack/register/seam note.
_RGB_SIL = (0.55, 0.55, 0.55)          # sign silhouette (grey)
_RGB_SEAT = (0.0, 0.0, 0.0)            # seat footprint outline (black)
_RGB_SEAT_FILL = (0.94, 0.90, 0.82)   # seat fill (pale tan)
_RGB_LIP = (0.90, 0.45, 0.0)          # L5 lip band (orange, dashed)
_RGB_NOT_CUT = (0.55, 0.55, 0.55)     # NOT CUT — LATER pieces (grey, dashed)
_RGB_SEAM_A = (0.0, 0.25, 0.85)       # seam ribbon A (blue)
_RGB_SEAM_A_FILL = (0.80, 0.86, 0.98)
_RGB_SEAM_B = (0.0, 0.55, 0.2)        # seam ribbon B (green)
_RGB_SEAM_B_FILL = (0.82, 0.94, 0.83)
_RGB_SEAMLINE = (0.75, 0.0, 0.0)      # the A|B seam polyline (red, dashed)

_ASSEMBLY_MAP_NOTE = [
    "ASSEMBLY: stack the layers L1 -> L5 (L1 is the deepest / base-side seat, L5 the",
    "top lip). The Ø6.35 dowels register the layers to each other and to the panels_",
    "base groove. Seam ribbons sit on the SEAT layers only (L1-L4) - there is no L5",
    "seam ribbon. Take a marker-labeled board off the CLEAN cut sheet and read its",
    "S-I-L label to place it: S = side A/B, I = piece 1..4 around the side, L = layer.",
]


def _fit_label_font(c, text, avail_len_pt, avail_thick_pt,
                    font="Helvetica-Bold", frac_len=0.86, frac_thick=0.55,
                    lo=6.0, hi=520.0):
    """Largest font size (pt) at which `text` fits inside a box avail_len x avail_thick
    (points), constrained by BOTH the running length and the thickness. Uses reportlab's
    real string metrics so the biggest marker-friendly size is chosen per part."""
    w100 = c.stringWidth(text, font, 100.0) or 1.0     # width at 100pt
    by_len = frac_len * avail_len_pt * 100.0 / w100
    by_thick = frac_thick * avail_thick_pt / 0.72      # cap height (~0.72 * size)
    return max(lo, min(hi, by_len, by_thick))


def _min_rect_label_geom(poly):
    """(cx, cy, length, thick, angle_deg) of a board's MINIMUM ROTATED RECTANGLE —
    the board's TRUE running length + thickness + orientation, so a label can run
    ALONG the board even when the nest rotated it to a diagonal (an axis-aligned bbox
    would wildly overstate the thickness of a diagonal strip). Angle normalized to
    (-90, 90] so text never reads upside-down."""
    import math
    mrr = poly.minimum_rotated_rectangle
    if mrr.geom_type != "Polygon":
        cen = poly.representative_point()
        minx, miny, maxx, maxy = poly.bounds
        return cen.x, cen.y, max(maxx - minx, 1.0), max(maxy - miny, 1.0), 0.0
    xy = list(mrr.exterior.coords)[:4]
    e1 = (xy[1][0] - xy[0][0], xy[1][1] - xy[0][1])
    e2 = (xy[2][0] - xy[1][0], xy[2][1] - xy[1][1])
    l1, l2 = math.hypot(*e1), math.hypot(*e2)
    length, thick, ev = (l1, l2, e1) if l1 >= l2 else (l2, l1, e2)
    ang = math.degrees(math.atan2(ev[1], ev[0]))
    if ang > 90.0:
        ang -= 180.0
    if ang <= -90.0:
        ang += 180.0
    cen = mrr.centroid
    return cen.x, cen.y, max(length, 1.0), max(thick, 1.0), ang


def _draw_board_label(c, board, X, Y, scale):
    """Draw a board's marker label as ONE line 'A-2-1 (121)' (both formats together,
    per the design), sized to the BIGGEST font that fits and rotated to run ALONG the board's
    long axis so long thin strips still read. `scale` = points per mm. PDF-only; never
    touches the DXF."""
    from shapely.geometry import Polygon as _Pg
    lab = board["label"]
    poly = _Pg(_expand_bulge_coords(board["outline"]))
    cxm, cym, length_mm, thick_mm, ang = _min_rect_label_geom(poly)
    text = f"{lab['human']} ({lab['code']})"
    fs = _fit_label_font(c, text, length_mm * scale, thick_mm * scale,
                         frac_len=0.90, frac_thick=0.62, lo=5.0, hi=150.0)
    c.saveState()
    c.translate(X(cxm), Y(cym))
    c.rotate(ang)
    c.setFillColorRGB(0, 0, 0.6)
    c.setFont("Helvetica-Bold", fs)
    c.drawCentredString(0, -fs * 0.34, text)
    c.restoreState()


def _draw_wall_sheet_page(c, a, MM, draw_labels):
    """Draw ONE nested wall SHEET page (1:1, SHEET frame). `draw_labels` toggles the
    per-part LABELS (True -> sheet{n}_LABELED PDF, False -> sheet{n}_CLEAN PDF). Emits
    its own page (setPageSize + showPage)."""
    x0, y0, x1, y1 = a.page_bbox                 # (0, 0, sw, sh) sheet frame
    w = x1 - x0
    h = y1 - y0
    c.setPageSize(((w + 2 * PDF_MARGIN_MM) * MM, (h + 2 * PDF_MARGIN_MM) * MM))

    def X(x):
        return (x - x0 + PDF_MARGIN_MM) * MM

    def Y(y):
        return (y - y0 + PDF_MARGIN_MM) * MM

    # sheet border.
    c.setStrokeColorRGB(0.6, 0.6, 0.6)
    c.setLineWidth(0.5)
    c.rect(X(0), Y(0), w * MM, h * MM, stroke=1, fill=0)

    for board in a.boards:
        pts = _expand_bulge_coords(board["outline"])
        c.setStrokeColorRGB(*_RGB_OUTLINE)
        c.setLineWidth(0.5)
        p = c.beginPath()
        p.moveTo(X(pts[0][0]), Y(pts[0][1]))
        for (px, py) in pts[1:]:
            p.lineTo(X(px), Y(py))
        p.close()
        c.drawPath(p, stroke=1, fill=0)
        # drill circles (green).
        c.setStrokeColorRGB(*_RGB_DRILL)
        c.setLineWidth(0.3)
        for (cx, cy, rad, _layer, _aci) in board["circles"]:
            c.circle(X(cx), Y(cy), rad * MM, stroke=1, fill=0)
        if draw_labels:
            # big marker label (human + code) at the board, PDF ONLY, never the DXF.
            _draw_board_label(c, board, X, Y, MM)

    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica", 8)
    tag = "S-I-L labels" if draw_labels else "no labels"
    c.drawString(PDF_MARGIN_MM * MM, (PDF_MARGIN_MM * 0.45) * MM,
                 f"TE Sign v3 addendum {a.num:02d} - {a.slug} — 1:1 mm, SHEET frame "
                 f"(datum bottom-left) — {len(a.boards)} boards ({tag})")
    c.showPage()


def _map_fit(sil_bounds, MM, page_w, page_h, left, right, top, bottom):
    """Return (X, Y, ppm): points-per-mm scale to fit `sil_bounds` (mm) inside the
    printable box [left, page_w-right] x [bottom, page_h-top] (points), centered."""
    x0, y0, x1, y1 = sil_bounds
    w_mm = x1 - x0
    h_mm = y1 - y0
    avail_w = (page_w - left - right)
    avail_h = (page_h - top - bottom)
    ppm = min(avail_w / (w_mm * MM), avail_h / (h_mm * MM)) * MM   # points per mm
    draw_w = w_mm * ppm
    draw_h = h_mm * ppm
    ox = left + (avail_w - draw_w) / 2.0
    oy = bottom + (avail_h - draw_h) / 2.0

    def X(x):
        return ox + (x - x0) * ppm

    def Y(y):
        return oy + (y - y0) * ppm

    return X, Y, ppm


def _map_stroke_poly(c, poly, X, Y, stroke_rgb, line_w, fill_rgb=None, dash=None):
    """Stroke (and optionally fill) a shapely Polygon/MultiPolygon in map space."""
    geoms = list(poly.geoms) if poly.geom_type == "MultiPolygon" else [poly]
    if dash is not None:
        c.setDash(dash, 0)
    for pg in geoms:
        cs = list(pg.exterior.coords)
        p = c.beginPath()
        p.moveTo(X(cs[0][0]), Y(cs[0][1]))
        for (px, py) in cs[1:]:
            p.lineTo(X(px), Y(py))
        p.close()
        if fill_rgb is not None:
            c.setFillColorRGB(*fill_rgb)
        c.setStrokeColorRGB(*stroke_rgb)
        c.setLineWidth(line_w)
        c.drawPath(p, stroke=1, fill=(1 if fill_rgb is not None else 0))
    if dash is not None:
        c.setDash([], 0)


def _draw_assembly_map_seats(c, amap, MM):
    """ASSEMBLY MAP 1/2: the sign silhouette with every perimeter group's SHARED seat
    footprint (L1-L4) filled + labeled once, and its narrower L5 lip band drawn
    distinctly (dashed orange) + labeled. One page."""
    from reportlab.lib.pagesizes import letter
    pw, ph = letter
    c.setPageSize((pw, ph))
    left, right = 36.0, 36.0
    top, bottom = 64.0, 150.0
    sil = amap["silhouette"]
    X, Y, _ppm = _map_fit(sil.bounds, MM, pw, ph, left, right, top, bottom)

    # title.
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(left, ph - 34, "TE Sign v3 — ASSEMBLY MAP 1/2 — WALL BOARDS ON THE SIGN")
    c.setFont("Helvetica", 8.5)
    c.drawString(left, ph - 48,
                 "Global sign frame (front view). Seat footprint = L1-L4 (shared); "
                 "L5 lip is the narrower dashed band. NOT to scale.")

    # silhouette outline (light).
    _map_stroke_poly(c, sil, X, Y, _RGB_SIL, 1.0)

    gidx = amap["group_index"]
    # each perimeter group: seat fill + label, then the L5 lip band dashed.
    for g in amap["groups"]:
        seat = g["seat_poly"]
        _map_stroke_poly(c, seat, X, Y, _RGB_SEAT, 0.8, fill_rgb=_RGB_SEAT_FILL)
    # lips + labels drawn AFTER all seat fills so a neighbor's fill never hides them.
    for g in amap["groups"]:
        seat = g["seat_poly"]
        lip = g["lip_poly"]
        cen = seat.representative_point()
        n_seat = len(g["seat_layers"])
        side, idx = gidx[g["group"]]
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica-Bold", 9)
        c.drawCentredString(X(cen.x), Y(cen.y) + 4,
                            f"{side}-{idx}  (seat L1-L{n_seat})")
        if lip is not None:
            _map_stroke_poly(c, lip, X, Y, _RGB_LIP, 0.9, dash=[3, 2])
            lcen = lip.representative_point()
            c.setFillColorRGB(*_RGB_LIP)
            c.setFont("Helvetica-Oblique", 7)
            c.drawCentredString(X(lcen.x), Y(lcen.y) - 6, f"{side}-{idx}-5 lip")

    _draw_map_legend(c, MM, pw, left, bottom, seats=True)
    c.showPage()


def _draw_assembly_map_seams(c, amap, MM):
    """ASSEMBLY MAP 2/2: the seam ribbons (seat-layer reinforcements). Faint seat band
    for context, the A|B seam polyline, and the two ribbons filled distinctly + labeled
    with which half each reinforces (they are near-mirrors, so this disambiguates)."""
    from reportlab.lib.pagesizes import letter
    from shapely.geometry import LineString
    pw, ph = letter
    c.setPageSize((pw, ph))
    left, right = 36.0, 36.0
    top, bottom = 64.0, 150.0
    sil = amap["silhouette"]
    X, Y, _ppm = _map_fit(sil.bounds, MM, pw, ph, left, right, top, bottom)

    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(left, ph - 34,
                 "TE Sign v3 — ASSEMBLY MAP 2/2 — SEAM RIBBONS (seat layers L1-L4)")
    c.setFont("Helvetica", 8.5)
    c.drawString(left, ph - 48,
                 "Ribbons bridge the A|B seam on the seat layers only. A and B are "
                 "near-mirrors — colour/label says which is which. NOT to scale.")

    # silhouette + faint seat band for context (no labels).
    _map_stroke_poly(c, sil, X, Y, _RGB_SIL, 1.0)
    for g in amap["groups"]:
        _map_stroke_poly(c, g["seat_poly"], X, Y, (0.75, 0.75, 0.75), 0.5)

    # the seam polyline (red dashed) — the boundary the ribbons straddle.
    seam_pts = amap["seam_polyline"]
    c.setDash([5, 3], 0)
    c.setStrokeColorRGB(*_RGB_SEAMLINE)
    c.setLineWidth(1.4)
    p = c.beginPath()
    p.moveTo(X(seam_pts[0][0]), Y(seam_pts[0][1]))
    for (px, py) in seam_pts[1:]:
        p.lineTo(X(px), Y(py))
    c.drawPath(p, stroke=1, fill=0)
    c.setDash([], 0)

    # "half A"/"half B" anchors so the reader knows which side is which.
    for side, col in (("A", _RGB_SEAM_A), ("B", _RGB_SEAM_B)):
        hp = amap["halves"][side].representative_point()
        c.setFillColorRGB(*[min(1.0, ch + 0.15) for ch in col])
        c.setFont("Helvetica-Bold", 9)
        c.drawCentredString(X(hp.x), Y(hp.y), f"half {side}")

    # the ribbons, distinct fills + labels naming the half each reinforces.
    ribbons = amap["seam_ribbons"]
    styling = {"A": (_RGB_SEAM_A, _RGB_SEAM_A_FILL), "B": (_RGB_SEAM_B, _RGB_SEAM_B_FILL)}
    for side in ("A", "B"):
        rib = ribbons[side]
        stroke, fill = styling[side]
        _map_stroke_poly(c, rib["poly"], X, Y, stroke, 1.0, fill_rgb=fill)
    # A and B ribbons overlap centrally (near-mirrors), so their labels would collide
    # on the shared centroid — offset each into its own half with a thin leader line.
    label_off = {"A": (-58.0, 52.0), "B": (58.0, -52.0)}
    for side in ("A", "B"):
        rib = ribbons[side]
        stroke, _fill = styling[side]
        cen = rib["poly"].representative_point()
        ax, ay = X(cen.x), Y(cen.y)
        dx, dy = label_off[side]
        lx, ly = ax + dx, ay + dy
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(0.6)
        c.line(ax, ay, lx, ly)
        sside, sidx = amap["group_index"][f"seam_{side}"]
        c.setFillColorRGB(*stroke)
        c.setFont("Helvetica-Bold", 9)
        c.drawCentredString(lx, ly + 3,
                            f"{sside}-{sidx}  (seam L1-L{max(rib['layers'])})")
        c.setFont("Helvetica-Oblique", 7)
        c.drawCentredString(lx, ly - 7, f"reinforces half {side}")

    _draw_map_legend(c, MM, pw, left, bottom, seats=False)
    c.showPage()


def _draw_map_legend(c, MM, pw, left, bottom, seats):
    """Swatch legend + the stack/register/seam note in the reserved bottom band."""
    y = bottom - 14
    sw = 16.0                                   # swatch width (pt)
    def _swatch(x, yy, stroke, fill, dash, label):
        if fill is not None:
            c.setFillColorRGB(*fill)
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(1.0)
        if dash is not None:
            c.setDash(dash, 0)
        c.rect(x, yy - 3, sw, 8, stroke=1, fill=(1 if fill is not None else 0))
        if dash is not None:
            c.setDash([], 0)
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica", 7.5)
        c.drawString(x + sw + 5, yy - 1, label)

    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(left, y + 6, "LEGEND")
    if seats:
        _swatch(left, y - 8, _RGB_SEAT, _RGB_SEAT_FILL, None,
                "seat footprint (L1-L4 share it — 4 boards per group)")
        _swatch(left + 260, y - 8, _RGB_LIP, None, [3, 2],
                "L5 lip band (narrower inner footprint, dashed)")
    else:
        _swatch(left, y - 8, _RGB_SEAM_A, _RGB_SEAM_A_FILL, None,
                "seam ribbon A (reinforces half A)")
        _swatch(left + 200, y - 8, _RGB_SEAM_B, _RGB_SEAM_B_FILL, None,
                "seam ribbon B (reinforces half B)")
        _swatch(left + 400, y - 8, _RGB_SEAMLINE, None, [5, 3], "A|B seam line")

    c.setFont("Helvetica", 7.6)
    ny = y - 30
    for ln in _ASSEMBLY_MAP_NOTE:
        c.drawString(left, ny, ln)
        ny -= 10.5


# --------------------------------------------------------------------------- #
#  STACK-PLACEMENTS map — THE definitive "where does each stack go"
#  page. The sign silhouette with the A|B seam drawn and the two halves washed
#  distinctly, every one of the 8 STACK locations labeled with WILDCARD notation (the
#  layer digit -> '*'): the 6 perimeter runs (A-1-*..A-3-*, B-1-*..B-3-*) at their run
#  centroids, and the 2 seam ribbons (A-4-*, B-4-*) with anti-collision leader lines.
#  Sides + indices come from the SAME derived group index + pure wall_piece_label the
#  labeled cut sheets use — never hand-placed. PDF-only; never touches the DXF.
# --------------------------------------------------------------------------- #
_RGB_HALF_A_FILL = (0.90, 0.93, 0.99)   # side A wash (pale blue)
_RGB_HALF_B_FILL = (0.90, 0.97, 0.90)   # side B wash (pale green)
_RGB_HALF_A_INK = (0.10, 0.26, 0.72)    # side A label ink (matches seam A hue)
_RGB_HALF_B_INK = (0.05, 0.48, 0.16)    # side B label ink (matches seam B hue)

_PLACEMENTS_LEGEND_NOTE = [
    "* = layers 1..5 stacked at this location (bottom L1 -> top L5; L5 is the narrower "
    "lip).",
    "A-4-* / B-4-* = seam ribbons, layers 1..4 only (no lip).",
    "NOT CUT — LATER (grey dashed): the seam ribbons (index 4) and "
    "the L5 lip boards are NOT in the current cut sheets; the perimeter stacks cut "
    "L1-L4 now.",
    "SIDE RULE: A/B names which half of the A|B seam the stack sits in; the piece index "
    "1..4 runs along that side from the seam anchor.",
]


def _placement_wildcard(side, index):
    """The wildcard placement label 'A-1-*' for a stack location — the layer digit
    replaced by '*'. Routed through the single-source formatter (wall_piece_label
    validates the side/index) so the side/index strings are never hand-placed."""
    lab = wall_piece_label(side, index, 1)     # layer only validates; replaced by '*'
    return f"{lab['side']}-{lab['index']}-*"


def _draw_placements_legend(c, MM, pw, left, bottom):
    """Swatch legend + the wildcard / side-rule note for the placements map."""
    y = bottom - 14
    sw = 16.0

    def _swatch(x, yy, stroke, fill, dash, label):
        if fill is not None:
            c.setFillColorRGB(*fill)
        c.setStrokeColorRGB(*stroke)
        c.setLineWidth(1.0)
        if dash is not None:
            c.setDash(dash, 0)
        c.rect(x, yy - 3, sw, 8, stroke=1, fill=(1 if fill is not None else 0))
        if dash is not None:
            c.setDash([], 0)
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica", 7.5)
        c.drawString(x + sw + 5, yy - 1, label)

    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(left, y + 6, "LEGEND")
    _swatch(left, y - 8, _RGB_SEAT, _RGB_SEAT_FILL, None,
            "perimeter run seat band (L1-L4, cut)")
    _swatch(left + 205, y - 8, _RGB_NOT_CUT, None, [2, 2],
            "L5 lip band — NOT CUT — LATER")
    _swatch(left + 410, y - 8, _RGB_SEAMLINE, None, [5, 3], "A|B seam line")
    _swatch(left, y - 24, _RGB_NOT_CUT, None, [3, 2],
            "seam ribbon A-4-* — NOT CUT — LATER")
    _swatch(left + 205, y - 24, _RGB_NOT_CUT, None, [3, 2],
            "seam ribbon B-4-* — NOT CUT — LATER")
    _swatch(left + 410, y - 24, _RGB_HALF_A_FILL, _RGB_HALF_A_FILL, None,
            "side washes (A blue / B green)")

    c.setFont("Helvetica", 7.6)
    ny = y - 44
    for ln in _PLACEMENTS_LEGEND_NOTE:
        c.drawString(left, ny, ln)
        ny -= 10.5


def _draw_assembly_map_placements(c, amap, MM):
    """THE placements map: the definitive "where does each wall stack go" page. The sign
    silhouette with the A|B seam drawn and the two halves washed distinctly; every one of
    the 8 STACK locations labeled with WILDCARD notation (layer digit -> '*'): the 6
    perimeter runs (A-1-*..A-3-*, B-1-*..B-3-*) at their run centroids (big), and the 2
    seam ribbons (A-4-*, B-4-*) with anti-collision leader lines (they overlap centrally).
    Each run's seat band footprint is drawn (+ its narrower inner lip band, subtly, for
    the perimeter runs) so the label sits on the stack's actual location. One page. Sides
    + indices come from the derived group index + the pure wall_piece_label formatter."""
    from reportlab.lib.pagesizes import letter
    pw, ph = letter
    c.setPageSize((pw, ph))
    left, right = 36.0, 36.0
    top, bottom = 64.0, 172.0
    sil = amap["silhouette"]
    halves = amap["halves"]
    gidx = amap["group_index"]
    X, Y, _ppm = _map_fit(sil.bounds, MM, pw, ph, left, right, top, bottom)

    # title.
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(left, ph - 34,
                 "TE Sign v3 — STACK PLACEMENTS — where each wall stack goes")
    c.setFont("Helvetica", 8.5)
    c.drawString(left, ph - 48,
                 "Global sign frame (front view). 8 stacks: 6 perimeter runs + 2 seam "
                 "ribbons. '*' = the stack at that spot. NOT to scale.")
    c.drawString(left, ph - 59,
                 "Perimeter stacks L1-L4 cut now; the seam ribbons (index 4) and "
                 "the L5 lip boards (both grey dashed) are NOT CUT — LATER.")

    # side washes (background) so A and B read as distinct halves, seam-relative.
    _map_stroke_poly(c, halves["A"], X, Y, _RGB_HALF_A_FILL, 0.4,
                     fill_rgb=_RGB_HALF_A_FILL)
    _map_stroke_poly(c, halves["B"], X, Y, _RGB_HALF_B_FILL, 0.4,
                     fill_rgb=_RGB_HALF_B_FILL)
    # silhouette outline over the washes.
    _map_stroke_poly(c, sil, X, Y, _RGB_SIL, 1.0)

    # the A|B seam polyline (red dashed) — the boundary the sides are named against.
    seam_pts = amap["seam_polyline"]
    c.setDash([5, 3], 0)
    c.setStrokeColorRGB(*_RGB_SEAMLINE)
    c.setLineWidth(1.4)
    p = c.beginPath()
    p.moveTo(X(seam_pts[0][0]), Y(seam_pts[0][1]))
    for (px, py) in seam_pts[1:]:
        p.lineTo(X(px), Y(py))
    c.drawPath(p, stroke=1, fill=0)
    c.setDash([], 0)

    # perimeter runs: seat band fill, then the subtle inner lip band, then the BIG
    # wildcard label (drawn last so no fill hides it).
    for g in amap["groups"]:
        _map_stroke_poly(c, g["seat_poly"], X, Y, _RGB_SEAT, 0.8,
                         fill_rgb=_RGB_SEAT_FILL)
    # L5 lip bands: NOT CUT — LATER — grey dashed so the map
    # stays truthful (the lip boards exist in the design but not on the cut sheets).
    for g in amap["groups"]:
        lip = g["lip_poly"]
        if lip is not None:
            _map_stroke_poly(c, lip, X, Y, _RGB_NOT_CUT, 0.6, dash=[2, 2])

    # "SIDE A" / "SIDE B" half anchors (drawn before the run labels so a run label wins
    # any overlap). Placed at each half's representative point.
    for side, ink in (("A", _RGB_HALF_A_INK), ("B", _RGB_HALF_B_INK)):
        hp = halves[side].representative_point()
        c.setFillColorRGB(*ink)
        c.setFont("Helvetica-Bold", 11)
        c.drawCentredString(X(hp.x), Y(hp.y), f"SIDE {side}")

    for g in amap["groups"]:
        side, idx = gidx[g["group"]]
        cen = g["seat_poly"].representative_point()
        ink = _RGB_HALF_A_INK if side == "A" else _RGB_HALF_B_INK
        c.setFillColorRGB(*ink)
        c.setFont("Helvetica-Bold", 15)
        c.drawCentredString(X(cen.x), Y(cen.y) - 5, _placement_wildcard(side, idx))

    # seam ribbons (index 4): NOT CUT — LATER —
    # grey dashed outlines + grey wildcard labels with an explicit NOT CUT tag,
    # offset into their own half with a leader line (the two ribbons overlap
    # centrally — same anti-collision as before). The map stays truthful: the
    # ribbons exist in the design/assembly, just not on the current cut sheets.
    ribbons = amap["seam_ribbons"]
    for side in ("A", "B"):
        _map_stroke_poly(c, ribbons[side]["poly"], X, Y, _RGB_NOT_CUT, 0.8,
                         dash=[3, 2])
    label_off = {"A": (-66.0, 60.0), "B": (66.0, -60.0)}
    for side in ("A", "B"):
        cen = ribbons[side]["poly"].representative_point()
        ax, ay = X(cen.x), Y(cen.y)
        dx, dy = label_off[side]
        lx, ly = ax + dx, ay + dy
        c.setStrokeColorRGB(*_RGB_NOT_CUT)
        c.setLineWidth(0.7)
        c.line(ax, ay, lx, ly)
        sside, sidx = gidx[f"seam_{side}"]
        c.setFillColorRGB(*_RGB_NOT_CUT)
        c.setFont("Helvetica-Bold", 15)
        c.drawCentredString(lx, ly - 5, _placement_wildcard(sside, sidx))
        c.setFont("Helvetica-Bold", 7.5)
        c.drawCentredString(lx, ly - 15, "NOT CUT — LATER")

    _draw_placements_legend(c, MM, pw, left, bottom)
    c.showPage()


# --------------------------------------------------------------------------- #
#  picture-style step pages — one page per LAYER (L1..L5), minimal
#  text, big diagrams: the sign silhouette faint, THIS layer's pieces drawn + labeled
#  (S-I-L), a big step number in a circle, dowel dots, per-piece "×1" callouts, and a
#  small "you are here" 5-stack side view. Everything derives from the assembly map +
#  the label scheme; nothing here touches the DXF.
# --------------------------------------------------------------------------- #
STACK_LAYER_COUNT = 5

# Per-layer instruction copy (minimal — picture-book voice). L1 registers on the back panel;
# L2-L4 are seat layers each carrying their seam ribbon; L5 is the narrower lip, no
# seam ribbon. Order L1 (deepest, on the back panel) -> L5 (top lip).
_PICTURE_LAYER_TITLE = {
    1: "Base seat — lay on the back panel",
    2: "Seat layer",
    3: "Seat layer",
    4: "Seat layer",
    5: "Lip — top layer (narrower band)",
}
_PICTURE_LAYER_SUB = {
    1: "Drop the Ø6.35 dowels through — they register this layer to the back-panel "
       "groove and every layer above.",
    2: "Stack on L1. The dowels align it. Add this side's seam ribbon (piece -4).",
    3: "Stack on L2. Dowels align it. Add this side's seam ribbon (piece -4).",
    4: "Stack on L3. Dowels align it. Add this side's seam ribbon (piece -4).",
    5: "Stack the lip boards last — NO seam ribbon on L5. Narrower inner footprint.",
}


def _draw_step_badge(c, cx, cy, r, layer):
    """A filled circle with the step (layer) number — the picture-book step marker."""
    c.setFillColorRGB(0.11, 0.11, 0.11)
    c.circle(cx, cy, r, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", r * 1.15)
    c.drawCentredString(cx, cy - r * 0.42, str(layer))


def _draw_you_are_here_stack(c, x, y, w, h, layer):
    """A small side-view of the 5-layer stack (L1 bottom .. L5 top); the CURRENT layer
    is filled/highlighted, the others hollow — the 'you are here' locator."""
    bar_h = h / STACK_LAYER_COUNT
    c.setFont("Helvetica", 6)
    for L in range(1, STACK_LAYER_COUNT + 1):
        by = y + (L - 1) * bar_h                     # L1 at the bottom
        bw = w if L < 5 else w * 0.62                # L5 lip is a narrower band
        if L == layer:
            c.setFillColorRGB(0.90, 0.45, 0.0)
            c.setStrokeColorRGB(0.2, 0.2, 0.2)
            c.setLineWidth(1.0)
            c.rect(x, by, bw, bar_h - 1.2, stroke=1, fill=1)
            c.setFillColorRGB(0, 0, 0)
        else:
            c.setStrokeColorRGB(0.55, 0.55, 0.55)
            c.setLineWidth(0.6)
            c.rect(x, by, bw, bar_h - 1.2, stroke=1, fill=0)
            c.setFillColorRGB(0.4, 0.4, 0.4)
        c.drawString(x + w + 4, by + bar_h * 0.28, f"L{L}")
    c.setFillColorRGB(0.35, 0.35, 0.35)
    c.setFont("Helvetica-Oblique", 6)
    c.drawCentredString(x + w / 2.0, y - 8, "you are here")


def _picture_layer_pieces(amap, layer):
    """The pieces present on `layer`, each a dict {poly, label, fill, stroke, seam_side}.
    Seat layers 1-4 = every group seat + both seam ribbons; lip layer 5 = group lips
    only (no seam). `seam_side` is None for perimeter pieces, 'A'/'B' for a seam ribbon
    (whose label is offset with a leader since the two ribbons overlap centrally).
    Labels come from the derived group index + the pure label formatter."""
    gidx = amap["group_index"]
    pieces = []
    for g in amap["groups"]:
        side, idx = gidx[g["group"]]
        if layer == 5:
            if g["lip_poly"] is None:
                continue
            poly = g["lip_poly"]
            fill, stroke = (1.0, 0.86, 0.66), _RGB_LIP
        else:
            poly = g["seat_poly"]
            fill, stroke = _RGB_SEAT_FILL, _RGB_SEAT
        pieces.append({"poly": poly, "label": wall_piece_label(side, idx, layer),
                       "fill": fill, "stroke": stroke, "seam_side": None})
    if layer != 5:
        for s in ("A", "B"):
            side, idx = gidx[f"seam_{s}"]
            rib = amap["seam_ribbons"][s]
            fill = _RGB_SEAM_A_FILL if s == "A" else _RGB_SEAM_B_FILL
            stroke = _RGB_SEAM_A if s == "A" else _RGB_SEAM_B
            pieces.append({"poly": rib["poly"], "label": wall_piece_label(side, idx, layer),
                           "fill": fill, "stroke": stroke, "seam_side": s})
    return pieces


def _draw_piece_label(c, poly, lab, X, Y, ppm):
    """Draw a perimeter piece's S-I-L label (human big + '(code) ×1' small) centered in
    the piece, oriented ALONG its long axis (via min-rotated-rect), sized to fit."""
    cxm, cym, length_mm, thick_mm, ang = _min_rect_label_geom(poly)
    fs = _fit_label_font(c, lab["human"], length_mm * ppm, thick_mm * ppm,
                         frac_len=0.82, frac_thick=0.62, lo=4.5, hi=20.0)
    c.saveState()
    c.translate(X(cxm), Y(cym))
    c.rotate(ang)
    c.setFillColorRGB(0.0, 0.0, 0.5)
    c.setFont("Helvetica-Bold", fs)
    c.drawCentredString(0, fs * 0.12, lab["human"])
    c.setFillColorRGB(0.3, 0.3, 0.3)
    c.setFont("Helvetica", fs * 0.58)
    c.drawCentredString(0, -fs * 0.60, f"({lab['code']}) ×1")
    c.restoreState()


def _draw_seam_piece_label(c, amap, side, lab, X, Y):
    """Draw a seam-ribbon label OFFSET into its own half with a leader line — the two
    ribbons are near-mirrors that overlap centrally, so labels at the shared centroid
    would overprint into an unreadable mash. Horizontal for readability."""
    rib = amap["seam_ribbons"][side]
    cen = rib["poly"].representative_point()
    half_rep = amap["halves"][side].representative_point()
    import math
    dx, dy = half_rep.x - cen.x, half_rep.y - cen.y
    d = math.hypot(dx, dy) or 1.0
    off = 150.0                                       # mm, into the half
    lxm, lym = cen.x + dx / d * off, cen.y + dy / d * off
    ax, ay = X(cen.x), Y(cen.y)
    lx, ly = X(lxm), Y(lym)
    stroke = _RGB_SEAM_A if side == "A" else _RGB_SEAM_B
    c.setStrokeColorRGB(*stroke)
    c.setLineWidth(0.7)
    c.line(ax, ay, lx, ly)
    c.setFillColorRGB(*stroke)
    c.setFont("Helvetica-Bold", 12)
    c.drawCentredString(lx, ly + 3, lab["human"])
    c.setFillColorRGB(0.3, 0.3, 0.3)
    c.setFont("Helvetica", 8)
    c.drawCentredString(lx, ly - 9, f"({lab['code']}) ×1  seam")


def _draw_picture_layer_page(c, amap, layer, MM):
    """ONE picture step page for `layer` (1..5). Faint silhouette, this layer's pieces
    drawn + S-I-L labeled, big step badge, dowel dots, and the you-are-here stack."""
    from reportlab.lib.pagesizes import letter
    pw, ph = letter
    c.setPageSize((pw, ph))
    left, right = 36.0, 150.0                        # right gutter for stack + text
    top, bottom = 96.0, 54.0
    sil = amap["silhouette"]
    X, Y, ppm = _map_fit(sil.bounds, MM, pw, ph, left, right, top, bottom)

    pieces = _picture_layer_pieces(amap, layer)

    # header: step badge + title.
    _draw_step_badge(c, left + 20, ph - 34, 18, layer)
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 17)
    c.drawString(left + 46, ph - 30, f"LAYER {layer}  —  {_PICTURE_LAYER_TITLE[layer]}")
    c.setFont("Helvetica", 9)
    c.drawString(left + 46, ph - 44, _PICTURE_LAYER_SUB[layer])
    c.setFont("Helvetica-Oblique", 8)
    c.setFillColorRGB(0.35, 0.35, 0.35)
    c.drawString(left + 46, ph - 56,
                 f"{len(pieces)} boards this layer  ·  each ×1  ·  labels = S-I-L (code SIL)")

    # you-are-here stack, upper-right.
    _draw_you_are_here_stack(c, pw - 118, ph - 150, 78, 92, layer)

    # faint silhouette.
    _map_stroke_poly(c, sil, X, Y, _RGB_SIL, 1.0)

    # pieces: fill + outline first, then labels on top so fills never hide them.
    for pc in pieces:
        _map_stroke_poly(c, pc["poly"], X, Y, pc["stroke"], 0.9, fill_rgb=pc["fill"])
    # dowel dots (Ø6.35 registration) — small solid dots, drawn above the fills.
    c.setFillColorRGB(0.1, 0.1, 0.1)
    for (dx, dy) in amap.get("all_dowels", []):
        c.circle(X(dx), Y(dy), 2.0, stroke=0, fill=1)
    for pc in pieces:
        if pc["seam_side"] is None:
            _draw_piece_label(c, pc["poly"], pc["label"], X, Y, ppm)
        else:
            _draw_seam_piece_label(c, amap, pc["seam_side"], pc["label"], X, Y)

    # minimal footer note.
    c.setFillColorRGB(0.2, 0.2, 0.2)
    c.setFont("Helvetica", 8)
    c.drawString(left, 30,
                 "Black dots = Ø6.35 dowels (they register every layer). "
                 "Seam ribbons (piece -4) sit on seat layers L1-L4 only.")
    c.showPage()


def _draw_final_stack_note(c, amap, MM, pw, ph, x, y_top):
    """The completed 5-stack side view + the 'drop the sandwich' closing note. Shares
    the cross-reference page (the one final page). Returns the y below the block."""
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(x, y_top, "DONE — the completed 5-layer sandwich")
    # side-view of the full stack (L1 bottom .. L5 lip on top).
    sx, sy, sw = x, y_top - 96, 96.0
    bar_h = 15.0
    c.setFont("Helvetica", 7)
    for L in range(1, STACK_LAYER_COUNT + 1):
        by = sy + (L - 1) * bar_h
        bw = sw if L < 5 else sw * 0.62
        shade = 0.78 - (L - 1) * 0.06
        c.setFillColorRGB(shade, shade * 0.94, shade * 0.82)
        c.setStrokeColorRGB(0.25, 0.25, 0.25)
        c.setLineWidth(0.8)
        c.rect(sx, by, bw, bar_h - 1.5, stroke=1, fill=1)
        c.setFillColorRGB(0.2, 0.2, 0.2)
        tag = f"L{L}" + (" lip" if L == 5 else " seat")
        c.drawString(sx + sw + 6, by + 3.5, tag)
    note = [
        "Once all five layers are stacked and the dowels are seated, the wall stack is",
        "a rigid 'sandwich'. Drop it onto the back panel — the dowels drop into the",
        "panels_base groove and self-register. No seam ribbon on L5 (the lip is the",
        "clean top edge). Mark every board from the CLEAN cut sheet using its S-I-L",
        "label before you start stacking.",
    ]
    c.setFillColorRGB(0.15, 0.15, 0.15)
    c.setFont("Helvetica", 8.5)
    ny = y_top - 18
    for ln in note:
        c.drawString(x + 210, ny, ln)
        ny -= 11.5
    return sy - 14


def _draw_xref_page(c, meta, MM):
    """The FINAL ASSEMBLY page: the completed-stack note + the cross-reference TABLE
    (internal id  <->  S-I-L label  <->  code  <->  sheet number), so a builder can map any
    marker label back to its DXF part identity and cut sheet."""
    from reportlab.lib.pagesizes import letter
    pw, ph = letter
    c.setPageSize((pw, ph))
    left = 40.0

    y = _draw_final_stack_note(c, meta["walls_assembly_map"], MM, pw, ph, left, ph - 40)

    # sheet index per part id (from the wall meta / golden nest, single source).
    golden = _load_golden_nest()
    sheet_of = {e["part_id"]: int(e["sheet_index"]) for e in golden["placements"]}
    label_map = meta["walls_label_map"]
    rows = []
    for pid, lab in label_map.items():
        rows.append((lab["side"], lab["index"], lab["layer"], lab["human"],
                     lab["code"], pid, sheet_of.get(pid, "?")))
    rows.sort(key=lambda r: (r[0], r[1], r[2]))

    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(left, y, "CROSS-REFERENCE — label ↔ internal id ↔ sheet")
    y -= 16
    # two columns of the 38 rows so they fit on one page.
    col_w = (pw - 2 * left) / 2.0
    header = ("LABEL", "CODE", "INTERNAL ID", "SHEET")
    half = (len(rows) + 1) // 2
    cols = [rows[:half], rows[half:]]
    for ci, colrows in enumerate(cols):
        cx = left + ci * col_w
        yy = y
        c.setFont("Helvetica-Bold", 8)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(cx, yy, header[0])
        c.drawString(cx + 62, yy, header[1])
        c.drawString(cx + 104, yy, header[2])
        c.drawString(cx + 210, yy, header[3])
        yy -= 3
        c.setStrokeColorRGB(0.6, 0.6, 0.6)
        c.setLineWidth(0.5)
        c.line(cx, yy, cx + col_w - 12, yy)
        yy -= 11
        c.setFont("Helvetica", 8)
        for (_s, _i, _l, human, code, pid, sheet) in colrows:
            c.setFillColorRGB(0.0, 0.0, 0.5)
            c.setFont("Helvetica-Bold", 8.5)
            c.drawString(cx, yy, human)
            c.setFillColorRGB(0.25, 0.25, 0.25)
            c.setFont("Helvetica", 8)
            c.drawString(cx + 62, yy, code)
            c.setFillColorRGB(0, 0, 0)
            c.drawString(cx + 104, yy, pid)
            c.drawString(cx + 214, yy, str(sheet))
            yy -= 11
    c.showPage()


def _draw_walls_cover_page(c, MM, sheet_count):
    """The wall-cut-sheets cover / job-setup notes page. Emits its own page."""
    from reportlab.lib.pagesizes import letter
    pw, ph = letter
    c.setPageSize((pw, ph))
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(20 * MM, ph - 22 * MM, "TE Sign v3 — WALL CUT SHEETS")
    c.setFont("Helvetica", 9)
    y = ph - 32 * MM
    for ln in _walls_cover_notes(sheet_count):
        c.drawString(20 * MM, y, ln)
        y -= 5.4 * MM
    c.showPage()


def _write_one_page_pdf(path, draw_fn):
    """Write ONE single-page PDF at `path`. `draw_fn(c)` must draw exactly one page
    (its own setPageSize + a single showPage). Returns the path."""
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import letter
    c = canvas.Canvas(path, pagesize=letter)   # draw_fn's setPageSize overrides this
    draw_fn(c)
    c.save()
    return path


def write_walls_pdfs(addendums, meta, cuts_dir, assembly_dir):
    """The walls PDFs of the export tree, single-page each:
        Cuts/     sheet{1..S}_CLEAN + sheet{1..S}_LABELED  (per nested sheet)
        Assembly/ map_placements                           (the wildcard stack map)
    The cover / seats-lips map / seams map / picture step pages / xref table are
    RETIRED from the export set (their draw code stays for later; logged loudly).
    Labels + maps are PDF-only (never the DXF). Returns the ordered list of paths."""
    from reportlab.lib.units import mm as MM

    wall_pages = [a for a in addendums if a.kind == "walls_sheet"]
    if not wall_pages:
        raise ValueError("write_walls_pdfs: no wall-sheet pages to write (P0)")
    amap = meta.get("walls_assembly_map")
    if not amap:
        raise ValueError("write_walls_pdfs: meta carries no walls_assembly_map (P0)")
    if "group_index" not in amap or not meta.get("walls_label_map"):
        raise ValueError(
            "write_walls_pdfs: meta carries no wall label scheme "
            "(group_index / walls_label_map) (hard error, P0)")
    print("WALLS PDFs: shipping sheet CLEAN/LABELED + map_placements only — "
          "cover / seats-lips / seams / step / xref pages RETIRED from the export "
          "set")

    sorted_sheets = sorted(wall_pages, key=lambda p: p.sheet_index)
    paths = []
    # per-sheet CLEAN (no labels) + LABELED (big S-I-L marker labels) -> Cuts/.
    for a in sorted_sheets:
        paths.append(_write_one_page_pdf(
            os.path.join(cuts_dir, walls_sheet_clean_pdf_filename(a.sheet_index)),
            lambda c, a=a: _draw_wall_sheet_page(c, a, MM, draw_labels=False)))
        paths.append(_write_one_page_pdf(
            os.path.join(cuts_dir, walls_sheet_labeled_pdf_filename(a.sheet_index)),
            lambda c, a=a: _draw_wall_sheet_page(c, a, MM, draw_labels=True)))
    # THE stack-placements map (L5 marked NOT CUT 2026-07-28).
    paths.append(_write_one_page_pdf(
        os.path.join(assembly_dir, WALLS_MAP_PLACEMENTS_PDF_FILENAME),
        lambda c: _draw_assembly_map_placements(c, amap, MM)))
    return paths


# --------------------------------------------------------------------------- #
#  LID + POLYCARB PDFs (pages 06+) — one 1:1 single-page cut sheet per nested 4x8
#  sheet (SHEET frame), plus the labeled polycarb PLACEMENT map (reference, not a
#  cut file). OUTER release loops black, INNER window cutouts orange (pb/td),
#  rebate pockets blue. NO drills (F1 is hand-drilled).
# --------------------------------------------------------------------------- #
def _nested_sheet_pdf_title(a):
    """The bottom-margin title line for a nested lid/polycarb cut sheet."""
    kinds = []
    if a.nest != "polycarb":
        kinds.append("OUTER black / INNER orange")
    if any(pp["pocket_loops"] for pp in a.placed_parts):
        kinds.append(f"{POCKET_REBATE_LAYER} rebate blue")
    extra = (" — " + ", ".join(kinds)) if kinds else ""
    return (f"TE Sign v3 addendum {a.num:02d} - {a.slug} — 1:1 mm, SHEET frame "
            f"(datum bottom-left) — {len(a.placed_parts)} part(s){extra}")


def _draw_nested_sheet_page(c, a, MM):
    """Draw ONE nested lid/polycarb SHEET cut page (1:1, SHEET frame). OUTER
    release loops black hairline; INNER window-cutout loops orange (visually
    distinct per toolpath, matching the DXF layer split); rebate POCKET rings blue
    at ~2x weight, drawn over the cut loops. NO drill circles. Emits its own page
    (setPageSize + showPage)."""
    x0, y0, x1, y1 = a.page_bbox                  # (0, 0, sw, sh) sheet frame
    w = x1 - x0
    h = y1 - y0
    c.setPageSize(((w + 2 * PDF_MARGIN_MM) * MM, (h + 2 * PDF_MARGIN_MM) * MM))

    def X(x):
        return (x - x0 + PDF_MARGIN_MM) * MM

    def Y(y):
        return (y - y0 + PDF_MARGIN_MM) * MM

    # sheet border.
    c.setStrokeColorRGB(0.6, 0.6, 0.6)
    c.setLineWidth(0.5)
    c.rect(X(0), Y(0), w * MM, h * MM, stroke=1, fill=0)

    def _stroke_ring(coords, rgb, lw):
        c.setStrokeColorRGB(*rgb)
        c.setLineWidth(lw)
        p = c.beginPath()
        p.moveTo(X(coords[0][0]), Y(coords[0][1]))
        for (px, py) in coords[1:]:
            p.lineTo(X(px), Y(py))
        p.close()
        c.drawPath(p, stroke=1, fill=0)

    for pp in a.placed_parts:
        # Match the DXF layer split: OUTER release loops black, INNER window
        # cutouts orange (polycarb parts have no inner loops — all black).
        for coords in pp["cut_outer_loops"]:
            if len(coords) >= 3:
                _stroke_ring(coords, _RGB_OUTLINE, 0.5)
        for coords in pp["cut_inner_loops"]:
            if len(coords) >= 3:
                _stroke_ring(coords, _RGB_CUT_INNER, 0.5)
        # Pocket rings LAST-over-cut and at ~2x the outline weight: at the window /
        # profile edges a POCKET ring runs exactly on a cut ring, so the heavier
        # blue is what tells the reader "this edge is also pocket boundary".
        for coords in pp["pocket_loops"]:
            if len(coords) >= 3:
                _stroke_ring(coords, _RGB_POCKET, 0.9)

    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica", 8)
    c.drawString(PDF_MARGIN_MM * MM, (PDF_MARGIN_MM * 0.45) * MM,
                 _nested_sheet_pdf_title(a))
    c.showPage()


_POLYCARB_MAP_NOTE = [
    "Each polycarb panel drops into its matching rebate pocket in the panels_base",
    "came (POCKET_D6.35). The panel id below (P01..P11 = the GT panel ids) names WHERE",
    "on the sign each nested piece lives — cut the pieces from the polycarb_sheet_N",
    "cut files, then place each by this map. CORNER ROUNDING: every panel's convex",
    "outline corners are filleted to r3.7 mm (>= the pocket's r3.175 internal fillet)",
    "so the piece seats — a deliberate cut-file-only deviation from the CAD solid.",
]


def _draw_polycarb_placement_page(c, meta, MM):
    """The polycarb PLACEMENT map (reference, NOT a cut file): the sign silhouette with
    every polycarb panel's GLOBAL footprint filled + labeled with its GT id (P01..P11),
    so the shop knows where each nested piece lives on the sign. One page. PDF-only."""
    from reportlab.lib.pagesizes import letter
    lids = meta.get("lids") or {}
    pmap = lids.get("polycarb_map")
    if not pmap:
        raise ValueError(
            "polycarb placement page: meta carries no lids.polycarb_map (P0)")
    pw, ph = letter
    c.setPageSize((pw, ph))
    left, right = 36.0, 36.0
    top, bottom = 64.0, 116.0
    sil = pmap["silhouette"]
    X, Y, _ppm = _map_fit(sil.bounds, MM, pw, ph, left, right, top, bottom)

    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(left, ph - 34,
                 "TE Sign v3 — POLYCARB PLACEMENT MAP — where each panel goes")
    c.setFont("Helvetica", 8.5)
    c.drawString(left, ph - 48,
                 "Global sign frame (front view). Panel ids P01..P11 = GT panel ids. "
                 f"{len(pmap['panels'])} pieces. NOT to scale.")

    _map_stroke_poly(c, sil, X, Y, _RGB_SIL, 1.0)
    for pan in pmap["panels"]:
        _map_stroke_poly(c, pan["poly"], X, Y, _RGB_SEAT, 0.8, fill_rgb=_RGB_SEAT_FILL)
    for pan in pmap["panels"]:
        cen = pan["poly"].representative_point()
        c.setFillColorRGB(0.0, 0.0, 0.5)
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(X(cen.x), Y(cen.y), pan["id"])

    c.setFillColorRGB(0.15, 0.15, 0.15)
    c.setFont("Helvetica", 7.8)
    ny = bottom - 14
    for ln in _POLYCARB_MAP_NOTE:
        c.drawString(left, ny, ln)
        ny -= 11.0
    c.showPage()


def _draw_polycarb_assembly_side_page(c, meta, side, MM):
    """ONE per-side polycarb ASSEMBLY map page (reference, NOT a cut file), 
    2026-07-26 hierarchy 'Side X -> panels -> placements': the page IS side `side`;
    every polycarb panel that side needs is drawn AT its placement in the half and
    labeled 'Pnn - Sn' (GT panel id + cut sheet), with an id -> sheet legend. A
    seam-straddling panel appears on BOTH side pages flagged SEAM. Loud (P0) on
    missing meta."""
    from reportlab.lib.pagesizes import letter
    lids = meta.get("lids") or {}
    pmap = lids.get("polycarb_map")
    sides = lids.get("polycarb_sides")
    sheet_of = lids.get("polycarb_sheet_of")
    halves = meta.get("halves")
    if not (pmap and sides and sheet_of and halves and side in halves):
        raise ValueError(
            f"polycarb side-{side} assembly page: meta is missing polycarb_map / "
            f"polycarb_sides / polycarb_sheet_of / halves (P0)")
    own = list(sides[side])
    straddle = list(sides["straddle"])
    show = set(own) | set(straddle)
    panels = {p["id"]: p["poly"] for p in pmap["panels"]}
    missing = sorted(show - set(panels))
    if missing:
        raise ValueError(
            f"polycarb side-{side} assembly page: side list names panels with no "
            f"placement footprint {missing} — id schemes diverged (P0)")

    pw, ph = letter
    c.setPageSize((pw, ph))
    left, right = 36.0, 36.0
    top, bottom = 74.0, 128.0
    sil = pmap["silhouette"]
    X, Y, _ppm = _map_fit(sil.bounds, MM, pw, ph, left, right, top, bottom)

    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(left, ph - 34, f"SIDE {side} — polycarb panels → placements")
    c.setFont("Helvetica", 8.5)
    c.drawString(left, ph - 48,
                 f"TE Sign v3 assembly map (front view, global frame, NOT to "
                 f"scale). This side needs {len(own)} panel(s)"
                 + (f" + {len(straddle)} SEAM-straddler(s)" if straddle else "")
                 + ". Label = GT panel id.")
    c.drawString(left, ph - 59,
                 "Flow: this page = one side → each shaded cell is one polycarb "
                 "piece → cut it from THE packed polycarb sheet → place it "
                 "exactly here.")

    # context: full silhouette light grey; THIS half emphasized; seam dashed red.
    _map_stroke_poly(c, sil, X, Y, _RGB_SIL, 0.8)
    _map_stroke_poly(c, halves[side], X, Y, (0, 0, 0), 1.4)
    seam_edge = halves["A"].boundary.intersection(halves["B"].boundary)
    seam_parts = (list(seam_edge.geoms)
                  if seam_edge.geom_type.startswith("Multi")
                  or seam_edge.geom_type == "GeometryCollection"
                  else [seam_edge])
    c.setStrokeColorRGB(0.85, 0.1, 0.1)
    c.setLineWidth(1.6)
    c.setDash([5, 3], 0)
    for g in seam_parts:
        if g.geom_type != "LineString" or len(g.coords) < 2:
            continue
        p = c.beginPath()
        cs = list(g.coords)
        p.moveTo(X(cs[0][0]), Y(cs[0][1]))
        for (px, py) in cs[1:]:
            p.lineTo(X(px), Y(py))
        c.drawPath(p, stroke=1, fill=0)
    c.setDash([], 0)

    for pid in sorted(show):
        fill = (1.0, 0.85, 0.85) if pid in straddle else _RGB_SEAT_FILL
        _map_stroke_poly(c, panels[pid], X, Y, _RGB_SEAT, 0.9, fill_rgb=fill)
    for pid in sorted(show):
        cen = panels[pid].representative_point()
        # single packed sheet since 2026-07-29 — no per-sheet tag (all pieces come
        # from the ONE sheet; the legend names it once).
        lab = pid + (" · SEAM" if pid in straddle else "")
        c.setFillColorRGB(0.55, 0.05, 0.05) if pid in straddle \
            else c.setFillColorRGB(0.0, 0.0, 0.5)
        c.setFont("Helvetica-Bold", 13)
        c.drawCentredString(X(cen.x), Y(cen.y), lab)

    # legend: every piece comes from THE single packed sheet.
    c.setFillColorRGB(0.15, 0.15, 0.15)
    ny = bottom - 14
    c.setFont("Helvetica-Bold", 9)
    c.drawString(left, ny, f"CUT SHEET FOR SIDE {side}")
    ny -= 12.0
    c.setFont("Helvetica", 8.5)
    c.drawString(left, ny,
                 "ALL pieces cut from the ONE packed polycarb sheet "
                 "(TE_Sign_v3_10_polycarb_packed — hand packing): "
                 + ", ".join(sorted(show)))
    ny -= 11.0
    c.drawString(left, ny,
                 "Red dashed line = A/B seam (same split as the panels_base "
                 "halves). "
                 + (f"SEAM-straddlers (on both side pages): "
                    f"{', '.join(sorted(straddle))}." if straddle
                    else "No panel straddles the seam."))
    ny -= 11.0
    c.drawString(left, ny,
                 "Reference page only — cut from TE_Sign_v3_10_polycarb_packed.dxf; "
                 "ids match the placement map and the GT panel ids.")
    c.showPage()


def _draw_led_path_side_page(c, meta, side, MM):
    """ONE per-side LED wiring map (reference, NOT a cut file) drawn from THE DESIGNER'S
    STRING PLAN in the GT (meta['led_paths'] <- load_led_string_plan), 
    A wiring diagram for both sides of the assembly: the
    side's back-panel half (light), every LED a numbered dot in GLOBAL STRING
    ORDER (1..N across the whole side — the order a builder places + screws the
    LEDs), SOLID polylines for in-panel strip runs, DASHED red wire jumps
    exactly per string_plan.jumps (mm label + arrowhead each), a big ENTRY
    marker at the string start and TERM marker at the termination, panel cells
    outlined + P-id labels, legend with the run/jump/total lengths.
    Bench document — big numbers, high contrast. A routing re-plan regenerates
    this page with zero code changes. Loud (P0) on missing meta."""
    import math
    from reportlab.lib.pagesizes import letter
    halves = meta.get("halves")
    led_paths = meta.get("led_paths")
    pmap = (meta.get("lids") or {}).get("polycarb_map")
    if not (halves and led_paths and side in led_paths and pmap):
        raise ValueError(
            f"LED path side-{side} page: meta is missing halves / led_paths / "
            f"lids.polycarb_map (P0)")
    path = led_paths[side]
    segs, jumps = path["segments"], path["jumps"]
    n_leds = path["led_count"]

    pw, ph = letter
    c.setPageSize((pw, ph))
    left, right = 36.0, 36.0
    top, bottom = 74.0, 118.0
    half = halves[side]
    X, Y, _ppm = _map_fit(half.bounds, MM, pw, ph, left, right, top, bottom)

    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(left, ph - 34, f"SIDE {side} — LED placement + wiring path")
    c.setFont("Helvetica", 8.5)
    c.drawString(left, ph - 48,
                 f"TE Sign v3 back-panel half {side} (front view, global frame, "
                 f"NOT to scale). ONE string: {n_leds} LEDs across "
                 f"{len(segs)} panels, {len(jumps)} wire jump(s). "
                 f"Numbering = wiring order.")
    c.drawString(left, ph - 59,
                 "Place + screw the LEDs onto the CNC-cut back panel in dot "
                 "order; run strip inside each panel (solid), jump wire between "
                 "panels (dashed).")
    c.drawString(left, ph - 70,
                 "THE STRING PLAN from the GT — regenerated on re-plan.")

    # LED dot centers in PAGE space. Every dot carries its wiring number to the
    # upper-right, so text placed near one gets covered — the helpers below keep
    # the panel / ENTRY / TERM labels out of those boxes (bench legibility).
    dots = [(X(px), Y(py)) for s in segs for (px, py) in s["points"]]

    def _label_clear(x, y, w):
        """True when the label box centered on (x, y) of width w holds no LED
        dot (dot radius 3 + its number, which sits up-right of the dot)."""
        return all(not (x - w / 2.0 - 4.5 <= dx <= x + w / 2.0 + 4.5
                        and y - 6.0 <= dy <= y + 13.0) for (dx, dy) in dots)

    # the half outline (light) + this side's panel cells (lighter, labeled).
    _map_stroke_poly(c, half, X, Y, _RGB_SIL, 1.2)
    own_ids = {s["id"] for s in segs}
    for pan in pmap["panels"]:
        if pan["id"] in own_ids:
            _map_stroke_poly(c, pan["poly"], X, Y, (0.78, 0.78, 0.78), 0.6)
    c.setFont("Helvetica", 9)
    for pan in pmap["panels"]:
        if pan["id"] not in own_ids:
            continue
        cen = pan["poly"].representative_point()
        px0, py0 = X(cen.x), Y(cen.y)
        w = c.stringWidth(pan["id"], "Helvetica", 9)
        # nudge off the representative point until the id is not under a dot;
        # if the cell is too crowded to place it clear, keep the true center
        # (the id is still readable next to its cell — never dropped).
        for (ox, oy) in ((0, 0), (0, -15), (0, 15), (-26, 0), (26, 0),
                         (0, -30), (0, 30)):
            if _label_clear(px0 + ox, py0 + oy, w):
                px0, py0 = px0 + ox, py0 + oy
                break
        c.setFillColorRGB(0.62, 0.62, 0.62)
        c.drawCentredString(px0, py0, pan["id"])

    ink = _RGB_HALF_A_INK if side == "A" else _RGB_HALF_B_INK
    red = (0.85, 0.15, 0.15)

    # in-panel strip runs (solid) in string order.
    c.setStrokeColorRGB(*ink)
    c.setLineWidth(1.5)
    for s in segs:
        pts = s["points"]
        if len(pts) < 2:
            continue
        p = c.beginPath()
        p.moveTo(X(pts[0][0]), Y(pts[0][1]))
        for (px, py) in pts[1:]:
            p.lineTo(X(px), Y(py))
        c.drawPath(p, stroke=1, fill=0)

    # wire jumps: dashed red, EXACTLY the jump records — arrowhead at the
    # destination LED + the jump length (mm) at the midpoint.
    for j in jumps:
        ax, ay = X(j["from"][0]), Y(j["from"][1])
        bx, by = X(j["to"][0]), Y(j["to"][1])
        c.setStrokeColorRGB(*red)
        c.setLineWidth(1.1)
        c.setDash([4, 3], 0)
        c.line(ax, ay, bx, by)
        c.setDash([], 0)
        # arrowhead: filled triangle just short of the destination dot.
        dx, dy = bx - ax, by - ay
        L = math.hypot(dx, dy) or 1.0
        ux, uy = dx / L, dy / L
        tipx, tipy = bx - ux * 4.2, by - uy * 4.2   # pull back off the dot
        bxx, bxy = tipx - ux * 6.0, tipy - uy * 6.0
        px, py_ = -uy, ux
        p = c.beginPath()
        p.moveTo(tipx, tipy)
        p.lineTo(bxx + px * 2.6, bxy + py_ * 2.6)
        p.lineTo(bxx - px * 2.6, bxy - py_ * 2.6)
        p.close()
        c.setFillColorRGB(*red)
        c.drawPath(p, stroke=0, fill=1)
        # mm label at the midpoint, offset perpendicular to the jump.
        mx, my = (ax + bx) / 2.0 + px * 7.0, (ay + by) / 2.0 + py_ * 7.0
        c.setFont("Helvetica-Bold", 6.5)
        c.drawCentredString(mx, my - 2.2, f"{j['len_mm']:.1f} mm")

    # ENTRY / TERM markers (big, unmissable at the bench) — drawn UNDER the
    # dots/numbers so the wiring numbers stay on top.
    e = segs[0]["points"][0]
    t = segs[-1]["points"][-1]
    c.setFont("Helvetica-Bold", 9.5)

    def _marker_label(mx, my, txt, rgb):
        """Draw a marker caption below-right of its LED, flipping to below-left
        when the right side is occupied by another numbered dot."""
        w = c.stringWidth(txt, "Helvetica-Bold", 9.5)
        c.setFillColorRGB(*rgb)
        if _label_clear(mx + 8.0 + w / 2.0, my - 10.5, w):
            c.drawString(mx + 8.0, my - 10.5, txt)
        else:
            c.drawRightString(mx - 8.0, my - 10.5, txt)

    c.setStrokeColorRGB(*ink)
    c.setLineWidth(1.6)
    c.circle(X(e[0]), Y(e[1]), 6.2, stroke=1, fill=0)      # ring around LED 1
    _marker_label(X(e[0]), Y(e[1]), f"ENTRY ({path['entry_panel']})", ink)
    c.setStrokeColorRGB(*red)
    c.rect(X(t[0]) - 5.2, Y(t[1]) - 5.2, 10.4, 10.4, stroke=1, fill=0)
    _marker_label(X(t[0]), Y(t[1]), f"TERM ({path['term_panel']})", red)

    # numbered LED dots, GLOBAL string order (1..N) — bench-legible. The first
    # and last numbers sit further out so the ENTRY ring / TERM square never
    # covers them.
    n = 0
    c.setLineWidth(0.7)
    for s in segs:
        for (px, py) in s["points"]:
            n += 1
            c.setFillColorRGB(*ink)
            c.setStrokeColorRGB(1, 1, 1)
            c.circle(X(px), Y(py), 3.0, stroke=1, fill=1)  # white rim = contrast
            ox, oy = (8.2, 4.6) if n in (1, n_leds) else (3.9, 2.8)
            c.setFillColorRGB(0.05, 0.05, 0.05)
            c.setFont("Helvetica-Bold", 7.0)
            c.drawString(X(px) + ox, Y(py) + oy, str(n))

    # legend.
    c.setFillColorRGB(0.15, 0.15, 0.15)
    ny = bottom - 14
    c.setFont("Helvetica-Bold", 9)
    c.drawString(left, ny, f"LEGEND — SIDE {side} WIRING (string plan)")
    ny -= 12.0
    c.setFont("Helvetica", 8.5)
    c.drawString(left, ny,
                 "SOLID = LED strip run inside one panel. DASHED (red, arrow + "
                 "mm) = wire jump between panels. Dot number = wiring order.")
    ny -= 11.0
    c.drawString(left, ny,
                 "Ring = ENTRY (power/data in, LED 1), square = TERM (last LED); "
                 "(rev) = strip laid opposite its panel strand.")
    ny -= 11.0
    c.drawString(left, ny,
                 "String order: "
                 + " → ".join(s["id"] + (" (rev)" if s["reversed"] else "")
                              for s in segs)
                 + f"  ({n_leds} LEDs).")
    ny -= 11.0
    c.drawString(left, ny,
                 f"Lengths (plan): strip runs {path['run_mm']:.1f} mm + wire "
                 f"jumps {path['jump_mm']:.1f} mm = {path['total_mm']:.1f} mm "
                 f"total.")
    ny -= 11.0
    c.drawString(left, ny,
                 "Ids match the polycarb maps / GT panels. Reference page only — "
                 "LED dips are CNC'd on the backpanel sheets (POCKET_D1.5_LED).")
    c.showPage()


def write_lid_pdfs(addendums, meta, cuts_dir, assembly_dir):
    """The lid/polycarb PDFs of the export tree, single-page each:
        Cuts/     one 1:1 cut-sheet PDF per EXPORT-ENABLED nested sheet (08-11 —
                  the panels_base 06/07 pages are export-disabled, kept for later)
        Assembly/ the polycarb placement map + the two per-side assembly maps
    Returns the ordered list of paths."""
    from reportlab.lib.units import mm as MM

    lid_pages = [a for a in addendums if a.kind == "nested_sheet"]
    if not lid_pages:
        raise ValueError("write_lid_pdfs: no nested lid/polycarb pages to write (P0)")
    paths = []
    for a in sorted(lid_pages, key=lambda p: p.num):
        if not a.export_enabled:
            continue                # logged by export() at the DXF pass
        paths.append(_write_one_page_pdf(
            os.path.join(cuts_dir, a.pdf_filename),
            lambda c, a=a: _draw_nested_sheet_page(c, a, MM)))

    # the labeled polycarb placement map (where each panel lives on the sign).
    paths.append(_write_one_page_pdf(
        os.path.join(assembly_dir, POLYCARB_PLACEMENT_PDF_FILENAME),
        lambda c: _draw_polycarb_placement_page(c, meta, MM)))
    # the per-side polycarb ASSEMBLY maps (side -> panels -> placements).
    for side in ("A", "B"):
        paths.append(_write_one_page_pdf(
            os.path.join(assembly_dir, polycarb_assembly_map_pdf_filename(side)),
            lambda c, side=side: _draw_polycarb_assembly_side_page(
                c, meta, side, MM)))
    return paths


# --------------------------------------------------------------------------- #
#  Orchestration
# --------------------------------------------------------------------------- #
def export(out_dir, seam_mode=DEFAULT_SEAM_MODE,
           width_mm=PRODUCTION_SIGN_W_MM, height_mm=PRODUCTION_SIGN_H_MM,
           write_pdfs=True):
    """Build + write the CURRENT export set into `out_dir` as the current
    two-folder tree — `Cuts/` (the DXFs imported into VCarve + their 1:1 /
    CLEAN / LABELED PDFs) and `Assembly/` (the labeled reference maps). Registry
    pages with export_enabled=False (BP fronts 01/02, braces 03, panels_base 06/07)
    are BUILT and validated but not written — logged loudly, kept for later.
    Returns (addendums, meta, files)."""
    cuts_dir = os.path.join(out_dir, "Cuts")
    assembly_dir = os.path.join(out_dir, "Assembly")
    os.makedirs(cuts_dir, exist_ok=True)
    os.makedirs(assembly_dir, exist_ok=True)
    addendums, meta = build_addendums(seam_mode, width_mm, height_mm)
    files = []
    for a in addendums:
        if not a.export_enabled:
            print(f"EXPORT-DISABLED: {a.stem} ({a.kind}) — kept in code, not in "
                  f"the current cut set")
            continue
        files.append(write_dxf(a, cuts_dir))
        # global-frame pages (the LED-only backpanel sheets 01/02) get their 1:1
        # PDF here; sheet-frame pages ship via the writers below.
        if write_pdfs and a.kind in ("front", "braces_profile"):
            files.append(write_pdf(a, cuts_dir))
    if write_pdfs:
        files.extend(write_walls_pdfs(addendums, meta, cuts_dir, assembly_dir))
        files.extend(write_lid_pdfs(addendums, meta, cuts_dir, assembly_dir))
        # per-side LED wiring maps -> Assembly/.
        from reportlab.lib.units import mm as MM
        for side in ("A", "B"):
            files.append(_write_one_page_pdf(
                os.path.join(assembly_dir, led_path_pdf_filename(side)),
                lambda c, side=side: _draw_led_path_side_page(c, meta, side, MM)))
    meta["files"] = files
    return addendums, meta, files


def _default_out_dir():
    # Generated cut files are scratch output: <family>/out/cnc (gitignored).
    return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         "..", "out", "cnc"))


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="te_sign_v3_cnc_addendum",
        description="Emit TE Sign v3 build-book machining ADDENDUMS (DXF + 1:1 PDF, "
                    "global frame, for VCarve import).")
    p.add_argument("--out", default=None,
                   help="output directory (default: <family>/out/cnc)")
    p.add_argument("--seam", default=DEFAULT_SEAM_MODE,
                   choices=list(ex.seams.SEAM_MODES),
                   help=f"global seam mode (default: {DEFAULT_SEAM_MODE})")
    p.add_argument("--width-mm", type=float, default=PRODUCTION_SIGN_W_MM)
    p.add_argument("--height-mm", type=float, default=PRODUCTION_SIGN_H_MM)
    p.add_argument("--no-pdf", action="store_true", help="skip the 1:1 PDFs")
    args = p.parse_args(argv)

    out_dir = args.out or _default_out_dir()

    result = {"pass": False, "files": [], "counts": {}, "errors": []}
    try:
        addendums, meta, files = export(
            out_dir, seam_mode=args.seam, width_mm=args.width_mm,
            height_mm=args.height_mm, write_pdfs=not args.no_pdf)
        result["files"] = files
        result["counts"] = meta["counts"]
        result["pass"] = True
    except Exception as ex_err:               # noqa: BLE001 — surface loudly in the line
        result["errors"].append(f"{type(ex_err).__name__}: {ex_err}")

    print("ADDENDUM:" + json.dumps(result, sort_keys=True))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
