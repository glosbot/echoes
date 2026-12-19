# Skill: fasteners, inserts, dowels

Fasteners are purchased parts with fixed sizes. The design fits them, never the other
way round. Hole sizes below are **starting points `[D]`** for metric hardware; the
datasheet of the selected part wins, and a measured part is `[GT]`.

## Choose the joint

| Need | Use |
|---|---|
| Opened often, in plastic | Machine screw into a heat-set brass insert |
| Opened rarely, in plastic | Self-tapping (thread-forming) screw into a plain boss |
| Clamp through two parts | Screw + nut (captive nut pocket on one side) |
| Removable panel in wood sheet | Machine screw into a threaded insert or T-nut |
| Permanent, wood sheet | Wood screw with a pilot hole; glue + dowels |
| Alignment only | Dowel pins, two per joint |
| No tools | Snap fit, magnet, friction |

Use as few screw sizes and lengths as possible across a design; every extra size is a
bill-of-materials line and an assembly mistake waiting.

## Hole sizes (mm)

| Thread | Clearance hole (close / normal) | Tap or self-tap pilot in plastic | Heat-set insert hole (typical) | Head diameter, socket cap | Nut across flats |
|---|---|---|---|---|---|
| M2 | 2.2 / 2.4 | 1.6 to 1.7 | 3.2 | 3.8 | 4.0 |
| M2.5 | 2.7 / 2.9 | 2.0 to 2.1 | 4.0 | 4.5 | 5.0 |
| M3 | 3.2 / 3.4 | 2.5 to 2.6 | 4.0 to 4.2 | 5.5 | 5.5 |
| M4 | 4.3 / 4.5 | 3.3 to 3.4 | 5.6 to 5.7 | 7.0 | 7.0 |
| M5 | 5.3 / 5.5 | 4.2 to 4.3 | 6.4 to 6.8 | 8.5 | 8.0 |

- Insert hole diameter and depth vary by maker: take them from the selected part's
  datasheet and record the part in the intent. Until a part is selected, the value is a
  review envelope, tagged accordingly.
- Printed holes come out small: add the process compensation on top
  ([fits](05_fit_tolerance_clearance.md)).

## Bosses and walls around a fastener

| Feature | Rule |
|---|---|
| Boss outer diameter, heat-set insert | Insert hole + 2 × (1.6 mm or more wall); about 2× the insert diameter |
| Boss outer diameter, self-tapping | 2 to 2.5 × screw diameter |
| Insert hole depth | Insert length + 1 mm or more, so displaced plastic has somewhere to go |
| Screw engagement | Insert: full insert length. Self-tapping in plastic: 2 to 2.5 × diameter |
| Edge distance | Hole centre ≥ 2 × hole diameter from any edge (more in plywood and acrylic) |
| Boss to wall | Tie tall bosses to the wall with ribs; a free-standing boss snaps |
| Counterbore | Head diameter + 0.5 mm, depth = head height + 0.2 mm |
| Countersink | Only in material thick enough to keep a cylinder under the cone |
| Print orientation | Insert axis along the print's Z where possible: round holes, strong boss |

## Tool access

A screw that cannot be reached cannot be tightened.

- Model the driver as a mock cylinder on the screw axis: bit diameter plus clearance,
  long enough to reach from outside. Check interference against every part present **at
  that assembly step**.
- Leave room for fingers or pliers at nuts.
- Soldering-iron access for heat-set inserts: straight in along the hole axis, before
  neighbouring parts are installed.
- `families/icefinder` includes a screwdriver-reach check as an example of this pattern.

## Screw length

`length = clamped thickness + engagement`, rounded **down** to the next standard length
if the hole is blind (so it never bottoms out), **up** if it is a through hole with a
nut. Standard lengths: 4, 5, 6, 8, 10, 12, 16, 20, 25, 30 mm.

Check: a void probe along the axis from under the head to screw-tip + 0.5 mm; the tip
must not touch the bottom of a blind hole or break through a show face.

## Dowels and alignment

- Two dowels locate a part; a third over-constrains it. Make one hole round and the
  other a short slot along the line between them when tolerance is loose.
- Hole = dowel diameter + location clearance on one part, press on the other.
- Offset the dowel pattern so the part cannot be assembled rotated or flipped.
- Stacked layers: the same dowel axes through every layer, verified by probes in each.

## Wood sheet specifics

| Fastener | Rule |
|---|---|
| Wood screw into the face | Pilot ≈ core diameter; clearance hole in the top piece; countersink or washer |
| Wood screw into a plywood edge | Weak and splits plies; use a cross dowel, an insert, or a block |
| Threaded insert / T-nut | Seat it on the face the load pulls against, so load pulls it in, not out |
| Glue joint | Needs clamping access; long-grain faces glue well, edges and end grain poorly |

## Modelling and verifying hardware

| Do | Why |
|---|---|
| Build each purchased part as a named mock body at datasheet size | Interference and access checks need it |
| Prefix and colour mocks so they are never exported as parts | They are not manufactured |
| Keep a hole schedule as data (position, diameter, depth, purpose) | One source for geometry, drawings and checks (`te_sign_v3_hole_schedule.py` is an example) |
| Probe every hole: void on the axis, material beside it | Catches missing and misplaced holes |
| List designed contacts (insert in pilot hole) explicitly | They are intentional overlaps, not collisions |
| Put the bill of materials in the intent with each line marked selected or placeholder | A placeholder is not a part |

## Not claimed without a test

Pull-out strength, torque limits, thread life, creep under clamp load.
