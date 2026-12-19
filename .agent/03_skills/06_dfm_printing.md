# Skill: DFM for 3D printing (FDM and resin)

Numbers are **starting points `[D]`** for a 0.4 mm nozzle FDM printer and a desktop
resin printer. Replace with the owner's machine and material limits; tag those `[GT]`.

## First decisions (write them in the intent, section Fabrication)

| Decision | Options | Drives |
|---|---|---|
| Process per part | FDM / resin | Minimum features, surface, strength direction |
| Material | PLA, PETG, ABS/ASA, TPU; standard or tough resin | Heat, creep, flexibility, shrink |
| Print orientation | Which face is on the bed | Overhangs, strength, surface, accuracy of holes |
| Supports | None (preferred) / where | Geometry of every overhang |
| Nozzle and layer height | e.g. 0.4 / 0.2 | Minimum wall, minimum detail |
| Build volume | X × Y × Z | Whether the part must be split |

## FDM checklist

| Topic | Rule of thumb | Check in CAD |
|---|---|---|
| Fits the bed | Bounding box in print pose < build volume minus a margin | Bounding box ([action 07](../02_actions/07_probe_geometry.md)) |
| Wall thickness | Multiples of the line width: 0.8 (two lines) minimum, 1.2 to 2.0 for structure | Paired probes across each wall |
| Floor / roof | 0.8 to 1.2 mm minimum (four to six layers) | Probes |
| Overhang | Up to about 45° from vertical prints without support | Review each downward face in print pose |
| Bridge | Up to about 10 to 20 mm flat span between supports | Measure each unsupported span |
| Horizontal hole | Roof droops; use a teardrop or a flat-topped hole above about 6 mm | Hole shape in print pose |
| Vertical hole | Prints 0.1 to 0.3 mm small in diameter | Add compensation on the hole |
| First-layer flare | Bottom edge spreads 0.1 to 0.3 mm | 0.3 to 0.5 mm chamfer on bed-side edges of mating parts |
| Sharp internal corners | Stress raisers; layer lines split there | 0.5 mm or larger fillet where loaded |
| Small features | Pins under 3 mm and tabs under 1.2 mm are weak | Thicken, or make them a separate metal part |
| Text and engraving | Line width 0.5 mm or more, depth 0.4 mm or more | |
| Layer direction | Weakest in tension across layers | Orient snap arms, bosses and clips so the load runs along layers |
| Warp | Long flat parts in shrinking materials lift at corners | Round corners, split long parts, add ribs rather than mass |
| Mass | Thick solid sections waste time and warp | Shell with ribs; let the slicer infill |

## Designing out supports

| Feature | Support-free form |
|---|---|
| Overhanging ledge | 45° chamfer under it |
| Horizontal round hole | Teardrop, or a flat roof with a sacrificial single-layer bridge |
| Counterbore facing down | Sacrificial bridge layer, or split the counterbore into two bridged steps |
| Internal cavity roof | Arch or gable instead of flat |
| Undercut clip | Reorient the part, or split it |
| Tall thin post | Add a fillet at the base, or print it lying down as a separate part |

If a support cannot be avoided, the intent names the face and accepts it explicitly.

## Splitting a part

Split when it exceeds the bed, when two regions want different orientations, or when a
hidden interior would need support. Then:

- Put the seam where it is hidden or where it follows a natural edge.
- Give the halves registration (pins and sockets, a tongue and groove) with a location
  fit ([fits](05_fit_tolerance_clearance.md)).
- Decide the join: screws into inserts, glue faces, snap. Model it.
- Each half becomes its own body with its own print pose.

## Snap fits and living features

- Cantilever snaps: long and thin beats short and thick; strain stays low when
  length is at least five to ten times the thickness. Print the arm flat so layers run
  along it.
- Give every snap a way out: a release slot or access for a tool.
- Flexing features in brittle materials (PLA, standard resin) break. Choose PETG or
  tough resin, or use a screw.

## Resin differences

| Topic | Rule |
|---|---|
| Minimum wall | About 1.0 mm supported, 1.5 to 2.0 mm for anything handled |
| Hollow parts | Need two drain holes (3 mm or more), or they trap resin and fail |
| Suction | Large flat faces parallel to the plate peel badly; tilt 15° to 30° |
| Supports | Almost always needed; choose which face carries the marks and say so |
| Accuracy | Better than FDM for small detail; holes still shrink slightly |
| Brittleness | Standard resin cracks at screws and snaps; use inserts or tough resin |
| Post-cure | Parts shrink and can warp; thin flat plates are the worst case |

## Hardware in prints

Heat-set inserts, self-tapping screws, captive nuts: [fasteners](09_fasteners_and_inserts.md).

## What to verify, what to state

- Verify in CAD: envelope, wall thickness, hole sizes, clearances, interference.
- Reason and state: overhangs, bridges, orientation, support need. The driver has no
  overhang or printability analysis; say "reviewed by reasoning, not measured".
- Never claim: strength, creep, heat resistance, optical behaviour. Those need a made
  part and a test.

## Release notes for a printed part

Material, colour if it matters, nozzle, layer height, orientation (which face down),
supports yes/no and where, wall count or infill where strength matters, quantity,
post-processing (inserts, drilling, sanding).
