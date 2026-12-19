# te_sign — the TE iceberg sign (model id `te_sign_v3`)

A large back-lit LED sign made from CNC-cut plywood and polycarbonate, written as parametric
Fusion code plus an offline fabrication pipeline. Read [`intent.md`](intent.md) first: it states
what the design must do, the z-stack, the full parameter table and the known gaps.

At the defaults it builds 45 bodies in about eight minutes (a layered wall, a recessed holder, 11
polycarbonate panels, an opaque top design, splice plates and latch markers) in a 1972.63 x
2509.52 mm footprint, 133.35 mm deep.

## Folder map

| Folder | What is in it |
|---|---|
| `intent.md` | The design intent (single source of truth) |
| `00_gt/` | Ground truth: logo artwork, sizing drawing, the designer's export (`te_sign_v3_ribs_panels.json`: seam, panels, LEDs, wall groups, insert points), as-built polycarbonate outlines |
| `01_components/` | Geometry builders, one module per layer (`te_sign_v3_back_panel.py`, `_outer_wall`, `_panels_base`, `_front_panel`, `_top_design`, ...) and the pure-Python helpers they share (`_stack`, `_seams`, `_walls`, `_dowels`, `_fasteners`, `_hole_schedule`, `_trace_graph`, ...) |
| `02_models/te_sign_v3_model.py` | Assembler and `get_model_schema()` (the parameter contract) |
| `03_tools/te_sign_v3_panel_designer.html` | Self-contained browser tool for selecting the seam, ribs, panels, wall groups, inserts and LED strings; it exports the JSON in `00_gt` |
| `04_build_book/` | Offline build-book composer (PDF) and its lint |
| `04_cnc/` | Offline CNC export (DXF / SVG / PDF, nesting), cost estimate, per-sheet images, handover package, numbered cut sheets |
| `05_tests/` | Offline pytest suite and `verify_te_sign_v3.py`, the payload that runs inside Fusion |
| `out/` | Default destination for everything generated (gitignored) |

File names keep the `te_sign_v3_*` prefix because the modules import each other by bare name.

## Build and verify in Fusion

1. `echoes health --wait 120` (Fusion running with the driver add-in).
2. Build: `echoes generate te_sign_v3` (add `--set key=value`; keys are in `intent.md` section 4), or
   `echoes schema te_sign_v3` to see the contract. A full build takes about eight minutes; the CLI
   submits it without blocking, so poll with `echoes result <job_id>` and do not retry while it runs.
3. Verify: `echoes exec --file families/te_sign/05_tests/verify_te_sign_v3.py --deadline 1200`. It
   builds in a driver-owned scratch document (never your document) and prints one line
   `VERIFY:{"pass": true|false, "errors": [...]}`.
4. Fast loop: edit the constant `ISOLATED_LAYER = None` at the top of the verify file to, for example,
   `"back_panel"` (one of `back_panel`, `ribs`, `outer_wall`, `panels_base`, `top_design`,
   `latch_guides`). It then builds and checks that one layer only. Run the full build once at the end
   to catch cross-layer effects.

Shorter form: `echoes verify te_sign --deadline 1200` finds the single `verify_*.py` in `05_tests/`;
`--define ISOLATED_LAYER=back_panel` sets the fast-loop layer without editing the file.

## Offline tests (no Fusion)

```
cd families/te_sign/05_tests
python -m pytest -q
```

The suite stubs Fusion's `adsk` modules and exercises the pure geometry, stack math, fastener
validation, nesting, cost, build-book and CNC code. It needs the dependencies below. One test module, `test_cnc_addendum.py`, is skipped with a stated reason: it needs
`05_tests/te_sign_v3_polycarb_packed_golden.json` (the pinned hand-packed polycarbonate arrangement), which is
not in this repository. The image and handover tests need matplotlib and skip without it. With every package
below installed the suite reports 358 passed, 1 skipped.

## CNC files and the handover package

All offline, all written under `out/` unless you pass a path.

```
# per-part DXF/SVG/PDF + nesting + manifest + README, as a function call:
python -c "import sys; sys.path.insert(0,'04_cnc'); import te_sign_v3_cnc_export as ex; ex.export('custom','out/cnc')"
# the same plus validation renders, per-sheet images, completeness check and a ZIP:
python 04_cnc/te_sign_v3_make_handover.py --out out/handover --zip out/handover.zip
# numbered single-page cut sheets (needs the polycarbonate golden, see above):
python 04_cnc/te_sign_v3_cnc_addendum.py --out out/cut_sheets
```

Set the environment variable `TE_SIGN_CONTACT` (or assign `te_sign_v3_cnc_export.CONTACT`) to print a
contact line on the PDF cover, README and handover index; it is empty by default. Sheet prices in
`04_cnc/te_sign_v3_cost.py` are placeholders: edit `SHEET_COSTS_USD` for real quotes.

## Build book

The data for the book is extracted from the built model, so the PDF needs Fusion once:

1. Build with the `build_book` parameter on (`echoes generate te_sign_v3 --set build_book=true`). The
   model renders views, writes `out/te_sign_v3_build_book_data.json`, then shells out to a system
   Python to run the composer and the lint. That Python must have reportlab and pypdfium2: set the
   environment variable `ECHOES_PYTHON` to it, otherwise `python3`, `python` and `py` on PATH are
   tried in that order. If none qualifies the model prints a clear error plus the manual command and
   carries on.
2. Or compose by hand from an existing data file:

```
python 04_build_book/te_sign_v3_compose_build_book.py --data out/te_sign_v3_build_book_data.json \
    --out out/te_sign_v3_build_book.pdf --proof-dir out/te_sign_v3_build_book_proofs \
    --render-dir out/renders
python 04_build_book/te_sign_v3_book_lint.py --data out/te_sign_v3_build_book_data.json
```

## Dependencies

Fusion side: only the driver's ops (`driver/ops`) and Fusion's own Python.
Offline side (plain Python 3.10 or newer, tested on 3.13.2): numpy 2.4.1, shapely 2.1.2, ezdxf 1.4.4,
reportlab 5.0.0, pypdfium2 5.6.0, Pillow 12.1.1, pytest 9.0.2, plus matplotlib (any recent 3.x; used
only for the per-sheet PNGs).

## Notes

- The panel designer HTML is generated from the GT data; the JSON it exports must stay equal to
  `00_gt/te_sign_v3_ribs_panels.json` (the tests compare its embedded defaults with the code).
- `00_gt/te_logo.svg` is the logo artwork the 73 centerline segments were traced from. The code does not
  read it at run time: the segments are embedded in `01_components/te_sign_v3.py`; the file is kept as the
  provenance of that data.
