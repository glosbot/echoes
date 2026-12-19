# CAD and PCB round trip (family `icefinder`)

> **Status: not validated.** The offline arithmetic below was run (see "What was run"). No KiCad board, no Fusion
> build and no physical part was involved. The check reports open rows today (owner decisions and missing data, listed
> at the end): treat the limits as a plan, not as fit approval.

The enclosure (CAD family `families/icefinder`) and its two boards (`pcb/IceFinderPCB` = contract board `brain`,
`pcb/IceFinderLightPCB` = contract board `light`) agree on measurements and placement through three kinds of files.
Neither side imports the other's code; each reads published data and checks its hash.

## Who publishes what

| File | Published by | Read by | What it carries |
| --- | --- | --- | --- |
| `families/icefinder/00_contract/mechanical_interface.json` + `mechanical_interface.sha256` + `mechanical_interface_v2.schema.json` | CAD (`00_contract/make_contract.py`) | PCB adapter `pcb/system/pcbsys/adapters/icefinder.py` | per board: outline (drawer frame), holes, Z planes, connector and standoff positions; `typed_zones` (height limits, keep-outs, cable sweeps, the capacitor-bank rule, body exceptions); frames; the sha256 of every input it was made from |
| `pcb/<Design>/01_limits/pcb_side_inputs.json` | PCB | `pcbsys limits` | which contract, which board of it, the fab profile, clearances, tolerances, anchor datums and rotations (board-side choices; marked EST where estimated) |
| `pcb/<Design>/01_limits/<limits_id>.json` + `current.json` | PCB (`pcbsys limits`, generated, never hand-edited) | every geometry gate (G1, G4, G6, G10, G11) | the limits document: outline, holes, keep-outs, height envelopes, anchors, the CAD-to-KiCad transform, and the identity that binds it to the contract sha256 |
| `families/icefinder/00_contract/inputs/brain_placed.json` (the one bound brain read-back), `light_placement.json`, `light_zones.json`, `control_poses.json`, `controls_usb.json`, ... | the board side hands them to CAD (data only: part positions, courtyards, heights, as read back from a board or a placement study) | CAD mocks and plan (`01_components/icefinder_v0_pcb.py`, `icefinder_v0_contract03.py`) | where the parts really are, so the enclosure can be checked against them |

Frames (one statement, used by both sides): the CAD frame has its origin on the pendant axis, millimetres, degrees
counter-clockwise seen from +Z. The drawer frame `(d, t)` maps to it by `x = 0.5 d - 0.86603 t`,
`y = 0.86603 d + 0.5 t`. The KiCad page is `x_k = x_cad + 100`, `y_k = 100 - y_cad`, F.Cu toward +Z; a top-side part
keeps its CAD rotation, a bottom-side part has `rot_k = (-rot_cad) mod 360`.

## Forward: contract to limits

```powershell
$PCB = "<REPO>\pcb"; $py = "$PCB\.tools\venvs\pcbsys\Scripts\python.exe"     # or any Python 3.12+ with jsonschema
& $py -I -B -X utf8 "$PCB\system\pcbsys\boot.py" limits          --design IceFinderPCB
& $py -I -B -X utf8 "$PCB\system\pcbsys\boot.py" limits-validate --design IceFinderPCB
& $py -I -B -X utf8 "$PCB\system\pcbsys\boot.py" limits          --design IceFinderLightPCB
& $py -I -B -X utf8 "$PCB\system\pcbsys\boot.py" limits-validate --design IceFinderLightPCB
```

`pcbsys limits` needs a git commit: the limits identity records the commit the contract was read at. In a checkout
with no commit it stops and says so; nothing is written. That is why no generated `current.json` ships in the two
design folders.

What the export refuses, loudly (`EXPORT FAILED`, exit 1, nothing written): a sidecar that is not the sha256 of the
contract; a contract that violates its schema or carries another schema id; a version not in `accepted_versions`;
status `superseded`; a missing `contract.board`, `export_parameters` or `transforms`; any `--override`; a number
the mapping needs that is missing from the contract, or one that contradicts another (for example a frame statement
that is not the stated matrix, or a hole outside the outline). There is no default for a missing value.

What the limits carry about trust: the contract is `draft`, so `fit_status` is `plan_only`. `limits-validate` accepts
the document as valid and fresh and reports blockers: rule V15 (plan-only limits can never PASS G4, G6, G10 or G11),
V10 (STEP Z calibration not verified), V13 (no snapshot). A contract edit, a sidecar change, an exporter change, a change of
the adapter code (`adapters/icefinder.py`, `limits_contract.py`) or of `pcb_side_inputs.json` makes the limits stale
(V12). Since contract 0.4 the adapter reads the contract only: no input file, no zone name or note is parsed for a
number. It refuses a board face its height zones do not cover (exact test: every zone and outline edge is split where
another edge meets it and probed 1 um to both sides; no sampling grid), a missing required zone (fixed inventory: bank,
cables, standoffs, body exceptions, face zones), and an override zone that overlaps a lower zone it does not name.
Zones scoped to one part (`applies_to_ref`: the J4 / J102 mating halves) are not envelopes; they are listed in
`scoped_height_allowances`. Where no receiving geometry is published a zone is `unresolved`: its envelope carries only
an independently established bound (brain underside 0: the bare-board Lid limit Z 2.13 leaves 0.20, less the rule's
0.25), else 0, and it is listed in `unresolved_height_zones`. No allowance is invented there.

## Return: placement inputs against the limits

```powershell
& $py -I -B -X utf8 "$PCB\system\pcbsys\boot.py" cad-roundtrip --family icefinder            # table + ROUNDTRIP:{...}
& $py -I -B -X utf8 "$PCB\system\pcbsys\boot.py" cad-roundtrip --family icefinder --json     # the full report
```

Read-only, offline, needs no commit and no KiCad. Exit 0 = every check agrees, 1 = at least one mismatch (each printed
as `MISMATCH [class] {...}` with the numbers, then the per-class totals), 2 = unknown family. It maps both boards from the contract in memory and compares:

| Check | Compared |
| --- | --- |
| `units`, `frame_statement` | contract units mm; limits frame mm / deg / board top +z; the drawer-frame coefficients and the page origin written in the placement and zone files equal the contract's |
| `inputs_sha256`, `inputs_bound` | every input the contract lists has the recorded sha256; every placement file the CAD mocks read is listed |
| `inputs_bound`, `placement_canonical`, `generator_sha256` | one brain placement: contract record (full path), CAD plan and file agree (sha256, count, DNP); no history file bound; the generator files are the ones that wrote the contract (make_contract*, and every family module the generator loads: optics, mocks = the CAD coax routes, pcb_mocks, geom, shapes, fx; the generator stops if it loads one not listed) |
| `outline`, `outline_source`, `outline_simplification` | the canonical source ring (brain `vertices_xy`, light `light_outline_dt`) against the limits outline: distance <= the recorded simplification deviation (+ the drawer-frame rounding of a `(d, t)` source), area within perimeter x that distance |
| `drawer_frame`, `courtyard_frame` | every `xy_dt` of every part, every courtyard vertex and every outline vertex, against its CAD `xy` |
| `holes`, `z`, `z_range` | hole centres, drills, standoff / head keep-out diameters (the corrected standoff keeps its read-back 5.94 = OD 5.69 + 1 x 0.25, checked); board Z planes; each part's Z range against its side of the board |
| `mic_port` | the read-back mic port = the contract port (xy, d, (d, t)) = U105's footprint origin (x, y, d, t); R = \|xy\|; diameter > 0; inside the mic body footprint and the outline |
| `inside_outline`, `keepouts`, `heights` | every courtyard inside the outline plus declared overhang regions; clear of the component keep-outs of its side; body height under the envelope it sits in (dense samples: 0.25 mm grid, 1e-3 inset) |
| `unresolved_heights` | every populated part with any sample on an `unresolved` zone, one row per zone with the part list; a part leaves it only if it is under an established bound (lowering a part never hides it otherwise) |
| `zone_evidence` | Lid-carve zones = the part's placed courtyard and brain bottom - Lid top - rule terms, the Lid tops and rule read from `support_geometry.json` (the contract copy must equal it); the unresolved bounds; BANK members = `bulk_bank.json` caps = the one strict `electrical.json` bulk clause (C181-C183 + C184 DNP; any other bulk clause fails) = the placed DNP flags; its 2.45 = the rule text, the reserve envelope = S_min - 2 x 0.05 - 0.10 - 2.45 over exactly those courtyards. Height-zone precedence is fixed by the adapter's table (a changed precedence stops the mapping) |
| `body_exceptions` | J1, SW101, SW102: body = its `edge_parts` fields and inside the placed courtyard; body and actuator (at every slide stop) inside the outline or overhang; Z, anchor. Moving parts re-derived from the source inputs (`controls_usb` act_y / act_w / act_z / body_x / travel / knob_pos, `control_poses`, `light_zones`, `base_reference` shell): every source-bound `edge_parts` field must equal it, and control_poses `knob_tip_R` must equal origin_R + act_y max. Swept volumes: body, actuator over its whole travel (push: radial; slide: both stops), board tab / receptacle, each against every receiving solid (Lid block, posts, cheeks, window walls, crown; pocket walls, roof, skin, Lid shelf) with the checker's own minimums; the contract's boxes and its full pair list must match; duplicated edge_parts fields must agree. Functional checks (formula and minimum) are the checker's table: actuator >= 0.50 proud of the OD, the push actuator still proud at full travel, USB receptacle inside the aperture Z. Only then is the courtyard row not raised |
| `kicad_xy`, `anchor_position`, `anchor_rotation` | page coordinates through the transform; the limits anchors against the placed connector / switch / standoff positions and rotations |
| `design_id`, `leds`, `stack_alignment` | LED positions; board-to-board connector and standoff alignment across the stack |
| `stack_gap` | every populated brain-top part against every populated light-underside part whose courtyards overlap in the drawer frame (`courtyard_dt`; touching is not overlap): the two heights against the standoff gap (3.87 - 2 x 0.05 - 0.10 = 3.67 mm) |
| `cable_sweep` | every populated part body (courtyard prism over its Z range) against the 3D cable (centreline + d 1.13): surface gap >= 0.10. The connector is named (WIFI U1, GNSS J101); the route starts in its courtyard, inside the mated plug envelope counted from the receptacle's mounting face (J101: light underside 7.93 -> Z 5.43..7.93; U1: module face -1.02 -> -3.52..-1.02); the mounting face per cable is the checker's table (U1 module face, J101 board face) and the placed footprint must be a recognised one for it; plug size and mated height re-read from `sourcing.json`; only the first plug length (4.0, ceiling 5.0) is exempt from that connector; the route is the CAD route, of its recorded length, ending at the antenna feed: angle = the antenna's first angle in `rf_reservations.json`, Z = the lead rule, radius clear of the flex inner face and within 1.5 of it |
| `anchor_orientation`, `bank_reserves` | switch actuator direction from `controls_usb` act_y + the placement's rotation convention vs the contract ray; the bank's reserved courtyards vs the read-back |
| `mating`, `cable_rules`, `bank_rule` | the mated plug (2.5 high, disc r 5.0 = plug diagonal) over the opposing board; bend radius / straight exit (always open); the bank caps against the rule (area, over the brain, reach from J102) |
| `exported_limits` | if a `current.json` exists: its contract sha256, its constraints and its whole describes block (scoped allowances, envelope zones, unresolved zones, ...) against the in-memory mapping. Not executed in this tree (no export): printed `--`, not counted |

## Limits of this check

| Limit | Effect |
| --- | --- |
| Generator and checker share the box model (`swept_boxes`, same frame and box rules) | an error common to both is not seen; the minimums and functional formulas are separate tables |
| Window walls are chord boxes, chamfered posts are full boxes, the tab corner radius is ignored | conservative on walls and posts; the tab corner is not modelled |
| Minimums 0.40 (Lid block) and 0.10 (posts), cheek clearance 0 | provisional screening thresholds borrowed from other features, not measured |
| Brain-underside bound parsed from the `lid_deletions` rule text | a rewording of that text stops the check (fails), it is not data |
| Route tolerances 1.5 deg and 0.5 mm, feed reach 1.5 mm, exemption ceiling 5.0 mm | a route inside these is accepted |
| Heights sampled on a 0.25 mm grid (plus inset corners) | a feature narrower than the grid between samples can be missed |
| Courtyard prisms stand for parts in the cable and stack checks | real bodies are smaller: the checks are conservative, not exact |
| Coverage probes 1 um off the zone edges | a gap narrower than 1 um is not found |

## Next evidence

| Evidence | Closes |
| --- | --- |
| Fusion interference with both slide stops and the push travel | the swept-box model (chord walls, full posts, tab corner) |
| Routed harness with real connector geometry | `cable_rules`, `mating:J101`, `mating:U1`, the route tolerances |
| Measured parts and printed coupons | stated heights, the 0.40 / 0.10 / 0 thresholds, the mic pocket depth |

## What is not validated

- The KiCad board files themselves: none ships. The placement JSON is taken as the read-back it says it is.
- Pad and pin positions, pin 1 orientation, connector mating polarity.
- Anchor Z axis; routing; copper keep-outs (copper, tracks, vias, pours); DRC; ERC.
- 3D interference in Fusion. Courtyard prisms, stated heights and the cable centrelines are compared, not real bodies.
- Cable bend radius, straight exit and slack (open rows, never claimed).
- Whether stated part heights are the real parts' heights. RF, optical, thermal and acoustic behaviour.
- The live CAD build: the CAD offline tests and the Fusion verification belong to the family (`families/icefinder/README.md`).

## Open rows (run of 2026-12-15, contract 0.4, sha256 `4616af7f...`)

`cad-roundtrip` exits 1: **56 checks executed, 2 not executed** (`exported_limits`), **15 rows, 7 DNP parts skipped**.
No `stale_source`, `mapping` or `representation` row.

`ROUNDTRIP:{"pass": false, "checks": 56, "not_executed": 2, "mismatches": 15, "by_class": {"stale_source": 0, "mapping": 0, "representation": 0, "owner_decision": 7, "open_engineering": 8}, "skipped": 7}`

| Class | Items | Numbers | Open question / missing datum |
| --- | --- | --- | --- |
| `owner_decision` | brain C7, U3 (under DNP C184: DNP-reservation conflict), Q4 (under C182), U9 (under C183) | 1.45 / 1.45 / 1.25 / 1.45 in 1.22 (3.87 - 2.45 - 0.2); real gaps Q4 2.42, U9 2.22, U9 / C183 0.12 | is 2.45 mandatory under every bank cap, the DNP one included? |
| `owner_decision` | light bank C183, C184 (DNP) | C183 12.96 from J102, 0.015 outside the brain and the candidate area; C184 14.82, 1.135 outside the candidate area | 20 mm reach instead of ~10 mm? accept the area violations? |
| `owner_decision` | light U105 (microphone) | ceiling Z 10.01, mic top Z 10.19: 0.18 penetration worst case, 0.28 more depth restores the 0.10 clearance | deepen the printed pocket? |
| `open_engineering` | `BRAIN_BOTTOM_UNPUBLISHED`: C1 C2 C3 C17 C22 C25 C26 R3 R5 R7 R9 R17 R18 R24 R25 SW2 SW3 U8 | bound 0 (bare-board Lid 2.13: 0.20 < rule terms 0.25) | the Lid top under them (published for C4 C5 J5 Q1 Q6 U1 U2 only) |
| `open_engineering` | `BRAIN_TOP_UNPUBLISHED`: C6 C7 C8 C23 D1 Q5 Q7 R11 R23 U3 U10 | no bound; courtyards reach up to 1.9 beyond the light outline | the obstacle above the brain top outside the light outline |
| `open_engineering` | `LIGHT_BOTTOM_UNPUBLISHED`: C183 C196 C197 C198 U103 | no bound | the obstacle below the light outside the published regions (`allowed_height.npy` not in the repo) |
| `open_engineering` | J102 orientation | rot 30.0 is a baseline from the checked placement | the J4 / J102 footprint pin positions |
| `open_engineering` | `mating:J101` | Q4 margin -0.08 over the r 5.0 disc, +0.62 over the J101 courtyard | plug orientation / cable exit direction |
| `open_engineering` | `mating:U1` | mated height 2.5 | receptacle position on U1 and its mounting face Z |
| `open_engineering` | `cable_rules` WIFI, GNSS | polylines, sharpest corner 91 deg; bend 6 mm [EST] both; straight 3 mm exit GNSS only | a routed harness with bend radii |

Against contract 0.3 (50 rows): **35 fewer rows net**. 45 former rows are gone (C198 now sits in a zone group), 5 are
kept (C7, Q4, U9, U105 heights; J102 orientation), 10 are new (U3 height, three unresolved-zone groups, two bank-rule,
two mating, two cable-rule rows).

| 0.3 rows | Outcome | Replacement check (passes, has a negative test) |
| --- | --- | --- |
| 2 `stale_source` (placement not bound, repack study bound) | resolved | `inputs_bound`, `placement_canonical` (full path); study in `00_contract/history/` |
| 3 representation (J1, SW101, SW102 outline) + 2 (SW heights) | resolved | `body_exceptions` with swept volumes (above); SW102 actuator at both stops (outer edge 1.40, allowance 1.65 half). Actuator Z depth 1.20 -> 2.10 (0.20 into the Lid block) now fails the round trip and the plan gate `slide swept volume` |
| 1 representation (U105 height) | `owner_decision` | mic pocket row above |
| 12 coax keep-outs (U1, J101, C182, J102, 8 brain bottom parts) | resolved | `cable_sweep`: all >= 0.10 (SW2 2.174, Q6 2.515, C182 1.230; J101 0.94 past its plug, U1 0.416) |
| 2 `stack_gap` J4 / C181, C182 + J4 height | resolved | touch in the drawer frame (xy copy overlaps 4e-5 by rounding); J4 uses its scoped mating allowance only |
| 3 light outline rows | resolved | `outline_simplification` (0.0102 <= 0.00999 + 0.00018 frame rounding) |
| 3 H101..H103 | resolved | d 6.20 >= OD max 5.69 + 2 x 0.25; read-back 5.94 kept and checked as OD + 1 x 0.25 |
| 3 anchor rotations | MODE, SLIDE resolved; J102 open | 255.5 / 184.4 from `controls_usb` act_y and the bottom rotation convention (assumes the controls_usb axes are the footprint's) |
| 7 brain heights under the bank zone | 4 resolved, C7 Q4 U9 `owner_decision` | reserve envelope bound to the electrical bank and the placed courtyards |
| 11 light heights (LEDs x6, C191, C198, J101, U104, C182) | 10 resolved, C198 in `LIGHT_BOTTOM_UNPUBLISHED` | typed zones (windows, opposing parts) |

## What was run

- `pcbsys cad-roundtrip --family icefinder` on this tree: the result above (2026-12-15).
- The export (`limits_export.export`, dry run and written into sandbox copies) inside the test suite below. A full
  `pcbsys limits` + `limits-validate` in a committed copy was last run on an earlier contract, not on this one.
- `pytest pcb/system/pcbsys/tests/test_limits_icefinder.py pcb/system/pcbsys/tests/test_cad_roundtrip_icefinder.py
  pcb/system/pcbsys/tests/test_geometry_overlap.py -m "slow or not slow"` (jsonschema + pytest only; without the
  `-m` only the quick set runs, see `pcb/pytest.ini`).

## Adding a family

Write `pcb/system/pcbsys/adapters/<family>.py` with `FAMILY`, `adapter(design, psi, overrides, root, family_rel)` and
`register(adapters, design_families)`; list it in `adapters/__init__.py` (`MODULES`, and `ROUNDTRIP_CHECKS` if it has a
return check). The contract-reading primitives and the geometry helpers are in `pcbsys/limits_contract.py`; the
contract every adapter has to meet is `system/setup/INTERFACE.md`, "CAD-limits adapters".
