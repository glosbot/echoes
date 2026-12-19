# Skill: DFM for CNC router work in sheet goods

Plywood, MDF, plastics and composites cut flat on a router. The reference family is
`families/te_sign` (layered sheet parts, offline nesting, cut files, cost).

Numbers are **starting points `[D]`**; the shop's machine, bits and stock decide.

## First decisions

| Decision | Why it matters |
|---|---|
| Sheet material, and its **measured** thickness | Every slot, rebate and stack height derives from it |
| Sheet size available (and the usable area after clamping margins) | Largest single part; where seams go |
| Bit diameter(s) | Minimum inside corner radius, minimum slot width, smallest hole |
| Machine travel and Z clearance | Largest part, deepest pocket |
| One-sided or two-sided machining | Features on both faces need a flip and registration |
| Who cuts it and what files they want | DXF layers, depths, naming |

## Geometry rules

| Topic | Rule | Why |
|---|---|---|
| Inside corners | Radius ≥ bit radius (6.35 mm bit → 3.2 mm corner). A square mating part needs relief: dog-bone or T-bone | A round bit cannot cut a sharp inside corner |
| Outside corners | Any; a small radius reduces splintering | |
| Slot width | ≥ bit diameter, better 1.1× so the bit clears chips | Full-width slotting burns and deflects |
| Smallest hole | Bit diameter (plunge) or about 1.5× (helical) | Smaller holes: mark a drill point instead |
| Pocket depth | Leave a floor of 3 mm or more in wood sheet | Thin floors tear and bow |
| Narrow webs | ≥ 2× sheet thickness between cutouts in plywood; more near an edge | Plies split |
| Part too large for a sheet | Split with a designed seam: finger joint, splice plate, scarf, or staggered seams between layers | A butt joint alone has no strength |
| Thin slivers | Avoid parts or offcuts narrower than about 10 mm | They move during the cut and get thrown |
| Hold-down | Parts need tabs or an onion-skin pass, or enough area for vacuum | Small parts shift on the last pass |
| Grain / face | State face-up side and grain direction when looks or stiffness matter | Plywood is stiffer along the face grain |
| Edge quality | Up-cut bits fray the top face, down-cut the bottom; compression bits for both | Note the visible face |

## Sheet thickness is a parameter

- Never write `18.0` in geometry. Use a thickness parameter per material, tagged
  `[GT]` once the actual stock is measured (measure several sheets; it varies).
- Slots for tabs: `thickness + 2 × clearance`
  ([fits](05_fit_tolerance_clearance.md)).
- Stacked layers: total height is `n × thickness`; the error multiplies by `n`. Keep
  one interface in the stack adjustable, or reference critical heights from one face.
- Keep the stack math in a pure function and test it offline
  (`families/te_sign/01_components/te_sign_v3_stack.py` is the pattern).

## Joints for sheet parts

| Joint | Use | Notes |
|---|---|---|
| Tab and slot | Locating panels at right angles | Dog-bone the slot corners; clearance per side |
| Finger joint | Corners, long seams | Finger width ≥ sheet thickness |
| Rebate / dado | Shelves, backs | Depth ⅓ to ½ of thickness |
| Dowels | Aligning stacked layers and seams | Two per part minimum; hole = dowel + location clearance |
| Splice plate | Joining two pieces end to end in one layer | Plate spans the seam on the hidden face; screw or glue |
| Staggered seams | Multi-layer builds larger than a sheet | Seams in adjacent layers offset so each layer bridges the other's seam |
| Screws + inserts or T-nuts | Removable panels | [fasteners](09_fasteners_and_inserts.md) |

## Design the data once, derive everything

Keep each sheet part's outline as plain data (closed polygons in mm) inside the family.
From that one source generate:

1. the Fusion bodies (for 3D checks: stack, interference, renders);
2. the 2D cut files (DXF / SVG / PDF), offline;
3. the nesting, the sheet count and the cost.

Then the cut file can never drift from the model. `te_sign` works this way; its export
and handover commands are in `families/te_sign/README.md`.

## Nesting and yield

- Parts must fit the sheet with a margin from the edge (about 10 to 25 mm) and spacing
  between parts of at least the bit diameter plus a few millimetres.
- Fix the rotation of parts where grain direction matters; allow free rotation otherwise.
- Report sheets needed per material and the yield. A design that needs one more sheet
  for one small part is a cost finding: can that part be split or shrunk?
- Sheet prices in a family may be placeholders; say so (`te_sign_v3_cost.py` states it).

## Cut-file conventions to agree with the shop

| Item | State explicitly |
|---|---|
| Units | mm, and one known dimension to check scale |
| Layers or colours | Outside cut, inside cut, pocket (with depth), drill point (with diameter and depth), engrave |
| Tool compensation | Whether lines are the finished edge (usual) or the tool path |
| Dog-bones | Drawn in the file, or to be added by the shop |
| Tabs | Drawn, or left to the operator |
| Part labels | Number every part; the same number in the assembly document |
| Quantity and material per file | |

## What to verify

| Claim | Check |
|---|---|
| Every part fits a sheet | Offline: bounding box of each outline vs usable sheet area |
| Outlines are valid | Offline: closed, non-self-crossing, positive area, inside-corner radius ≥ bit radius |
| Layers stack to the intended height | Offline stack math + bounding box of the built stack |
| Dowel and screw holes line up through the layers | Probes: void at each hole axis in every layer it must pass through; material just beside it |
| Seams are bridged | The body above and below a seam has material across it at the seam line |
| No layer collides with another | Interference check ([action 08](../02_actions/08_interference_and_clearance.md)) |
| Nesting matches the bodies | Part count in the nest equals body count per layer |

## What CAD cannot tell you

Tear-out, burn, bit deflection, sheet warp, real thickness. State these as untested.
