# Toolchain interface note (environment -> pcbsys)

Status: not validated. Offline tests only; see pcb/README.md.

Version: interface v3 (isolated pcbsys launcher; demos in `CapabilityDemoPCB\` / `TestBoard1LedPCB\`, shared adapters in
`system\pcbsys\boardkit\`). Authority for versions and hashes is `../toolchain.lock.json`.
The environment installer is the only writer of that file. The resolved paths for THIS machine are in
`<REPO>\pcb\.tools\paths.json` (the installer writes it). The portable forms are in the lock's
`portable_paths`. Validation state per tool is recorded as `state` + `validated_by` in the lock.
A Windows user path may contain spaces or an apostrophe (`<user>`), so always quote paths and pass them
as argv lists, never through a shell string.

| Role | Executable (this machine) | Invocation |
| --- | --- | --- |
| KiCad CLI 9.0.8 | `%LOCALAPPDATA%\Programs\KiCad\9.0\bin\kicad-cli.exe` | commit `b09c98053a892ff12d5c4f3c2070ca9bfca20106`; `sch erc/export`, `pcb drc/export/render` |
| pcbnew Python (KiCad-bundled CPython 3.11.5) | `%LOCALAPPDATA%\Programs\KiCad\9.0\bin\python.exe` | `import pcbnew`; use it only for pcbnew work |
| **Headless KiCad config** | `REPO\pcb\.tools\kicad_config` | set `KICAD_CONFIG_HOME` to it for EVERY kicad-cli / pcbnew-python run. It has global `echoes_fab` fp/sym lib-table entries (`system\libs\fab`) and `environment.vars.ECHOES_FAB_3D`; `setup\headless_kicad_config.py` writes it (installer step 5, also `-VerifyOnly`). Without it, headless runs rewrite the user's `%APPDATA%\kicad\9.0\kicad_common.json` (e.g. `system.working_dir`). Also export `ECHOES_FAB_3D=REPO\pcb\system\libs\fab\echoes_fab.3dshapes`. pcbsys (`hooks.kicad_env`), `CapabilityDemoPCB\run_demo.py`, `TestBoard1LedPCB\build.py` and the multi-unit fixture set both themselves. |
| pcbsys driver + checkers | `REPO\pcb\.tools\venvs\pcbsys\Scripts\python.exe` (CPython 3.12.13; jsonschema 4.26.0, pytest 9.1.1) | `<pcbsys python> -I -B -X utf8 REPO\pcb\system\pcbsys\boot.py <command>...` from any cwd (isolated; gates start checkers this way with a temp cwd). Path arguments are resolved against the cwd: pass absolute paths. `cd pcb\system; <pcbsys python> -B -m pcbsys...` is for pytest / development only. G0 PASS on it |
| Circuit tool: SKiDL 2.3.0 + `system\pcbsys\boardkit\sch_wired.py` / `sch_writer.py` (kicad-sch-api 0.5.6), easyeda2kicad 1.0.1 | `REPO\pcb\.tools\venvs\circuit\Scripts\python.exe` (CPython 3.12.13) | env `KICAD9_SYMBOL_DIR=<KiCad>\share\kicad\symbols`. Run with the cwd in a scratch/results dir because SKiDL writes `*.erc/*.log/_sklib.py` into the cwd. Templates: `TestBoard1LedPCB\src\circuit.py` (flat, wired), `ExampleBoardPCB\02_circuit\src\circuit.py` + `schematic.py` (hierarchical via `pcbsys\sch_hier.py`) |
| STEP reader (OCP) | `REPO\pcb\.tools\venvs\step\Scripts\python.exe` (cadquery-ocp 7.8.1.1.post1) | `system\pcbsys\step_scripts\step_z.py <file.step> <out.json>` |
| Java for Freerouting | `REPO\pcb\.tools\jre\jdk-25.0.4.1+1-jre\bin\java.exe` | Temurin 25. The system Java 21 cannot load the jar (class v69). |
| Freerouting 2.4.1 | `REPO\pcb\.tools\freerouting\freerouting-2.4.1.jar` | `java.exe -jar <jar> -de in.dsn -do out.ses -mp 30 -mt 1 --gui.enabled=false --profile.allow_telemetry=false --usage_and_diagnostic_data.disable_analytics=true` |
| Fabrication Toolkit 5.3.1 (headless) | `REPO\pcb\.tools\fabtoolkit\plugins\fabrication_toolkit` (the GUI plugin folder under `Documents\KiCad\9.0` only with the installer's `-ConfigureUserKiCad`) | `cd <that plugins dir>; <pcbnew python> -m fabrication_toolkit.cli -p <board.kicad_pcb> -nI` writes `<board dir>\production\`. It exits 0 even on error, so check its outputs. Never pass `-nB` (inverted in 5.3.1). Never combine `--autoTranslate` with rotations.json. |
| uv 0.11.28 (standalone, not PlatformIO's) | `REPO\pcb\.tools\uv\uv.exe` | ONLY from PowerShell, with the ABSOLUTE `UV_*` values in the lock `tools.uv.env` plus `UV_PYTHON_INSTALL_REGISTRY=0`. A `/c/...` or relative value writes to `C:\c` (forbidden). |
| atopile 0.15.9 | not usable (illegal-instruction crash on import) | do not call |

## Rules for the driver

- Three Python worlds, always as subprocesses: KiCad's `python.exe` (pcbnew), the circuit venv
  (SKiDL, kicad-sch-api, easyeda2kicad), and the pcbsys venv (driver/checkers). The step venv is only
  for STEP reading.
- Headless routing loop (run on the original author's machine): pcbnew `ExportSpecctraDSN(board, path)` -> Freerouting ->
  pcbnew `ImportSpecctraSES(board, path)` -> `pcbnew.SaveBoard(path, board)` -> kicad-cli DRC.
- Command lines, exit codes and hashes are in the evidence files named in the lock
  (`demo_validated_by` = `CapabilityDemoPCB/results/20250922_205232`, `testboard_validated_by` =
  `TestBoard1LedPCB/results/20250922_205328`, `fixtures_validated_by` =
  `system/pcbsys/tests/fixtures/multiunit_lm393/results/20250922_205504`).
- Fresh machine or moved repo: the lock's `tools.*.path` values are this machine's absolute paths and are
  descriptive only. verify_lock resolves `.tools\paths.json` (written for this repo location) or the lock's
  `portable_paths`, compares sha256 and the KiCad commit, and checks the seeded headless lib tables point at
  this repo. After a move run `setup\install_tools.ps1 -VerifyOnly` to re-seed them (`SETUP.md`).
- Never write under `C:\c`: absolute Windows paths only for every tool argument and env var.

## Shared board-build adapters (`system/pcbsys/boardkit/`, pcbsys-owned)

They sit inside the pcbsys package, so every gate fingerprints them (`package`): an edit stales every gate.
Scripts are run by path (circuit venv or KiCad python) or put on `sys.path`; `pcbsys/sch_hier.py` imports
`sch_wired` lazily.

`sch_hier.build(placeholders={lib_id: spec})` draws a part with no library symbol as a rectangle placeholder; spec
keys: `pins` [(num, name, ktype)], `ref_prefix`, `sides`, `description`, `reason` and optional `graphic_from`
(`"<lib>:<symbol>"`, e.g. `"Switch:SW_Push"`, resolved through `lib_paths` else the pinned `KICAD9_SYMBOL_DIR`): the
stock symbol's drawing (polylines, circles, arcs, beziers) is copied inside the rectangle with a lead from each
mapped pin (stock pins map by NUMBER), pin names are hidden, and the rectangle and every pin (connection point,
side, number, name, type) stay those of the plain placeholder, so the sheet routes identically. A missing stock
library / symbol, a stock pin the template lacks, a drawing that cannot fit, or any unknown spec key is a SchError
(never a silent plain rectangle). Details: `placeholder_raw` / `_placeholder_graphic` docstrings.

| File | Runs in | Does |
| --- | --- | --- |
| `system/pcbsys/boardkit/sch_wired.py` | circuit venv | readable WIRED `.kicad_sch`: layout table -> symbols, orthogonal wires (fail loud on a clash), power symbols, PWR_FLAGs, field tidy. Supports multi-unit symbols (`REF.2` layout keys). Pin geometry is parsed from the KiCad library. |
| `system/pcbsys/boardkit/sch_writer.py` | circuit venv | the flat `.kicad_sch` writer of the circuit-tool decision (S0 demo, `pcbsys flow`) |
| `system/pcbsys/boardkit/check_connectivity.py` | circuit venv | net-PARTITION diff of the SKiDL manifest, KiCad `.net` and board manifest; exit 1 on any difference |
| `system/pcbsys/boardkit/board_tool.py` | pcbnew python | `manifest`, `verify` (every pad vs CAD prediction), `models` (3D model per assembled part), `dsn`, `ses`, `stats`, negative fixtures |
| `system/pcbsys/boardkit/fab_export.py` | circuit venv | fab BOM/CPL from kicad-cli outputs + set equality (assembled parts) + CPL-vs-CAD pose check |

Reference-board scripts (not pcbsys; environment owner):

| File | Runs in | Does |
| --- | --- | --- |
| `CapabilityDemoPCB/run_demo.py` | circuit venv | the S0 capability demo (37 steps) -> `CapabilityDemoPCB/results/<stamp>/` (a G0 input) |
| `CapabilityDemoPCB/flow.json` | pcbsys | the same circuit as a `pcbsys flow --design CapabilityDemoPCB` file (`root: src`) |
| `TestBoard1LedPCB/src/place.py` | pcbnew python | round-board placement, project-local library, silk reference placement, BOM/pos exclusions |
| `TestBoard1LedPCB/lib/fetch_lib.py` | circuit venv | easyeda2kicad import with pad remapping to KiCad stock symbols (+ provenance.json) |
| `TestBoard1LedPCB/build.py` | circuit venv | the whole flow; `--selftest` touches only `results/`; without it, it deletes and rewrites `kicad/` and `review/` |
| `system/pcbsys/tests/fixtures/multiunit_lm393/run_fixture.py` | circuit venv | 3-unit LM393 placed and wired by `sch_wired`: ERC 0, netlist == source |

Placement conventions exercised on KiCad 9.0.8 (every pad, all four angles, both sides):
top `pad_cad = pos + Rccw(rot_cad)(lx, -ly)`; bottom `pad_cad = pos + Rccw(-rot_cad)(lx, ly)` with
`rot_k = (-rot_cad) mod 360` after `Flip(pos, FLIP_DIRECTION_LEFT_RIGHT)`.
CPL from `pcb export pos --use-drill-file-origin` equals CAD (x, y) with aux origin = CAD origin.

## CAD-limits adapters (`system/pcbsys/limits_export.py` + `limits_contract.py` + `adapters/`, pcbsys-owned)

`pcbsys limits --design <D>` picks the adapter from the family named by `<D>/01_limits/pcb_side_inputs.json`
`cad_family` (its last path component), never from the design id. `limits_export.DESIGN_FAMILIES` pins a design to
one family; a pcb_side_inputs family that differs is an ExportError. Adapters register themselves through
`pcbsys/adapters/__init__.py`.

| Family | Kind | Shipped | Reads | `identity.modules` (V12 freshness) |
| --- | --- | --- | --- | --- |
| `icefinder` | contract, schema `/2`, two boards (`contract.board`: `brain` or `light`) | yes: `adapters/icefinder.py`, return check `adapters/icefinder_roundtrip.py` (`pcbsys cad-roundtrip`), guide `docs/cad-pcb-round-trip.md` | `00_contract/mechanical_interface.json` + its schema + `.sha256` sidecar (contract 0.4: every height zone, keep-out and cable is a `typed_zones` entry; no input file is read; never imported code) | contract json + contract schema + the mapping code itself (`pcbsys/adapters/icefinder.py`, `pcbsys/limits_contract.py`) |
| `ExampleBoard` (V1) | layout | no (described for reference) | a family layout module imported read-only | the imported layout modules |
| `example_contract_v0` | contract, schema `/1`, one board | no (described below as the contract an adapter has to meet) | as `icefinder` | contract json + contract schema |

The `icefinder` adapter differs from the `/1` description below in its mapping only: the outline is given in a drawer
frame and rotated into the CAD frame, the board is chosen by `contract.board`, keep-outs, height envelopes, overhang
regions and anchors come from the contract's per-board sections, and the board-to-board fixings are collision
participants. Loading, refusals, the identity block, the fit status and staleness are the same.

Contract adapter (no limits schema change; schema 2.1.0, V1 files stay valid):

- pcb_side_inputs `schema_version` 1.1.0 of a contract family: `contract` {`path`, `schema_path`, `sha256_path`,
  `expected_schema_id`, `accepted_versions`}, `param_overrides` {} (overrides are refused), `export_parameters`
  {`board.fabrication_profile_id` / `layer_count`, `hole_kind`, `clearances.metal_part_to_antenna_mm`,
  `tolerances.assembly_*`, `overhang_margin_mm`, `anchors` {USB_C, MODE_SW, POWER_SW_PADS, BATTERY_PADS}: kind, tol,
  datum, `rot_deg` for rays, `collision_participants`}, `transforms` {`step`, `calibration`} only (the KiCad
  transform comes from the contract). `retired_v1` is history; the exporter never reads it.
- Refused loudly (ExportError): sidecar != sha256(contract); contract schema violation or `$id` / `schema` mismatch;
  version not in `accepted_versions`; status `superseded`; a `board_to_cad` matrix other than
  `[[1,0,-ox],[0,-1,oy]]` (rotated / mirrored frames cannot be expressed by `transforms.kicad`); an inverse that is not
  the inverse; a landmark whose `kicad_xy` != inverse(`cad_xy`) (> 1e-4 mm: mirrored import) or collinear landmarks;
  outline not CCW, area or `outline_kicad` mismatch; an outline vertex inside an edge feature or the antenna notch; a
  hole not inside the outline; the antenna keep-out (rf.esp_antenna notch + cu_keepout) matching no zero-height region
  on both sides; the MODE contact-row centre off its ray; the battery crossing the board band over the outline.
- Mapping: outline = contract outline (CAD frame; KiCad = `transforms.kicad`, origin from the contract inverse,
  checked against `outline_kicad`); `cutouts` [] (notch, scallops, flats are part of the outline); holes NPTH,
  `kind` = `hole_kind`, `keepout_dia_mm` = drill + 2 x copper_edge_clearance; keep-outs `HEAD_*` (F.Cu,
  components_top, d head), `BOSS_*` (B.Cu, components_bottom, d boss), `ANT_ESP32_S3` (all layers: copper, tracks,
  vias, pours, components_top; the module's own antenna end is bottom side), `ANT_GNSS` (all layers: pours, vias;
  tangential x radial box at the rim on the antenna angle); `height_envelopes` = `height_limits` unchanged (z_limit =
  z_top + h / z_bottom - h, `includes_clearance_mm` 0); overhang `MODE_SW_STEM` (tab -> shell pocket -> U-slot -> stem
  tip + margin); anchors USB_C / MODE_SW rays, POWER_SW_PADS / BATTERY_PADS points (pad centroid); collision
  participants = enclosure reservations + battery + PCB-side extras; `cad_run_id` = `<family>_contract_<version>`.
- Identity block: `describes.claim` = `parameters_only` (nothing built or probed); `describes.source_function` =
  `contract_adapter/1 ` + canonical JSON {adapter, family, contract {path, schema, version, status, date,
  review_status, sha256, sha256_sidecar, schema_path, schema_sha256}, plan {run_id, gates, ok}, source_sha256,
  cad_reference, fit_status, fit_status_rule, unresolved_items, unresolved_values, checks, transform}. It is covered by
  `describes_sha256` -> `input_id` -> `limits_id`.
- Fit status: contract `draft` -> `plan_only`, `published` -> `contract_published`. pcbsys rule **V15**
  (limits_validate): the block is complete, its contract path / schema are identity modules with those hashes, its
  family is `cad_family`'s, its fit status matches the contract status; `plan_only` is a blocker of G4 / G6 / G10 /
  G11 (geometry may be evaluated, never a fit PASS). Gate records of G1 and G4 carry `limits_fit_status`
  (`plan_only` | `contract_published` | `not_declared` for layout exports); G4 prefixes its reason with it;
  `boot.py status` prints it on the limits line and per gate.
- Staleness: contract or contract-schema bytes (modules), a sidecar that no longer names the exported sha256 (V12),
  the exporter, pcb_side_inputs.json. G1 resolves `limits_sources` (current.json's modules + pcb_side_inputs.json),
  so a contract edit also stales G1 evidence. The export report lists the plan sources that moved since the contract
  was published (`contract_source_check`, a warning for the contract owner, not a limits input).
