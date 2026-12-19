# TE iceberg sign (v3) — design intent

> Model id: `te_sign_v3` · Family folder: `families/te_sign/` · Source of truth for what the
> design must do. If you change a geometry rule, change this file, the component defaults and
> `get_model_schema()` in the same change.

## 1. Purpose

The TE iceberg sign is a large, back-lit LED sign made from CNC-cut plywood and polycarbonate. It
reproduces an iceberg line-art logo (73 centerline segments, 32-vertex silhouette) as a multi-layer
sandwich: a plywood back panel that carries the LEDs, a laminated Baltic-birch perimeter wall, a
plywood holder (`panels_base`) recessed flush into a groove in that wall, eleven cut polycarbonate
diffuser panels seated in the holder, and an opaque birch top design that stroke-traces the whole
artwork over everything. Wall top, holder top and every polycarbonate top are coplanar, so the top
design lies flat with no step and no visible gap.

"Good" means:

- every fabricated piece fits a 4 x 8 ft sheet (the sign itself is far larger than a sheet, so the
  back panel, holder, top design and wall are all split on one shared seam);
- the layers meet on one flush plane and nothing overlaps (panels vs wall, holder strips vs wall,
  all verified in CAD);
- all fasteners are hidden behind the opaque top or on the rear face;
- a builder can cut and assemble the sign from the generated build book and the CNC files alone.

The family is a complete pipeline: parametric Fusion geometry (`01_components`, `02_models`), a
panel / seam / LED designer tool (`03_tools`), an offline build-book composer (`04_build_book`) and
an offline CNC exporter with nesting and cost estimate (`04_cnc`).

## 2. What it is: layers and z-stack

z = 0 is the rear face of the back panel; +z points to the viewer. All numbers are millimetres at
the defaults (wall layer count n = 5, 3/4" top design, 1/4" polycarb). Every plane is a function of
n and is computed in `01_components/te_sign_v3_stack.py` (pure Python, no Fusion); the build
asserts it loudly (`assert_flush`).

| # | Layer (id) | Material | z span (mm) | Bodies |
|---|---|---|---|---|
| 0 | Sign map (`sign`) | sketch only | 0 | none (73 centerline segments + annotations) |
| 1 | Back panel (`back_panel`) | 3/4" plywood, 19.05 | 0 to 19.05 | `BP_A`, `BP_B` + 4 rear splice plates `back_brace_NN` (z 0 down to -19.05) |
| 2 | Ribs (`ribs`, optional, off) | 2x2 lumber, 38.1 | 19.05 to 57.15 | one stick per selected trace edge |
| 3 | Outer wall (`outer_wall`) | n x 3/4" Baltic birch | 19.05 to 114.3 | `wall_L{i}_{A\|B}`, 2n bodies (10 at n = 5) |
| 4 | Holder (`panels_base`) | 3/4" plywood, 19.05 | 95.25 to 114.3 | `panels_base_A`, `panels_base_B` + 6 underside splices `pb_splice_NN` |
| 5 | Front panels (`front_panel`) | polycarbonate, 6.35 | 107.95 to 114.3 | 11 bodies `panel_P01` to `panel_P11` |
| 6 | Top design (`top_design`) | 3/4" birch plywood, 19.05 | 114.3 to 133.35 | `top_design_A`, `top_design_B` |
| 7 | Latch guides (`latch_guides`) | marker bodies | 54.3 to 133.35 | 8 bodies `latch_guide_NN` |

Default build: 45 bodies (6 + 10 + 8 + 11 + 2 + 8), whole-fixture depth 133.35 mm, footprint equal
to the silhouette bounding box 1972.63 x 2509.52 mm.

Cross-section at the wall (n = 5):

```
z 133.35  ─── top design (opaque birch, 19.05) ────────────────────────────
z 114.3   ═══ FLUSH PLANE: wall top = holder top = polycarb top ═══════════
              wall layer 5 = outer LIP ring only (17.6 mm wide)
z 107.95      polycarb panels (6.35) seat in the holder rebate
z 95.25   ─── holder (19.05) drops into the groove; layers 1-4 are the seat
              wall layers 1-4 (full 38.1 mm band + seam ribbon)
z 19.05   ─── back panel (19.05, LED-mount face up) ──────────────────────
z 0
```

Key rules of the stack:

- **Wall.** n laminated layers (`WALL_LAYER_THICKNESS_MM` = 19.05, the one constant that owns the
  wall z-stack). Layers 1 to n-1 are the full 38.1 mm band plus a one-sided seam ribbon per half;
  layer n is a narrow lip band only (`lip = 38.1 - groove width`, 17.6 mm at the defaults). The step
  between lip and seat stack is the emergent groove, depth one layer (19.05).
- **Holder.** Strips (came) cut from 16 selected trace segments plus a border ring that sits in the
  groove; polycarbonate rebates run along every strip and border. Rebate depth equals the polycarbonate
  thickness, which must stay below the holder thickness so the rebate never cuts through.
- **Top design.** Strokes a welded copy of all 73 segments with round joins plus a perimeter border
  strip, so it covers every holder strip, rebate and the wall groove. Thickness 19.05 to 38.1.
- **Sign map.** The z = 0 sketch layer is the reference for everything else and is not fabricated.

Designer-side artefacts (not Fusion layers): the polycarbonate panel set (11 panels, locked), the
seam polyline, the LED layout (74 LEDs, hexagonal fill, 166.7 mm pitch; 40 on side A, 34 on side B),
the insert points and the wall cut-groups G1 to G6 all live in `00_gt/te_sign_v3_ribs_panels.json`
and are produced by `03_tools/te_sign_v3_panel_designer.html`.

## 3. Requirements

Tags: `[GT]` measured ground truth, `[D]` designer default or decision, `[EST]` estimate.

**Size and stock**

- R1. The measured sign is 6'-9 3/4" wide x 8'-8" high (81.75 x 104 in, 2076.45 x 2641.60 mm); the
  artwork extents are bbox x 19.0..757.502, y 47.0..992.0 in logo SVG units, scaled independently in x
  and y to hit these numbers exactly. `[GT]`
- R2. The default build is 95 % of the measured sign, 6'5.6625" x 8'2.8" (1972.63 x 2509.52 mm), so
  both seam halves fit a 4 x 8 ft sheet when nested at an angle (side A needs about 1155 mm of
  oriented width; side B about 733 mm). Set width inches 9.75 and height inches 8.0 (feet 6 and 8) to
  build full size. `[D]`
- R3. Every fabricated sheet material is 4 x 8 ft (1219.2 x 2438.4 mm). `[D]`
- R4. Nominal stock: back panel 3/4" plywood (19.05); wall layers 3/4" Baltic birch (19.05); holder
  3/4" plywood (19.05); top design 3/4" birch-veneer plywood (19.05); polycarbonate panels 1/4"
  (6.35); ribs 2x2 lumber (38.1 square). `[GT]`
- R5. True Baltic birch is metric (3/4" nominal is 18.0 mm actual). If 18 mm stock is delivered, set
  `WALL_LAYER_THICKNESS_MM` to 18.0 in `te_sign_v3_stack.py` and re-derive the buyable F2 screw
  length; the F2 length is written against the stack function so it follows. `[D]`

**Stack and flushness**

- R6. Wall layer count n defaults to 5 (range 1 to 6); wall top = flush plane = 19.05 + 19.05 n
  (114.3 at n = 5). `[D]`
- R7. Wall top, holder top and every polycarbonate top lie on the one flush plane; the top design
  starts there (114.3 to 133.35 at the defaults). `assert_flush(n)` validates this loudly. `[D]`
- R8. The holder thickness equals the groove depth (one layer, 19.05); the groove width equals
  `pb_border_width_mm + pb_fit_clearance_mm` (20.5 mm), reconciled by the model so the two can never
  drift; an outer lip (17.6 mm) always remains and conceals the holder. `[D]`
- R9. Polycarbonate thickness defaults to 6.35 mm and must be strictly below the holder thickness;
  rebate depth equals it. `[D]`
- R10. Polycarbonate panels overlap neither the wall nor the holder (cut-to-fit against both, zero
  collision); holder internal strips stop at the wall's inner face (cavity = outline inset by 38.1);
  only the border ring sits in the groove. `[D]`
- R11. The top design covers the holder footprint completely: strip width at least the larger of the
  holder strip and the holder border; this is checked loudly. `[D]`

**Seam and splitting**

- R12. Back panel, holder, top design and wall split on ONE global seam chosen by `seam_mode`
  (`custom` default = the designer-chosen seam; `jagged`, `vertical`, `horizontal`). Half A is the
  half containing the lower-left-most outline point; pieces are `BP_A/BP_B`, `panels_base_A/B`,
  `top_design_A/B`, `wall_L{i}_A/B` in every mode. `[D]`
- R13. The back panel halves are joined by splice plates on the REAR face (outside the light path)
  and the holder halves by hidden underside splices below the holder (in the strip shadow). `[D]`
- R14. The panel set is exactly 11 polycarbonate panels (P01 to P11) selected in the designer from the
  holder's triangular faces; the set is locked and stored in the GT JSON. `[GT]`

**Fastening and registration**

- R15. 1/4" (6.35 mm) dowels register the glue-up: at most 3 per cut piece (near start, middle, near
  end along the piece centerline, `DOWEL_END_MARGIN_MM` = 40; a short piece gets 2 or 1), riding the
  lip centerline so one dowel passes through every wall layer including the lip; the same axes continue
  as blind pockets in the back panel top face with the floor guarded at least 6 mm above the rear
  face. `[D]`
- R16. Two hidden screw tiers, one insert SKU (1/4"-20 hex-drive threaded insert, 12.7 mm OD x
  12.7 mm long). F1 fastens the top sandwich only (holder + polycarbonate + top design): a 1" (25.4)
  button-head screw driven from the holder bottom up into an insert in the top design's back face; 6 per
  half at inset 27.85 mm, engagement 10.35 mm, 5.35 mm web left in the top. F2 pulls the holder onto
  the wall stack from the back: a socket-head screw of length 19.05 n + 6.35 mm (4" at n = 5) through the
  back panel and seat layers into an insert in the holder border; 4 per half at inset 24.9 mm,
  engagement 12.7 mm, rear counterbore 6.35 mm. `[D]`
- R17. Fastener keep-outs: at least 40 mm from the seam, 15 mm from any LED, 2 x insert OD from any
  dowel, and 2 x insert OD between the two tiers. Placement is validated pre-geometry by a 16-row
  cross-validation matrix (row 4 retired) (`validate_fastener_configs`); a breach raises, nothing is silently clamped.
  Tier-2 screws snap to strip-to-wall nodes where available. `[D]`
- R18. Five fixed type tags are etched beside holes on the correct face of the correct piece: D1
  dowel (back panel top), F1 clearance (holder bottom), F2 clearance (back panel top), T1 insert (top
  design bottom), T2 insert (holder bottom). Counts at the defaults: D1 24, F1 12, F2 8, T1 12,
  T2 8. Bottom-face tags are mirrored so they read when the piece is flipped. `[D]`
- R19. Eight side draw latches clamp the polycarbonate + top sandwich to the walls; the latch guides
  mark their positions (50 mm wide, 15 mm proud of the wall face, from 60 mm below the wall top to the
  top of the top design). `[D]`

**Light and LEDs**

- R20. LED positions come from the GT JSON (74 LEDs: 40 on side A, 34 on side B). Each LED gets a
  6.35 mm diameter, 1.5 mm deep placement dip on the back panel's LED-mount face. `[D]`
- R21. Each side's LEDs form one continuous string whose order is stored in the GT JSON
  (`leds.string_plan`); the wiring map is drawn from it and every claim is cross-checked against the
  GT geometry (hard error on any disagreement). `[D]`

**Fabrication**

- R22. The CNC deliverable is DXF (authoritative, millimetres, R2000, closed polylines, no text) plus
  PDFs; the operation is encoded in the layer name; one 1/4" (6.35 mm) end mill, screw-to-spoilboard
  hold-down. `[D]`
- R23. Wood nests keep a 12.7 mm part-to-part gap, a 25.4 mm sheet-edge margin and a 5.0 mm raster
  grid, nest with true-shape packing and rotation, and fail loudly (never split or scale) if a piece
  cannot fit one 4 x 8 sheet. `[D]`
- R24. The optimisation target is wood sheet count, not dollars; there is no fixed budget. `[D]`
- R25. Sheet prices in `te_sign_v3_cost.py` are placeholders (baltic_birch 95, plywood 80, birch_ply
  115 USD per sheet, polycarbonate 0) and must be replaced by real quotes; an unpriced material raises.
  `[EST]`
- R26. No silent fallbacks: a missing input, invalid combination or failed check raises with numbers
  rather than producing a plausible but wrong part. `[D]`

## 4. Parameters

Generated from `get_model_schema()` (80 keys in three cards). The model reads every key by this
name; defaults are shown to six decimals and ranges are inclusive. A key that is not here (for
example the fastener counts and insert dimensions) is a code-level default in
`te_sign_v3_fasteners.FASTENER_DEFAULTS`, not a user parameter.

**Generation card**

| Key | Default | Range | Step | Meaning |
|---|---|---|---|---|
| `width_feet` | 6 | 0 to 30 | 1 | Overall sign width, whole feet (width = feet + inches). |
| `width_inches` | 5.6625 | 0 to 11.75 | 0.25 | Overall sign width, extra inches. Default total 6'5.6625" = 1972.63 mm (95 % of the measured 6'9.75"). |
| `height_feet` | 8 | 0 to 30 | 1 | Overall sign height, whole feet. |
| `height_inches` | 2.8 | 0 to 11.75 | 0.25 | Overall sign height, extra inches. Default total 8'2.8" = 2509.52 mm (95 % of the measured 8'8"). |
| `seam_mode` | custom | custom / jagged / vertical / horizontal | - | The ONE global seam shared by back panel, holder, top design and wall: `custom` = the designer-chosen seam, `jagged` = automatic welded node path, `vertical` / `horizontal` = straight centre line. |
| `enable_sign` | true | on / off | - | Build the 2D sign map (73 centerline segments, z = 0, no solids). |
| `enable_gt_annotations` | true | on / off | - | Sign map: draw the ground-truth dimensions and title block. |
| `enable_build_book` | false | on / off | - | Sign map: draw the build-book layer (segment IDs, dimensions, sheet). |
| `enable_back_panel` | true | on / off | - | Build the back panel layer. |
| `back_panel_split` | true | on / off | - | Split the back panel into BP_A / BP_B on the global seam (so each half fits a sheet). |
| `back_brace_count` | 4 | 1 to 8 | 1 | Number of rear splice plates joining BP_A and BP_B. |
| `back_brace_width_mm` | 160 | 30 to 400 | 10 | Splice plate width along the seam. |
| `back_brace_thickness_mm` | 19.05 | 6 to 40 | 1 | Splice plate thickness (extends behind z = 0). |
| `back_brace_span_mm` | 400 | 60 to 2500 | 50 | Splice plate length across the seam. |
| `back_brace_inset_mm` | 40 | 0 to 150 | 5 | Splice plate inset from the silhouette edge. |
| `enable_led_dips` | true | on / off | - | Cut a shallow placement dip at every LED position on the LED-mount face. |
| `led_dip_diameter_mm` | 6.35 | 2 to 12 | 0.5 | LED dip diameter. |
| `led_dip_depth_mm` | 1.5 | 0.5 to 10 | 0.5 | LED dip depth. |
| `enable_dowel_pockets` | true | on / off | - | Cut the blind 1/4" dowel registration pockets in the back panel's top face (at most 3 per cut piece). |
| `enable_screw_holes` | true | on / off | - | Cut the base-screw (F2) through holes and their rear head counterbores. |
| `screw_head_cb_dia_mm` | 14 | 8 to 24 | 0.5 | Screw-head counterbore diameter (rear face). |
| `enable_panel_led_engrave` | true | on / off | - | Engrave the panel borders and the LED path as a thin visual assembly aid. |
| `engrave_width_mm` | 0.6 | 0.3 to 2 | 0.1 | Engrave line width. |
| `engrave_depth_mm` | 0.3 | 0.1 to 2 | 0.1 | Engrave depth. |
| `enable_hole_labels` | true | on / off | - | Etch a type tag (D1 / F2) beside every dowel and base-screw hole on the LED-mount face. |
| `hole_label_char_mm` | 10 | 4 to 20 | 1 | Hole-label glyph height. |
| `hole_label_depth_mm` | 0.3 | 0.1 to 2 | 0.1 | Hole-label etch depth. |
| `enable_ribs` | false | on / off | - | Build the optional 2x2 stiffening ribs on the back panel (off: the holder replaces their role). |
| `use_rib_json` | true | on / off | - | Take the rib selection from the designer JSON in `00_gt`; off = seeded random subset. |
| `rib_count` | 8 | 1 to 30 | 1 | Rib count in random mode. |
| `rib_seed` | 42 | 1 to 99999 | 1 | Random seed in random mode. |
| `enable_outer_wall` | true | on / off | - | Build the layered outer wall. |
| `wall_layer_count` | 5 | 1 to 6 | 1 | Wall layer count n; the wall is n layers of 19.05 mm, so the wall top / flush plane is z = 19.05 + 19.05 n. |
| `wall_groove_width_mm` | 20.5 | 4 to 36 | 0.5 | Width of the emergent groove the holder border seats in; the build overrides it with `pb_border_width_mm + pb_fit_clearance_mm` when the holder is enabled. Lip = 38.1 - this, and must stay > 0. |
| `wall_boss_width_mm` | 0 | 0 to 40 | 0.5 | Wall boss disc width at fastener axes; 0 = off. |
| `enable_panels_base` | true | on / off | - | Build the panels_base holder. |
| `pb_strip_width_in` | 1.5 | 0.5 to 4 | 0.25 | Holder came strip width (full width per segment). |
| `pb_border_width_mm` | 20 | 6 to 34 | 0.5 | Holder border-ring width; border + fit clearance must stay under the 38.1 mm wall thickness so an outer lip remains. |
| `pb_fit_clearance_mm` | 0.5 | 0 to 3 | 0.1 | Fit clearance between the border ring and the groove (groove width = border + this). |
| `pb_rebate_width_in` | 0.1875 | 0.125 to 1.5 | 0.125 | Rebate ledge width per side (3/16" default). |
| `pb_poly_thickness_mm` | 6.35 | 3 to 15 | 0.5 | Polycarb thickness; the rebate depth equals it and must stay below the holder thickness. |
| `pb_clearance_mm` | 0.5 | 0 to 3 | 0.1 | Panel-edge clearance in the rebate. |
| `panels_base_split` | true | on / off | - | Split the holder into panels_base_A / _B on the global seam. |
| `pb_splice_span_mm` | 300 | 60 to 800 | 20 | Underside splice plate span across the seam. |
| `pb_splice_thickness_mm` | 19.05 | 6 to 40 | 1 | Underside splice plate thickness (below the holder). |
| `pb_base_insert_pockets` | true | on / off | - | Cut the Tier-2 (F2) insert pockets in the holder border (base-to-wall fastening). |
| `pb_hole_labels` | true | on / off | - | Etch F1 / T2 tags on the holder's bottom face (mirrored, readable from below). |
| `pb_hole_label_char_mm` | 10 | 4 to 20 | 1 | Holder hole-label glyph height. |
| `pb_hole_label_depth_mm` | 0.3 | 0.1 to 2 | 0.1 | Holder hole-label etch depth (guarded below the web over the F1 counterbores). |
| `enable_front_panel` | true | on / off | - | Build the polycarb front panels (11 cut pieces). |
| `front_panel_thickness_mm` | 19.05 | 1 to 25.4 | 0.5 | Thickness of the legacy v2 solid-sheet fallback only; the panelized build uses `pb_poly_thickness_mm`. |
| `panel_opacity` | 0.35 | 0.05 to 1 | 0.05 | Display opacity of the panels (view only). |
| `panel_seat_clearance_mm` | 0.5 | 0 to 3 | 0.1 | Panel inset beyond the land half-width so the edge sits on the ledge. |
| `panel_f1_clearance` | true | on / off | - | Cut F1 shank clearance holes through the polycarb (a hole that touches no panel is a legal no-op). |
| `enable_top_design` | true | on / off | - | Build the opaque top design layer. |
| `top_design_thickness_mm` | 19.05 | 19.05 to 38.1 | 0.5 | Top design thickness; 3/4" to 1.5" (19.05 to 38.1 mm). |
| `top_strip_width_in` | 1.75 | 0.25 to 4 | 0.25 | Top strip width (floor; automatically raised to cover the holder strip). |
| `top_coverage_margin_in` | 0.25 | 0 to 2 | 0.125 | Overhang of the top strokes beyond the holder strip, each side. |
| `top_border_strip` | true | on / off | - | Add the perimeter border strip so the top covers the wall groove uniformly. |
| `top_clip_to_outline` | true | on / off | - | Clip the strokes to the sign outline. |
| `top_design_split` | true | on / off | - | Split the top design into top_design_A / _B on the global seam. |
| `top_design_insert_pockets` | true | on / off | - | Cut the blind T1 insert pockets from the back face (the design face stays solid). |
| `td_hole_labels` | true | on / off | - | Etch T1 tags on the top design's bottom face (mirrored). |
| `td_hole_label_char_mm` | 10 | 4 to 20 | 1 | Top-design hole-label glyph height. |
| `td_hole_label_depth_mm` | 0.3 | 0.1 to 2 | 0.1 | Top-design hole-label etch depth (guarded below the web). |
| `enable_latch_guides` | true | on / off | - | Build the side-latch position markers. |
| `latch_count` | 8 | 2 to 24 | 1 | Number of latch markers, evenly spaced by arc length around the perimeter. |

**Live pose card (view only)**

| Key | Default | Range | Step | Meaning |
|---|---|---|---|---|
| `pose_only` | false | on / off | - | Apply the pose to the existing build: no clear, no rebuild (view only). |
| `pose_preset` | Assembled | Assembled / Exploded / Fanned / Isolate layer | - | Pose preset (view only): Assembled, Exploded, Fanned or Isolate layer. |
| `pose_gap_in` | 8 | 0 to 24 | 1 | Gap between layers for the Exploded / Fanned / Isolate presets (in). |
| `isolate_layer` | top_design | back_panel / ribs / outer_wall / panels_base / front_panel / top_design / latch_guides | - | Layer shown by the Isolate preset. |
| `pose_dz_back_panel` | 0 | -24 to 24 | 0.5 | Manual z nudge of the back panel (in), added to the preset. |
| `pose_dz_ribs` | 0 | -24 to 24 | 0.5 | Manual z nudge of the ribs (in). |
| `pose_dz_outer_wall` | 0 | -24 to 24 | 0.5 | Manual z nudge of the outer wall (in). |
| `pose_dz_panels_base` | 0 | -24 to 24 | 0.5 | Manual z nudge of the holder (in). |
| `pose_dz_front_panel` | 0 | -24 to 24 | 0.5 | Manual z nudge of the polycarb panels (in). |
| `pose_dz_top_design` | 0 | -24 to 24 | 0.5 | Manual z nudge of the top design (in). |
| `pose_dz_latch_guides` | 0 | -24 to 24 | 0.5 | Manual z nudge of the latch markers (in). |

**Build-book card**

| Key | Default | Range | Step | Meaning |
|---|---|---|---|---|
| `build_book` | false | on / off | - | Also render, extract data and compose the build-book PDF (needs a system Python, see the README). |
| `force_rebuild` | false | on / off | - | Ignore the params-hash cache and rebuild before composing the book. |

The three cards are the contract between the palette, the API and the tests. The Generation card is
assembled from `LAYER_CARDS` in `02_models/te_sign_v3_model.py` (layer order, enable key, default,
section title) so the toggles, the schema and the build's enable map cannot drift. A parameter that
only one layer needs is declared by that layer's `get_schema()`; cross-layer values (`wall_layer_count`,
`seam_mode`, the holder widths, the Tier-2 fastener keys) are injected into every consuming layer by
`compute_layer_params`, so no layer silently falls back to its own default.

## 5. Interfaces

**Seam.** One polyline per `seam_mode` (`te_sign_v3_seams.get_seam_polyline`) splits the back panel,
the holder, the top design and each wall layer. The custom seam runs from an anchor on the outline
through six nodes along trace segments (S58, S40, S44, S30, S03 chain) to the outline again; a hop
between nodes must be a real trace edge. Splices cross the seam: rear plates on the back panel, hidden
underside plates below the holder; the top design is not spliced (it is glued on).

**Wall to back panel.** The wall stands on the back panel registered by dowels (through holes in every
wall layer, blind pockets in the back panel). F2 screws pass through the back panel and the seat layers
(not the lip layer, which has no material at that inset).

**Holder to wall.** The holder border ring drops into the groove: groove width = border + fit clearance
(20.5), the border's inner edge lands on the wall's inner face and the fit clearance sits on the outside.
Holder strips are clipped to the cavity so they meet the border and stop at the wall face.

**Polycarbonate to holder.** Panels seat on a 3/16" (4.7625 mm) ledge per side with 0.5 mm edge
clearance; each panel is boolean-cut by both holder halves and both wall halves (copied in as tools),
so panel-to-holder and panel-to-wall overlap is zero.

**Top design to everything.** Sits flat on the flush plane; its strokes are at least as wide as the holder
strip plus the coverage margin, and a perimeter border strip covers the wall groove. T1 insert pockets are
cut up from its back face and leave a solid 5.35 mm web in front of each insert (guard 5.0 mm).

**LED / back panel.** LEDs mount on the back panel's top (LED-mount) face at the 74 GT positions marked by
1.5 mm dips; strands follow the panel strands in the GT. The front is lit through the polycarbonate and
masked by the opaque top design.

**Tier-1 / Tier-2 coaxiality.** F1 and T1 iterate the same placement; F2 and T2 the same placement; the
clearance tag rides the entry piece and the insert tag the receiving piece of one axis.

**Latches.** Eight side draw latches clamp the sandwich to the walls; the guides are markers only and are
not fabricated.

## 6. Fabrication

**Sheets.** Every material is 4 x 8 ft. Wall boards: 24 seat boards + 6 lip boards + 8 seam ribbons = 38
parts at n = 5 (Baltic birch, folder `baltic_birch_19.05mm`); back panel, holder and splices (plywood);
top design halves (birch-veneer plywood); 11 polycarbonate panels (their own folder).

**CNC export** (`04_cnc/te_sign_v3_cnc_export.py`): per-part DXF (+ SVG and PDF), a manifest, a placement
JSON and README for a shop that re-nests to its own stock; a layout-suggestion nesting SVG per sheet;
`te_sign_v3_make_handover.py` wraps the export, per-sheet images and a completeness check into one ZIP.
Layer names encode the operation, depth and colour (CUT_THROUGH ACI 1, pocket layers ACI 5, drill layers
ACI 3) so one CAM selection equals one toolpath.

**Cut sheets** (`04_cnc/te_sign_v3_cnc_addendum.py`): numbered single-page machining exports for a CAM
program. Back-panel sheets 01/02: the half profile plus the LED dip pockets only (no fasteners, no
dowels). Wall sheets 04/05: the 24-board cut set (G1 to G6 x layers L1 to L4), pure outlines with corner
reliefs, no drill circles; the seam ribbons and the lip boards are excluded for now and drawn NOT CUT on the
placement map. Top-design sheets 08/09: outer release loop and inner window loops split by operation, with
no drills (concave show-face corners round to r 3.175). Polycarbonate sheet 10: all 11 panels, corners
rounded to r 3.7, on one sheet in a hand-packed arrangement stored as pinned data. Holder sheets 06/07
and the braces page 03 are fully buildable but not exported by default. Back-face operations (holder
bottom counterbores and insert pockets, top-design T1 pockets, the F1 clearance holes) are hand-drilled and
deliberately absent from every DXF; their coordinates stay available from `te_sign_v3_fasteners` and
`te_sign_v3_hole_schedule`. Reference PDFs (not cut files): wall placement map, polycarbonate placement map,
per-side polycarbonate assembly maps, per-side LED wiring maps. Counts of pages and boards are derived from
golden nest fixtures in `05_tests/`, and the exporter halts if a re-nest drifts from its golden.

**Cost** (`te_sign_v3_cost.py`): sheet counts per material from the nest, an informational dollar estimate
from the placeholder prices, and a transport warning for any polycarbonate panel larger than 1219.2 mm in
both axes. At the production size the offline run reports 8 wood sheets (Baltic birch 2, birch ply 2,
plywood 4).

**Build book** (`01_components/te_sign_v3_build_book.py` extracts data from the built model;
`04_build_book/te_sign_v3_compose_build_book.py` composes the PDF; `te_sign_v3_book_lint.py` re-reads the data
JSON and the composer's output and asserts every count and number agrees). Pages: cover, hero render, the
optimised nests, one walk-through page per layer, parts inventory, pocket map, seam diagram, two side
sections (top sandwich, wall + back panel), wall segment identity plate, seven action steps (assemble each
side independently, join, build the top sandwich, F2 from the back, latches), F1 screw-stack detail, exploded
view, and the shop appendix (bill of materials, panel table, hole schedule, hardware, part-ID cross
reference, segment maps). The data schema is `te_sign_v3_build_book/5`; the extractor, composer and lint
carry the same version string and a test guards equality.

**Tolerances worth knowing.** Dowel pocket floor at least 6 mm above the rear face; hole-label etch depth
below the web it sits over; polycarbonate seat clearance 0.5 mm; fit clearance of the holder in the groove
0.5 mm; snap tolerance of the designer's planar split 2.0 SVG units; trace weld tolerance 3.5 SVG units
(about 10 mm).

## 7. Verification

| Check | Where | Proves |
|---|---|---|
| Stack math | `05_tests/test_stack.py` | every z plane per n, flush assertion, screw stack / engagement per n, retired constants raise |
| Wall geometry | `test_walls.py`, `test_wall_groups.py` | pure layered-wall footprints, boards, seam ribbons, cut-group derivation from the GT |
| Dowels | `test_dowels.py` | at most 3 per piece, lip-centerline axes, every wall layer carries the dowel |
| Fasteners | `test_fasteners.py` | tier placements, keep-outs, the cross-validation rows, defaults mirrored by the designer HTML |
| Hole schedule | `test_hole_schedule.py` | five fixed tags on the right face of the right piece, coaxial pairs |
| Model routing | `test_model_routing.py` | cross-layer parameters reach every layer, loud validation before geometry |
| Build book | `test_build_book.py` | pure data builders are n-correct, composer renders a synthetic data set, schema lockstep |
| CNC export | `test_cnc_two_tier.py`, `test_two_tier_consumers.py`, `test_cost.py` | two-tier drill marks, consumer stubs, cost accounting |
| Cut sheets | `test_cnc_addendum.py` | registry, layer names, no text entities, nest contracts, label scheme, wiring-map cross-checks |
| Handover package | `test_cnc_handover.py`, `test_make_handover.py`, `test_sheet_images.py` | package structure and README, completeness check, per-sheet images |
| Verify payload | `05_tests/verify_te_sign_v3.py` | in Fusion: 45 bodies, every body solid, per-layer z spans against the stack, footprint against the silhouette, point probes (material in the back panel, wall band at layer 1 and at the lip, top-design border strip; void in the open cavity and above each layer) |

The offline tests need no Fusion (Fusion's API is stubbed). The verify payload prints exactly one
`VERIFY:{...}` line. Set `ISOLATED_LAYER` in it (for example `"back_panel"`) to build and check one layer in
seconds; a full build takes about eight minutes, so submit it without waiting and poll.

Not covered by anything automatic: interference analysis of the full assembly, the printed build book against
the physical sign, and the fit of the real hardware.

## 8. Status and known gaps

- Built in CAD: yes. The full default build (45-body cascade, flush plane 114.3, top 133.35, all three
  interfaces probed clean) last passed live in Fusion at the default size.
- Offline tests: the pure-Python suite is the regression net; the verify payload in this repository has not
  been run by its author against live Fusion and needs a first live run.
- Interference: the full assembly reports 55 overlaps, all of the accepted kind (latch markers, splice
  plates, panel contacts); no structural interface collides.
- Open: the as-built polycarbonate re-capture is blocked by a size mismatch. The as-built JSON and the CNC
  exporter use the measured size (2076.45 x 2641.60 mm) while Fusion builds at the 95 % default
  (1972.63 x 2509.52 mm); a measured-size Fusion build fails an existing back-panel LED / seam-split check.
- Open: the hand-packed polycarbonate arrangement (cut sheet 10) is pinned data in
  `05_tests/te_sign_v3_polycarb_packed_golden.json`; that fixture is not part of this repository, so the
  cut-sheet exporter and its test module cannot run until it is regenerated or supplied.
- Open: schema label text still carries some outdated wording (for example 2x6 wall, 5x10 sheet, a flush
  plane of 158.75) from earlier revisions; the parameter keys, defaults and ranges are authoritative.
- Open: the wall stock thickness question (3/4" nominal versus 18.0 mm actual Baltic birch) and, if 18 mm is
  bought, the re-derivation of the F2 screw length.
- Open: the top design could be split to fit a smaller sheet; that is documented as an option only because it
  adds visible seams on the show face.
- Not built or verified here: physical fabrication and in-use testing.
- Sheet prices are placeholders (`[EST]`).

## 9. Locks

- The seam chain of the `custom` seam, the 11-panel set and the 16-segment holder set stored in
  `00_gt/te_sign_v3_ribs_panels.json` are designer decisions; change them only by re-exporting from the
  designer tool and re-running the tests.
- Wall layer thickness (`WALL_LAYER_THICKNESS_MM`) is the one constant that owns the wall z-stack.
- The back-panel component is shared by the CNC exporter (LED positions, panel strands); change it only
  together with its readers.
- Nest golden fixtures are pinned data; re-capture them deliberately, never to make a drift pass.
