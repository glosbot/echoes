# Operation: prepare a manufacturing release

Goal: a folder a shop or a printer operator can use without asking questions, and that
can be traced back to the exact source and parameters.

**A release is prepared only when the owner asks for it.** A passing verify or a
finished review does not start one.

## What exists in this repository, and what does not

| Need | Status |
|---|---|
| STEP export of a component | No CLI command. Done with the Fusion API in a payload ([action 12](../02_actions/12_export_geometry.md)); `families/icefinder/05_tests/icefinder_v0_operator.py export` is a working family-level example |
| STL / 3MF export | No driver helper and no family example. Fusion API only; treat as unverified here |
| 2D cut files (DXF / SVG / PDF), nesting, cost, handover ZIP | Family-level and offline: `families/te_sign/04_cnc/` |
| Illustrated assembly book | Family-level: `families/te_sign/04_build_book/` |
| Slicing, G-code, CAM toolpaths | Not implemented. Out of scope for the driver |
| A generic release packager | Not implemented. Follow the checklist below by hand |

## Gate: do not start unless

- [ ] Full `echoes verify <family>` passes **on the exact source being released**
- [ ] Offline tests pass
- [ ] A [DFM review](05_dfm_review.md) exists with no open blockers
- [ ] The intent's "Status and known gaps" is current
- [ ] The parameter set is fixed and written down (defaults, or the listed overrides)

## Steps

| # | Do | Notes |
|---|---|---|
| 1 | Create `families/<family>/out/release/<stamp>/` | `out/` is gitignored. Never write releases into the source tree |
| 2 | Build the release parameter set in a scratch document | [action 03](../02_actions/03_build_in_scratch.md) |
| 3 | Run the verify checks on **that** build | Same job or the next one; no edits in between |
| 4 | Export each manufactured part in its **manufacturing pose** | Printed parts: bed face down. Sheet parts: flat, in sheet coordinates |
| 5 | Leave out everything that is not made: mock hardware, tool bodies, reference bodies | Name such bodies with a clear prefix so the exporter can skip them (`icefinder` uses `MOCK_`) |
| 6 | Check each exported file | Exists, size > 0; for STEP, re-import into a scratch document and compare bounding box and volume with the source body when the fit matters |
| 7 | Write `manifest.json` | One row per file: name, sha256, source body, units, pose |
| 8 | Write the release README | [`../04_templates/release_readme.md`](../04_templates/release_readme.md) |
| 9 | Report | Folder path, file list with hashes, the `VERIFY:` line, open risks |

## Per process

| Process | Hand over | Must state |
|---|---|---|
| FDM / resin printing | STEP per part (STL only if asked) | Material, layer height, nozzle, orientation, supports yes/no, infill or wall count where strength matters, quantity |
| CNC router, sheet goods | DXF or SVG per part or per nested sheet, plus a dimensioned PDF | Sheet material and **measured** thickness, bit diameter assumed, which lines are through cuts / pockets / drill points and their depths, grain or face side, quantity |
| Laser | DXF or SVG | Material and thickness, kerf assumed, cut / score / engrave by layer or colour, units |
| Purchased hardware | A bill of materials | Standard, size, length, quantity, and whether each line is a selected part or a placeholder |

## Rules

- **Units and scale are stated in the README and checked in one file.** A DXF read as
  inches is the classic failure.
- **Unchanged parts are copied, not regenerated.** If a previous release exists and a
  part did not change, copy the file and confirm the hash matches the old manifest.
  Regenerating can move a vertex by a rounding step and makes "what changed" unreadable.
- **Never delete an older release.** The owner prunes.
- **The README points to the intent** for the design reasoning; it does not repeat it.
- **Say what is temporary or assumed** (placeholder prices, unselected hardware,
  estimated dimensions).
- **Do not order, upload or send anything.** Handing over files is the end of this
  operation.

## Done when

- [ ] Every manufactured part has a file, in pose, with a hash
- [ ] Nothing non-manufactured is in the set
- [ ] README and manifest are complete
- [ ] The report lists the files, the `VERIFY:` line, and every assumption
