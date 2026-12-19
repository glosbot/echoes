# approvals.py: owner records, their validator and the derived live status

`approvals.py` implements the owner-record system of CONVENTIONS 4a (revision 2). Its behaviour is defined by this file and by `CONVENTIONS.md` 4a.

It is wired into the runner:

- `pcbrun decide...` and `pcbrun approvals status|verify...` hand over to `approvals.main`.
- `render_bundle.py` seals `evidence/sheet_identity.json` in every answerable preview.
- The render takes the per-sheet status and the review-index sections from the records (`render_derived`).
- `pcbrun verify` stage 90 generates `07_approval/safety.md` from `safety.json` (`safety_md`).

```powershell
$PCB = "<REPO>\pcb"
$py = "$PCB\.tools\venvs\pcbsys\Scripts\python.exe"
$run = "$PCB\system\runner\pcbrun.py" # or approvals.py directly: same arguments, without the word `approvals`
& $py -I -B -X utf8 $run decide sheet_ack --design D --artifact <abs preview> --sheet <file stem|title|root|path> [--sheet...] [--removed]
                                                 --response-ref "<transcript.jsonl>#<uuid>" --quote "<exact>" [--supersedes ID] [--dry-run]
& $py -I -B -X utf8 $run decide exception_accept --design D --artifact <abs preview> --subject g8_row:<row>|safety_item:<S-n>|finding_group:<stamp>:<group>
                                                 --bound "<text>" [--until "<text>"] --response-ref... --quote... [--supersedes ID] [--dry-run]
& $py -I -B -X utf8 $run decide stage_approval --design D --artifact <abs preview> --rg RG-schematic|RG-placement|RG-layout|RG-prefab
                                                 --response-ref... --quote... [--supersedes ID] [--dry-run]
& $py -I -B -X utf8 $run decide fab_authorization --design D --artifact <abs RG-prefab preview> --package 06_exports/<RUN_ID> --qty N
                                                 --vendor <fab> --variant <k=v> --response-ref... --quote... [--supersedes ID] [--dry-run]
& $py -I -B -X utf8 $run decide withdrawal --design D --withdraws <record_id> --response-ref... --quote... [--artifact <abs preview>]
& $py -I -B -X utf8 $run approvals status --design D [--preview <abs preview>] [--json]
& $py -I -B -X utf8 $run approvals verify --design D
```

Every `decide` also takes `--recorded-by`. The default is `manager (agent session <sessionId of the message>)`.

`--sheet` accepts a file stem (`02_charger`), a title (`Charger`, case-insensitive), `root` or the path. **A bare number
is refused.** The preview counts PDF pages, with the root as page 1, while the files are numbered separately, so
"02" is ambiguous. Questions and the index name sheets as `Charger (02_charger)`.

## Exit codes

| code | meaning |
|---|---|
| 0 | record(s) written; dry run passed; status derived; `verify`: every record valid |
| 1 | refused, nothing written (`PCBRUN ERROR:` on stderr); `verify`: at least one record invalid |
| 2 | usage error (argparse) |
| 3 | the pcbrun runner lock (`flow_runs/pcbrun/<D>/.active/`) is held |
| 4 | `stage_approval` only: `pcbsys review record` reports STALE at birth. The exit mirrors pcbsys; no owner record is written |

The last stdout line is always `PCBRUN:{"status", "exit_code", "run_dir", "record", "records"}`. `status` is one of
WRITTEN, DRY_RUN, REFUSED, STALE, LOCKED, DERIVED, VERIFIED, INVALID or ERROR. `record` is the first record path;
`records` lists all of them (a sheet batch writes one per sheet).

## Where things are written

- **Records.** `pcb/<D>/reports/decisions/<YYYYMMDD_HHMMSS>_<kind>_<slug>.json`, written only by `decide`.
  - Each record is write-once: a temp file, then a rename that never replaces an existing name, under the runner
    lock. `--dry-run` takes no lock and writes nothing.
  - A new record's stamp is later than every existing record's, so the file order is the write order. Only one
    `decide` call (a batch) may share a stamp.
  - The slug is the sheet stem, the subject id, the RG, the RUN_ID, or the withdrawn `record_id[:12]`.
  - `record_id` = `util.sha256_canonical(record without record_id)`.
- **Derived status.** Only `flow_runs/pcbrun/<D>/<stamp>_approvals/derived/{status.json, sheets.md, exceptions.md,
  readiness.md}`.
  - These files are labelled "derived at run time from the owner records, not approvable content".
  - Nothing is ever written into the design tree, `07_approval/`, a preview or a seal (test N9). A read-only
    `status` leaves every file of the design folder byte-identical.
- **pcbsys writes.** `stage_approval` runs `pcbsys review record` (dry run first). pcbsys then writes its own
  `reports/<stamp>_review_<RG>.json` and updates `run_state.json`.
- **The catch-up page.** After every `decide` that is neither a dry run nor lock-refused, `<D>/08_review_gate/dashboard.html` is
  regenerated (`pcbrun.review_page`: after the decision and its lock, under a fresh runner lock).
  - A failure is only a warning: `review_page: WARNING` in the PCBRUN line and on stderr. The decision's exit code
    never changes.
  - The page is derived status. It is never approvable content and never an input (README, "dashboard.html").

## Record kinds (envelope `echoes.pcb.owner_record` 1.0.0, closed world)

Envelope fields:

- `schema_id`, `schema_version`, `design_id`, `kind`, `record_id`
- `response_ref {transcript, message_uuid, message_sha256, message_time}`
- `response_evidence {transcript, message_uuid, timestamp, text, line_sha256}`: the write-time snapshot of the owner's
  message (see below)
- `quote`, `decided_at` (= the message time), `recorded_at`, `recorded_by`
- `artifact {preview, seal_record, seal_id, bundle_id, purpose}` (null only for a withdrawal)
- `supersedes`, `scope`

The `scope` of each kind, and the preview purposes each kind may bind:

| kind | scope | sealed `purpose` allowed |
|---|---|---|
| `sheet_ack` | `subject: sheet`: `sheet` (design-relative path), `sch_sha256` and `dep_fingerprint` (from the preview's `evidence/sheet_identity.json`), `shown_png {path, sha256}`, `batch {names, total_records}`. `subject: removed_sheet`: `last_acknowledged {record_id, sch_sha256, dep_fingerprint}` and `absent_in` (the preview) in place of the identity | owner_decision, stage_approval |
| `exception_accept` | exactly one `subject`, plus `bound`, `until` (text or null) and `does_not_change`. The subjects: `g8_row {id, limit {op, value, unit}, stated, recomputed, evidence {path of a reports/gates/*_G8/g8_budget_check.json, sha256}}`. The values are the ones shown in the preview's `evidence/g8_budget_check.json`, and they must equal that G8 record. `safety_item {id, blocks, safety_json_sha256}` (from the preview's `approval/safety.json`). `finding_group {id "<report stamp>:<group>", report_sha256}` | owner_decision, stage_approval |
| `stage_approval` | `review`, `pcbsys_review_record {path, sha256}`, `readiness_at_decision {sheets, must_findings_open, exceptions_in_force}`. `pack_items` = every `approval/*` of the preview's `hashes.json`: required for RG-prefab (which also needs limits.json /.md, safety.json /.md and rationale.md in the copy); when given for another RG it must match | stage_approval |
| `fab_authorization` | `package {path pcb/<D>/06_exports/<RUN_ID>, manifest_sha256}`, `prefab_stage_approval` (the newest effective RG-prefab stage_approval; the artifact must be its preview), `qty`, `vendor`, `variant`, `open_first_power_items`, `open_intended_use_items` | stage_approval |
| `withdrawal` | `withdraws`, `reason_quote_is_the_quote: true`. A withdrawal cannot be withdrawn: write a new decision instead | owner_decision, stage_approval (artifact optional) |

**Supersession.** The first four kinds may carry `supersedes`. It must name an earlier valid record of the same kind
and the same subject that is neither withdrawn nor already superseded. Of a chain, only the newest counts.

**Batches.** A `--sheet` given several times is a batch: one record per NAMED sheet, all with the same
`response_ref` and `response_evidence`. The batch is all or nothing.

## The response snapshot

At write time every record stores `response_evidence`:

- the transcript path and the message uuid;
- the line's `timestamp`;
- the literal user-message `text`: the string content, or the `text` parts joined with LF, not folded;
- `line_sha256`, the sha256 of the raw `.jsonl` line (bytes without the line ending).

The snapshot must agree with `response_ref`: the same transcript, uuid and time, and `message_sha256` = the sha256 of
the LF-folded snapshot text.

The rules:

- **Write.** The transcript line must exist and be a message the user typed.
- **Read, while the line exists.** The line is re-verified. The raw line sha256 and the extracted text must equal the
  snapshot, and a mismatch is a hard failure (`invalid`). A damaged line that still names the uuid, or a uuid that
  occurs twice, is invalid too.
- **Read, after the transcript file or the line is gone.** The record stays valid on its snapshot, and every read
  says so: `transcript unavailable - verified at write <date> (...)`. It appears in `verify`, in the sheet row detail,
  in `status.json` `records.notes`, in sheets.md "Records standing on their write-time snapshot", in exceptions.md and
  in the index's open owner issues. It is never silent.
- **Always.** The quote and the naming checks run on the snapshot text.

## The validator (one validator; it runs on write and on read)

`validate(ctx, rec, prior, write=False, notes=None)` returns `[]` for a valid record. Otherwise it returns the
problems, and a record read with problems is `invalid: <reason>` and counts for nothing. The rules:

- **Envelope.** Every field is present, has the right type and no field is unknown. The kind is known, `design_id` is
  this design, `record_id` matches, and `decided_at` equals the message time (to the second). A record without
  `response_evidence` is refused.
- **Quote.**
  - It must be at least 8 characters, and not made only of generic words (`GENERIC_WORDS`, extensible: ok / fine /
    looks good / yes / approved...).
  - It must be a literal substring of the user's own words in the message. CRLF is folded to LF. Nothing else is
    normalised: no whitespace collapsing, no case folding.
- **Naming.**
  - `sheet_ack`: the message must name the sheet, by its file stem, its stem without the number, its title, or
    `root`. Never by a bare number.
  - `exception_accept`: the message must name the item, by its id or short id (`R14`, `S-13` / `S13`, the finding
    group), or by the plain-language name of a `rationale.md` heading `### <id> - <name>` in the preview's copy.
- **The message line** (while it exists). The transcript lies under the operator's transcript tree (`APPROVALS_TRANSCRIPT_ROOT`), and the
  uuid occurs exactly once. That line must be a message the user typed:
  - `type: user`, `message.role: user` and `origin.kind: human`;
  - not `isMeta`, `isCompactSummary`, `isVisibleInTranscriptOnly` or `isSidechain`;
  - not a tool result, and not a task-notification, peer or system line.

  **Queued commands.** A message the owner types while a task is running is stored as a queued-command line:
  `{"type": "attachment", "attachment": {"type": "queued_command", "prompt":...}}`. It counts exactly like a user
  message when all of these hold:
  - `commandMode` is `prompt`;
  - `origin.kind` is `human`;
  - it is not meta and not a sidechain.

  The same line type also carries queued task notifications, peer messages and meta prompts; those never count. Any
  `<pasted_content>` block inside the prompt is cut out: the owner did not write it.

  **User's own words** = the text with injected blocks cut out: `<pasted_content>`, `<system-reminder>`, IDE /
  command / task-notification wrappers (`INJECTED_TAGS`). Each cut becomes a NUL, so no quote can span one. Tool
  results, task notifications, peer, meta and command lines and compact summaries are refused.
- **Artifact.**
  - The folder lies directly under `<D>/reports/previews/`, and `pcbsys preview verify` exits 0.
  - `seal_record` / `seal_id` equal `preview.find`, and `bundle_id` / `purpose` equal `evidence/bundle.json`.
  - The purpose is allowed for the kind; `diagnostic` answers nothing.
- **Scope.** The scope is checked against the evidence, which is re-read and re-hashed (see the table above).
  - A `sheet_ack` needs `evidence/sheet_identity.json` in the preview.
  - A `stage_approval` is checked against the pcbsys review record: same RG, `approved` by the owner, the same quote, the
    same preview.
  - A malformed scope is invalid, never a crash.
- **References.** `supersedes`, `withdraws`, `prefab_stage_approval` and `last_acknowledged` are checked against the
  valid records that come earlier in file order (stamp, then kind order).
- **Write only.**
  - `stage_approval`: owner readiness (below), then `pcbsys review record... --dry-run`. Exit 4 gives exit 4 and
    exit 1 gives exit 1, with nothing written. Only then the real `review record`, whose new record file is bound
    with its sha256.
  - `fab_authorization`: the fabrication rule, and `pcbsys review show RG-prefab` must be PASS.
- **Misplaced records.** A record anywhere else in the design folder is `invalid: misplaced` and ignored: under
  `07_approval/`, in a preview, in the design root, or in a subfolder of `decisions/`.

## Derivation (`status`, `derive_status`, `render_derived`)

- **Effective records.** Valid records only; withdrawals, withdrawn records and superseded records are dropped.
- **Sheet status.** Each current sheet (root + `sheets/*.kicad_sch`) is compared with the newest effective
  `sheet_ack` for its path, and labelled title + stem:
  - `acknowledged`;
  - `changed (direct)` (the `.kicad_sch` sha256 differs);
  - `changed (dependency: net X; ref R1 (variant v: supplier_pn); limit row Y)`. The component names come from comparing
    the acknowledged preview's `sheet_identity.json` `dep` with the current one;
  - `new`;
  - `removed`, until a `removed_sheet` ack names it, then `removed (acknowledged)`;
  - `unknown: no current verify run` (see below).

  An ack never transfers to a renamed sheet: a new path is `new`. The PNG sha256 that was shown is printed and never
  compared.
- **Current verify run.** The newest verify run is current only if all of these hold:
  - stages 10, 20 and 40 are PASS;
  - every file they recorded still has the LATEST hash the run recorded for it (the pcbrun preview rule: a file a
    later stage regenerates is not an edit);
  - every current sheet file is among stage 40's outputs.

  Otherwise every sheet is `unknown: no current verify run`. The render passes its own identity instead.
- **Removed functionality.** Refs and inter-sheet nets in the last acknowledged identity that are absent now, listed
  under their sheet.
- **Exceptions.** `in force` while the subject still equals the current evidence, otherwise `stale`. The current
  evidence is:
  - for a G8 row: the newest `reports/gates/*_G8` record: its `g8_budget_check.json` sha256 AND the row values;
  - for a safety item: the sha256 of `07_approval/safety.json`;
  - for a finding group: the newest `agent_review` report of that RG, by sha256.

  An exception never changes a gate. The technical column is `pcbsys status`, unchanged; an in-force G8 exception
  only annotates it, e.g. `G8 FAIL, accepted exception <id>` (test N12).
- **Owner readiness.** It lists every reason, and none is converted into another. Per RG:
  - RG-schematic and RG-prefab: every sheet is acknowledged at its current identity, and every removal is
    acknowledged.
  - Every RG: no open `must` finding in the newest `reports/<stamp>_agent_review_<RG>.json` without an in-force
    `finding_group` exception.
  - RG-prefab also needs:
    - a valid `safety.json`;
    - no `blocks: fabrication` item left `open` without an in-force exception;
    - no pack defect. A `04_checks/g8_waivers.json` `waivers` entry without an in-force `exception_accept` on that
      row is a pack defect.
- **Fabrication, first power, intended use.**
  - `fabrication` = RG-prefab owner-ready.
  - `first_power` / `intended_use`: BLOCKED while an `open` item of that class has no in-force exception.
    `pending_physical` items are listed; ordering may proceed while `first_power` is BLOCKED.
- **Pack changes.** `07_approval` files changed, new or removed since the newest `stage_approval`'s sealed
  `approval/` copy.

## Sheet identity (`sheet_identity`, sealed as `evidence/sheet_identity.json`)

`sheet_identity(design_dir, verify_run_dir, pngs=None)` is deterministic: the same design and the same verify run give
the same bytes. Per sheet it holds `{path, name, page, sch_sha256, png, png_sha256, dep_fingerprint, dep}`, where
`dep_fingerprint = sha256_canonical(dep)` and `dep` has three parts:

- **`inter_sheet_nets`.** For every hierarchical / global label on the sheet, the far ends `[sheet path, ref, pin]`
  that are not on this sheet. For the root, local labels and sheet pins count too. The pins come from
  `source_manifest.json`, which stage 40's connectivity proof shows equal to the SKiDL `.net`, pin for pin. The
  ref-to-sheet assignment comes from the `.kicad_sch` symbol instances (`render_bundle.symbols`).
- **`refs`.** Per ref, per variant: `{value, footprint, supplier_pn, dnp}`, or `{absent: true}`. The variants are `default`
  plus every variant that stage 20 of the verify run recorded.
- **`limits_rows`.** Every G8 row of the verify run's G8 evidence whose named refs meet the sheet's refs:
  `{row, limit {op, value, unit}, stated, limits [{key, value, unit}]}`. There is never a status.
  - A row's refs are its `refs` list when it has one. Otherwise they are every design ref named in its id or values,
    except a leading requirement id such as `R14_` / `R1-01_`. The names are matched case-insensitively, and joined
    names are split (`q4q5` -> Q4, Q5).
  - This binding is heuristic: `budget.py` has no ref binding. A row that names no ref binds to no sheet.
  - The limit keys are those pcbrun stage 90 joins: the keys a row names in its own fields, plus the `_lim` keys of
    its function in `budget.py` `rows_for`.

## The safety register (`safety_problems`, `safety_md`)

The schema is `echoes.pcb.safety` 1.x.y: `{schema_id, schema_version, design_id, items[], note?}`. The format is closed
world: an unknown field anywhere is a problem.

Each item holds:

- `id` (`S-<n>`, unique);
- `concern`, `hazard`, `mitigation` and `acceptance_criteria` (non-empty text);
- `evidence[] {kind: gate_row|datasheet|review|bench_test|vendor|cad, ref}`;
- `blocks` (fabrication | first_power | intended_use | none);
- `test_owner` (designer | bench | vendor | firmware);
- `status` (mitigated | pending_physical | open);
- an optional `note`.

An item with no evidence must be `open`. A decision field (`by`, `quote`, `approved`, `waived`,...) anywhere is a
problem.

`safety_md` renders the generated `safety.md` (banner, a summary per `blocks` class, the register). Stage 90 writes
it. An invalid register fails stage 90, and no `safety.md` is generated from it.

## Agent review report (an assumption; no producer exists yet)

Findings are read from `pcb/<D>/reports/<YYYYMMDD_HHMMSS>_agent_review_<RG>.json`, with
`findings[] {id, severity must|should|note, group, resolved}`. The newest report per RG counts. When there is no
report, readiness shows "no agent review report" and does not block.

## What is implemented, and what is not

Implemented and tested:

- all five kinds, supersession, withdrawal and sheet batches;
- the one validator (write and read), with the response snapshot and the transcript re-verification;
- the artifact, purpose and scope evidence checks, and write-once storage in write order under the runner lock;
- the derivation, including dependency-sensitive carry-forward, removed sheets / refs / nets, exceptions in force or
  stale, and readiness across all columns;
- the safety register validator and the stage 90 `safety.md` generator;
- the render wiring: the sealed sheet identity, the derived sheet status, the index sections, and names by
  title + stem;
- the `pcbrun decide` / `pcbrun approvals` entry points.

Not implemented:

- **Index extras.** Per-sheet source and render diffs in index section (1) are left to render_bundle's existing
  base-preview compare.
- **Release README.** The "DO NOT POWER" / PENDING_PHYSICAL list of the release README (4a.6) is not generated: no
  release README generator exists. The data is in `derive_status["readiness"]`.
- **pcbsys.** `review record` does not refuse a diagnostic purpose (the one pcbsys change of contract section 8). The
  runner refuses first.
- **Design data.** There is no converter from a hand-kept `safety.md` to `safety.json`. A design without
  `safety.json` gets the RG-prefab readiness reason "safety register not valid: 07_approval/safety.json missing".

Known limits:

- `pcbsys review record` does not print its record path. The runner takes the one new `reports/*_review_<RG>.json`
  that appeared during the call.
- Row-to-sheet binding of the limits rows is heuristic (see above).

## Test hooks and tests

The hooks:

- `APPROVALS_TRANSCRIPT_ROOT` (the transcript root; required, no default);
- pcbrun's own hooks: `ECHOES_REPO_ROOT`, `PCBRUN_PCBSYS_PY`, `PCBRUN_PCBSYS_BOOT`, `pcbrun.EXEC`.

The tests are in `tests/test_approvals.py`, with fixtures in `tests/fixtures/approvals/`:

- **The fixture design.** `ApprovalBoard` has a root and 3 sheets, two variants, a G8 record and an approval pack
  with `safety.json`. Its build outputs are stored as `02_circuit/build_fixture/`, because the repo ignores
  `pcb/**/build/`; the sandbox renames the folder to `build/`.
- **pcbsys.** `fake_boot.py` runs the real pcbsys for everything; a test can override single commands.
- **Previews.** They are sealed by the real `pcbsys preview seal --after-creation`.
- **Transcripts.** They are synthetic, in the real line shape.

They cover:

- the contract's negative tests N1 to N16;
- the response snapshot: it is written, a tampered snapshot is refused against a present transcript, a deleted
  transcript or line leaves the record valid with the note, and a record without the snapshot is refused;
- bare sheet numbers refused;
- identity, transcript, safety, dry-run and write-once;
- the lock, finding / safety exceptions and the render hooks.

Run them with the whole runner suite: `& $py -I -B -m pytest -q -p no:cacheprovider "$PCB\system\runner\tests"`.
