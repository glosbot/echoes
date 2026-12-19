# Echoes PCB: code-first boards (SKiDL, KiCad 9, Freerouting, fab outputs)

> **Status: not validated.** This folder has not been run end to end from this repository.
> Only the offline tests were run, without the toolchain; they pass, and every test that needs the toolchain is skipped. The installer,
> both demo boards, routing, every gate and the fabrication export are unproven here. Treat it
> as a preview and do not rely on its output for a real board. Details are under [Status](#status).

A board here is text: a Python circuit source (SKiDL) with explicit supplier part numbers, a generated
KiCad schematic, a Python placement script, and a routed `.kicad_pcb`. A driver, `pcbsys`, runs the headless tools
(KiCad CLI, KiCad's bundled `pcbnew` Python, Freerouting), writes write-once evidence, and re-derives the status of every
gate each time you ask. Nothing is trusted without a record bound to the exact inputs it was made from.

It is the electrical twin of a CAD design family: the CAD side exports a limits file (outline, keep-outs, connector
positions), the board consumes it and can hand a STEP model back for an interference check. One family adapter ships
(`icefinder`, two boards) with an offline consistency check of the data that flows back to CAD:
`docs/cad-pcb-round-trip.md`. No fab and no parts supplier is built in: `docs/your-own-fab-and-supplier.md`.

## What is here

| Path | What it is |
| --- | --- |
| `system/` | the engine: `pcbsys/` (driver, gates, checkers, KiCad hooks, board-build adapters in `boardkit/`), `runner/` (`pcbrun.py`, owner records, the review dashboard generator), `setup/` (installer and pinned requirement locks), `schemas/`, `templates/`, `fab_rules/` (fab profile and DRC rule files), `toolchain.lock.json`, and the two normative specs `CONVENTIONS.md` and `SYSTEM_DESIGN.md` |
| `CapabilityDemoPCB/` | the S0 capability demo: a small 2-layer board that exercises every tool end to end (`run_demo.py`, `flow.json`, `src/`) |
| `TestBoard1LedPCB/` | a single-LED showcase build (`build.py`, `src/`, `lib/fetch_lib.py`) |
| `IceFinderPCB/`, `IceFinderLightPCB/` | the limits inputs (`01_limits/pcb_side_inputs.json`) of the two boards of the CAD family `families/icefinder`; no circuit or layout |
| `docs/` | how the system fits together, how to run it, the owner-approval model, how to add a board, [the CAD and PCB round trip](docs/cad-pcb-round-trip.md), [using your own fab and parts supplier](docs/your-own-fab-and-supplier.md) |
| `AGENTS.md` | the working rules for an AI agent (or a person) driving this folder |
| `THIRD_PARTY.md` | tools and packages the system drives, with licences, and what is deliberately left out |

Read `system/CONVENTIONS.md` (paths, stage, gate and review ids, statuses) and then `system/SYSTEM_DESIGN.md`
(toolchain evidence, CAD contract, invalidation, sealed previews and reviews, stages, threat model). Where this README
disagrees with those two or with the driver's own output, they win.

## Requirements

- Windows 10 1809 or newer / Windows 11, x64, PowerShell 5.1+, git on PATH, about 12 GB free on the `%LOCALAPPDATA%`
  drive and 4 GB on the repo drive. The installer is Windows-only; the engine's Python code is plain Python, but the
  pinned path templates, the installer and the KiCad discovery code assume Windows.
- KiCad 9.0.8 (user scope; KiCad 10 is deliberately not used). The installer fetches the official release.
- Python 3.12 virtual environments, three of them, created by the installer with uv from the hashed lock files
  (`system/setup/requirements-*.lock.txt`):
  - `pcbsys` (jsonschema, pytest): runs the driver and checkers;
  - `circuit` (SKiDL 2.3.0, kicad-sch-api 0.5.6, PyMuPDF, easyeda2kicad): builds circuits and schematics;
  - `step` (cadquery-ocp): reads STEP files for the board-top Z calibration.
- Freerouting 2.4.1 on a portable Temurin JRE 25 (the system Java 21 cannot load the jar).
- KiCad is installed per-user in `%LOCALAPPDATA%\Programs\KiCad\9.0`, outside the repository. The venvs, uv, the Python
  runtime, the JRE, Freerouting and the headless KiCad configuration live in the git-ignored folder `pcb/.tools/`.
  Nothing is installed machine-wide and no administrator prompt is needed. Your own KiCad preferences are changed only
  if you ask for it (next section).

## Install the toolchain

> **Experimental.** The installer has never been executed from this repository (PowerShell parses it without errors,
> nothing more). Expect to debug it.

Known self-test blockers (the self-test prints `SELFTEST INCOMPLETE`, not `PASS`, until they are cleared):

| Blocker | Effect | Cleared by |
| --- | --- | --- |
| `TestBoard1LedPCB/lib/Echoes_FAB.pretty` is not shipped (fetched from the parts supplier you configure) | test board build is skipped | fill in `system/fab_rules/parts_source.json`, run `TestBoard1LedPCB/lib/fetch_lib.py` |
| `toolchain.lock.json` names capability-demo, test-board and calibration evidence files that are not shipped | G0 reports FAIL ("toolchain lock mismatch") or BLOCKED | run the demo and the calibrations locally, then re-pin the evidence paths and hashes in the lock |
| the lock pins executable hashes and paths recorded on another machine | step 6 (verify against the lock) is unproven here | compare the `pcbsys tools` output with the lock |

### What it writes outside the repository

Read this before you run the command below. The installer was not run from this repository (see Status), so this
section describes what the script is written to do; `system/setup/SETUP.md` has the same tables and the full step list.

| Location outside the repository | When | What | How to undo |
| --- | --- | --- | --- |
| `%LOCALAPPDATA%\Programs\KiCad\9.0` (plus Start-menu entries and an `HKCU` uninstall key written by KiCad's own installer) | every full install, if no per-user KiCad 9.0 is there | KiCad 9.0.8, per-user, about 7 GB with libraries and 3D models. The pipeline needs its `kicad-cli` and bundled Python | Windows "Installed apps" -> KiCad 9.0 -> Uninstall |
| the same folder, when another KiCad 9.0.x is already installed there | only with `-ReplaceUserKiCad` | replaces your 9.0.x in place with the pinned one. Without the switch the installer stops and leaves it alone | reinstall the version you had |
| `%APPDATA%\kicad\9.0\sym-lib-table`, `fp-lib-table` | only with `-ConfigureUserKiCad`, only if the file is missing | KiCad's own template table | undo (below) |
| `%APPDATA%\kicad\9.0\kicad_common.json`, `kicad.json` | only with `-ConfigureUserKiCad`, only while KiCad is closed | five preferences of your GUI KiCad, listed below; a changed file is first copied to `<file>.bak_<stamp>` | undo (below) |
| `Documents\KiCad\9.0\scripting\plugins\fabrication_toolkit` | only with `-ConfigureUserKiCad` | the Fabrication Toolkit plugin, so the KiCad GUI shows it; a different existing file is first copied to `<file>.bak_<stamp>` | undo (below) |
| `%APPDATA%\freerouting`, `%LOCALAPPDATA%\freerouting`, `%APPDATA%\skidl` | later, when the pipeline or the self-test runs Freerouting or SKiDL | those tools' own settings and caches | not undone: these folders belong to those tools and may hold your own settings |

Undo of `-ConfigureUserKiCad`. Every file and folder it writes outside the repository is listed in
`pcb\.tools\user_kicad_install_record.json` as created, replaced (with its backup) or untouched. With KiCad closed:

```powershell
python "<REPO>\pcb\system\setup\install_record.py" undo --record "<REPO>\pcb\.tools\user_kicad_install_record.json"          # list only
python "<REPO>\pcb\system\setup\install_record.py" undo --record "<REPO>\pcb\.tools\user_kicad_install_record.json" --apply  # do it
```

It deletes only files the installer created, moves each backup back over the file it replaced, removes a folder only
if the installer created it and it is empty, and leaves any file you changed since the install. Do not delete these
folders by hand: they may hold your own files.

Preferences `-ConfigureUserKiCad` can change (`setup/kicad_quiet.py`), and nothing else:

| File | Key | Set to | Effect |
| --- | --- | --- | --- |
| `kicad_common.json` | `do_not_show_again.data_collection_prompt` | `true` | the data-collection question is not shown; you stay not opted in |
| `kicad_common.json` | `do_not_show_again.update_check_prompt` | `true` | the update-check question is not shown |
| `kicad.json` | `system.check_for_kicad_updates` | `false` | KiCad does not check for updates |
| `kicad.json` | `system.first_run_shown` | `true` | the first-run wizard is not shown |
| `kicad.json` | `pcm.check_for_updates` | `false` | the plugin manager does not check for updates |

Default (no switch): your GUI KiCad configuration and your Documents folder are not touched. Headless runs use only the
isolated configuration `pcb\.tools\kicad_config` (`KICAD_CONFIG_HOME`). Everything else the installer writes is
under the git-ignored `pcb\.tools\`. `-VerifyOnly` writes nothing outside the repository. Nothing needs an
administrator prompt and nothing is installed machine-wide.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "<REPO>\pcb\system\setup\install_tools.ps1"
```

Written to be idempotent; prints `INSTALL_OK` last. `-VerifyOnly` installs nothing and re-seeds the headless KiCad config after a
repo move. `-ConfigureUserKiCad` and `-ReplaceUserKiCad` are opt-in and off by default (table above). Details, flags and the exact pinned versions: `system/setup/SETUP.md`, `system/setup/INTERFACE.md`,
`system/toolchain.lock.json`. Do not combine the installer with Git-Bash style `/c/...` paths: pass absolute Windows
paths to uv and the tools.

The libraries the original project kept (`system/libs/fab/`) are not shipped; the fetched library folder is created by the fetch step.

## Quick start

Everything below is read-only. `<REPO>` is the folder that contains `pcb/`.

```powershell
$PCB = "<REPO>\pcb"
$py  = "$PCB\.tools\venvs\pcbsys\Scripts\python.exe"
$env:PYTHONDONTWRITEBYTECODE = "1"
& $py -I -B -X utf8 "$PCB\system\pcbsys\boot.py" --help
& $py -I -B -X utf8 "$PCB\system\pcbsys\boot.py" status CapabilityDemoPCB
```

`-I` keeps the working directory, `PYTHON*` variables and the user site off `sys.path`; `boot.py` loads the package from
its own folder, so the working directory does not matter. Pass absolute paths for every path argument.

On a fresh checkout `status` prints the stage table and every gate / review with a reason (all `NOT_RUN`, and
`BLOCKED` where no checker exists). That is the correct starting state, not an error.

Run the engine's offline tests. They need only Python 3.12 or newer, `git` on PATH, and two packages; no KiCad, no
Freerouting, no tool venvs:

```powershell
python -m pip install "jsonschema==4.26.0" pytest          # or use $py from the pcbsys venv, which has both
python -B -m pytest "$PCB\system\pcbsys\tests" -q -p no:cacheprovider                  # quick set
python -B -m pytest "$PCB\system\runner\tests" -q -p no:cacheprovider                  # separate invocation: two conftest files
python -B -m pytest "$PCB\system\pcbsys\tests" -q -p no:cacheprovider -m "slow or not slow"   # everything
python -B -m pytest "$PCB\system\runner\tests" -q -p no:cacheprovider -m "slow or not slow"
```

| Suite | Quick set (default) | Everything (`-m "slow or not slow"`) | What is only in the slow set |
| --- | --- | --- | --- |
| `pcbsys` | 318 passed, 131 skipped (449 of 563 collected), about 3.5 min | 563 collected; 432 passed, 131 skipped, about 11 min | `test_review.py` (sealed previews and review records), the sandbox-repository tests of the `icefinder` export and round trip (republish, stale export, broken-input detection) |
| `runner` | 221 passed, 5 skipped (226 of 314 collected), about 45 s | 314 collected; 308 passed, 6 skipped, about 6.5 min | `test_approvals.py` (owner records) and `test_pcbrun.py` (the runner end to end): they start the engine in subprocesses many times per test |

Quick-set and full-set numbers as run on 2026-12-16 (Windows, Python 3.13, no toolchain installed). The split is in `pcb/pytest.ini` (marker `slow`, deselected by default). Run everything before you change the engine,
the runner or the approval code, and in CI.

Tests that drive the pinned toolchain are skipped, with the reason, when the toolchain was never installed here (no
`pcb/.tools/paths.json`). Once it is installed, or with `ECHOES_PCB_REQUIRE_TOOLCHAIN=1`, a missing pinned tool is a
failure again, so an installed machine cannot skip its tool tests silently (`system/pcbsys/tests/conftest.py`).
Only failures caused by a missing tool are converted; any other failure stays a failure.

## Stages, gates and reviews

Stages `S0`..`S9`, gates `G0`..`G11`, owner reviews `RG-intent`, `RG-schematic`, `RG-placement`, `RG-layout`, `RG-prefab`.

| Stage | Does | Gate / review |
| --- | --- | --- |
| S0 | environment and capability demo | G0 |
| S1 | design intent, limits export | G1, RG-intent |
| S2 | parts research | (candidate report) |
| S3 | circuit, schematic, parts, electrical budget | G2, G3, G8, then RG-schematic |
| S4 | placement | G4, then RG-placement |
| S5 | routing | G5, G9 |
| S6 | 3D round trip into the CAD model | G10, then RG-layout |
| S7 | assembly checks (BOM, placement file) | G6, G7 |
| S8 | fabrication package | G11, then RG-prefab |
| S9 | stop: notify the owner; ordering is a manual act | |

Status vocabulary: `PASS | FAIL | BLOCKED | NOT_RUN | STALE | UNKNOWN | PENDING_PHYSICAL`. Only `PASS` satisfies a
prerequisite. A gate is `PASS` only when a record written by `pcbsys` is bound to its current inputs; a changed input,
checker or prerequisite makes it `STALE`; a check that cannot complete is `BLOCKED`. Every arrow of the data flow is
hashed into the input manifest of the gates that consume it, so a change upstream stales exactly the dependent gates.
See `docs/architecture.md`.

## Owner approval model

The person who owns the board is called "the owner". Agents prepare evidence; they do not approve. Approvals are owner
records, written only by the runner from the owner's own message: an acknowledgement per schematic sheet, an acceptance
of one named non-PASS item, a stage approval per review gate, a fabrication authorization (package, quantity, variant)
and a withdrawal. Each record carries a reference to the owner's actual message, the exact quote, an explicit scope and
the sealed artifact it applies to. Silence or "looks good" is no record; a failing gate never becomes a pass by
acceptance. Ordering is never automated. Details: `docs/owner-approval.md`.

## Status

**Not validated.** Nothing below is evidence that the pipeline works from this repository.

What was run on this copy (2026-12-15 and 2026-12-16, Windows, Python 3.13):

- Every Python file under `pcb/` byte-compiles (syntax check, in memory).
- `pcbsys` offline tests, everything (`pytest pcb/system/pcbsys/tests -m "slow or not slow"`; Windows 11, Python 3.13.2,
  jsonschema 4.26.0, pytest 9.0.2, no toolchain): **432 passed, 131 skipped, 0 failed, 563 collected** (quick set: 318
  passed, 131 skipped, 114 deselected). Every skip is a test that needs something that is not on this machine and prints
  its reason (`-rs`): 108 need the pinned toolchain (KiCad, the circuit and step venvs, Java), 18 need calibration,
  capability-demo, imported-library or other evidence only a toolchain run produces, 1 needs to run from a virtual
  environment, and 2 need permission to create file symlinks (not granted to this Windows account; the folder-link
  cases of the same safety checks ran, using directory junctions), and 2 are POSIX-only path cases. None of those has
  run here.
- `runner` offline tests, everything (same environment): **308 passed, 6 skipped, 0 failed, 314 collected** (quick set: 221
  passed, 5 skipped, 88 deselected).
- Not run: Python 3.12 on Windows (not installed here; the code is written for 3.12 and the pinned venvs use 3.12.13)
  and any Linux run (no usable Python environment with pytest was available). Some tests use Windows-only pieces
  (directory junctions, `%LOCALAPPDATA%` paths); whether they all skip cleanly on Linux is unknown.
- `pcbsys status CapabilityDemoPCB` ran read-only from this copy and printed the table above.
- CAD link, family `icefinder` (offline, jsonschema only; details and numbers in `docs/cad-pcb-round-trip.md`):
  `pcbsys cad-roundtrip --family icefinder` ran on this tree against contract 0.4 and exits 1: 56 checks run, 2 not run
  (no export in this tree), 15 open rows (7 owner decisions, 8 missing data), 7 DNP parts skipped. It is a plan-level
  check; its limits are listed in `docs/cad-pcb-round-trip.md`. A full `pcbsys limits` / `limits-validate` export has not
  been run on contract 0.4 (it last ran on 0.3, in a committed scratch copy).
- The offline tests of the adapter, the round-trip check and the supplier configuration
  (`test_limits_icefinder.py`, `test_cad_roundtrip_icefinder.py`, `test_provider.py`) are part of the counts above.
- The installer changes described under "Install the toolchain" (opt-in switches, repo-local plugin copy, the
  self-test that skips or reports instead of failing) were parsed by PowerShell without errors and were not executed.
- `pcbsys gate run G0 --design CapabilityDemoPCB` ran in a scratch copy without the toolchain: `FAIL`, "toolchain
  lock mismatch" (tools missing), as expected.

What was NOT run in this copy: the installer, the capability demo, the test board build, any gate run, routing,
fabrication export, previews, review records, owner records, the Fusion side of the CAD link, or anything that
contacts a supplier.

**The formal release workflow cannot finish today.** A board cannot be taken from S0 to a fabrication package with
this release, whatever you install:

| Gate | State in this release | Why |
| --- | --- | --- |
| G0 | cannot pass on a fresh checkout | `toolchain.lock.json` names capability-demo, test-board and calibration evidence files (paths and hashes) that are not shipped and that a fresh run cannot reproduce byte for byte. Generate the evidence locally and re-pin the lock; until then G0 is FAIL or BLOCKED. The only shipped file the lock hashes, `fab_rules/profiles.json`, matches its locked hash |
| G8 | always BLOCKED | no electrical-budget checker ships (`system/pcbsys/budget.py` is a stub) |
| G6, G7, G10, G11 | always BLOCKED | no checker is implemented; a design cannot supply one |
| G4, G6, G10, G11 for `icefinder` | cannot pass | the limits are `plan_only` (draft contract) |

What does work offline: the tests, `status`, `limits` / `limits-validate`, `cad-roundtrip`, and reading the code.

Known gaps in this release:

- The CAD-limits export (`pcbsys limits`) has one adapter (`pcbsys/adapters/icefinder.py`). It needs a git commit
  (the limits identity records it), so no generated limits file ships. For any other family write an adapter, or a
  limits file by hand, and check it with `pcbsys limits-validate`.
- The CAD and PCB data of `icefinder` do not agree yet (open mismatches above); the limits are plan-only. The
  contract carries the capacitor bank rule as a typed zone (`BANK`, with its polygons); two conditions of that rule are
  open owner decisions ([docs/cad-pcb-round-trip.md](docs/cad-pcb-round-trip.md)).
- The installer is experimental and its self-test cannot print `SELFTEST PASS` on a fresh checkout (blockers under
  "Install the toolchain").
- Parts-supplier snapshots are git-ignored and stay on your machine.
- No fab and no parts supplier is configured. `fab_rules/profiles.json` and the `.kicad_dru` files are example
  profiles; `parts-snapshot` and `lib-import` stop until `fab_rules/parts_source.json` is filled in; the demo boards
  carry example supplier part numbers. The review dashboard still assumes one supplier's fee model and link shape.
- No board design (intent, circuit, layout, reports) is shipped, only the two demo builds. The folder layout of a
  design is in `docs/new-board.md`.
- Windows only for the installer and path templates.
