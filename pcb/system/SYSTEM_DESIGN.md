# Echoes PCB System - System Design

Status: design specification of the PCB engine. These are specifications; `pcbsys status` and the gate records say
what is implemented and current on a given checkout. S0 must discover the current machine rather than trust any
recorded runtime snapshot. Every toolchain statement below is tagged **[verified]** (run on the original
author's machine), **[documented]** (read in the vendor's primary source, not run) or **[untested]** (an
integration assumption).

Companion normative files: `CONVENTIONS.md` (paths, stage/gate/review IDs, statuses, identity,
transforms, fabrication profile, invocation) and `schemas/limits.schema.json` (the CAD contract). Where this
document and those two disagree, those two win and this one gets fixed.

Layout note: this engine folder is `pcb/system/`; the S0 demo is `pcb/CapabilityDemoPCB/`, the single-LED showcase
`pcb/TestBoard1LedPCB/`, the shared board-build adapters `system/pcbsys/boardkit/` and the multi-unit schematic
fixture `system/pcbsys/tests/fixtures/multiunit_lm393/`. `pcbsys <command>` below means the isolated invocation of
`CONVENTIONS.md` 12 (`<pcbsys python> -I -B -X utf8 <pcb>/system/pcbsys/boot.py <command>`).

## 1. Purpose, requirements, non-goals

**Purpose.** A code-first PCB design system, the electrical twin of the Fusion CAD side: boards
are text (SKiDL Python circuit source + generated `.kicad_sch` + Python placement), built, checked and packaged by headless CLI tools,
reviewed with the owner through the generated dashboard (with KiCad available for detailed inspection), fabricated and assembled by the fab.

### Iterative dashboard workflow

For every design, `<Design>/08_review_gate/dashboard.html` is the primary review interface;
chat is the discussion channel. Follow [runner/DASHBOARD.md](runner/DASHBOARD.md):
requirements-first **System architecture**, structured **Your decisions**, engineering **Review**,
**PCB and Routing**, supporting **Revisions** and **Now working on**, then final **BOM & availability**
and manufacturing-package review. Research part availability throughout development.

Iterate requirements and components together, starting with rough functional sketches. After each
meaningful discussion or implementation milestone, update the applicable intent/specification,
structured dashboard inputs, open questions and revision ledger, then regenerate the dashboard.
Use actual schematics and circuit lines in Review; publish dated diagrams, screenshots and checks
for placement/routing. Preserve previous questions and failed attempts with their applicability
clearly identified. Record actual Git checkpoint tags/commits; mark planned ones as planned.

Keep requested architecture separate from the implemented circuit. For GPIO/interface changes,
record the firmware pin, board aliases, signal path and silkscreen requirement together; identify
existing pin conflicts and require verification against the final netlist and assembly drawing.
Dashboard navigation and discussion notes are not formal approvals. Existing gate, sealed-preview
and owner-record requirements remain in force. This is the starter workflow for all designs and
will be revised iteratively with the owner.

**Requirements (the owner, binding, unchanged).**

- R1 Programmatic: every board is code the owner and agents write together. Free tools only.
- R2 the fab: every assembled line is a fab-assemblable SUPPLIER_PN part; the fab fabricates AND
  assembles; the owner only pays.
- R3 One folder per board design, mirroring `cad/.../design/<Family>/`.
- R4 CAD link: the CAD owns every mechanical number; the board consumes one generated limits file
  (schema-validated, identity-hashed, `CONVENTIONS.md` 1/6/7) and the board STEP goes back into
  the Fusion model for interference. The CAD is not locked; the board fails loudly when it no
  longer fits.
- R5 Autonomy: agents progress within authorized scope, presenting schematic, placement and
  routed-board artifacts for the owner's review before their dependent stages; independent work
  continues during review. Runs resume without repeating or corrupting work.
- R6 P0 laws: no silent fallbacks, no claim without a captured result file bound to its inputs,
  CLI-first verification, never destroy unrelated work, scratch in `tmp/`.

**Non-goals.** Ordering/paying at the fab (never automated). SPICE simulation in v1. Editing
Fusion code from the board side. Replacing the owner's electrical judgement. Non-the fab fabs in v1.

## 2. Toolchain: what is proven, what is assumed, and the capability demo (S0 / G0)

### 2.0 Selected circuit tool

**SELECTED: SKiDL 2.3.0** (Python circuit source in `02_circuit/`) **+ the custom `.kicad_sch` writer
`system/pcbsys/boardkit/sch_writer.py`** (kicad-sch-api 0.5.6; the wired variant `sch_wired.py` and, for a design's
review schematic, the hierarchical `pcbsys/sch_hier.py` build on it) for the human-readable schematic, run in a
uv-managed CPython 3.12 circuit venv. KiCad 9 does the checks: native `kicad-cli sch erc` on the written schematic,
netlist export, pcbnew board reads, DRC. Part choice is **explicit supplier part numbers in the source**; SKiDL
selects nothing, so every line is verified at G2.

**Not used: atopile.** On the original author's CPU its native extension crashed on import (illegal instruction), so
it could not be evaluated; SKiDL's own `generate_schematic` was rejected for an overlapping, non-deterministic sheet.

Pinned toolchain (authority: `toolchain.lock.json`; paths: `setup/INTERFACE.md`): KiCad 9.0.8, KiCad-bundled Python
3.11.5 for `pcbnew`, Freerouting 2.4.1 on a portable Temurin JRE 25 (system Java 21 cannot load it), uv + CPython
3.12.13 circuit venv (SKiDL 2.3.0, kicad-sch-api 0.5.6). Fabrication export: `kicad-cli` gerbers / drill / pos + the
engine's own fab BOM / CPL writer (`pcbsys/boardkit/fab_export.py`). A KiCad fabrication-plugin path exists in the
installer but the export path the engine uses is `kicad-cli`. Never combine such a plugin's `--autoTranslate` rotations
with `fab_rules/rotations.json`.

Open S0 items on any new machine (G0 stays BLOCKED until each has a result file): STEP board-top Z calibration for
G10 (`pcbsys step-cal`), the 4-layer rule-file canary (`pcbsys/rules_check.py`), the constrained-routing round trip
(`pcbsys/route4l.py`), a re-read of the fab's capabilities page cited by `fab_rules/profiles.json`, CPL rotation
evidence for each part (`fab_rules/rotations.json`; no entry ships VERIFIED), and the per-board transform
calibration (`transforms.calibration.status` stays `unverified` until measured).

### 2.1 Evidence status per tool

Evidence is recorded per tool in `toolchain.lock.json` (`state`, `validated_by`) and in the result files a run of
the capability demo writes. Nothing may move from [documented] / [untested] to [verified] except by a G0 result file
that names the command, the version and the output hash. KiCad 10 exists; KiCad 9 in this document is a
compatibility target, not a claim of the latest version. Choose one supported, pinned version after checking its
APIs; do not combine v9 command documentation with an untested v10 runtime.

### 2.2 Environment bootstrap and capability demo

A pinned toolchain, a small 2-layer board (`CapabilityDemoPCB/`: USB-C
power-only sink, AMS1117 LDO, two capacitors, three resistors, one LED; 8 parts, 36 x 28 mm, parts on both
sides), and one result file per step in `CapabilityDemoPCB/results/<stamp>/` (runs 20250922_194716,
20250922_205232 = the lock's `demo_validated_by`, and 20250923_121337 after the engine move, all 37/37). The
runner is `CapabilityDemoPCB/run_demo.py` (circuit venv; it sets `KICAD_CONFIG_HOME` and `ECHOES_FAB_3D`
itself); the same circuit runs through the driver as `pcbsys flow --design CapabilityDemoPCB`.
Each step names its **command**, its **output artifact** and its **checker**:

Bootstrap uses direct official-tool commands and small standalone scripts before `pcbsys`
exists. The driver later wraps those commands (run on the original author's machine); neither installing tools nor running the
demo depends on an unwritten driver. Tool-independent schema/intent/checker work can run in
parallel. An authorized setup task installs free tools without repeated approval requests;
account sign-in or an OS administrator prompt is handled only if actually encountered.
Commands below are documented forms to resolve against the pinned tools' `--help`, not
invented callable interfaces or promises that every listed flag works.

| Step | Command (documented form, exact flags fixed by the demo) | Output | Checker / proof |
| --- | --- | --- | --- |
| D1 code -> electrical artifacts | pinned local build command (done: SKiDL circuit `.py` in the circuit venv, section 2.0; `ato build` rejected), in `CapabilityDemoPCB/` | list every emitted file with sha256; record auth/network requirements | independent source-side net/pin representation and KiCad board required; board nets alone do not establish source intent |
| D2 connectivity proof | independently compile source connectivity; separately read board connectivity; use native schematic parity only when a matching native schematic exists | source net/pin manifest, board net/pin manifest, diff | 0 differences; inject a wrong/missing board connection and prove failure; never compare two exports of the same board |
| D3 schematic document | if D1 emits `.kicad_sch`: `kicad-cli sch erc --format json` + `sch export pdf`; else the **generator route** (2.3) | `erc.json`, `schematic.pdf` | ERC 0 errors; the PDF's netlist (D2 source) equals the board netlist |
| D4 placement | discovered KiCad Python adapter with asymmetric top/bottom fixture | `demo.kicad_pcb` | poses and pin-1 locations at 0/90/180/270 degrees read back correctly; this certifies rotation/side conventions |
| D5 DSN/SES round trip | pcbnew `ExportSpecctraDSN` -> `java -jar freerouting.jar -de demo.dsn -do demo.ses` -> pcbnew `ImportSpecctraSES` | `demo.dsn`, `demo.ses`, routed `.kicad_pcb` | `kicad-cli pcb drc`: 0 unconnected; track count > 0 |
| D6 DRC | `kicad-cli pcb drc --format json --exit-code-violations` with `fab_rules/fab_4l_std_1oz_v1.kicad_dru` | `drc.json` | exit 0; also a deliberately violating board must exit 5 (negative test) |
| D7 BOM / CPL | `kicad-cli pcb export pos --format csv --units mm --use-drill-file-origin` + `bom_writer.py` (or the Fabrication Toolkit if it runs headless) | `BOM.csv`, `CPL.csv` | `check_bom_cpl.py`: refdes sets equal; CPL X/Y equal the placed poses after the transform in `CONVENTIONS.md` 8 |
| D8 STEP | pinned STEP exporter with proven flags/origin | `demo.step` | qualified STEP reader measures bare-board bbox and asymmetric part locations; board-top Z, thickness, export options and tool version recorded in calibration evidence; models are not included in the board bbox |
| D9 runtime discovery | standalone discovery script first; `pcbsys preflight` once implemented | `toolchain.lock.json` | section 2.4; no dependency on an unwritten driver |

G0 = PASS only when D1..D9 all have result files from the same pinned versions. Any step that
fails becomes a named blocker with the alternative in 2.3 or section 14.

**`pcbsys flow` steps (as implemented, `pcbsys/flow.py`,).** `flow --design <D> [--route]` runs these
steps into its run directory and records each (argv, exit code, duration, output sha256, detail) in the write-once
`flow_record.json`; a failing step stops its dependents, nothing is skipped silently:

| Step | What | Pass condition |
| --- | --- | --- |
| F1 circuit | circuit venv python `<circuit.script>` | SKiDL netlist, `.kicad_sch` (+ sheets), source manifest written |
| F2 erc | `kicad-cli sch erc --severity-all --exit-code-violations` | exit 0 |
| F3 / F4 / F5 | schematic PDF + SVG; `sch export netlist` (KiCad's reading of the hierarchy); BOM | outputs present |
| F6 / F7 | KiCad python `<layout.script>` -> placed board; pcbnew manifest | outputs present |
| F8 | G3 connectivity: source == SKiDL netlist == schematic netlist == board | 0 differences |
| F9 | guarded DRC of the placed board (rule file byte copy + canary) | 0 errors (unrouted allowed) |
| F10 | top / bottom renders | PNGs present |
| R1 | pcbnew `ExportSpecctraDSN` | `board.dsn` |
| R2 | Freerouting 2.4.1 (pinned JRE), `-mp` = flow.json `route.passes` (default 20); killed after `route.timeout_s` (default 900 s) | exit 0 and `board.ses`; a timeout FAILs and stops routing |
| R3 | pcbnew `ImportSpecctraSES` into `ses_import/<board>` (placed `.kicad_pro` + rule file beside it) | board written |
| R3b | zone refill (`flow.refill_zones`, the route4l C8 logic): stale check, `ZONE_FILLER` into `routed/<board>`, stale check | no zone fill stale after the refill (the SES import keeps the placed pours; stale pours gave the board's first routed run 356 clearance + 218 hole-clearance false errors) |
| R3c | schematic set into `routed/`: root + every sheet the hierarchy reaches + `sym-lib-table` / `fp-lib-table` + in-project `${KIPRJMOD}` libraries (URIs leaving the run directory rewritten to the same target) | no missing sheet / library (with only the root copied, parity reported every sheet part as an extra footprint) |
| R4 | routed board manifest; G3 connectivity routed board == source | 0 differences |
| R5 | guarded DRC of `routed/<board>`, then `kicad-cli pcb drc --schematic-parity` | 0 errors, 0 unconnected, 0 parity (parity checked when `routed/<board stem>.kicad_sch` exists) |
| R6 | routed renders | PNGs present |

flow.json `route` block (optional): `{"timeout_s": <number > 0>, "passes": <int >= 1>, "note": "..."}`; any other
key or a bad value is a FlowError before F1. The resolved values (and their source, `flow.json` or `default`) and
the Freerouting flags are recorded as `route_settings` in `flow_record.json`.

### 2.3 Schematic review is not removed, and tool checks are not "KiCad ERC"

With the section 2.0 decision the schematic is a native `.kicad_sch` from `sch_writer.py`, so
G3 includes real `kicad-cli sch erc`, and the source netlist is SKiDL's, compared against pcbnew's
board nets. The text below keeps the original atopile-era requirements, which still apply.

**As implemented (pcbsys 0.1.0, G3 checker `g3 0.6.0`,).** The review schematic is the hierarchical
KiCad project written by `pcbsys/sch_hier.py` (`02_circuit/<D>.kicad_sch` + `sheets/`); exactly one schematic
root may exist. G3 proves source manifest == SKiDL netlist == `kicad-cli sch export netlist` of the hierarchy
(== the pcbnew board once `03_layout/<D>.kicad_pcb` exists; before that the record says scope `pre_board`,
board comparison NOT_RUN, and S5/S8 require `G3:full`) and ERC exit 0 with zero violations on every sheet
instance. ERC also reads the libraries its lib tables resolve, so those are declared inputs (resolver
`g3_libraries`, `pcbsys/sch_tree.py`): the referenced `.kicad_sym` files and the used `<lib>.pretty/<fp>.kicad_mod`
files of every project-table library, and the headless config's global tables. The stock libraries those global
tables reach through `${KICAD9_SYMBOL_DIR}` / `${KICAD9_FOOTPRINT_DIR}` live outside the repo, and the toolchain
lock pins only the KiCad binaries (sha256 + commit) and the COUNT of stock library files, not their content. So
G3 binds them itself: every KiCad process gets both variables forced to `share/kicad/{symbols,footprints}` next
to the resolved kicad-cli (`hooks.kicad_env`; inherited `KICAD*` variables dropped, a `KICAD*` variable in the
headless `kicad_common.json` FAILs), and the external resolver `g3_stock_libraries` hashes every used stock
`.kicad_sym`, every used stock `<lib>.pretty/<fp>.kicad_mod` and the headless `environment.vars` into the
manifest's `external_inputs` (an edit stales a recorded G3). The KiCad binaries were a hidden input too (round 3:
`PCBSYS_KICAD_CLI` / `tools.json` redirected kicad-cli, and through it `KICAD9_*_DIR`, to a fake install with byte
copies of the used stock libraries: same gate_input_id, and an ERC the real kicad-cli fails PASSed). A gate now runs
only the lock's pinned install: kicad-cli and KiCad python must resolve to the lock's `portable_paths` location with
the lock's sha256 (`hooks.pinned_tool`; a byte copy elsewhere is refused because its stock dirs are not the pinned
ones), else G3 is BLOCKED, and resolver `g3_kicad_tools` hashes both binaries into `external_inputs`. The local
overrides remain for development runs only. A referenced file missing, outside the repo, or a
non-stock library reached only through the global table FAILs the check, and any edit to one stales a recorded
G3. ERC can be narrowed from the project file, so the `.kicad_pro` `erc` section is policed
(`pcbsys/erc_policy.py`): an exclusion, any rule ignored or downgraded below its KiCad 9 default unless the
ALLOWLIST names exactly that rule and severity with a written reason, any `erc.pin_map` entry below KiCad's
default pin-conflict matrix (captured from a KiCad-saved project; absent = default; no allowlist), a malformed
pin_map, or an unknown `erc` key FAILs. Today the allowlist holds only `global_label_dangling: ignore`
(sch_hier gives each sheet-local net one global label so KiCad net names equal the SKiDL names; the pin-for-pin
netlist proof replaces the dangling-label check). A design-local `gates.json` may add gates and add inputs to a
built-in gate (`extra_inputs`), never replace a built-in spec, and never define a `G<n>` / `RG-*` id pcbsys has not
implemented (GateSpecError; round 3: a one-liner "G4" printed PASS and S4 showed done). Such a stage gate evaluates
BLOCKED ("checker not implemented") whatever run_state holds, and a stage is `done` only when its exits and its
prerequisites are PASS now.

- **Netlist-equivalent artifacts:** G3 compares an independently compiled source-side net/pin
  manifest with the separately read board and review schematic. Record atopile's own checks
  as `atopile_checks`, never ERC. A board-derived "source netlist" is not independent evidence.
  Native schematic parity is used only with a matching `.kicad_sch`; otherwise a tested adapter
  compares canonical part/pin/net sets and proves intentional connection errors are detected.
- **Human-readable schematic:** if D1 shows atopile emits a native `.kicad_sch`, RG-schematic
  reviews that file plus `kicad-cli sch erc` (G3 then includes real KiCad ERC). If it does not,
  test an explicit schematic authoring/generation adapter. A netlist import is not presumed to
  generate a readable schematic, and no nonexistent `kicad-cli` generator is implied. The
  schematic must be legible and electrically equivalent to the source and board, with native
  ERC where supported. A per-net pin list helps debugging but cannot pass RG-schematic.
- If the pinned local atopile route cannot meet these requirements, record the blocker and
  propose a concrete alternative (for example KiCad-native schematic authority with scripted
  checks, or a separately demonstrated code-to-schematic adapter). Record the chosen authority
  and migration consequences; no silent switch of tools, circuit authority or hosted service.

### 2.4 Windows runtime discovery and version validation (`pcbsys tools` + the G0 checker)

- Tool paths come only from `toolchain.lock.json` and `setup/INTERFACE.md` (KiCad 9.0.8 is a
  per-user install under `%LOCALAPPDATA%\Programs\KiCad\9.0`, not `C:\Program Files`);
  `pcbsys tools` / G0 compare paths, executable hashes and the KiCad commit against the lock. Keep the driver environment separate
  from the circuit venv (uv CPython 3.12, SKiDL) and from KiCad's bundled python (pcbnew); the
  driver spawns tested adapters as subprocesses. Java is always the pinned portable Temurin
  JRE 25 from the lock, never PATH or `JAVA_HOME` (system Java 21 cannot load Freerouting 2.4.1).
- `toolchain.lock.json` records for each: absolute path, `--version` output (`kicad-cli version
  --format commit`, `ato --version`, `java -version`, jar sha256), sha256 of the executable
  where meaningful, and the demo result stamp that validated it. A mismatch between the lock and
  the discovered runtime is a G0 FAIL; the run does not "try anyway".
- Validated versions are only those a demo run recorded: see `toolchain.lock.json`
  `demo_validated_by` (S0 demo `CapabilityDemoPCB/results/20250922_205232`) and the pcbsys calibration reports in
  `system/calibration/` (G0 requires both; `pcbsys/checks.py` `G0_CAPABILITIES`).
- After a repo move or an engine rename, `setup/install_tools.ps1 -VerifyOnly` re-seeds the headless KiCad config
  (lib tables, `ECHOES_FAB_3D`) and `.tools/paths.json` for the new location and verifies the lock, without
  network, downloads, installs or `%APPDATA%` writes (`setup/SETUP.md`).

## 3. Architecture and data flow

```
Fusion family layout module (rp_layout.derive_layout, RUN_ID) <- CAD owns numbers (read-only import)
        | pcbsys limits (system/pcbsys/limits_export.py) + 01_limits/pcb_side_inputs.json
        v
01_limits/<limits_id>.json (schema-valid, identity-hashed, immutable) + current.json
        |
00_intent/*.md --RG-intent--> 02_circuit/*.py (SKiDL) --> netlist + BOM +.kicad_sch (sch_writer) +.kicad_pcb (nets)
        | --G2/G3/G8 + RG-schematic (the owner)-->
03_layout/place.py (pcbnew) -->.kicad_pcb --G4 + RG-placement (the owner)--> DSN -> route -> SES --G5/G9-->
        |
kicad-cli pcb export step --> CAD session (task-owned doc) --G10--> RG-layout
        |
S7 G6/G7 (+G4/G8 re-run) --> S8 06_exports/<RUN_ID>/ + manifest (atomic) --G11--> RG-prefab (the owner)
```

Artifact ownership and git tracking: `CONVENTIONS.md` section 1. Rule: generated files are never
hand-edited except the routed `.kicad_pcb` (the owner's touch-ups); every hand edit changes
`pcb_sha256` and therefore invalidates gates per section 6.

Where the pieces live: the engine `pcb/system/` (driver `pcbsys/` with `boot.py`, the shared
board-build adapters `boardkit/` and the tests; `setup/`, `toolchain.lock.json`, `fab_rules/`, `libs/fab/`,
`schemas/`, `templates/`, `calibration/`), the pinned runtimes `pcb/.tools/`, one folder per board
`pcb/<DesignId>/`, and two reference boards that are not gated designs (`CapabilityDemoPCB/`,
`TestBoard1LedPCB/`). Every KiCad process gets the repo's headless config (`KICAD_CONFIG_HOME` =
`pcb/.tools/kicad_config`) and `ECHOES_FAB_3D` (12a).

## 4. The CAD contract (`01_limits/`)

### 4.1 One schema, one exporter, one file per identity

- Schema: `system/schemas/limits.schema.json` (draft 2020-12, `schema_id echoes.pcb.limits`,
  version 2.1.x). Validators refuse unsupported versions. `artifact_kind: template` is never
  accepted as active limits, even when structurally schema-valid.
- Exporter: `system/pcbsys/limits_export.py` (`CONVENTIONS.md` 7). It lives in the PCB tree,
  imports the family layout module read-only, and never writes under `cad/`. No
  exporter in the family tree (K9 withdrawn: no family-tree edit is needed).
  Since the adapter is picked by the family in `pcb_side_inputs.json`: `layout` (V1
  ExampleBoard, as above) or `contract` (example_contract_v0: the published shared mechanical contract,
  `pcbsys/limits_contract.py`; a draft contract yields `fit_status: plan_only`, which rule V15 turns into a
  G4/G6/G10/G11 blocker). Details: `setup/INTERFACE.md` "CAD-limits adapters". The adapter shipped in this
  release is `pcbsys/adapters/icefinder.py` (contract schema `/2`, two boards; `docs/cad-pcb-round-trip.md`).
- File name = `identity.limits_id` = `<cad_run_id>_<input_id[:12]>`. Same inputs => same
  `limits_id`. If that file exists, verify semantic equality then reuse its original bytes and
  `exported_at`; log the new export invocation separately. Different semantic content under
  an existing ID is a hard error. Timestamps must not defeat idempotent export.

### 4.2 Four provenance sections

| Section | Written by | Enforced by geometry checks? | Becomes a fact when |
| --- | --- | --- | --- |
| `cad_constraints` | exporter from the layout module | YES (the only enforced section) | it is in the export |
| `manufacturer_facts` | PCB side (`pcb_side_inputs.json`), datasheet-backed, with `verified_by` | used to locate part datums; `unverified` => dependent checks BLOCKED | never a CAD fact; the CAD may consume it in a later generation |
| `pcb_choices` | PCB side, each tied to a decision ID | validator refuses a choice contradicting a constraint | - |
| `proposed_cad_changes` (K-ids) | PCB side | NEVER | only when a NEW export (new `cad_run_id`, new `limits_id`) carries the change inside `cad_constraints`; `status: applied_in_cad` is informative |

This removes the old contradictions: `windows`/`forbidden_windows` are now `cutouts` (substrate
must be absent) versus `keepouts` (per copper layer, with explicit `forbids`); anchors are one
form (`constraint.type point|ray` with a named `datum`); units are mm/deg only; side is `top`
(+Z) / `bottom` (-Z) everywhere; `z_top - z_bottom = thickness_mm` is validator rule V1.

### 4.3 Explicit geometry the file must carry

Per copper layer keepouts (`layers[]` enumerates `F.Cu`, `In1.Cu`, `In2.Cu`, `B.Cu`), board
`cutouts`, permitted component `overhang_allowances` (outside these, zero overhang), per-side
`height_envelopes` with `z_limit_abs` and recomputed `available_height_mm` (union must cover
the outline per assembled side), `clearances`, `tolerances` (print process, outline fab,
assembly placement/rotation, stackup) which checks apply as worst-case margin, and
`collision_participants` (what G10 must find; a required participant missing => BLOCKED).

### 4.4 Identity and the "describes" claim

`identity` binds the file to: artifact kind, `cad_run_id`, family git commit + dirty flag, the EXACT
`param_overrides` passed to `derive_layout` and their hash, every imported family module and
its hash, exporter hash, schema hash, pcb-side inputs hash, source snapshot, `describes_sha256`
and `transforms_sha256`; `input_id` is the canonical-JSON hash of the schema's explicit payload
(`exported_at` excluded). The last two hashes bind Fusion evidence and calibration changes.
For generated files, `describes.claim` is `parameters_only` unless a Fusion
build + probe job pair (`fusion_evidence`) proves the owned document was built from the same
overrides and content; only then `matches_built_document`. Schema shape alone does not prove
that evidence: validators read and hash referenced sources/evidence before accepting the
claim. Templates use `illustrative_only` and cannot satisfy gates. Dirty trees are allowed
when complete relevant source content is captured and hashed; a clean commit is not a
substitute for content verification or a reason to create an unauthorized commit.

### 4.5 Transforms

Normative text in the schema's `transforms` block, summarized in `CONVENTIONS.md` 8: CAD -> KiCad
(`x + ox`, `-y + oy`, rotation same on top / negated on bottom, side map F/B), CAD -> STEP
(user origin removes the offset; Z offset has G0 evidence for actual thickness/options;
missing or mismatched calibration => G10 BLOCKED),
CAD -> CPL (mm, CCW positive, then per-part evidence-backed correction).

### 4.6 Worked examples (illustrative, not active limits)

Both examples are `artifact_kind: template`, `describes.claim: illustrative_only`, with exporter /
`exported_at` / `pcb_side_inputs_sha256` / `source_snapshot` null as the template branch requires.
They validate structurally and on V1-V7, V9, V14 against the current schema bytes (their
`schema_sha256` is re-derived whenever the schema changes). `pcbsys limits-validate --operational`
and G1 refuse both (V0: template masquerading as an export). Never copy either into `01_limits/`.

- **Generic system template:** `system/templates/limits.example.DemoBoard.json` - a synthetic 20 x 20 mm DemoBoard
  (the S0 capability-demo shape; zero-commit family, literal-string module hash).
- **Operational limits** exist only as exporter output: `<Design>/01_limits/<limits_id>.json`
  + `current.json` (`artifact_kind: generated`, `describes.claim: parameters_only`).

### 4.7 When the CAD changes

1. `pcbsys limits --design X [--override k=v]` writes the new file and
   `reports/<stamp>_limits_diff.json` (per section: added/removed/moved with deltas).
2. Recompute gate-scoped manifests: G1 validates the new export; downstream invalidation
   follows section 6.1. Electrical gates survive only if their relevant limits projections
   are unchanged (for example anchor roles, parts choices, power/thermal constraints).
3. `check_limits.py` runs immediately on the current board; every violation is a G4 FAIL (implemented as
   `pcbsys check G4`,: the new `current.json` changes G4's inputs, so a recorded G4 turns STALE and its
   re-run checks the board against the new limits).
4. The diff is attached to the next review record.

### 4.8 CAD-change requests (board -> CAD)

The board never edits the CAD. A request is a `proposed_cad_changes` entry (K-id) in
`pcb_side_inputs.json` plus `reports/<stamp>_cad_request_<K>.md` (what, numbers, why, failing
check, cheapest CAD-side alternative) and a `run_state.blockers[]` entry naming the gates it
blocks. Fusion code changes need the owner's explicit go; independent work continues (section 6.4).

## 5. Evidence bound to complete inputs

- Each gate declares an `input_manifest` of consumed artifacts or tested semantic projections,
  relevant tool/checker/schema versions and prerequisite evidence. `gate_input_id` hashes that
  manifest; a differing gate input makes its record STALE. Requirements and decisions under
  `00_intent/` are inputs to every affected gate. Routing-only changes do not stale a schematic
  review whose electrical inputs remain unchanged. Untested projections use whole-file hashes.
- **The whole pcbsys package is a checker input of every gate** (round 4, `gates.package_rows`): each manifest
  carries `package`, the sha256 of every file of the RUNNING package (all `*.py` incl. `cli.py`, `__main__.py`,
  `__init__.py`, `util.py`, `kicad_scripts/`, `step_scripts/`, `schemas/`; not `tests/` or bytecode caches). No
  checker file can be "missing from the list" any more (round-3 atk_cli: the dispatcher `cli.py` was doctored for
  one G8 run and restored; G8 stayed PASS). Any package change makes every gate STALE (re-run); it never touches
  a review (section 7).
- `run_state.identity` and its non-recursive `run_input_id` are captured for traceability,
  not compared for gate freshness. The global digest excludes itself and result records.
- Parts evidence (`reports/parts_evidence_<stamp>.json`) is hashed into `parts_evidence_sha256`;
  new stock/availability evidence therefore changes identity and re-opens G2/G6/G11 (nothing
  else).
- **Immutable manifests.** Every gate record, review record, limits file and export manifest is
  written once (temp + rename) and never rewritten; corrections are new files. A file whose
  content differs from what an index (`run_state.gates[]`) recorded is a hard error.
- **Reject undeclared dependencies.** A checker may consume only declared inputs. Tests mutate
  each relevant input and prove freshness changes. An input outside the manifest is a checker
  defect; stop the affected gate until its manifest is complete. Inputs named inside other inputs are
  declared through resolvers (`resolved_inputs` in the gate spec): G8's budget generator and every repo file a
  G8 limit cites, G3's library files (section 2.3); an unresolvable one is a missing input, never a pass. Whole-file byte changes may
  leave a tested semantic projection unchanged; that is deliberate, not a hash collision.
- **Atomic publication.** `06_exports/<RUN_ID>/` is built in `06_exports/.staging_<RUN_ID>/`,
  its `manifest.json` (every file sha256, `run_input_id`, `limits_id`, toolchain lock hash,
  prerequisite gate/review record hashes) is written last, and the folder is renamed into place in one
  operation; `01_limits/current.json` is likewise replaced by write-temp + rename. A crash
  leaves either the old state or the complete new one, never a partial package. G11 validates
  the staged candidate before publication; its result is external and references the candidate
  manifest hash. The manifest excludes itself, G11 and subsequent RG-prefab records to avoid
  self-referential hashes. RG-prefab then reviews that exact immutable package.

## 6. Dependency-based invalidation and crash recovery

### 6.1 Invalidation matrix (what a change re-opens)

| Change | Detected by | Re-opens (becomes STALE/NOT_RUN) | Survives |
| --- | --- | --- | --- |
| CAD re-export, geometry only (same electrical/part constraints) | limits diff / scoped manifests | G1 for the new export; G4, G5, G9, G10, G6 if positions change, G7 if sets change, G11; affected RG-intent, RG-placement, RG-layout, RG-prefab | G2/G3/G8 and RG-schematic only when their consumed projections are unchanged |
| CAD re-export changing anchor roles / `pcb_choices` / layer count | limits diff | G1 and every affected downstream gate/review | unrelated evidence only |
| Electrical change without CAD change (circuit source edit) | `circuit_tree_sha256`, `netlist_sha256` | G3, G8, G2 if BOM lines changed, G4 (new/removed footprints), G5, G7, G9, G10 (if footprints changed), G11; RG-schematic, RG-layout, RG-prefab | G1, RG-intent |
| Track/pour/via edit only | board copper projection; unchanged placement/netlist | G5, G9, G4 copper checks (including new cutouts/keepouts), G11; RG-layout, RG-prefab | electrical and placement reviews only if reviewed projections are unchanged; G10 only if its complete 3D inputs are unchanged |
| Footprint move / rotation | placement projection | G4, G5 (pours refilled first), G6, G9, G10, G11; RG-placement, RG-layout, RG-prefab | electrical gates if connectivity/pin mapping unchanged |
| Footprint or 3D model replacement | models/footprint hash | G2 footprint proof, G4, G5/G9 if copper geometry changed, G6, G10, G11; affected reviews | G3/G8 only if pin mapping/connectivity/rating inputs unchanged |
| Intent / requirement / decision change | intent and decision projections | all gates/reviews using the changed requirement; conservative whole-intent invalidation until projections are tested | demonstrably unrelated evidence |
| New supply/stock evidence | `parts_evidence_sha256` | G2, G6, G11; RG-prefab | geometry and electrical gates |
| Rule file / checker / profile change | `rules_sha256` | every gate that uses the changed file | - |
| Toolchain change | `toolchain_lock_sha256` | G0 and everything after | - |

Rules: after any move, pours are refilled (`pcbnew` `ZONE_FILLER`) before G4/G5 run; G4 tests
copper (tracks, vias, pours) against keepouts/cutouts independently of footprints; a gate that
depends on a STALE gate is itself STALE. As implemented: G4 and G5 refill a copy in memory and FAIL
when the stored fill differs (the design must refill before running them); their DRC runs on the refilled copy. G4
re-runs on the routed board too (copper vs keep-outs; unconnected items allowed), since routing edits its input.

### 6.2 Writer lock, process identity, budgets

- One writer per design: `run_state.lock/` created with atomic `mkdir`, holding
  `owner.json` (`run_id`, `pid`, `hostname`, `started_at`, `agent`). A second driver refuses.
  Own-lock re-entry only if the recorded pid is dead and no job is in a non-terminal state (the
  same rule the CAD session helper uses; never age-based takeover).
- Every external process (ato, kicad-cli, Freerouting, KiCad python, Fusion job ids) is
  recorded in `run_state.jobs[]` with `pid`/`job_id`, command, start time, expected duration
  and status. Budgets persist in `run_state.budgets` (per-stage attempts used, wall-clock used,
  run total); a resume continues the budget, it does not reset it.

### 6.3 Checkpoints and reconciliation

- Before any external mutation (Freerouting SES import, pcbnew save, Fusion submit, export
  staging), the driver writes `run_state.stage_status: "mutating"` plus the intended output
  path and a pre-image hash; after it, `"mutated"` plus the post-image hash.
- Resume protocol: read `run_state.json`; recompute identity; for every job recorded
  non-terminal: Fusion jobs -> ONE bounded `GET /api/result/<id>` via the CAD session helper (an unknown
  outcome stays `unknown`; **never resubmit a Fusion job blindly**, the run stops with a blocker
  and the owner decides); local processes -> pid liveness check; a dead pid with a `mutating` marker
  means the output is untrusted: compare pre/post hashes, discard a partial output, re-run that
  step only. Then mark gates STALE per 6.1 and continue at the earliest non-PASS stage.
- Per-job Fusion logs (`%TEMP%\echoes_job_<id>.txt`) are copied next to the G10 record.

### 6.4 Parallel independent work vs. the stop rules

A blocker attaches to specific gates (`blocks_gates`). Stages whose prerequisites do not include
a blocked gate may continue (e.g. circuit research while K3 blocks placement). Waiting for
The owner's schematic/placement/layout review pauses dependent mutations, not independent research,
documentation or checker work. A conflict or repeated failure stops the affected branch;
uncertain shared writes or an exhausted global budget stop the whole run. `stop_reason`
distinguishes `stopped`, `awaiting_user_review` and `waiting` (independent work exhausted).

## 7. Enforceable reviews

- Reviews are prerequisites: final circuit choices require RG-intent; S4 requires
  RG-schematic, S5 requires RG-placement, S7 requires RG-layout, and fabrication requires
  RG-prefab. The owner supplies the schematic/placement/layout/prefab reviews under the current
  instruction to review the board as it progresses. Agent reports support those reviews.
- A review record `reports/<stamp>_review_<RG>.json` holds: `reviewer` (name/model + role),
  `disposition` (PASS / PASS_WITH_NOTES / FAIL), `findings[]` (id, severity, text, resolved),
  `unresolved_count`, `input_manifest`, `gate_input_id`, snapshot `run_input_id` and the sha256
  of every artifact read. `PASS_WITH_NOTES`
  with `unresolved_count > 0` of severity `must` is stored as FAIL by the driver.
- `PASS_WITH_NOTES` is a review disposition, not a new gate status; without required open
  findings it maps to PASS. A change to a reviewed input makes that review STALE.
- **Sealed previews (implemented, `pcbsys/preview.py`).** A preview folder's own `hashes.json` can be rewritten
  together with the content it lists, so it cannot prove what the reviewer saw. The folder is sealed once, when
  it is created (round 4: by `pcbsys preview create`, next bullets; `preview seal <folder> --design <D>
  --after-creation` for a folder rendered elsewhere), which verifies it against its hashes.json and
  writes the write-once record `reports/seals/<stamp>_seal_<folder>.json` (sha256 + bytes of every file,
  hashes.json included, and `seal_id`), indexed in `run_state.json` `previews` with the record's own sha256. The
  preview folder is never written; a sealed folder that changed cannot be re-sealed (a changed preview is a new
  folder). `review record` (`pcbsys/review.py`) refuses an unsealed preview and any folder that differs from its
  seal or its hashes.json, binds the seal record as a reviewed input, and records the decision against the
  preview files, the sources the preview declares (`evidence/inputs_identity.json`, REQUIRED with a `generated`
  time; declared hashes: an edit after the preview makes the review STALE at birth, exit 4) and the prerequisite
  gates' current inputs. The seal snapshots the content of every gate input when the preview is sealed; a gate
  input the preview did not declare is compared with that snapshot BY CONTENT (round 3: a file-mtime test was
  defeated by `shutil.copy2` of older content): one that differs, did not exist then, or a seal without a
  snapshot is bound at content the reviewer never saw, so the record is STALE at birth as well. A gate input
  that APPEARS after the decision (a new glob match or optional input, e.g. `04_checks/g8_waivers.json`, another
  `00_intent/*.md`) makes the review STALE too: every evaluation compares the prerequisite gates' current inputs
  with the bound set. A seal is written only for a fresh preview (nothing newer than hashes.json `generated`,
  within 2 h of it, no declared source already changed; re-checked on the record at review time), and every
  seal record for the folder counts: any file under `reports/seals/` and any `*.json` of kind `preview_seal`
  anywhere in the design folder. So dropping the index entry and moving the record elsewhere IN THE DESIGN
  FOLDER does not permit a second seal. **Residual (stated, not closable locally):** a record deleted, or moved
  out of the design folder, together with its index entry leaves nothing for pcbsys to find; the folder then
  reads as never sealed and a re-hashed, fresh-looking folder can be sealed again (round-3 attack: the record
  moved to `reports/` and the review proceeded; that case is now refused, the deletion case is not detectable).
  The anchor against it is the seal_id / sealed_at presented with the preview and printed by `review record`,
  and git history of `reports/seals/`.
  `--dry-run` writes nothing and exits as the write would (4 = it would be STALE). A review never satisfies a
  gate: the output names the stage's other prerequisites that are not PASS (RG-schematic: S4 also needs G2, G3,
  G8 PASS).
- **Seal binding at creation (round 4, `pcbsys preview create`).** Round-3 atk_rv: a gate input edited after the
  preview was rendered but before `preview seal` was snapshotted at its NEW content, so the review bound it as
  "seen". `pcbsys preview create --design <D> --name <stamp>_<review> -- <render command...>` closes the
  window: it snapshots every gate input and every design file, runs the render command into a fresh temp folder
  (`{out}` / env `PCBSYS_PREVIEW_OUT`; the render must exit 0 and write `evidence/inputs_identity.json` generated
  during the render, sources unchanged), writes `hashes.json` if the render did not, re-snapshots under the design
  lock and refuses (nothing published) when anything moved, then copies the folder to `reports/previews/<name>`
  and seals it with the PRE-render snapshot (`mode: "create"`, render command, exit code and output hashes in the
  record). `preview seal` writes a NEW seal only with `--after-creation` (`mode: "seal_after_creation"`: undeclared
  gate inputs are then bound as of sealing, not rendering); `review record` prints the seal mode. Seals written
  before round 4 (no `mode`, e.g. `previews/20250923_rg_schematic_r6_3`) stay valid unchanged.
- **What a review binds (round 4, manager's rule).** A review record binds the DESIGN artifacts the reviewer saw
  (preview files, the seal record, the preview's declared design sources) and the prerequisite gates' DESIGN inputs
  (their manifests' `inputs`, minus tooling and RG context) - never checker implementation: the gates' `checker`,
  `package` and `external_inputs` sections are not bound, and tooling (`system/**`, `.tools/**`) is context.
  A pcbsys or KiCad change stales the GATES, which are re-run; the review of an unchanged design stands. The record
  (and every new seal) also keeps a snapshot of every design file (`design_files`: the design folder minus
  `reports/`, `run_state*`, caches), so a file that a LATER pcbsys starts reading is neither "new since the review"
  (its content is what existed at the decision) nor "late" (it equals the seal's snapshot); editing it still
  stales the review. Checked on the real `previews/20250923_rg_schematic_r6_3` seal after this round's pcbsys
  changes: `review record --dry-run` would evaluate PASS (gates G2/G3/G8 STALE, as they should be). At 10:22 the
  KiCad GUI rewrote `02_circuit/ExampleBoardPCB.kicad_pro` (full default settings; a `-backups/*.zip` and a
  `.kicad_prl` appeared), so the live dry-run now reports STALE on that one declared source - a design change,
  correctly; the same dry-run in a sandbox with that file restored from the preview's native copy (sha256 = the
  declared one) evaluates PASS. (After the engine move several declared sources of that preview moved
  or changed - board sources, the lock and pcbsys files under the old engine path - so `review record --dry-run`
  on it now evaluates STALE, exit 4: RG-schematic needs a new preview.)
- **Native copies and viewing (`preview create --native`, `preview checkout`).** A plain copy of the
  working KiCad project keeps lib-table URIs relative to the WORKING folder, which resolve to nothing from
  `reports/previews/<p>/native` (the r6_3 native copy reports footprint link issues). With `--native <project
  dir>`, pcbsys itself (not the render) copies the project into `{out}/native/` inside the before/after snapshot
  window and makes it self-contained (`pcbsys/native.py`): used non-stock symbol libraries, used footprints and 3D
  models bundled under `native/lib/`, `${KIPRJMOD}/lib/...` lib tables and model paths only; a static check (the
  authority: no absolute path, no `..`, every used nickname present) and a headless ERC of a scratch copy with zero
  library issues must pass, else nothing is published. `evidence/native_bundle.json` lists every file with its
  source and transform, and the bundled sources join the declared sources. Stock KiCad 9 libraries resolve through
  the viewer's install. The KiCad GUI rewrites any project it opens, so the rule for the owner is: **open the preview
  copy, never the working project** - `pcbsys preview checkout <preview folder> --design <D>` copies a sealed
  preview's `native/` to `pcb/<D>/review_copies/<preview>/` (ignored, never a design file, never
  overwritten) and prints the `.kicad_pro` to open. Opening the working project changes gate and review inputs
  (on it rewrote `02_circuit/ExampleBoardPCB.kicad_pro` and staled the r6_3 review binding);
  opening the sealed `native/` folder makes it differ from its seal, and it can then never be reviewed. KiCad GUI
  per-user files (`*.kicad_prl`, `*-backups/`, `fp-info-cache`, locks, autosaves) are git-ignored and never design
  files (`preview.design_files` skips them).
- Each human checkpoint provides clickable files plus legible schematic pages, dimensioned
  top/bottom placement or routed copper renders, relevant 3D views and, for the KiCad GUI, a `preview checkout`
  copy of the preview's self-contained native project; explain changed
  decisions and unresolved findings. Wait for the owner's response before the dependent stage, then record it with
  `pcbsys review record` (his words in `--quote`).
  Elapsed time or an agent's review is not approval. Existing setup authorization need not be
  requested again. Reviews do not edit the artifacts they approve.
- What permits a **prototype fabrication package** (S8 output): G0..G11 PASS with each
  gate's input manifest still current, all four pre-package reviews PASS for their reviewed
  artifacts, no `must` finding open, reproducible source content captured (commit retrieval
  proved or a verified complete source snapshot, including authorized uncommitted changes),
  parts evidence within the release freshness
  window (8.4), and (next bullet), every schematic sheet acknowledged by the owner at its current
  identity (`.kicad_sch` sha256 + dependency fingerprint), his RG-prefab `stage_approval` binding the pack copy in
  the sealed preview, no open safety item with `blocks: fabrication` without his exception, and, before any order,
  his `fab_authorization` naming the package. What still requires **physical qualification**
  (PENDING_PHYSICAL, listed in the
  package README): USB enumeration/flash, charge profile and NTC window, off-state current,
  boost ripple and LED data integrity, RF range, switch reach/feel through the wall, thermal in
  the closed case, drop/vibration. RG-prefab (the owner) is the order decision, not a design gate.
- **The owner's approval process (contract in `CONVENTIONS.md` 4a, revision 2; runner implementation in `runner/APPROVALS.md`).**
  Its intent: limits, exceptions and safety concerns live in files the owner reviews before a prototype is ordered, every
  schematic sheet is acknowledged, and follow-on changes need fresh review. Why it is shaped as it is: the RG reviews above
  bind ONE decision to a whole preview, which cannot say which sheet he understood, and the limits, waivers and safety
  facts he must weigh before spending money are spread over `g8_limits.json`, `g8_waivers.json`,
  `01_limits/current.json`, the budget and the gate evidence. Revision 2 (same day, from his reviewers' findings)
  separates five things that revision 1 blurred and removes the hash cycle it would have built:
  (1) **Five owner record kinds**, each a write-once JSON in `<D>/reports/decisions/` (outside the design-tree snapshot,
  never in a preview, never under `07_approval/`), written only by `pcbrun decide <kind>` from his actual answer:
  `sheet_ack` ("I have understood this sheet", or "this sheet is gone"; one record per sheet a batch answer NAMES),
  `exception_accept` (one named non-PASS item - a G8 row with the values he saw and the evidence sha, a safety item, a
  finding group - with an explicit bound; the technical status does not change), `stage_approval` (the RG decision;
  for RG-prefab it also binds the pack copy in the sealed preview), `fab_authorization` (one sealed package, quantity,
  vendor, variant; ordering stays his act) and `withdrawal` (`supersedes` on any). Every record carries a
  `response_ref` to his message (transcript `.jsonl` + message `uuid`, quote verified unchanged in it), the exact quote,
  an explicit scope and the sealed artifact (`seal_id`, `bundle_id`, purpose); silence or "looks good" produces none.
  Engineering checks (gate records) and unresolved findings (review finding records) are not owner records.
  (2) **Dependency-aware sheet identity**: `.kicad_sch` sha256 + a fingerprint of the sheet's inter-sheet net far ends,
  its refs with value / SUPPLIER_PN per variant and the limits rows on it, all from the sealed preview's
  `evidence/sheet_identity.json`; a change in either is `changed (direct | dependency:...)` and needs a new ack; the
  rendered PNG sha256 is evidence of what he saw, not a key; removed sheets, refs and nets are listed and need an
  explicit ack of the removal.
  (3) **No hash cycle**: approvable content = the sealed preview and the pack parts that come from gate evidence or
  hand-kept data (`limits.*` from `pcbrun verify` stage 90; `safety.json` canonical + generated `safety.md`;
  `rationale.md`, the renamed `waivers.md`, handwritten and never an owner quote); live status (sheet status, exceptions
  in force, readiness) is derived from the records at run / render time into a run directory and index sections
  labelled derived, never into the design tree; writing a record then regenerating status leaves every approvable hash
  unchanged. The generated exception summary comes from the records; `g8_waivers.json` (pcbsys's WAIVED mechanism) is no
  longer fed by the process and stays empty.
  (4) **Release blockers**: every safety item states `blocks` (`fabrication` | `first_power` | `intended_use` | `none`),
  a test owner and acceptance criteria; an open `fabrication` item refuses RG-prefab and `fab_authorization`,
  `first_power` blocks the bring-up procedure, `intended_use` blocks wearing or giving the board.
  (5) **Preview purposes** are sealed (`evidence/bundle.json` `purpose`: `diagnostic` never answerable, `owner_decision`
  answers only its listed questions with gate statuses unchanged, `stage_approval` the RG decision), and every
  answerable preview carries one review index (changes since the last acknowledged state, affected sheets and why,
  evidence, open issues, precisely scoped questions naming the record kind each would create).
  What exists today is what `system/runner/README.md` says (stage 90 `limits.*`, the sealed `purpose`, the render-time
  sheet status reading `not yet acknowledged`); **the records, `pcbrun decide` / `pcbrun approvals`, the fingerprint
  file, the refusals and the negative tests are to be implemented** (contract: `runner/APPROVALS.md`).
  Until then per-sheet answers live word for word in the RG `--quote` and the dated report with the message reference,
  hand-derived tables are labelled as such, and nothing hand-derived is a prerequisite proof (CONVENTIONS 4a.8).

## 8. The fab gate proves assembly eligibility (G2 for the BOM, G6 for the CPL)

### 8.1 Per line (G2), all required

1. Exact identity: `supplier_pn` C-number AND `mpn` AND `manufacturer` recorded and matching the vendor
   record fetched (page or API) - not a package-name match.
2. Selected PCBA service recorded once per design (`Economic` or `Standard`; the fab FAQ: Extended
   parts cost "$3 per extended component" as feeder loading; "Preferred Extended" parts are
   exempt on Economic). Each line's library class (`Basic` / `Preferred` / `Extended`) comes from
   the vendor record, never inferred.
3. Assembly availability for that service and side (vendor record says assemblable; THT lines
   need the vendor's THT-assembly confirmation; a line the fab will not assemble is FAIL - it is
   **never** defaulted to hand soldering; hand assembly is an owner decision recorded in the
   intent with the "$3.5 hand-soldering" cost noted).
4. Quantity, measured in individual components: `base_qty = qty_per_board x build_qty`;
   `required = base_qty + attrition_qty`. `attrition_qty` uses the vendor's
   published rule when found, else `max(ceil(0.1 x base_qty), 5)` individual components per line,
   recorded as an assumption; `stock >= required` at the evidence timestamp. This replaces the
   old inconsistent "3x / min 50" and "5x" rules; both are withdrawn.
5. Timestamped evidence: `reports/parts_evidence_<stamp>.json` with per line: source URL or API
   endpoint, fetched-at, raw fields (stock, class, price, assemblable, package), sha256 of the
   raw response. A vendor outage / parse failure sets the line `UNKNOWN` (gate BLOCKED), never
   PASS.
6. Geometry and pin map: the footprint used on the board has pad count, pitch and pin-1 position
   verified against the part's datasheet drawing (record: datasheet URL, page, the values read,
   `verified_by`); the 3D model (or a conservative bounding box marked `envelope`) exists.
7. Extended count vs cap: the cap is a per-design intent value (`max_extended_lines`); the old
   system default of 6 is withdrawn. The board's estimated 10-14 Extended lines must be
   reconciled in its intent (either raise the cap with the fee accepted or reduce lines) before
   G2 can PASS - open decision U3 in the review file.

### 8.2 Per CPL line (G6)

Rotation/polarity/side per exact part and footprint: `fab_rules/rotations.json` entries are
keyed by `(supplier_pn, footprint_name)` and carry evidence (`source`: the fab preview screenshot path
or the vendor's part orientation image, `verified_at`, `verified_by`). A boolean alone is
rejected by the schema of that file. CPL Mid X/Mid Y equal the placed pose after the
`CONVENTIONS.md` 8 transform; Layer equals the assembly side; a bottom-side line on a
single-side design is FAIL.

### 8.3 BOM/CPL set comparison (G7)

Sets compared: schematic/netlist refdes, board footprints, BOM lines (expanded), CPL lines.
Explicit exclusions, each listed in the intent and echoed in the record: DNP (`dnp` attribute),
test pads (`TP*`, footprint type `unspecified`), mounting holes (`H*`), fiducials, logos,
net-ties, board-edge markers. After exclusions the four sets must be identical and quantities
must sum; any residue is FAIL with the residue listed.

### 8.4 Freshness

Research evidence: <= 30 days old is acceptable for S2/S3 work (result `PASS` but labelled
`research_fresh`). Release evidence for G11/RG-prefab: <= 3 days old, all lines re-fetched under
one stamp. Stale evidence = STALE, not FAIL and not PASS.

## 9. Electrical and geometry checks

### 9.1 G8 electrical budget runs BEFORE layout (S3 exit)

G8 is the design-specific electrical-budget gate (`pcbsys check G8`; `pcbsys/budget.py` is an extension point in
this release, see `CONVENTIONS.md` 3a). A checker reads a per-design calc sheet with datasheet citations and proves:
regulator start-up and load transients within the parts' stated limits, charge current within the declared cell's
rating, discharge within its continuous rating, an off-state leakage budget, connector current margin, thermal
derating and signal levels. Rules every such checker keeps: design limits come only from a cited limits file (a
quote found in the design intent), never from the budget; the budget is reproduced from its declared generator
(isolated, byte-identical) and key rows are recomputed from the budget's own inputs; a summed worst-case row is
closed-world (a contributor outside the sum, an unquantified one, or a negative credit blocks or fails); the built
variant must equal the budget's variant; waivers relax only a pure limit violation and only with the owner's own
quote found in the intent file that carries a resolved marker naming the row. A FAIL row fails the gate; a BLOCKED
row or an open `blocks=G8` intent item blocks it.

### 9.2 G9 critical routes (S5 exit)

Resolve intent roles (USB D+/D-, boost switching loop SW/L/Cout, charger BAT/TS, antenna feed
if present, LED data) to exact board net names. Route critical nets under explicit constraints
before general autorouting. Freerouting 2.4.1 `-inc` takes **net class** names (verified in its
`GlobalSettings`); pcbsys therefore puts exactly the critical nets in a dedicated KiCad net class
and proves from the exported DSN that the class lists exactly those nets. Critical copper must be
LOCKED before DSN export (KiCad writes it as `(type fix)`); unlocked critical copper fails the
pre-condition. Demonstrated by `pcbsys/route4l.py` (report
`system/calibration/*_constrained_route_4l.json`): 4 layers / 1.2 mm, GND and +3V3 inner planes
filled with ZONE_FILLER, an all-layer keepout rule area, USB-class pair pre-routed and locked;
DSN -> Freerouting `-inc USB` -> SES import preserved the critical copper, footprint poses and
keepout; the board was refilled (the fill is stale after routing), DRC'd with the 4-layer rules
(exercised), and exported to Gerbers with all 4 copper layers checked in the `.gbrjob`. Five
negatives (unlocked pair, tampered copper, no refill, malformed rules, dropped layers) fail at
the expected step. Finding: Freerouting necks default-class tracks down to 0.1874 mm inside
SOT-23 pin fields; nets that need full width must be pre-routed and locked like critical nets.
Read back critical copper before and after import, comparing net/layer/geometry signatures;
unexpected deletion or modification fails the round trip. G9 then measures USB coupling and
length match, converter loop geometry, antenna clearance and resistor placement against
datasheet-backed constraints. RG-layout explicitly reviews each critical circuit.

**Interface decisions** (for example a full-speed USB pair) are the design's, recorded in its intent: route such a
pair short, length-matched and coupled where the stackup allows; the G9 check is geometric (pair length difference
within the declared limit, total length within the declared maximum, no layer change on either net) and does not
check impedance.

**As implemented (G9 `g9 0.1.0`,, `pcbsys/layout_gates.py`).** The routed board is the design board
`03_layout/<D>.kicad_pcb` (the SES import is written into it; CONVENTIONS 1). G9 re-runs the G3 comparison against it
(source manifest vs SKiDL netlist, KiCad's netlist of the schematic root and the pcbnew manifest of the routed board,
pin for pin) and requires 0 unconnected items. Critical nets are declared by the design in `03_layout/critical_nets.json`
(`echoes.pcb.critical_nets/1`; an empty list needs a written reason; absent = BLOCKED). A `locked_route` group gets
route4l's protections on the real board: the declared KiCad net class, every track / via locked, widths equal to the
class width, no vias when declared, `max_length_mm` / `max_skew_mm` (the geometric USB check above), and critical
copper plus every footprint pose identical to `03_layout/route/<D>.placed.kicad_pcb`, the placed board the routing
started from (absent = BLOCKED). Converter-loop geometry, antenna clearance and resistor placement have no check yet:
a group of such a kind is BLOCKED, never passed.

### 9.3 G10 3D interference with complete participants

- The board STEP includes a model for every assembled part: a verified vendor STEP or a
  conservative bounding envelope built from `manufacturer_facts.body_mm` (marked `envelope` in
  the record). A part with neither => BLOCKED.
- The job (via the CAD session helper on the task-owned document, clean-slate rebuild first)
  imports the STEP as occurrence `05 PCB` (orange), lists every body found, matches
  `collision_participants` (a required participant missing => BLOCKED), then runs
  `analyzeInterference` between `05 PCB` and each participant, and `measureMinimumDistance`
  against the tolerance sums (`tolerances`) - clearance below the worst-case margin is FAIL even
  at zero nominal interference. Battery, cables, plugs (the USB plug sweep) and assembly access
  (Lid on/off path, screw driver access) are participants, not optional extras.
- Only demonstrably retired electronic mockups or nonphysical reference bodies may be
  excluded through a documented `ignore_bodies` list; record each body's identity and reason.
  Printed XIAO seats, ribs, bosses, walls and other physical solid features remain collision
  participants until an authorized CAD change actually removes them in a new verified build.
  A name containing "placeholder" or a proposed K-request does not make a physical feature
  absent. Report every exclusion and the CAD evidence supporting it.
- The Fusion guard applies to the explicitly task-owned document only (`<task-owned document>`,
  token in the session state file); the job never touches another document.
- Measurement calibration (impl contract 0.16) runs first: known overlapping cubes must report
  count 1 with the expected bbox; otherwise G10 is BLOCKED.

## 10. Stages, prerequisites and budgets

| Stage | Prerequisites (PASS with current gate-scoped inputs) | Actions | Exit | Attempts / wall |
| --- | --- | --- | --- | --- |
| S0 bootstrap + demo | setup authorized by the task | direct discovery/install/demo commands, pinned lock, fab capability re-read; wrap in driver later | G0 | 2 / 60 min |
| S1 intent + limits | tested exporter/schema runtime for G1; no full G0 prerequisite | build exporter, schema/semantic checks, limits diff, intent completeness beside S0 | G1, then RG-intent | 1 / 10 min |
| S2 preliminary parts | current research assumptions; G1 before finalizing mechanical claims | candidate facts/eligibility, provisional BOM and fee estimate; candidate status is not G2 | candidate report | 3 / 30 min |
| S3 circuit | G0, G1, RG-intent, preliminary candidate evidence | build circuit, independent connectivity proof, readable schematic, power budget; verify final built BOM and iterate parts choices | G2, G3, G8, then RG-schematic (the owner) | 5 / 45 min |
| S4 placement | G2, G3, G8, RG-schematic, current limits | placement, pour fill, geometry checks; dimensioned top/bottom and 3D review bundle | G4, then RG-placement (the owner) | 5 / 30 min |
| S5 routing | G4, RG-placement | constrain/pre-route critical nets, DSN export, autoroute other nets, SES import/readback, refill, DRC | G5, G9 | 3 / 60 min |
| S6 3D | G5, G9 and calibrated transforms | STEP export, guarded Fusion job, interference + distances | G10, then RG-layout (the owner) | 2 / 30 min |
| S7 assembly checks | G10, RG-layout and all relevant earlier gates current | CPL/BOM proofs; rerun any gate whose actual inputs changed | G6, G7 | 2 / 15 min |
| S8 package | G0..G10 and all pre-package reviews current; release-fresh evidence | stage candidate, exports and manifest; G11 validates before atomic publication | G11 | 1 / 15 min |
| S9 pre-fab review | G11 | notify the owner with the review summary; STOP | RG-prefab | - |

A stage is `done` (`pcbsys status`) only when its exit gates AND its prerequisites are PASS now; exits PASS with a
prerequisite not PASS reads "NOT done... waiting on" (round 3). An exit gate whose checker pcbsys has not
implemented (G6, G7, G10, G11) evaluates BLOCKED, and a design cannot define it in `gates.json`.

**Gate checkers as implemented (pcbsys 0.1.0,; inputs and rules: `CONVENTIONS.md` 3a).**

| Gate | Checker | State | What it does not prove (stated in its records) |
| --- | --- | --- | --- |
| G0 | `checks.check_g0` | implemented | - |
| G1 | `checks.check_g1` | implemented | - |
| G2 | `checks.check_g2`, `parts.py` | implemented | - |
| G3 | `checks.check_g3` | implemented (scopes `pre_board` / `full`) | - |
| G4 | `layout_gates.check_g4` (`g4 0.1.0`) |: netlist footprints placed once with their ids, outline / cutouts / keep-outs / hole keep-outs / overhang / sides / stackup / origin vs the limits, fill current, courtyard + silk 0, guarded pre-route DRC 0 errors, project DRC severities policed; board absent = BLOCKED (`pre_board`); V10 calibration, open K-requests and open intent items naming G4 = BLOCKED | anchors, height envelopes (G10), hole drill presence |
| G5 | `layout_gates.check_g5` (`g5 0.2.0`) | implemented: guarded DRC on the refilled copy of the routed board, 0 errors, 0 unconnected, fill current, project severities policed | schematic parity (G9 does it pin for pin) |
| G6, G7 | - | NOT implemented: BLOCKED | - |
| G8 | `checks.check_g8`, `budget.py` | implemented | residual risks 13a |
| G9 | `layout_gates.check_g9` (`g9 0.1.0`) |: routed board == source == SKiDL netlist == schematic pin for pin, 0 unconnected, `locked_route` critical groups (`03_layout/critical_nets.json`): class, locked, width, vias, length / skew, critical copper and poses == the pre-route board | switching-loop geometry, antenna clearance (such a declared group is BLOCKED), impedance (not required, 9.2) |
| G10, G11 | - | NOT implemented: BLOCKED | - |

These are operational stage budgets after their implementation exists, not limits on building
the whole system. Setup/implementation effort and human-review waiting are recorded separately;
waiting does not consume an active-work budget. Retries require new evidence or a documented
change; do not repeat unchanged failures. Budgets persist across resumes. Fusion jobs: expected
duration recorded; past 2x expected = stop signal. Separate workers own separate output paths;
one design writer owns circuit/layout mutations, and one setup worker owns global installers.

## 11. `run_state.json` (v3, excerpt; written by `pcbsys` 0.1.0)

```json
{
  "schema_version": "3.0.0", "design": "ExampleBoardPCB", "run_id": "20250930_101500",
  "lock": {"pid": 12345, "hostname": "...", "agent": "implementer", "started_at": "..."},
  "identity": {"limits_id": "v4_20250921_r7_ab12cd34ef56", "limits_sha256": "...", "intent_tree_sha256": "...", "circuit_tree_sha256": "...",
               "netlist_sha256": "...", "bom_sha256": "...", "pcb_sha256": "...", "placement_sha256": "...",
               "rules_sha256": "...", "checkers_tree_sha256": "...", "schemas_tree_sha256": "...", "route_constraints_sha256": "...",
               "models_tree_sha256": "...", "toolchain_lock_sha256": "...", "parts_evidence_sha256": "..."},
  "run_input_id": "hash of the identity object above; traceability only",
  "stage": "S5", "stage_status": "mutating", "mutation": {"step": "import_ses", "target": "03_layout/ExampleBoardPCB.kicad_pcb", "pre_sha256": "..."},
  "gates": {"G4": {"status": "PASS", "record": "pcb/ExampleBoardPCB/reports/gates/20250930_103000_G4/record.json",
                    "record_sha256": "...", "gate_input_id": "...",
                    "input_manifest": "pcb/ExampleBoardPCB/reports/gates/20250930_103000_G4/inputs.json", "reason": null},
            "G10": {"status": "BLOCKED", "record": ".../20250930_093000_G10/record.json", "record_sha256": "...", "gate_input_id": "...",
                    "reason": "measured_step_z_of_board_top_mm is null"}},
  "reviews": {"RG-intent": {"status": "PASS", "record": "pcb/ExampleBoardPCB/reports/..._review_RG-intent.json", "record_sha256": "..."},
              "RG-schematic": {"status": "PASS", "reviewer": "owner", "record": "...", "record_sha256": "..."},
              "RG-placement": {"status": "PASS", "reviewer": "owner", "record": "...", "record_sha256": "..."}},
  "previews": {"pcb/ExampleBoardPCB/reports/previews/20250922_rg_schematic":
                 {"record": "pcb/ExampleBoardPCB/reports/seals/..._seal_20250922_rg_schematic.json",
                  "record_sha256": "...", "seal_id": "...", "sealed_at": "..."}},
  "jobs": [{"kind": "freerouting", "pid": 4242, "cmd": "...", "started_at": "...", "expected_s": 600, "status": "running"}],
  "budgets": {"attempts": {"S3": 2, "S5": 1}, "wall_s": {"S5": 1310, "total": 5400}, "limits": {"total_s": 14400, "attempts_total": 40}},
  "blockers": [{"id": "BLK-003", "kind": "cad_request", "ref": "K3", "blocks_gates": ["G4"], "resolved": false}],
  "decisions": [{"id": "DEC-003", "stage": "S2", "text": "...", "default_used": true, "reversible": true}],
  "stop_reason": null
}
```

The `status` fields in `gates`/`reviews` are the values recorded when the record was written.
They are an index, not the truth: `pcbsys status` / `gates.evaluate` re-derive the current
status on every read. An absent entry (G5 above) is `NOT_RUN`; a record, evidence file or input
manifest that is missing or differs from its recorded hash is `NOT_RUN` (never PASS); a changed
declared input, checker, checker version, config or prerequisite record is `STALE`; a recorded
PASS whose prerequisite is not currently PASS is `STALE`. A review record carries
`reviewer`, `disposition`, `findings[]` and `reviewed_inputs[]` (`path`, `sha256`); an open
`must` finding maps PASS_WITH_NOTES to FAIL and a changed reviewed input makes it `STALE`.
Each gate directory `reports/gates/<stamp>_<G>/` holds `inputs.json` (the declared manifest whose
canonical hash is `gate_input_id`), `stdout.txt`, `stderr.txt`, checker evidence files and
`record.json` (command, exit code, evidence and output hashes); all are write-once. Checker exit
codes: 0 PASS, 3 BLOCKED, 4 STALE, other FAIL. `previews` indexes the preview seals (section 7): per preview
folder the seal record, its sha256, `seal_id` and `sealed_at`.

## 12. Roles, Fusion touch, stop rules, what always needs the owner

- Roles: a coordinator owns integration and writer assignments; independent setup, system,
  parts/research and review workers use disjoint output paths. An independent agent reviews
  evidence; the owner reviews the schematic, placement, routed layout and fabrication package.
  An agent's review never records the owner's approval on his behalf.
- Fusion: `CONVENTIONS.md` 10 (only health/result/exec; session helper; owned document;
  never close/save/delete; clean-slate rebuild; no messageBox; overdue = stop). Uncertain Fusion
  outcomes are never retried blindly (6.3).
- Stop the affected branch after an unchanged gate error set repeats three times, conflicting
  requirements need a decision, or an actual external action is needed. Continue independent
  work. Stop all shared mutations for uncertain process ownership or exhausted global budget
  (default 4 active hours / 40 execution attempts, excluding human-review waiting).
- Honor existing authorization for free tool setup and reversible PCB work without asking
  again. The owner handles actual OS elevation/sign-in when required, purchases, physical actions,
  unresolved product tradeoffs and the human review checkpoints. CAD code changes and any
  exception requiring hand assembly need explicit scope authorization; prepare the concrete
  request and impact first. Agents research/recommend battery and charging choices with evidence
  for review, but cannot fabricate approval or order hardware.
- **Delegated engineering decisions.** When the owner delegates engineering choices (part values, protection
  topology, current limits inside safe component ratings, thermal derating), the manager records each as decided
  under the owner's delegation (dated, with reason) in the change manifest / decision tables and in
  `07_approval/rationale.md` - never as the owner's quote and never as a waiver. Safe component operating limits are
  not waivable by preference. Product, cost and look choices, CAD K-requests, every waiver and owner ruling, and every
  RG approval stay the owner's.
- **Honesty rules.** Never invent an owner quote or decision. A waiver or ruling exists only in the owner's own words
  (`--quote`; from CONVENTIONS 4a revision 2 an owner record in `reports/decisions/` with a `response_ref` to the
  actual message and the exact quote, never a hand-kept file: `07_approval/rationale.md` holds no owner quote, and
  silence or a generic answer is no decision); a G8 FAIL never becomes a workflow PASS, the only softer label being
  the runner's `NEEDS_DECISION` for the verified owner-decision-only case (CONVENTIONS 5, never a gate status); a
  diagnostic preview is labelled `DIAGNOSTIC - NOT FOR APPROVAL` and never presented for a decision.
- **Per-revision change manifest and bounded ownership.** A revision worked by parallel agents is described in
  `<D>/00_intent/change_manifest_<rev>.json` (`echoes.pcb.change_manifest/1`):
  base preview, decisions with `by`, changes with owner + file + exact values, an `ownership` map (`spec`,
  `mechanical`, `source`, `runner_only`, `frozen_now`), affected variants and expected checks. A worker edits
  only files in its own set; `runner_only` files are written only by the build/runner step; `frozen_now` by
  nobody; an edit needed outside the set goes back to the manager, never around it.
- **Run length.** Short checkpointed runs (one step, a manager checkpoint between) rather than hour-long briefs.

### 12a. DRC rules-loaded guard and path safety

- kicad-cli 9.0.8 silently ignores a malformed `.kicad_dru` (false DRC PASS). Every pcbsys DRC
  (`rules_check.guarded_drc`: G4, G5, flow F9/R5, route4l C9) parse-checks the file, requires a byte
  copy next to the board, and runs a canary DRC on a scratch copy with a 1.0 mm track on net
  PCBSYS_CANARY; only the `pcbsys canary sentinel` rule (max 0.5 mm) can flag it, so its absence
  means "rules not loaded" -> FAIL. The profile calibration runs one fixture per rule class with
  and without the file.
- The owner's standing rule: nothing may be written under `C:\c`. pcbsys refuses any tool path that is
  not an absolute Windows path, that lies under `C:\c`, or (for repo-local tools and uv dirs) that
  is outside `REPO\pcb\.tools`; G0 FAILs on such a path in the configuration or the lock.
- Portable tools: pcbsys resolves paths from `pcb/.tools/paths.json` when it was written for
  this repo location, else from the lock's `portable_paths` (${REPO}, ${LOCALAPPDATA},...). It never
  compares the lock's machine-specific `tools.*.path`; it compares sha256 and the KiCad commit, and
  checks the seeded headless lib tables point at this repo. A relocated checkout passes G0 (tested).
- Every kicad-cli / pcbnew-python process runs with `KICAD_CONFIG_HOME=REPO\pcb\.tools\kicad_config`
  and `ECHOES_FAB_3D` (`hooks.kicad_env`); the owner's GUI config under %APPDATA%\kicad is never used
  (tested by mtime). The pcbsys venv (`.tools\venvs\pcbsys`) is the gate driver; records name it. The S0 demo,
  the test-board build and the multi-unit fixture set both variables themselves; a direct kicad-cli / KiCad-python
  call sets them in its own shell (`setup/INTERFACE.md`).
- Deep locations (a repo or test sandbox whose paths exceed 260 characters): Windows `CreateProcess` still
  limits the program path and the working directory to MAX_PATH. `hooks.tool` returns the 8.3 short form (or
  the real path behind a junction) of a tool path that is too long, and `hooks.launch_cwd` does the same for a
  working directory (the G8 generator runs in its evidence dir); no short form -> ToolMissing (BLOCKED), never
  a skipped step. git runs with `core.longpaths=true`, and the limits exporter treats any git stderr or
  unparseable `git status --porcelain` output as an error (git reports unreadable long paths as a warning with
  exit 0, which used to read as a clean tree). Index flags that make git status skip a dependency's worktree
  (skip-worktree, incl. sparse checkout; assume-unchanged) are an error too (round 3: a modified dependency read
  clean with them), and git runs with `core.fsmonitor=false`. The pcbsys suite is run with the default temp dir
  and a long `--basetemp` (331 passed at 205 characters; at 218 characters git's own "Filename too
  long" in fixture `git init` calls fails 9 tests - a test-environment limit, the suite has no length guard).
- fab part libraries: `pcbsys lib-import` (easyeda2kicad in the circuit venv) writes the shared
  `system/libs/fab/echoes_fab.*` library, rewrites 3D references to `${ECHOES_FAB_3D}/<name>.step`,
  and checks pads against cited datasheet land patterns or the KiCad stock footprint, the symbol
  pins, and the STEP model placement. Only VERIFIED parts may be used; see `libs/fab/manifest.json`.

## 13. Reporting, git, secrets

Reports in `<design>/reports/` (dated md + json records) and, where the project keeps a
report log, a pointer report there. Commits only on the owner's word. `06_exports/` and `run_state.json`
tracked; caches ignored. Authentication requirements are a G0 finding (SKiDL/KiCad need none;
atopile was rejected before auth could be evaluated). Never commit credentials, tokens or account response dumps. If a
service requires sign-in, identify the exact action and preserve independent local progress;
do not silently migrate the design to a hosted service. the fab availability can use public
evidence where sufficient; inaccessible or unverified eligibility remains UNKNOWN/BLOCKED.

## 13a. Threat model and residual risks (pcbsys, round 4, manager's statement)

**What pcbsys defends against:** accidental errors, stale or missing evidence, silent skips and careless agents
(an agent that edits the wrong file, forgets to re-run a gate, seals late, words an unknown so that a checker
misses it, or reports a PASS it did not earn). Every such case must end NOT_RUN / STALE / BLOCKED / FAIL, never a
PASS, and is covered by a negative test.

**What it does NOT defend against:** deliberate tampering by someone with repo write access with the pcbsys code
itself, the Python runtime or the KiCad binaries (a doctored checker that prints PASS, a patched interpreter or
DLL, a rewritten record together with its index). That is covered by human review of the changes and by git
history, not by pcbsys. pcbsys still makes such tampering visible where it is cheap: the whole running package
is fingerprinted into every gate (a doctored-then-restored file stales every gate), records are write-once and
hash-indexed, the pinned kicad-cli / KiCad python binaries are hashed into G3.

### Residual risks (stated, not closed)

- **Limit quote semantics.** G8 checks that a limit's quote states the value, one quantity of its unit family and
  the subject words, in a design intent file; it cannot prove the sentence MEANS that limit (a quote lifted from
  another row of the same table, e.g. a power-state table's "off | ~185 uA", can satisfy the rules). Limits are
  reviewed by humans at the RG reviews (RG-intent, RG-schematic: `g8_limits.json` is a bound design input).
- **KiCad DLLs and the Python runtime.** G3 hashes the kicad-cli / KiCad python executables, not the DLLs or the
  bundled Python they load; pcbsys hashes its own package, not the interpreters (pcbsys venv, circuit venv,
  KiCad's CPython) or site-packages. The lock and G0 pin versions and executable hashes; the rest is the
  tampering class above.
- **Moved or deleted seal records.** A seal record deleted, or moved out of the design folder, together with its
  run_state entry leaves nothing to find; the folder reads as never sealed. Anchors: the seal_id / sealed_at shown
  with the preview and printed by `review record`, and git history of `reports/seals/` (section 7).
- **Legacy seals.** A seal written by `preview seal --after-creation` or before round 4 binds undeclared gate
  inputs as of sealing, not rendering (the window `preview create` closes); `review record` prints the mode. The
  r6_3 preview is such a seal (declares 42 sources; rendered from inputs_identity `generated` 09:38, sealed 09:46).
- **The render command and the generator are design/agent code.** `preview create` proves nothing moved while
  the render ran and binds what it wrote; it does not prove the render shows everything it should. The G8
  generator is reproduced byte for byte and isolated from its folder, cwd and PYTHONPATH, but it can still read
  files by explicit path (every file next to it is fingerprinted; other paths are the generator's own logic,
  reviewed at RG-schematic).
- **A summed row pcbsys does not know.** The closed-world rule covers the rows G8 recomputes as sums
  (`budget.SUMMED_ROWS`: R09, R14). A new summed requirement needs its own row and SUMMED_ROWS entry; until then
  it is not checked at all (visible: no row).
- **Operator honesty at reviews.** pcbsys records who the operator says decided (`--by owner`, `--quote`); it does
  not authenticate the reviewer.
- **Edit-and-revert during a render (`preview create`).** pcbsys compares CONTENT snapshots of every gate input
  and design file taken before and after the render. A file edited and then restored byte for byte while the
  render runs yields equal snapshots, so the preview can show content that neither snapshot holds. Anchors: the
  render's own `evidence/inputs_identity.json` hashes (taken when it read each source) and the review itself. Not
  closable without file-system journaling.
- **Checker isolation (closed, what remains).** Gate checkers ran as `python -m pcbsys` with cwd and
  PYTHONPATH at the engine root, so a stray module beside the package (e.g. a `json.py` in `system/`) shadowed
  the standard library unfingerprinted. They now run as `<pcbsys python> -I -B -X utf8 system/pcbsys/boot.py
  check...` with cwd = a fresh temp dir and no PYTHONPATH; boot.py loads the package by its own location (negative
  tests: `test_builtin_checkers_run_isolated_through_boot`, `test_boot_ignores_stray_modules_that_dash_m_imports`).
  Remaining: site-packages of the pcbsys venv are importable (the tampering class above); `-m pcbsys` stays for
  pytest / development and is not isolated.
- **R14 nested closed world and prose (closed, what remains).** `usb_r6.thermal_worst_W` is an allowed
  R14 field that G8 read only partly, and prose was not scanned, so a drain could hide in a nested key or in words.
  Now (`budget.NESTED`, `PROSE`, `PROSE_CURRENT_OK`): the nested map holds only the keys G8 reads, `note` and
  numeric `<name>_W[_<qualifier>]` breakdown keys without a current unit; any other key is `outside` (BLOCK unless
  The owner rules it as `thermal_worst_W.<key>`); a current quantity in `justification` / `note` other than the cited
  500 mA (the R14 limit) and 100 mA (USB 2.0 unconfigured) is a `wording` finding (BLOCK). Remaining: what the
  prose MEANS beyond current quantities is reviewed by people (the budget is a bound RG-schematic input); a current
  written without a number ("a few milliamps") is caught only by the UNQUANTIFIED words.
- **Preview native copies.** `preview create --native <project dir>` bundles the used non-stock libraries and 3D
  models into `native/` (static self-containment check = authority, plus a headless ERC of a scratch copy with zero
  library issues). Stock KiCad libraries stay referenced by nickname and resolve through the viewer's own KiCad 9
  install; a viewer with a non-default global library table can still see stock-library warnings. Opening a sealed
  native copy in the GUI rewrites it and breaks the seal: open `pcbsys preview checkout` copies only. Native copies
  made before (20250922_rg_schematic, 20250923_rg_schematic_r6_3) are not self-contained and stay as
  history.

## 14. Risks and open decisions

Standing risks: SKiDL / kicad-sch-api surface drift and the known kicad-sch-api 90/270-degree pin-position bug (pin
versions, keep the writer's own tests); KiCad API drift (lock + assert); stock volatility (freshness windows); RF and
physical fit are PENDING_PHYSICAL; a CAD application importing a STEP can wedge (G10 simply stays not-PASS).
