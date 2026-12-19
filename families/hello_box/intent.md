# hello_box

The smallest complete family: a parametric open-top box with an optional lid. It exists
to show the whole loop (intent, component, schema, verify payload) in about 100 lines.
All dimensions are millimetres.

## Geometry rules

- **Base** `hello_box_base`: a `width` x `depth` x `height` block centred on the origin in
  XY, sitting on z = 0. A cavity of `(width - 2*wall)` x `(depth - 2*wall)` is cut from
  z = `wall` up through the top, leaving a floor and four walls of thickness `wall`.
- **Lid** `hello_box_lid` (only when `lid_enabled`): a plate `width` x `depth` x `wall`
  centred at x = `width + 10` (10 mm beside the base, so both print flat), with a lip of
  height `wall` under it. The lip footprint is the cavity shrunk by `lid_clearance` per
  side: `(width - 2*wall - 2*lid_clearance)` x `(depth - 2*wall - 2*lid_clearance)`.
- The build is rejected if `2*wall >= min(width, depth)`, if `wall >= height`, or if the
  clearance leaves no lip.

## Parameters

| key | default | min | max | step | meaning |
|---|---|---|---|---|---|
| `width` | 60 | 20 | 200 | 1 | outer X size, mm |
| `depth` | 40 | 20 | 200 | 1 | outer Y size, mm |
| `height` | 30 | 10 | 100 | 1 | outer Z size of the base, mm |
| `wall` | 2 | 1 | 5 | 0.5 | wall, floor and lid-plate thickness, mm |
| `lid_enabled` | true | | | | build the lid |
| `lid_clearance` | 0.2 | 0 | 1 | 0.05 | gap between lip and cavity, per side, mm |

Keep this table, `get_model_schema()` and `DEFAULTS` in `01_components/hello_box.py`
identical; `tests/driver/test_hello_box_and_palette.py` checks all three.

## Verification

`05_tests/verify_hello_box.py` builds the defaults in a driver-owned scratch document and
checks: two solid bodies; bounding boxes equal the parameters; material inside a wall, in
the floor and in the lid plate and lip; void in the cavity, above the open top and just
outside the lip; then rebuilds with `lid_enabled = false` and expects one body.
