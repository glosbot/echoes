# IceFinder_v0 - design intent

Status: **design files and a Fusion build exist; nothing in this family has been printed, measured or fit-approved.**
Every number below is tagged: `[GT]` measured or stated as ground truth by the person who owns the product, `[D]` designed
(a choice made in this model), `[BASE]` inherited from the base parts shipped in `00_base_parts/`, `[SUP]` taken from a
supplier datasheet or catalogue entry, `[EST]` an estimate. Where this file says "verified" it means a check in
`05_tests/` or a probe in the verify payload, never a physical test.

## 1. Purpose

IceFinder_v0 is a wearable pendant enclosure: a round black PETG holder (shell + Lid) that carries a two-board PCB stack, a
flat lithium pack, antennas, a radial ring of light output behind a printed diffuser, a deep-blue resin Face, two controls
(a MODE push switch and a slide switch, both mounted on tabs of the light board and reached through windows in the shell), a
USB-C port, and a small sliding drawer. The model reuses ten base STEP solids
(`00_base_parts/`) unchanged where it can and adds the deltas needed for the custom two-board stack.

The drawer is part of this family for one reason: it exists to test mechanism design and the agents' understanding of
multi-stage assembly. Its geometry, travel, clearances and checks are modelled and verified like any other part.

## 2. Parts and assembly sequence

| Part | Material | Source |
| --- | --- | --- |
| Shell (holder) | black PETG | base solid `shell.step` + the contract 0.4 deltas (two control windows, USB pocket and skin aperture; the base MODE boss and U-slot are removed) |
| Lid | black PETG | base solid `lid.step` + the contract 0.4 deltas (pack platform with fence, coil pocket, station bosses for the inserts, a block and a post behind each control; the wired MODE and slide cradles and the USB tongue are removed) |
| Face | deep-blue resin | base solid `face.step`; by default the raised lettering is removed so the Face shows the iceberg only (`face_text` on keeps the solid as exported) |
| Diffuser (one piece, clear) + mask plate (black) | clear PETG / black PETG | generated in `01_components/icefinder_v0_optics.py` |
| Drawer body, bolt A (optional bolt B) | black PETG | base solids `drawer_body.step`, `bolt_a.step`, `bolt_b.step` |
| Brain board, light board | PCB | simulated from placement data (`01_components/icefinder_v0_pcb_mocks.py`), not printed |
| Pack, spring, screws, inserts, coil, cables | purchased | `MOCK_*` bodies, orange or part-coloured, never printed |

Assembly sequence (service sequence is the reverse):

1. Install the three brass heat-set inserts in the shell seats (front down), then place the mask and diffuser straight from the rear
   and tighten the three rear screws.
2. Inspect and alignment-check the two boards and the spacers with USB and the pack disconnected.
3. **Boards mate**: join the brain board and light board through the 20-contact board-to-board connector pair outside the holder.
   The nominal facing gap is 4.00 mm. The connector alone is not structural retention.
4. **Module installs in the holder**: lower the mated pair into the holder as one module. Retention of the pair (a zip tie is a
   candidate, not a selected part) and module-to-Lid attachment are an open requirement (R9).
5. **Lid**: attach the pack to the Lid platform with foam tape, route the leads, close the Lid and fasten the stack
   screws into the Lid inserts.
6. **Face and diffuser**: the Face sits on the diffuser carrier; the three mounting shoulders clamp the diffuser to the shell seats.
7. **Drawer**: the drawer slides on the Lid from the mouth edge, captive under the hook columns, and is held by bolt A.
   Insertion of the chassis (Lid, drawer, spring, pack, boards) along +Z into the shell is checked with bolt A standing in the shell.

## 3. Requirements

Numbering is stable. No requirement below is tagged `[GT]` unless the value is a physical measurement or an explicit instruction
recorded in the family's generated contract (`00_contract/make_contract_v03.py` marks each leaf with its provenance).

| Id | Requirement | Tag |
| --- | --- | --- |
| R1 | Printed parts are FDM PETG (black) except the Face (deep-blue resin). No other printing material. Purchased assembly hardware is exempt. Exception: the diffuser is clear PETG (section 3.1). | [D] |
| R2 | The outside envelope of the base holder is preserved. | [D] |
| R3 | The two boards, with all components on both sides, are modelled and checked for interference against printed parts and hardware. | [D] |
| R4 | The brain board carries USB-C, the MODE button is wired, the slide switch rides on a light-board tab. | [D] |
| R5 | The pack sits on an integral Lid platform with a low fence and foam tape; no separate part, no support material, pouch not clamped. | [D] |
| R6 | The diffuser is one printed piece with a continuous structural rim; the interface to the shell uses three 12.0 mm wide shoulders with M2 brass inserts and screws. Strength is not claimed. | [D] |
| R7 | The drawer sweep, chassis insertion and bolt A motion are collision-checked (gated) against Lid and shell. | [D] |
| R8 | The MODE stem keeps at least 1.0 mm proud when pressed (0.25 mm switch travel). | [D] |
| R9 | The boards are mated and retained as one module before installation. Retainer and module-to-Lid attachment are unselected. | [D], open |
| R10 | The nominal gap between brain top (Z 3.93) and light underside (Z 7.93) is 4.00 mm. | [D] |
| R11 | The light-board outer edge needs a support from the Lid (pedestal plus selectable cap). Not built. | [D], open |
| R12 | The drawer exists to test mechanism design and the agents' understanding of multi-stage assembly. | [D] |
| R13 | The default build is a single solid per printed part (`isSolid`, one lump) with every delta probe passing. | [D] |
| R14 | Heights of off-the-shelf parts come from datasheet class data or estimates; they are not measured. | [EST] |

### 3.1 Requirements against contract 0.4

The table above is the requirement list as it was written. The default build is the contract 0.4 delta set, and four
requirements no longer match it. They are listed here as they stand; none of them was reworded to fit the build (R1 only
gained a pointer to its exception here).

| Id | State | What contract 0.4 and its checks actually do |
| --- | --- | --- |
| R1 | exception | The one-piece diffuser is clear PETG, not black: it carries the light. All other printed parts are black PETG, the Face is resin. |
| R4 | changed | MODE is no longer wired. The contract's `removed` list names the wired MODE cradle, the wired slide cradle and the base MODE boss and U-slot. MODE is the board push switch SW101 on a light-board tab, behind a shell window. USB-C on the brain board and the slide switch on a light-board tab still hold. |
| R7 | partly checked | Gated in Fusion: the drawer travel, and the chassis +Z insertion with bolt A held in its unlocked pose. Bolt A's own lock / unlock motion is not swept. The insertion against bolt A at rest is computed and reported, not gated. |
| R8 | not met as written | R8 was written for the wired stem: 1.0 mm proud after 0.25 mm travel. The 0.4 plan uses the board switch: travel 0.40 mm (0.3 +0.1), knob 0.70 mm proud of the shell outside at rest and 0.30 mm at full travel. The plan gate accepts anything at or above 0. The 1.0 mm figure is not checked by the default build; the gate `MODE proud when pressed >= 1.0` belongs to the superseded 0.1 checks. The owner has to restate R8 or change the design. |
| R9 | open | unchanged: retainer and module-to-Lid attachment are unselected. |
| R11 | open | unchanged: not built. |

Sections 4 and 5 still carry numbers of the superseded 0.1 deltas (`s01_deltas`: MODE boss, U-slot, MODE recess, wire deck,
insert bosses). The contract 0.4 `removed` list names those deltas; they describe the `s01_deltas` path, not the default build.

## 4. Parameters

Generated from `02_models/icefinder_v0_model.py` (`get_model_schema()`). Model id: `icefinder_v0`. Component groups: `plan`
(editable inputs of the layout plan), `derived` (read-only plan outputs), `front_support` (read-only review dimensions), `build`.

The driver's generic Generate (`echoes generate icefinder_v0`, `POST /api/generate`, the panel's Generate button) does not
build this family: the build needs a plan computed outside Fusion and bound to the contract. The request fails with a message
that names `echoes verify icefinder`, and nothing is built. The schema is still served, so the panel shows the parameters.

| Group | Key | Name | Type | Default | Range | Unit |
| --- | --- | --- | --- | --- | --- | --- |
| plan | `mode_boss_face_R` | MODE boss face R (boss height = R - 38.50) | float | 39.5 | 38.9..40.5 | mm |
| plan | `mode_boss_w` | MODE boss width (D) | float | 7.0 | 5.5..9.5 | mm |
| plan | `mode_backstop_gap` | MODE backstop gap to the housing | float | 0.05 | 0.0..0.1 | mm |
| plan | `mode_holddown_gap` | MODE hold-down gap (sets the Lid recess depth) | float | 0.05 | 0.0..0.3 | mm |
| plan | `boss_od` | insert boss d | float | 5.8 | 5.8..8.0 | mm |
| plan | `tongue_upper_r_in` | USB tongue upper block inner face R | float | 33.43 | 33.43..33.8 | mm |
| plan | `deck_d0` | wire deck d start | float | -24.8 | -25.75..-23.0 | mm |
| plan | `deck_d1` | wire deck d end | float | -21.65 | -23.0..-20.55 | mm |
| plan | `edge_clear` | board edge to plastic | float | 0.3 | 0.2..0.6 | mm |
| derived | `mode_proud` | MODE stem tip proud of the boss | float (read-only) | 1.5 |  | mm |
| derived | `mode_slot_w` | MODE U-slot width | float (read-only) | 4.1 |  | mm |
| derived | `mode_crown_z` | MODE U-slot crown Z | float (read-only) | 0.38 |  | mm |
| derived | `mode_recess_depth` | Lid recess depth | float (read-only) | 1.02 |  | mm |
| derived | `mode_pocket_R1` | shell pocket outer R | float (read-only) | 35.65 |  | mm |
| derived | `insert_hole_d` | insert hole d | float (read-only) | 3.2 |  | mm |
| derived | `insert_hole_z0` | insert hole bottom Z (depth 4.0 from Z 2.33) | float (read-only) | -1.67 |  | mm |
| derived | `deck_z0` | wire deck bottom Z | float (read-only) | 3.5 |  | mm |
| derived | `deck_z1` | wire deck top Z | float (read-only) | 4.2 |  | mm |
| front_support | `support_rim_thickness` | Structural perimeter rim thickness | float (read-only) | 1.0 | | mm |
| front_support | `support_shoulder_width` | Three mounting shoulders width | float (read-only) | 12.0 | | mm |
| front_support | `support_shoulder_thickness` | Screw clamp pad thickness | float (read-only) | 1.6 | | mm |
| front_support | `support_insert_od` | Review envelope: M2 brass insert OD | float (read-only) | 3.2 | | mm |
| build | `mode_boss_chamfer_deg` | MODE boss +Z chamfer (base style) | float | 45.0 | 45.0..60.0 | deg |
| build | `mode_boss_round` | MODE boss face edge round (base style) | float | 0.8 | 0.0..1.5 | mm |
| build | `mode_slot_leadin` | U-slot 45-deg lead-in at the boss face | float | 0.4 | 0.0..0.8 | mm |
| build | `removal_margin` | removal / fill tool margin past the base feature | float | 0.3 | 0.1..0.6 | mm |
| build | `fuse_depth` | joins overlap into existing material | float | 0.2 | 0.05..0.5 | mm |
| build | `interference_tol_mm3` | interference volume threshold | float | 0.001 | 0.0..0.01 | mm3 |
| build | `drawer_step` | drawer sweep pose step | float | 2.0 | 0.5..5.0 | mm |
| build | `insertion_step` | chassis insertion pose step | float | 0.5 | 0.25..2.0 | mm |
| build | `insertion_depth` | chassis insertion start below home | float | 12.0 | 8.0..30.0 | mm |
| build | `face_text` | Face lettering (raised text around the iceberg) | bool | False |  |  |
| build | `include_bolt_b` | place the optional bolt B (alternative) as well | bool | False |  |  |
| build | `include_mocks` | build the MOCK bodies | bool | True |  |  |
| build | `s01_deltas` | apply the superseded section 0.1 option-A Lid / shell deltas + their mocks | bool | False |  |  |
| build | `contract03` | build the contract-0.3 two-board delta set (00_contract/cad_plan_v03.json) | bool | True |  |  |
| build | `diffuser_t` | IF0 16 Diffuser optical thickness (ring + iceberg bosses) | float | 1.0 | 0.6..1.2 | mm |
`s01_deltas` switches on the superseded first-milestone Lid/shell deltas; `contract03` (default on) builds the two-board delta set
and drops the base sleeve, centre bridge and the two seat parts (`led_sleeve.step`, `centre_led_bridge.step`, `seat_3.step`,
`seat_diffuser_3.step`; they remain importable with `contract03` off).

## 5. Mechanical interface contract (summary)

`00_contract/make_contract_v03.py` generates `mechanical_interface.json` (version 0.4, status draft) and its `.sha256`, plus
`cad_plan_v03.json`, which is bound to the contract by that hash. Before anything is cleared or built, the verify payload and
the operator's build job compare both plan identities (the layout plan and the CAD plan) with the current contract and stop on a
mismatch; the model repeats the check for any plan it is given. They also compare the three PCB input hashes the simulated boards
are built from (brain placement, light placement, brain outline) with the contract's `sources.inputs`, and refuse a plan or PCB
snapshot that is not a JSON object. Every
leaf is `{v, p}` with provenance `p` in measured / supplier / chosen / inherited / unresolved. `pending` lists generator inputs
that are missing; it is empty in 0.4. The items that are still open are listed under `unresolved` (U1 to U9 in 0.4). The schema
is `mechanical_interface_v2.schema.json`.

Key interface numbers (all in the assembly frame, mm, origin on the pendant axis, +Z toward the Face):

- Board substrates: brain Z 2.33 to 3.93, light Z 7.93 upward; 4.00 facing gap between them [D].
- Face body Z 13.4 to 17.4 [BASE]. Diffuser carrier rim R 30.75..32.26, Z 11.60..12.60; shoulder pads to Z 13.20 [D].
- Three station screws at R 33.80 into brass inserts (OD 3.20, length 3.00, pilot 2.80) [D]; supplier parts unselected.
- MODE (contract 0.4): push switch SW101 on a light-board tab; knob tip R 39.2, 0.70 proud of the shell outside (R 38.5), travel
  0.40, 0.30 proud at full travel [D]. Superseded 0.1 numbers (`s01_deltas` only): boss face R 39.5, stem tip proud 1.5, U-slot
  width 4.1, wire deck Z 3.5..4.2 at d -24.8..-21.65.
- Pack footprint 41.5 x 24.8 [GT], pack platform in the Lid.
- MODE switch body (EVQPUB02K) in the mock: 4.70 wide along the edge (`body_s_half` 2.35 = `controls_usb` body_x), 3.50
  radial; area 16.45 = `light_zones` MODE_switch_body [SUP]. Was 3.50 wide (1.75) until 2026-12-13: CAD body change.
- Brain placement: `inputs/brain_placed.json` is the one bound read-back (72 parts, 4 DNP); the repack study moved to
  `00_contract/history/` and is bound by nothing.

Contract 0.4 `typed_zones` (schema `oneOf` per kind, empty geometry refused; the PCB adapter reads only these, no names or
prose):

| Kind | Zones | Carries |
| --- | --- | --- |
| `height_limit` | per board face: scoped (one part), override, specific, bare, unresolved (no published receiving geometry: only an established bound, else 0); faces covered exactly | polygons, max height, basis, what it derives from; unresolved: bound, its source, the missing datum |
| `placement_candidate` | `BANK` | 2.45 required, rule reach 10 from J102, study reach 20, the placed caps, two owner questions |
| `cable_sweep` | `CABLE_WIFI` (to U1), `CABLE_GNSS` (to J101), connector named | 3D centreline, d 1.13, mated height 2.5 from the receptacle's mounting face (start Z window; face per cable is explicit: U1 module face, J101 board face; an unrecognised footprint stops the generator), plug 3 x 4, GNSS straight exit 3; routes from `icefinder_v0_mocks.py` (in `sources.generator`) |
| `solid_exclusion` | `STANDOFF_H1..H3` (d 6.20 = OD max 5.69 + 2 x 0.25), `HEAD_H1..H3` (d 4.90) | centre, diameter, body OD, clearance |
| `body_exception` | `BODY_USB` (J1), `BODY_MODE_SW` (SW101), `BODY_SLIDE_SW` (SW102) | real body, slide stops; swept volumes (body, actuator over its travel, board tab / receptacle) vs every receiving solid, with minimums (plan gates `* swept volume`); actuator R = origin_R + `controls_usb` act_y, travel = datasheet max; gates: knob >= 0.5 proud of the OD, MODE push still proud at full travel, control_poses knob_tip_R = origin_R + act_y max |

- Drawer, bolt A and the chassis motions use base poses derived from the base STEP vertices by `05_tests/derive_base_poses.py`
  and stored in `00_contract/base_import.json`; the importer checks every STEP hash before use.

## 6. Printing

Black PETG (the diffuser clear PETG, R1 exception), 0.4 mm nozzle, 0.2 mm layers, supports OFF everywhere. Shell and mask print front down, the diffuser flat on
its Z 11.60 face, the Lid rear down (inner face up for the pack platform). The Face is deep-blue resin. There is no STEP export
for contract 0.4: the operator's `export` command stops with "EXPORT NOT AVAILABLE" (exit code 2), because its manifest predates
the contract. Physical
coupon, torque, pull-out, creep and optical-evenness tests have not been done.

## 7. Verification

Offline (no Fusion, Python with numpy and jsonschema): `05_tests/test_icefinder_v0_layout.py`,
`test_icefinder_v0_build_offline.py`, `test_icefinder_v0_contract03.py`, `test_icefinder_v0_focus.py`,
`test_icefinder_v0_snapshot_binding.py`. They cover plan gates, probe expectations for every delta, tool/feature clearance,
STEP hashes and transforms, mock specs, job-body compilation, the document guard, and the refusal of a plan or PCB snapshot
that is not bound to the contract (before any document is touched).

Live: `echoes verify icefinder` submits `05_tests/verify_icefinder.py` through the driver. It builds the default model in a
driver-owned scratch document and prints one `VERIFY:` line. Run `05_tests/make_verify_snapshots.py` first (needs numpy) to
write the offline plan snapshots it reads from `00_contract/snapshots/`. The operator
(`05_tests/icefinder_v0_operator.py`: `ensure-doc`, `build`, `checks`, `import-pcb`, each with `--dry-run`) runs the
full build and the motion and clearance checks (drawer sweep, chassis insertion, MODE press, USB plug, screwdriver reach).

Gate semantics for the diffuser (screw-shoulder clamp): the `MOCK_FRONT_*` screws and inserts are installed with the diffuser and
mask, so in the chassis +Z insertion sweep they stand fixed in the shell and are not part of the moving chassis. The diffuser and
mask install check is the axial entry only; there is no install turn when the lock kind is `screw_shoulders` (the 10 degree turn
sweep runs only for another lock kind). The diffuser seats on the holder shell by contact, so its clearance limit to the shell is
0.0 (contact allowed, interference forbidden).

## 8. Status and known gaps

- Nothing is printed, measured, ordered or fit-approved. The CAD is a review model.
- Several requirements are still open: board-pair retention and module-to-Lid attachment (R9) are blocked on live Fusion work
  (connector clearance, retainer path, insertion sweep); the light-board edge support (R11) is a recorded proposal only.
- The diffuser support (R6) is a geometric improvement, not a tested strength multiplier.
- Component heights of purchased parts are datasheet or estimate values (R14); native vendor 3D models are not shipped.
- The contract is a draft. Its `pending` list is empty; nine items are open under `unresolved` (U1 to U9: battery plug and lead
  exit, diffuser and mask retention, GNSS antenna choice, NFC lead groove route, the connector stack tolerance, screw length, J2
  against the MODE post, the Wi-Fi coax rise, the mask plate look and diffuser optics).
- R1 has a stated exception (clear diffuser); R4, R7 and R8 diverge from the requirements as written (section 3.1 says how);
  R9 and R11 remain open.
- This public copy ships sanitised base STEP files (header fields neutralised, geometry unchanged) and data-only inputs. The
  contract, CAD plan and base poses in `00_contract/` are generated from them by `make_contract.py` and `derive_base_poses.py`.
- Offline tests (Windows, Python 3.13, 2026-12-16): layout 11/11, build 16/16, contract 6/6, component focus 4/4, snapshot
  binding 7/7.
- Fusion, what was run and on which revision:
  - 2026-12-13, Windows, contract `62931b6d...`: the build and its checks ran; all 54 gates were recorded true in the local
    `out/verify/checks.json`. That file is not shipped, and the final `VERIFY:` line of the run was not kept.
  - 2026-12-15: the contract inputs and generator text were edited (text only: seller, brand and catalogue numbers, prices,
    stock figures and a footprint library nickname removed; the battery stand-in renamed `MOCK_PACK_LIPO_1000`). No number
    changed. The regenerated contract is `4616af7f7e6f...` (plan gates 67/67).
  - 2026-12-15, Windows, contract `4616af7f7e6f`: `echoes verify icefinder` passed in Fusion, `VERIFY` pass true, no errors,
    54 passing gates plus the report-only item below, 28 minimum-clearance pairs measured. The verdict covers only the checks
    listed below.
    Re-run the same day after the verify payload began checking both plan identities before it clears and naming the bolt A
    and Face import gates "z only": pass true, no errors, 54 passing gates plus the report-only item below, 28 clearance pairs,
    contract `4616af7f7e6f`.
- Report-only item, not a gate, open: with the light board at its lowest tolerance position (7.68), the board overlaps the
  GNSS coax stand-in `MOCK_COAX_GNSS` by 2.31 mm³ in the last local run (`light_worst_low_vs_coax` in `out/verify/checks.json`).
  The overlap is real in the model and small. The lowest-position gate leaves the coax out; the coax is gated only in the
  drawer sweep. A pass does not mean this overlap is gone.
  - macOS is not run.
- The Fusion verdict covers exactly these checks, on the default parameters: STEP import Z span of five base parts, and the
  volume of three of them (Lid, shell, drawer body; bolt A and the Face have no reference volume, so their import gates are
  named "z only");
  Lid, shell, diffuser and mask each one solid lump; the optics plan gates; the delta probes; the component-focus declaration;
  static interference of the gated pairs (printed parts,
  mocks, both simulated boards); Face lettering off; drawer travel; chassis +Z insertion with bolt A held unlocked; MODE knob
  press and slide travel against shell and Lid; USB plug clearance; screwdriver reach to H1..H3; diffuser and mask axial entry;
  diffuser height over the light board, its LEDs, its other parts and the station screw heads; the light board at its lowest
  tolerance position against the Lid, drawer, pack and brain board (not the coax: report-only, see above);
  and 28 minimum-clearance pairs. It does not cover R8's 1.0 mm figure, bolt A's own motion, R9, R11, strength, optics, or
  anything physical.
- The contract's `unresolved` item U7 says a CAD gate fails for J2 against the MODE post. The 2026-12-13 run recorded no gated
  hit between the boards and the printed parts. The two statements have not been reconciled; U7 is left as written.
