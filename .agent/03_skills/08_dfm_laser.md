# Skill: DFM for laser cutting

Flat parts cut or engraved from sheet: acrylic, plywood, MDF, card, thin plastics, and
(on suitable machines) sheet metal. No family in this repository targets laser cutting
yet; this is general know-how. The data-first approach of
[CNC sheet work](07_dfm_cnc_sheet.md) applies unchanged.

Numbers are **starting points `[D]`**; the machine and material decide.

## First decisions

| Decision | Why |
|---|---|
| Material and measured thickness | Slot widths; whether it can be cut at all |
| Bed size | Largest part |
| Kerf for this material on this machine | Every fit |
| Cut / score / engrave operations | File layers |
| Which face is the show face | The underside can carry marks from the bed |

Confirm the material is safe to laser. Some plastics release corrosive or toxic gas
when cut (PVC is the standard example) and must never be used. If the material is not
known to be laser-safe, flag it as a blocker.

## Kerf

The beam removes a strip of material (the kerf), commonly 0.1 to 0.25 mm wide for thin
sheet on a CO₂ machine. Parts come out smaller and holes larger by half the kerf per
edge.

| Want | Draw |
|---|---|
| Exact outer size | Outline offset outward by kerf / 2 |
| Exact hole or slot | Opening offset inward by kerf / 2 |
| Press fit tab in slot | Slot width = thickness − a fraction of the kerf; test on a coupon |
| Loose fit | Slot width = thickness + clearance |

- Make `kerf` a parameter, tagged `[EST]` until a test cut is measured, then `[GT]`.
- Agree with the operator whether the file is nominal geometry or already compensated.
  Compensating twice is the classic error.
- The cut edge is slightly tapered through the thickness; thick sheet shows it.

## Geometry rules

| Topic | Rule |
|---|---|
| Inside corners | Can be sharp, but add a small radius (0.5 mm) or relief at slot corners: acrylic cracks from sharp inside corners |
| Minimum feature width | About the sheet thickness for free-standing strips; thinner parts burn or snap |
| Hole diameter | Not smaller than about half the thickness |
| Spacing between cuts | At least the thickness; close parallel cuts overheat and warp |
| Small parts | Fall through the bed; add bridging tabs or cut them from a carrier |
| Engraved text | Stroke 0.3 mm or more; state depth or just "surface" |
| Nodes | Small bumps on tab edges give a press fit that tolerates thickness variation |
| Living hinges | Lattice patterns in plywood flex but are fragile; treat as decorative unless tested |
| Heat | Long thin acrylic parts bow; plywood chars at edges, which shows on a show face |

## Joints

Same family as sheet CNC, without the bit-radius limit: tab and slot, finger joints,
T-slot for a captive nut and screw (slot width = nut across-flats + clearance, nut
pocket depth = nut thickness + clearance), stacked layers on dowels or screws.

Acrylic can be solvent-welded on flat faces; laser-cut edges are stressed and may craze
with solvent, so prefer mechanical joints at cut edges.

## File conventions

| Item | State |
|---|---|
| Units | mm, plus one reference dimension |
| Operation per layer or colour | Cut through / score / engrave; the shop's own colour scheme if it has one |
| Line type | Hairline vectors for cuts; closed paths; no duplicates (a doubled line is cut twice and burns) |
| Order | Inner cuts before outer cuts, engraving before cutting |
| Kerf | Compensated in the file, or nominal |
| Material, thickness, quantity | Per file |

## What to verify

| Claim | Check (offline, on the outline data) |
|---|---|
| Fits the bed | Bounding box of each part vs bed minus margin |
| Paths are clean | Closed, no self-crossing, no duplicate segments, no zero-length segments |
| Slots match the sheet | Slot width equals the formula from thickness, clearance and kerf |
| Tabs meet slots | Position of every tab equals the position of its slot in the mating part |
| Stack assembles in 3D | Build the bodies in Fusion at measured thickness; interference check |

## What CAD cannot tell you

Actual kerf, char, taper, warp, whether a press fit holds. Cut a coupon with the real
slot and tab sizes first; record the result in the intent as `[GT]`.
