# Operation: DFM review pass

Goal: find what will go wrong when the design is made, while it is still cheap to
change, and turn each finding into a parameter, a rule in the intent, or a check.

Output: a filled [`../04_templates/dfm_review.md`](../04_templates/dfm_review.md).

## Inputs

- The intent: process and material per part, machine limits, assembly sequence.
- A current passing `VERIFY:` line. Do not review geometry that does not build.
- The owner's real limits when known: printer bed and nozzle, sheet sizes and
  thicknesses in stock, router bit diameters, laser bed and kerf. Unknown limits are
  `[EST]` and listed as open questions, not silently assumed.

## Pass order

Run the passes in this order; a finding in an early pass changes later ones.

| # | Pass | Question | Skill |
|---|---|---|---|
| 1 | **Process fit** | Is each part made by the right process, in one piece that fits the machine? | [06](../03_skills/06_dfm_printing.md) [07](../03_skills/07_dfm_cnc_sheet.md) [08](../03_skills/08_dfm_laser.md) |
| 2 | **Orientation and access** | How does each part sit on the bed or sheet? Can the tool reach every feature from that side? | same |
| 3 | **Minimum features** | Walls, slots, holes, radii, bridges, overhangs against process limits | same |
| 4 | **Fits** | Every mating pair: nominal gap, tolerance stack, which side absorbs error | [05](../03_skills/05_fit_tolerance_clearance.md) |
| 5 | **Fasteners and inserts** | Hole sizes, edge distances, tool access, standard lengths | [09](../03_skills/09_fasteners_and_inserts.md) |
| 6 | **Assembly** | Can it be put together in the stated order, by hand, and taken apart? Do moving parts move? | [10](../03_skills/10_assemblies_and_mechanisms.md) |
| 7 | **Material and cost** | Sheet count and yield, print time and supports, part count, special tools | [07](../03_skills/07_dfm_cnc_sheet.md) |
| 8 | **Robustness** | What happens at the ends of each parameter range and at the tolerance extremes? | [03](../03_skills/03_verification_design.md) |

## How to measure instead of guess

| Claim | Measure with |
|---|---|
| Part fits the bed / sheet | Bounding box of the body in its **manufacturing pose** ([action 07](../02_actions/07_probe_geometry.md)) |
| Wall or web is at least t | Paired probes: material at mid-wall, void at ±(t/2 + margin) |
| Gap between two parts is g | `measureMinimumDistance` ([action 08](../02_actions/08_interference_and_clearance.md)) |
| Nothing collides | Interference check on all bodies, mock hardware included ([action 08](../02_actions/08_interference_and_clearance.md)) |
| A moving part clears along its travel | Interference at stepped poses along the motion ([skill 10](../03_skills/10_assemblies_and_mechanisms.md)) |
| A tool or driver can reach | A mock body for the tool (cylinder for a bit or screwdriver), then interference |
| Parts nest on N sheets | The family's offline nesting, if it has one (`families/te_sign/04_cnc/`) |

## Classify every finding

| Severity | Meaning | Action |
|---|---|---|
| **Blocker** | Cannot be made or assembled as drawn | Fix before any release |
| **Risk** | Can be made; likely to fail, need rework or hand fitting | Fix, or record the accepted risk in the intent with the owner's decision |
| **Cost** | Works; wastes material, time or parts | Propose; the owner decides |
| **Note** | Good practice, optional | List |

## Turn findings into the design

For each fix, prefer in this order:

1. A **geometry rule** in the code that cannot be violated (the component raises if a
   wall would be thinner than the process minimum).
2. A **parameter** with a range that excludes the bad values, tagged `[D]` with the
   reason in the intent.
3. A **check** in the verify payload or an offline test that fails when it regresses.
4. A written **assembly or fabrication note** in the intent, when geometry cannot carry it.

A DFM fix is a design change: run it through
[change an existing design](03_change_existing_design.md). Changes to look, cost or a
locked part are the owner's call.

## Done when

- [ ] Every part has a stated process, material, pose and machine envelope
- [ ] Every mating pair has a stated nominal gap with a tag
- [ ] Blockers are fixed and verified; risks are fixed or accepted in the intent
- [ ] Interference check reports zero unplanned collisions
- [ ] The review file states what was measured and what was only reasoned
- [ ] Nothing in the review claims a physical test that was not done
