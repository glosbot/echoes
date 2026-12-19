# Using your own fab and parts supplier

`pcbsys` names no fabrication house and no parts supplier. Everything that depends on one is a file you fill in.
As shipped, each of these files holds example values and the commands that need a real supplier stop and tell you
what is missing.

| What | File | Shipped state |
| --- | --- | --- |
| Fab capabilities (track / space, drills, rings, edge clearance, thickness set) | `system/fab_rules/profiles.json` | two EXAMPLE profiles (`fab_4l_std_1oz_v1`, `fab_4l_fine_1oz_v1`) |
| DRC rules for those capabilities | `system/fab_rules/<profile id>.kicad_dru` | the rule files of the two example profiles |
| Parts supplier: endpoint, JSON shape, part-number format, vocabulary | `system/fab_rules/parts_source.json` | no endpoint, any non-empty part number accepted |
| Placement rotation corrections for your fab's assembly | `system/fab_rules/rotations.json` | four `NOT_VERIFIED` example rows |
| Supplier part numbers in a circuit | the `SUPPLIER_PN` field of every assembled part | the demo boards carry `EXAMPLE-...` values |

## 1. Fab profile

The numbers in `profiles.json` and the `.kicad_dru` files are one conservative example set. They are not any fab's
guarantee and were not re-read from a capabilities page for this release.

1. Save your fab's published capabilities page (the gate G0 asks for a dated snapshot) and record it under
   `capabilities_source` (`url`, `read_at`, `snapshot`, `snapshot_sha256`).
2. Copy a profile, give it your own `id`, set `design_values_mm` at or above the fab's minimums, write what the fab
   publishes into `vendor_minimums_mm`, and list the board thicknesses it offers.
3. Copy the `.kicad_dru`, change the values to the same numbers, name it in the profile's `rule_file`.
4. Name the profile id in each design's `01_limits/pcb_side_inputs.json`
   (`export_parameters.board.fabrication_profile_id`). `limits-validate` rule V1 refuses an unknown profile, a layer
   count or a thickness the profile does not offer.
5. Run `pcbsys step-cal`: the STEP Z calibration is per thickness.

## 2. Parts supplier

Gate G2 checks every BOM line against a dated snapshot of your supplier's public part data.
`pcbsys parts-snapshot --design <D>` takes it; with nothing configured it prints `PARTS SNAPSHOT NOT TAKEN`, the reason
and these steps, exits 2 and writes nothing.

In `system/fab_rules/parts_source.json`:

- `part_data.endpoint`: the supplier's public, read-only part-detail GET URL with one `%s` for the part number
  (shape: `https://parts.example.invalid/detail?code=%s`). The environment variable `ECHOES_FAB_PARTS_ENDPOINT`
  overrides it for one run. Read the supplier's terms of use first; pcbsys sends GET requests only.
- `part_data.response`: how to read one JSON answer: the field and value that mean success, the object that holds the
  part, and the key of each of the nine fields pcbsys uses (`supplier_pn`, `mpn`, `manufacturer`, `package`,
  `library_type`, `stock`, `status`, `assembly_process`, `datasheet`). The keys shipped are an example of one shape.
- `part_data.assemblable`, `part_data.basic_library_types`: the values that mean "the fab can place it" and "no
  per-line surcharge".
- `supplier_pn_pattern`: a regular expression for your supplier's catalogue numbers.

Snapshots stay local. A snapshot writes the supplier's raw answers to `<D>/reports/parts_raw/<stamp>/` and an
evidence file with the full request URLs to `<D>/reports/parts_evidence_<stamp>.json`. Both are git-ignored
(`pcb/.gitignore`): they are the supplier's data, fetched under your account of their terms, and are not published
with the repository unless you un-ignore them on purpose.

If your supplier has no such endpoint or answers in another format than flat JSON, G2 cannot be evidenced by
`parts-snapshot`; it stays BLOCKED. That is the honest state, not an error to work around.

Then replace the `EXAMPLE-...` values in the circuit source with real catalogue numbers and declare `mpn` and
`manufacturer` per part; G2 compares them with the supplier's answer.

## 3. Footprints and 3D models (optional converter)

`pcbsys lib-import` and `TestBoard1LedPCB/lib/fetch_lib.py` can call the third-party tool `easyeda2kicad`. That tool
downloads from the one supplier ecosystem it was written for; it is optional and nothing else depends on it. To use
it, write its part-number option (one `%s`, see `easyeda2kicad --help`) into `library_importer.id_argument`. With any
other supplier, add symbols, footprints and STEP models to `system/libs/fab/` by hand; `pcbsys lib-import --no-fetch`
still runs the pad, symbol and 3D checks against `package_expectations.json`.

## 4. Rotation corrections

`rotations.json` is keyed by (supplier part number, footprint). Only `VERIFIED` rows with evidence (your fab's assembly
preview, dated) are applied. Check your fab's rotation sign convention; the table assumes counter-clockwise positive.

## What still carries one supplier's shape in this release

- The review dashboard (`system/runner/review_report.py`) builds part links from a placeholder search URL
  (`fab.example`) and its fee wording assumes a "basic / extended" library model.
- `parts_policy.json` uses the field `pcba_service` and `max_extended_lines` from the same model.
- Test fixtures under `system/*/tests/` use `C<digits>` style numbers as sample data.

None of this was exercised against a real fab or supplier from this repository.
