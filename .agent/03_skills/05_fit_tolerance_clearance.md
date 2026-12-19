# Skill: fit, tolerance, clearance

CAD is exact. Made parts are not. Every place two things meet needs a decided gap, and
the decision belongs in the intent as a parameter with a provenance tag.

All numbers below are **starting points `[D]`** for a first build. Replace them with
values measured on the actual machine and material, then tag those `[GT]`.

## Vocabulary

| Term | Meaning |
|---|---|
| Nominal | The dimension in the model |
| Tolerance | How far a made dimension may be from nominal |
| Clearance | Designed gap between mating surfaces (positive: loose) |
| Interference | Designed overlap (negative clearance: press fit) |
| Stack-up | Sum of tolerances along a chain of parts |
| Datum | The surface or axis that dimensions are measured from |

## Fit classes: clearance per side

| Fit | Use | FDM (0.4 mm nozzle) | Resin print | CNC router, wood sheet | Laser, acrylic/ply |
|---|---|---|---|---|---|
| Loose / drop-in | Lids, covers, parts placed by hand | 0.3 to 0.5 | 0.15 to 0.25 | 0.5 to 1.0 | 0.2 to 0.3 |
| Sliding | Drawers, guides, parts that move | 0.2 to 0.3 | 0.1 to 0.15 | 0.3 to 0.5 | 0.1 to 0.2 |
| Location / snug | Parts positioned by the fit, removable | 0.1 to 0.2 | 0.05 to 0.1 | 0.1 to 0.25 | 0.0 to 0.1 |
| Press | Held by friction | 0.0 to −0.1 | 0.0 to −0.05 | −0.05 to −0.15 (tab in slot) | kerf-compensated, test first |

Values in mm, per side. A slot for a tab therefore grows by twice the value.

## Rules

1. **Every mating pair gets a named clearance parameter.** Never bake a gap into two
   unrelated numbers. `hello_box` does this with `lid_clearance` (per side).
2. **State per side or total, in the parameter's label.** Mixing them halves or doubles
   every fit.
3. **Put the clearance on the part that is cheaper to remake**, or on the cut feature
   (hole, slot) rather than the solid one (pin, tab). Keep purchased and already-made
   parts at their measured size.
4. **Measured parts are ground truth.** A board, battery, screw or sheet thickness goes
   into the intent as `[GT]` with how it was measured. The model wraps around it.
5. **Sheet thickness is never nominal.** "18 mm" plywood is rarely 18.0. Make the
   thickness a parameter, measure the actual stock, and derive every slot from it.
6. **Holes print and cut small; outer dimensions print large.** Compensate on the hole.
7. **Decide what absorbs the error.** In any chain, one interface must be loose or
   adjustable (a slot instead of a hole, a gap hidden by a lip).
8. **A fit that matters gets a test piece before the full part.** Model the coupon as a
   small family or a parameter set and say in the intent that the value is `[EST]` until
   the coupon is measured.

## Stack-up: the short method

1. Draw the chain of dimensions from one datum to the gap you care about.
2. Add the tolerances along the chain (worst case), or root-sum-square them when there
   are four or more independent contributors.
3. The designed clearance must exceed that sum, or the chain needs an adjustable link.

| Chain | Typical trap |
|---|---|
| N stacked sheets | N × the thickness error of one sheet. Ten layers of "18 mm" sheet can be 3 mm off |
| Board on standoffs inside a case | Standoff height + board thickness + connector height + case wall, each with its own error |
| Lid lip in a cavity | Both walls' position error plus both lip faces |
| Parts located by several pins | Hole-position error accumulates; use two pins (one round, one slotted), not four |

## Datums

- Dimension features from the surface that locates the part in use, not from whatever
  edge is convenient in the sketch.
- Mating parts share a datum: build both from the same origin and the same parameters,
  so a change moves both.
- Say in the intent which face is the datum for each interface.

## Verifying fits in CAD

| Check | How |
|---|---|
| The designed gap exists | Minimum distance between the two bodies equals the clearance parameter ([action 08](../02_actions/08_interference_and_clearance.md)) |
| Nothing overlaps | Interference over all bodies is zero, except the listed press fits |
| The fit survives the range | Build at the smallest and largest clearance values; both valid |
| Worst-case parts still assemble | Build with the mating part's dimensions at +tolerance and −tolerance if they are parameters |

CAD can show that the **nominal** gap is what you designed. It cannot show that the gap
is right. Only a made part does that; until then the intent says "not physically tested".

## Recording a fit result from the owner

When the owner reports a made part ("too tight", "0.3 mm of play", "does not go in"):

1. Write it into the intent in their words, with the date, tagged `[GT]`.
2. Change the clearance parameter; keep the old value in the intent as superseded.
3. Note which made parts now differ from the code defaults.
