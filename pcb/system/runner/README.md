# pcbrun: a thin, resumable runner over pcbsys

`pcbrun.py` wraps the commands that already exist (`circuit.py`, `schematic.py`, `pcbsys status / gate show / gate run
/ parts-snapshot / preview create / preview verify`, `kicad-cli`). For each one it keeps the real exit code, the raw
reports, stage records bound to sha256 hashes, and a way to resume. It re-implements no check and never edits
`system/pcbsys/**`. `render_bundle.py` (the preview render command)
lives in this folder too. Stage 90 and render_bundle produce the approval pack of CONVENTIONS 4a (see below).

```powershell
$PCB = "<REPO>\pcb"
$py = "$PCB\.tools\venvs\pcbsys\Scripts\python.exe"
& $py -I -B -X utf8 "$PCB\system\runner\pcbrun.py" state --design ExampleBoardPCB [--manifest 00_intent/change_manifest_<rev>.json]
& $py -I -B -X utf8 "$PCB\system\runner\pcbrun.py" iterate --design D [--views 01_usb_input,3] [--in-place]
& $py -I -B -X utf8 "$PCB\system\runner\pcbrun.py" verify --design D [--manifest M] [--with-g2] [--audit] [--gates G1,G3,G8] [--jobs 4] [--r14-expect J] [--resume RUN_DIR]
& $py -I -B -X utf8 "$PCB\system\runner\pcbrun.py" preview --design D --kind diagnostic|owner_decision|release [--name N] [--verify-run RUN_DIR] [--dry-run]
& $py -I -B -X utf8 "$PCB\system\runner\pcbrun.py" decide <sheet_ack|exception_accept|stage_approval|fab_authorization|withdrawal> --design D...
& $py -I -B -X utf8 "$PCB\system\runner\pcbrun.py" approvals status|verify --design D [...]
& $py -I -B -X utf8 "$PCB\system\runner\pcbrun.py" report --design D
```

`report` regenerates `<D>/08_review_gate/dashboard.html`, the owner's catch-up page (see "dashboard.html" below). It exits 0 on the `REVIEW_OK`
line, 1 when the generator fails, and 3 when the runner lock is held.

`decide` and `approvals` are the owner records of CONVENTIONS 4a. pcbrun hands them to `approvals.py`, which can
also run on its own (`approvals.py decide|status|verify`). Its usage, record kinds, validator and derivation are in
[`APPROVALS.md`](APPROVALS.md).

`lines.py` validates the circuit line catalogue `<D>/08_review_gate/lines.json` (CONVENTIONS 4a.10; stage `75_lines`
below). It runs on its own too, read-only, stdlib only (pcbsys or circuit venv):

```powershell
& $py -I -B -X utf8 "$PCB\system\runner\lines.py" --design D [--netlist <path>] [--lines <path>] [--pin-names <net>] [--json]
```

One stdout line `LINES_PASS {counts}` (exit 0) or `LINES_FAIL {counts}` (exit 1); `--json` prints the full result
first. Relative paths are taken against the design folder; the defaults are `02_circuit/build/<NAME>.net` and
`08_review_gate/lines.json`.

A relative `--manifest` path is resolved against the design folder. `--cmd-timeout S` overrides every command
timeout. Defaults: circuit 900 s, schematic 1800 s, gate 1800 s, preview 3600 s.

## Exit codes

| code | meaning |
|---|---|
| 0 | PASS, UNVERIFIED (iterate), state captured, or preview dry run OK |
| 1 | FAIL (any stage FAIL) or a runner error (`PCBRUN ERROR:` on stderr) |
| 2 | usage error (argparse) |
| 3 | REFUSED: runner lock held, active writer process, KiCad `*.lck` on the project to be written, pcbsys `run_state.lock` (verify / preview), a failed process probe, or a preview whose verify run is stale or not PASS (an owner_decision / release preview also needs `75_lines` PASS) |
| 4 | NEEDS_DECISION: only through the R14 rule in `70_g8_classify` |

The last stdout line is always `PCBRUN:{"status", "exit_code", "run_dir"}`.

`decide` / `approvals` (approvals.py) use their own codes:

| code | meaning |
|---|---|
| 0 | written; dry run passed; status derived; every record valid |
| 1 | refused, nothing written (`PCBRUN ERROR:`); `approvals verify`: an invalid record exists |
| 2 | usage |
| 3 | the runner lock is held |
| 4 | `decide stage_approval`: `pcbsys review record` would be STALE at birth (mirrored; nothing written) |

Their last line also carries `record` / `records`.

## Run directory

`pcb/system/flow_runs/pcbrun/<design>/<YYYYMMDD_HHMMSS>_<action>[_n]/` (git-ignored). Contents:

- `run.json`: one entry per invocation, with argv, pid, pcbrun sha256, python / kicad-cli / circuit-python versions, and lock notes.
- `stages/NN_<stage>.json`: `{stage, status, started_at, finished_at, duration_s, inputs, outputs, commands, facts,
  errors, reused_from}`. Written atomically when the stage ends, including on FAIL or exception.
- `logs/<stage>/<key>.{stdout,stderr}.txt`: the literal output of every command.
- `raw/`: `sch_report.json`, `gates/<G>/{show,run,show_after,record,inputs,g8_budget_check}.json`, `pcbsys_status.txt`, `probe.json`.
- `work/`: the scratch working directory of every subprocess (SKiDL drops files into its cwd), plus `regen/` for the audit.
- `views/` (iterate only): the requested sheet SVGs and `UNVERIFIED.txt`.
- `summary.json`: overall status, per-stage status and duration, `not_run`, and `blockers` with an owner for each.

Paths inside records are relative to `pcb/` and use forward slashes.

Hashed paths (inputs and outputs of a stage):

- Source inputs: `00_intent/*`, `01_limits/*`, `02_circuit/src/*`, `02_circuit/lib/**` and `04_checks/*`.
- Generated project: `02_circuit/*.kicad_sch`, `*.kicad_pro` and `sheets/*`.
- Build outputs: the `.net`, `source_manifest.json`, the BOM CSVs and `build_info.json`.
- Schematic outputs: the files under `build/sch`.

**Resume** (`--resume RUN_DIR`) reuses a stage only when both of these hold:

- Its record is PASS, UNVERIFIED or SKIPPED_CURRENT.
- Every recorded input and output file still has the same sha256. A missing file counts as a mismatch.
- No file listed in `facts.absent_inputs` has appeared. Stage 90 uses this for the hand-kept files.

When a stage reruns, every stage after it reruns as well. A reused stage is recorded as `RESUMED`, and
`reused_status` keeps the status it was reused with.

**Lock**: pcbrun takes an exclusive lock per design, by atomically creating `flow_runs/pcbrun/<design>/.active/` with
`owner.json` inside. If the owning pid is gone, the lock is reclaimed and a note is recorded. `state` and
`preview --dry-run` only read the lock and never take it. The process probe runs `Get-CimInstance Win32_Process` and
matches:

- kicad / eeschema / pcbnew processes whose command line names the design;
- python processes running `circuit.py`, `schematic.py`, `pcbrun.py`, `render_bundle.py` or pcbsys for the design.

The probe skips pcbrun's own process and its ancestors.

## verify stages

| stage | what | PASS needs |
|---|---|---|
| 10_circuit_default | circuit venv `circuit.py`, no args | exit 0, last `CIRCUIT_OK` json with `errors == []`, build = `02_circuit/build`, `.net`, `source_manifest.json` and `_bom_full.csv` written by this run |
| 20_variants | one override per variant, enumerated with `ast` (see below); bounded parallelism (`--jobs`), every variant queued | the same test for every variant; each `source_manifest.json` readable |
| 30_line_counts | recounts assembled SUPPLIER_PN lines from each `_bom_full.csv` (Assembled true, unique SUPPLIER_PN, Class `base` = Basic) | equal to the CIRCUIT_OK json, `SPEC_LINE_COUNTS` (ast), manifest `expected_checks.circuit_<v>.supplier_pn_lines` and the section-4 statements of the CURRENT spec, the newest `00_intent/circuit_spec_r*.md` by revision (`current_spec_md`, facts `spec_md`; was hard-wired to r6; `spec_md_counts: unparsed` is not a failure) |
| 40_schematic | circuit venv `schematic.py` (check mode) | exit 0, `build/sch/sch_report.json` rewritten by this stage (hash or mtime changed), `checks.pass is True`, `connectivity_default_build` present and passing; facts: erc, sheets, `sheet_count` (root + sub-sheets), title `(rev "...")` |
| 50_expected | only with `--manifest`: `circuit_<v>.{<Ref>: [value, supplier_pn], supplier_pn_lines, absent_supplier_pn}`, `schematic.{sheets, checks_pass, erc_violations, title_revision}`, `sheet_text_absent` | every check equal; unknown keys (such as the prose `gates`) are listed under `unchecked`, never passed |
| 60_gates | `gate show` first; a record with `gate_input_id == current_gate_input_id` is reused whatever its status (PASS = SKIPPED_CURRENT, else `CURRENT_<status>`; a failing gate is not re-run for unchanged inputs: that only wrote an identical record under a new id and made the approval pack, which cites the G8 record id, stale on every resume); otherwise `gate run` (G2 is preceded by `parts-snapshot` when its reason mentions missing inputs) | every gate except G8 at PASS. The G8 verdict belongs to stage 70. Gate statuses are copied unchanged |
| 70_g8_classify | the R14 rule | G8 PASS gives PASS. A non-PASS G8 gives NEEDS_DECISION only when every listed condition holds, and FAIL otherwise; G8 itself stays FAIL |
| 75_lines | `lines.py` checks `<D>/08_review_gate/lines.json` (schema `echoes.pcb.lines/1`) against the default build netlist `02_circuit/build/<NAME>.net` (see "Line catalogue" below). Inputs hashed: the netlist, lines.json, lines.py; a missing lines.json is listed in `facts.absent_inputs`. Output `raw/lines_check.json`; facts: status, reason, `parts` / `nets` (covered/total), counts, the uncovered / bad-hop / bad-tap / unknown lists (capped), the `LINES_` marker; `summary.json` `lines` holds the verdict | `LINES_PASS`: every part and every net on a line, no finding, `netlist.sha256` current. Anything else (missing file, stale binding, any finding) FAILs the stage and the run (exit 1); the first error is the plain reason `N parts / M nets without an explained line[;...]`. Not a hard stop: 80 and 90 still run |
| 80_audit | regeneration proof (`schematic.py --out work/regen --no-check`, root and sheets byte-compared); KiCad ERC at default severities on a scratch copy (rule severities stripped: disclosure); native dry run = `not_available` | runs only with `--audit` or when the hash of schematic.py + sch_hier.py + erc_policy.py + the.kicad_pro `erc` section + toolchain.lock.json differs from `flow_runs/pcbrun/<design>/audit_last.json`; otherwise SKIPPED with the reason |
| 90_approval_pack | writes the GENERATED, approvable part of the approval pack `<D>/07_approval/` (CONVENTIONS 4a.4): `limits.json` + `limits.md` from gate evidence (see below), and `safety.md` from the hand-kept `safety.json` (`approvals.safety_md`) when that file exists. Runs whenever 40 passed, also when gates FAIL, so the pack shows the failing limits | files written; a `safety.json` that fails `approvals.safety_problems` (schema `echoes.pcb.safety` 1.x) FAILs the stage and writes no `safety.md`. Inputs hashed: this run's raw G8 record / inputs / g8_budget_check, `04_checks/g8_limits.json`, `01_limits/current.json`, `pcbsys/budget.py`, `runner/approvals.py`, and the hand-kept files that exist (`safety.json`, `rationale.md`; the interim hand-kept `safety.md` while there is no `safety.json`). Outputs hashed: the written files |

Hard stops: when 10 or 40 fails, the stages after it are listed in `not_run` (90 included: no pack without a
passing schematic).

The overall status is FAIL when any stage is FAIL. Otherwise it is NEEDS_DECISION when stage 70 says so. Otherwise it
is PASS.

Variant enumeration covers two kinds of override:

- `pack=<key>` for every `PACK_TABLE` key other than `PACK_DEFAULT`.
- `<key>=<value>` for every `OPTIONS` key and every value in `_VALID[key]` other than the default. Booleans are written `true` / `false`.

**R14 rule (70)**. Every condition below is recorded with its value, and the rows that break the rule are named.
Non-PASS rows whose text cites a decision that the manifest lists as open are annotated "owner decision".

- The G8 record status is `FAIL` and its exit code is non-zero.
- `missing_inputs` and `missing_checker` are both empty.
- Exactly one row has a status other than PASS: `R14_usb_input_mA`, with status FAIL and `limit_violation` true.
- `|recomputed - stated| <= 0.05`, and both values are > 500.0 and <= 510.0.
- The limit is `<= 500.0`.
- The operands are `ilim500_max_mA` 498.0 and `vbus_domain_mA` 3.087 ± 0.01. Either can be overridden by
  `--r14-expect` or by the manifest `r14_expect`.
- `unquantified_in_sum` is empty.
- The `reproduce` and `circuit_binding` rows are PASS.
- `intent_errors` is empty.
- No waiver note contains "invalid".
- The ids in `open_intent_items_blocking_G8` are a subset of `{D14b}`.

## Approval pack (stage 90)

The pack is **not an approval** and holds no approval or decision status. Live status never sits inside
reviewable content: records live outside the snapshot, and the per-sheet status is
derived at render time (see render_bundle below).

Stage 90 writes `limits.json` and `limits.md`. It writes `safety.md` only when `safety.json` exists, and only
generated from it. It never creates or edits the hand-kept files:

- `safety.json`: the canonical safety register, data only;
- `rationale.md`: the reasoning, which replaces `waivers.md`;
- the interim `safety.md`, while no `safety.json` exists.

It leaves any other file in `07_approval/` alone.

A hand-kept file that exists is hashed as an input. A missing one is listed in the stage facts (`hand_kept_missing`),
in the limits.md header and in `summary.json` `approval_pack`. The state of `safety.md` is recorded in the facts and
the header: generated, interim hand-kept, or missing.

Every generated file starts with the banner `generated by pcbrun - do not hand-edit` (the first md line, the JSON key
`_generated`). The output is deterministic: no timestamps and no run dir. Paths are repo-relative (`pcb/...`).

`limits.json` / `limits.md`:

- **G8 rows**: every row of this run's G8 evidence (`raw/gates/G8/g8_budget_check.json`), with the requirement,
  the limit (unchanged, plus the parsed op, value and unit), stated, recomputed, the margin (limit - stated for
  `<=` / `<`, stated - limit for `>=`, the smaller end distance for `within [a, b]`; negative = violated), the row
  status unchanged, the source (`quote` + `path` of the joined `g8_limits.json` entries), and the G8 gate status
  and record path from stage 60 on every row. A G8 that did not run in this run is `NOT_RUN` on every row, never
  the last PASS.
- **Join**: a row's limit keys are the `g8_limits.json` keys named in its own fields (`rating_key`,
  `capacity_key`), plus the constant keys that its function in `pcbsys/budget.py` `rows_for` passes to `_lim`,
  read with `ast` and never imported. A row with no key carries `source_note` (the checker's own rule or a
  budget-derived bound). A limits file changed since the G8 record read it, or a budget.py different from the one
  the record ran, is listed as a problem.
- **Limits-file entries**: every `g8_limits.json` entry with its quote, path, owner and the rows that use it.
- **CAD limits**: `01_limits/current.json` `cad_constraints`, one row per item of board, outline, cutouts
  (battery envelope), holes, keepouts, height_envelopes, overhang_allowances, anchors (connector datums),
  clearances and tolerances. Polygons are summarised as points, bbox and sha256. Rows carry the `limits_id` and
  the G1 status. Other sections are listed as `not_tabulated`.

## iterate / preview

- `iterate` runs the presentation loop. It calls `schematic.py --out <run>/iterate_project --no-check`, so the design
  is only read, then exports SVGs with kicad-cli and copies only the requested views to `views/NN_<stem>.svg`. The
  status is UNVERIFIED and `views/UNVERIFIED.txt` says "presentation-only, --no-check, not a checkpoint".
  `--in-place` writes the design project instead. It is still `--no-check` and still UNVERIFIED, and it is refused
  while a KiCad lock exists.
- `preview` needs a current verify run.
  - Stages 10 and 40 must be PASS, and every file they recorded must still have the latest hash the run recorded for
    it. A file a later stage regenerates, such as `lib/<D>_local.kicad_sym`, compares with its last recorded hash.
  - A release preview also needs 60 to have run G2, G3 and G8. Their statuses are shown but do not have to be PASS.
  - Line catalogue (`pcbrun.lines_stage_problems`): an owner_decision or release preview needs `75_lines` PASS in the
    verify run (a run without the stage does not qualify). For every kind, a `75_lines` input changed since the run
    (the netlist, lines.json or lines.py re-hashed, or a lines.json that was absent now exists) refuses: re-verify
    (`--resume` reruns 75 onward; 10..70 are reused). A diagnostic preview goes ahead with 75 FAIL; the facts record
    `lines.stage_status` with `required: false`, and the render lists the FAIL under Open issues.
- `--kind` sets the sealed `purpose` (`evidence/bundle.json` and the index banner): `diagnostic` -> `diagnostic`,
  `owner_decision` -> `owner_decision`, `release` -> `stage_approval`. The default names are
  `<YYYYMMDD>_diag_schematic_<rev>`, `<YYYYMMDD>_decision_schematic_<rev>` and `<YYYYMMDD>_rg_schematic_<rev>`.
- The preview runs `pcbsys preview create --design D --name N --native 02_circuit -- <circuit_py> -B
  render_bundle.py --design D --kind K --verify-run RUN --derived-dir <preview run>/derived [--manifest M]
  [--base B] {out}`, then `pcbsys preview verify`.
  - `--manifest` is the verify run's own `--manifest`, taken from `run.json` invocations. It must be unchanged since
    the run hashed it.
  - `--base` is that manifest's `base.preview`. A `base.preview` that is not a folder refuses the preview.
  - When the verify run had no manifest, neither is passed and `manifest_note` says so. render_bundle states it in
    index.md and CONTEXT.md.
- The preview records the seal record, `seal_id`, `bundle_id`, the sealed `purpose` (which must match `--kind`),
  `manifest` / `base_preview` and `derived/sheet_status.json`. `--dry-run` prints the argv after checking the
  preconditions.

## render_bundle.py: purpose, approval pack, sheet status, open issues

`--kind diagnostic|owner_decision|release` sets the sealed `purpose` in `evidence/bundle.json`
(`diagnostic` | `owner_decision` | `stage_approval`), shown in index.md and CONTEXT.md. The banners:

- diagnostic keeps `DIAGNOSTIC PREVIEW - NOT FOR APPROVAL...` on top and under every page image;
- owner_decision puts `OWNER DECISION REQUEST - answers only the listed questions; technical gate statuses
  unchanged` on top. The questions are the open owner decisions under Open issues;
- release (stage_approval) has no banner and reads "presented, not reviewed".

For every kind, render_bundle copies `<D>/07_approval/`, whatever exists, byte for byte into `{out}/approval/`.
The copies are content outputs (they count toward `bundle_id`), and their sources are declared in
`evidence/inputs_identity.json`. The render is refused when:

- a pack file that stage 90 hashed has changed since the verify run;
- a pack file (generated or hand-kept) has appeared since stage 90 ran, so the pack no longer describes the design
  (re-verify).

**Recheck of the verify run (every kind).** Before and after rendering, render_bundle re-hashes every design file
any stage recorded, and refuses when a file a stage listed in `facts.absent_inputs` exists now. Only pcbsys state,
sealed previews, seals and checkouts are skipped (`RECHECK_SKIP`). `08_review_gate/` is deliberately not skipped: its `lines.json` is a `75_lines` input, so a catalogue edited or created after the verify run
refuses every kind, diagnostic included, until a re-verify. The line verdict in `evidence/verify_summary.json` thus
always describes the lines.json on disk. dashboard.html and annotations.json are in no verify record, so editing them
never refuses. The catalogue is never copied into a preview and is no part of a sheet's identity.

**Sheet identity.** render_bundle writes `evidence/sheet_identity.json` (`approvals.sheet_identity`, CONVENTIONS
4a.3). It is a content output, so it counts toward `bundle_id`, and it holds each sheet's `.kicad_sch` sha256, its
dependency fingerprint and the PNG that was shown. An answerable purpose (owner_decision, release) that cannot compute
it is refused. A diagnostic render goes ahead without it and says why (`bundle.json` `sheet_identity`).

Sheets are named everywhere in the index by **title + file stem**, e.g. `Charger (02_charger)`, never by a bare
number. The page number is the PDF page only.

`index.md` gets these additions:

- **Change manifest / base preview**, in the header. Where the manifest came from (`--manifest`, or the verify run's
  `--manifest`), or explicitly "none: the verify run... ran without --manifest". `bundle.json` holds
  `change_manifest`, `change_manifest_source` and `base_preview`.
- **Approval pack**: a link to every file. It names the generated files (`limits.*`, `safety.md`) and the hand-kept
  files (`safety.json`, `rationale.md`) that are missing, and says whether the verify run's stage 90 wrote the
  generated ones. `bundle.json` `approval_pack` holds the same.
- **Sheet status (derived status at render time, not approvable content)**: computed while rendering from the owner
  records (`approvals.render_derived`) and informational only. One row per sheet: title + stem, page, the
  `.kicad_sch` sha256, the rendered PNG sha256 (12 hex digits), the derived status and what changed.
  - The statuses are `acknowledged`, `changed (direct)`, `changed (dependency:...)`, `new`, `removed` and
    `removed (acknowledged)`, with details. A record that stands on its write-time snapshot says so.
  - A withdrawn revision-1 file `reports/*_sheet_approvals_*.json` makes every row `unknown:...`, never guessed.
    Without a sheet identity (diagnostic) the rows read `unknown: no sheet identity (...)`.
  - "What changed" compares against the base preview's declared `.kicad_sch` sha256, and also its rendered PNG
    sha256 where the base `evidence/bundle.json` lists pages. Sheets that only the base declares follow as
    `removed since base` rows.
  - The same rows go to `--derived-dir/sheet_status.json` (pcbrun: `<preview run>/derived/`), the only file
    render_bundle writes outside `{out}`. They never go to `bundle.json`, `07_approval/` or anywhere else in the
    design tree.
- **Derived review-index sections**, for owner_decision and release only (`approvals.review_index_sections`):
  - changes since the last acknowledged state;
  - the affected sheets and why;
  - open owner issues: safety items, must findings, stale exceptions, pack defects and invalid records;
  - the questions, each `Q<n>:... -> <record kind> --sheet <stem>, scope..., against this preview`.
- **Open issues**: each distinct problem appears once, grouped.
  - Gates: the non-PASS ones, status and reason unchanged.
  - G8 rows that are not PASS: stated vs limit, recomputed, owner-decision ids from 70.
  - Open owner decisions: the manifest's open decisions, then EVERY open intent item G1 counts
    (`pcbsys.intent_check` over the verified `00_intent/*.md`, with or without `blocks=`), then the items a gate
    names that neither lists. Each id appears once, with the lists that name it. A line under the list gives the
    count and the ids of the open intent items.
  - Other stages. 60 drops its `gate X status` lines, and 70 shows only its R14-rule verdict.
  - Summary blockers that name no stage or gate.

  The DIAGNOSTIC banner is unchanged.

## Line catalogue (lines.py, stage 75_lines)every circuit LINE determined and explained, every part on at least one line. A line
is a functional path through series parts (ESP32 pin -> resistor -> button -> GND is one line); parts hanging on it
(decoupling caps, pull-ups, TVS, test pads) are its taps. The contract is CONVENTIONS 4a.10; `lines.py` checks it and
never changes it. What exists:

- `lines.py`: KiCad netlist reader (the SKiDL export or `kicad-cli sch export netlist`; DNP and test points
  recognised), the validator `check(netlist, lines_path, design, pin_names)`, the CLI above, and `page_model` for
  the review page. Findings: schema / design / revision / netlist binding; group ids from the fixed list (usb,
  battery, switch, rails, led, sense, mcu, nav, test, ground) and each line's group declared; ids `^[A-Z][0-9]{2,3}$`,
  unique; kind; fitted (`always` | `variant:<name>` | `not fitted`); word limits (title 8, what 20, why 30, numbers
  15, tap role 10); the path grammar (REF.PIN with the netlist pin NUMBER, or NET; every REF.PIN next to a NET has
  that pin on that net; two consecutive REF.PIN of one part = a series pass-through, the same pin twice is not; no
  two NETs adjacent; no two parts adjacent without the net between; a single-NET path only for kind ground; every
  path names a net); taps (the part has a pin on the tap net, the tap net is on the path); coverage (every component,
  fitted, DNP and test points alike, on a path or a tap; every net on a path); no status field or "approved" /
  "approval" value anywhere. `netlist.sha256` is the netlist's CONTENT hash (`lines.netlist_sha256`: the bytes without
  the `(date "...")` timestamp line every SKiDL / kicad-cli export rewrites, so a rebuild with no electrical change
  keeps the binding; the plain file hash is reported beside it as `file_sha256`). A different content hash is STALE
  and FAILs, but coverage is still counted against the given netlist, so the gap lists are the delta. Notes that never fail: `fitted: always` holding a DNP part, a
  `not fitted` line whose parts are all fitted, a declared group with no line. Pin names are display only.
- `pcbrun verify` stage `75_lines` (table above) and the preview rule (iterate / preview above).
- render_bundle rechecks lines.json like every hashed file (render_bundle section above).
- dashboard.html "Circuit lines" section: coverage bars, lines per group, one card per line (a vertical chain of part
  boxes with pin names, net labels, taps as side stubs), the problems the check found; each part card in the sheet
  viewer lists the ids of the lines it is on and jumps to them. The `read` ticks are a per-browser reading aid only.

The catalogue is written by the design's board designer every schematic round; the validator's uncovered / unknown /
bad lists are that round's to-do.

## dashboard.html (the owner's catch-up page)

The current requirements-first dashboard workflow and input contracts are in
[DASHBOARD.md](DASHBOARD.md). That document supersedes older tab-order descriptions below.
The canonical path is `<D>/08_review_gate/dashboard.html`; the generator retains the
`REVIEW_OK` protocol marker. New conceptual sections come from `dashboard_sections.py` and
the per-design architecture, questions, PCB progress and revision JSON files. Engineering
schematics, lines, evidence and formal records remain separate from discussion sketches.one standalone HTML page per design, top to bottom, short and visual, showing the
latest changes to the schematics, the PCB, the parts and the risks.

The page is `<D>/08_review_gate/dashboard.html`. The generator is `review_report.py`, run with the circuit venv python (PyMuPDF makes
the sheet thumbnails; without it the PNGs are embedded as they are).

**What it reads:**

- the change manifests;
- `reports/*_review_r*_findings.json`;
- the verify runs;
- the previews;
- `07_approval/safety.json`;
- `reports/owner_questions.json` and `reports/revision_notes.json`;
- `reports/decisions/`;
- the cost estimate.

It also reads `reports/workflow_log.json`, `reports/current_tasks.json` (the "Now working on" list),
`08_review_gate/annotations.json`, and `08_review_gate/lines.json` with the default build netlist (through
`lines.page_model`).

It writes nothing else. The page is one self-contained file:

- images are `data:` URIs;
- scripts are inline only (the sheet data and the viewer);
- the only external reference is the Google Fonts stylesheet.

The page is written to `<D>/08_review_gate/dashboard.html`.

**Sheets (zoomable, annotated).** Every sheet of the newest sealed preview is embedded at full resolution: JPEG
rendered from its sealed `schematic.pdf` by PyMuPDF, kept within ~9 MB; without PyMuPDF the sealed PNGs are used.

- **Mapping.** Each sheet is bound to its `.kicad_sch` through the preview's recorded page map (`evidence/bundle.json`
  pages), never the PNG index. A test fails on an off-by-one.
- **Markers.** A numbered marker sits just above each part's Reference field, taken from the preview's own
  `native/*.kicad_sch`. The mapping is sheet mm / paper size = image fraction; it was checked by overlay renders of
  two r6.6 sheets, one A4 and one A3.
- **Cards.** A marker's card shows the part's what / why and its group from `annotations.json`, `not fitted` for a
  DNP part, and `annotation missing` when there is no text.
- **Viewer.** Click a thumbnail to open it. Wheel or pinch zooms, drag pans, and Esc or the close button closes it.
  There is no library.
- **Purpose.** Each thumbnail shows its sheet purpose.

**How the work flows** comes right after the decisions, from `workflow_log.json`:

- a stage strip, where done / active / started / waiting each have their own color and shape;
- a bar chart of where the time went;
- the loop timings of one round;
- why there is no PCB layout yet.

**When it regenerates:** automatically at the end of every `verify`, every `preview` and every `approvals decide`
(pcbrun `decide` included), and on demand with `pcbrun report`.

- The automatic run happens after the action's own work is complete: after sealing, after the action has released
  the runner lock. It takes the runner lock again, so it never writes inside another action's preview-create
  window, and it waits for no pcbsys `run_state.lock`.
- If a lock is held, the step is SKIPPED with the reason. A refused action or a dry run changes nothing, so the step
  is SKIPPED.
- After verify / preview the step is recorded as `stages/99_review_page.json`, in `summary.json` `review_page`, and
  as `review_page` in the PCBRUN line. After a decide it appears in the PCBRUN line.
- **A failure is a WARNING only.** The action's own status and exit code never change. Only `pcbrun report` itself
  fails (exit 1).

**Derived status, never content.** dashboard.html is not approvable content:

- it is never an input of any stage and never hashed into a verify record;
- it is never declared or copied by render_bundle;
- render_bundle ignores `99_review_page` when it reads a verify run.

A change of the page therefore never refuses a preview (tests: the verify -> report -> preview sequence, the preview
ordering create -> verify -> report, and render_bundle's copy / declare check).

## Environment

Every subprocess gets:

- an argv list (never a shell string), an explicit cwd under `work/`, `capture_output` and a timeout;
- `KICAD_CONFIG_HOME = pcb/.tools/kicad_config`, `ECHOES_FAB_3D = system/libs/fab/echoes_fab.3dshapes` and
  `PYTHONDONTWRITEBYTECODE=1`.

The circuit and kicad kinds also take `pcbsys.hooks.circuit_env` / `kicad_env`. When a timeout expires, the
direct child is killed. A grandchild (for example a kicad-cli started by schematic.py) can outlive it.

Test hooks, never needed for real runs:

- `ECHOES_REPO_ROOT` (the pcbsys sandbox root);
- `PCBRUN_CIRCUIT_PY`, `PCBRUN_PCBSYS_PY`, `PCBRUN_PCBSYS_BOOT`;
- `PCBRUN_KICAD_CLI`: a path; a `.py` file runs under the current python, and `none` skips the version probe;
- `PCBRUN_SKIP_HOOKS_ENV=1`;
- the monkeypatchable module functions `EXEC` and `list_processes`.

## Tests

```powershell
& $py -I -B -m pytest -q -p no:cacheprovider "$PCB\system\runner\tests" -m "slow or not slow"   # without -m: the quick set only (pcb/pytest.ini)
```

`tests/test_pcbrun.py` uses only fixtures, from `tests/fixtures/pcbrun/`:

- `FixtureBoard/`: stand-ins for `circuit.py` and `schematic.py`, with the same CLI and markers, plus a CAD
  `01_limits/current.json` and a `04_checks/g8_limits.json` for the approval pack. The stand-in circuit.py writes a
  real small KiCad netlist (R1 R2 U1 U2 TP1 on VIN V3 SIG GND, deterministic bytes), and
  `08_review_gate/lines.json` is a valid 3-line catalogue bound to its sha256, so `75_lines` PASSes in the fixture (a
  change of the stand-in netlist needs a new sha256 there);
- `fake_boot.py`: a stand-in for pcbsys;
- `fake_kicad_cli.py`;
- `g8/`: trimmed copies of the real ExampleBoardPCB G8 record `20250923_131523_G8`.

The `pcbrun_sb` fixture in `conftest.py` builds a throwaway repo, so the tests never start KiCad, never use the
network and never write to a real design. The stage 90 tests cover:

- the G8, limits-file and CAD rows;
- that no status or sheet file lands anywhere in the design tree;
- that hand-kept files (`rationale.md`, the interim `safety.md`) are never created or modified, and that one
  appearing reruns a resumed stage 90;
- `safety.md` generated from a valid `safety.json`, and an invalid register FAILing the stage;
- deterministic output;
- each preview `--kind`: its name, its sealed purpose, and `--derived-dir` in the preview run dir;
- a preview passing the verify run's `--manifest` and its `base.preview` (or saying there is none), and the
  latest-hash rule;
- `decide` / `approvals` routed to approvals.py;
- `75_lines`: PASS facts and inputs, a missing or incomplete catalogue FAILing verify with the plain reason (80 / 90
  still run), a stale binding, a resumed run rerunning 75 only, an owner_decision / release preview refused on 75
  FAIL while a diagnostic one goes ahead, a lines.json edited or created after verify refusing every preview until
  re-verify, a verify run without 75;
- the writer-probe regression (a pcbsys-venv reader process is no writer; scripts matched at a path boundary).

`tests/test_lines.py` runs `lines.py` on the FixtureBoard netlist: the valid catalogue, and one mutation per finding
(hop pin not on the net, a same-part pass-through onto a net the part is not on, the same pin twice, two parts
adjacent, a path starting with two nets, a nonexistent pin number, unknown part / net, single-net non-ground path,
no net, tap net not on the path, tap part without a pin on the net, uncovered part, uncovered net, duplicate / bad
id, unknown group, every word limit, kind / fitted values, status fields and "approved", stale sha256 with coverage
still counted, missing file, not JSON), the CLI (defaults, `--json`, exit codes, an isolated `-I` run), the page
model's part -> line ids and the review section.

`tests/test_render_bundle.py` renders the synthetic `fixtures/render/FixturePCB` with an injected page renderer.
It also covers:

- the `approval/` copy for every kind;
- the render-time sheet status: `new` from the records, `unknown` when a withdrawn revision-1 file exists,
  `derived/sheet_status.json` and the base render compare;
- sheets named by title + stem;
- the derived questions for answerable kinds;
- `evidence/sheet_identity.json`;
- the purpose field and the owner-decision banner;
- the refusals when a pack file was edited or appeared after verify;
- the refusal of every kind when `08_review_gate/lines.json` (a `75_lines` input) was edited or appeared after
  verify;
- the change manifest taken from a pcbrun `run.json`, or "none" stated explicitly;
- every open intent item listed once (D28 without `blocks=`);
- the open-issues dedup (every distinct item exactly once).

`tests/test_approvals.py` covers the owner records. See APPROVALS.md.

`tests/test_review_report.py` runs `review_report.py` on fixtures:

- an empty design;
- the approvals sandbox with a verify run, a sealed preview, findings, questions, notes and a cost estimate;
- owner records.

It checks that the output is one self-contained file, with no external URL except the fonts stylesheet and every
image embedded, and that it never contains `approved`.

`tests/test_pcbrun.py` also covers `99_review_page`:

- it runs after verify, and after the preview is sealed and verified;
- it is SKIPPED on a dry run;
- a generator failure is a WARNING that never changes the action's exit code;
- `pcbrun report` gives exit 0, 1, or 3 while the lock is held;
- dashboard.html is never in a stage record.
