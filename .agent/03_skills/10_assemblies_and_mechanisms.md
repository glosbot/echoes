# Skill: assemblies, mechanisms, assembly sequence

A set of parts that each pass their own checks can still be impossible to put together.
An assembly is correct when it can be **built in a stated order** and, if it moves,
**moves through its whole travel without collision**.

Reference: `families/icefinder`. Its drawer exists to test mechanism design and the
agents' understanding of multi-stage assembly; the family models the travel, the
clearances and the insertion steps and checks them like any other geometry.

## 1. Write the assembly sequence first

The intent's "Parts and assembly" section lists numbered steps. For each step state:

| Field | Example |
|---|---|
| What is added | Lid |
| Onto what | Shell with boards installed |
| Along which direction | +Z, straight |
| What holds it | Three screws into inserts |
| What must already be there | Inserts installed, cables routed |
| What must **not** be there yet | The cover that would block the screwdriver |

The service sequence (taking it apart) is the reverse; if a step cannot be reversed
(glue, a one-way snap), say so.

## 2. Check each step, not just the end state

The finished assembly having zero interference proves only that the parts can
**exist** together, not that they can get there.

| Check | Method |
|---|---|
| End state | Interference over all bodies = 0 except listed designed contacts ([action 08](../02_actions/08_interference_and_clearance.md)) |
| Insertion path of a part | Place the part at stepped positions along its insertion direction, from fully out to home; overlap volume with everything already installed at that step must be 0 at every position |
| Sub-assembly as a module | Group parts that are joined before installation and sweep them as one |
| Tool access at the step | Mock tool body on its axis vs the parts present **at that step** |
| Order dependency | Repeat the sweep with a later part present; if it now collides, the order matters and the intent must say so |
| Trapped parts | Anything captive (spring, nut, cable) has a stated step where it goes in and something that keeps it there |

Step size for sweeps: small enough that a collision cannot hide between two poses;
half the thinnest wall is a safe start. Make the step a parameter and state it in the
result (`icefinder` exposes `drawer_step` and `insertion_step`).

## 3. Mechanisms: degrees of freedom

For every moving part, write down:

| Item | Question |
|---|---|
| Motion | Slide along which axis; rotate about which axis; how far |
| Guide | Which surfaces constrain the other five degrees of freedom |
| Stops | What limits travel at each end; is the stop strong enough for a hand |
| Retention | What keeps it from coming out (detent, bolt, latch, friction) |
| Actuation | How a person or actuator moves it; how much room fingers need |
| Clearance | Sliding fit per side on the guide ([fits](05_fit_tolerance_clearance.md)) |
| Return | Spring, gravity, or manual; where the spring lives and its compressed length |
| Failure | What happens when it is forced past the stop, or assembled reversed |

Rules of thumb:

- **Guide length ≥ 2 × guide width**, or the slide racks and jams.
- A slide needs clearance on **all** guided faces, and a lead-in chamfer at the mouth.
- A hinge needs clearance along its axis as well as around the pin.
- A press button needs travel + over-travel + a proud height that survives being
  pressed (state the minimum proud height when pressed).
- Detents and snap latches flex: check strain and layer direction
  ([printing](06_dfm_printing.md)).
- Springs, magnets and switches are purchased parts with datasheet sizes and forces:
  mock them at size, tag the numbers by source.

## 4. Modelling moving parts in code

| Approach | Use when |
|---|---|
| Build each moving part as its own component/occurrence | Always, for anything that moves or is installed separately |
| Pose by parameter (a travel value in the schema or in the check) | The pose changes what must be verified |
| Temporary copies moved to stepped poses for overlap volume | Sweeps; leaves the model untouched (pattern in `families/icefinder/01_components/icefinder_v0_fx.py` and `icefinder_v0_checks.py`) |
| Occurrence transform for view-only repositioning | Exploded views and travel pictures; set the transform on the occurrence addressed from the root context |

Fusion joints exist in the API, and `GET /api/introspect` lists the joints of the active
design, but the driver has no helper for creating joints or running motion studies.
Stepped-pose interference is the method used here.

## 5. Interfaces between sub-systems

When a mechanical part must fit something designed elsewhere (a circuit board, a
purchased module, a base part supplied as STEP):

- Record the interface as **data** with provenance per number (measured, supplier,
  chosen, inherited, unresolved), not as prose. `icefinder`'s `00_contract/` is the
  pattern: a generated contract, a schema, and a hash that the build checks, so a stale
  plan is refused rather than built.
- Unresolved inputs are listed as pending and block the features that need them. They
  are not filled with a guess that later reads as fact.
- Imported base parts are verified by hash before use and left unchanged where
  possible; the family adds deltas on top.
- Mock everything that occupies space: boards with their tallest components, cables
  with bend radius, connectors with the mating plug inserted.

## 6. Designed contacts

Some overlaps are intentional: a press fit, a heat-set insert in its pilot, a glued
face. Keep an explicit list of allowed pairs with the reason, and gate everything else
at zero. Report gated, designed and report-only pairs separately.

## 7. Review questions

1. Can I state the assembly order without looking at the model?
2. At each step, what direction does the part travel, and is that path clear?
3. Is there a step where a tool must reach a place that a previous step closed?
4. Can it be assembled wrong (rotated, mirrored, swapped)? Can the geometry forbid it?
5. What holds each part before its fastener goes in?
6. Does every moving part have a guide, two stops and a retention?
7. Can it be taken apart for service without breaking anything?
8. Which of these were checked in CAD, and which are only reasoned?

## Not claimed without a made part

Friction, feel, wear, spring force, latch strength, tolerance behaviour of a slide.
The intent states these as untested until someone tests them.
