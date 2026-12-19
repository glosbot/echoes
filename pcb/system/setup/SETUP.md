# PCB toolchain setup (reproducible)

Authority for versions and hashes: `../toolchain.lock.json` (written by the environment installer only).
Exact invocation: `INTERFACE.md`. Everything is user scope; no administrator prompt is needed.
The engine folder is `pcb\system`; the demo
boards are `pcb\CapabilityDemoPCB` and `pcb\TestBoard1LedPCB`.

## What the installer writes outside the repository

Read this before you run it. The installer was not run from this repository (see Status), so this section describes
what the script is written to do.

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

## One command

> **Experimental.** The installer has never been executed from this repository (PowerShell parses it without errors,
> nothing more). Expect to debug it.

Known self-test blockers (the self-test prints `SELFTEST INCOMPLETE`, not `PASS`, until they are cleared):

| Blocker | Effect | Cleared by |
| --- | --- | --- |
| `pcb/TestBoard1LedPCB/lib/Echoes_FAB.pretty` is not shipped (fetched from the parts supplier you configure) | test board build is skipped | fill in `pcb/system/fab_rules/parts_source.json`, run `pcb/TestBoard1LedPCB/lib/fetch_lib.py` |
| `toolchain.lock.json` names capability-demo, test-board and calibration evidence files that are not shipped | G0 reports FAIL ("toolchain lock mismatch") or BLOCKED | run the demo and the calibrations locally, then re-pin the evidence paths and hashes in the lock |
| the lock pins executable hashes and paths recorded on another machine | step 6 (verify against the lock) is unproven here | compare the `pcbsys tools` output with the lock |

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "<REPO>\pcb\system\setup\install_tools.ps1"
# -VerifyOnly install nothing: re-seed the repo-local headless config +.tools\paths.json,
# verify against the lock, then the self-test (steps 5-7 only)
# -SkipSelfTest skip the self-test (test-board build + G0 gate run)
# -KiCadVersion 9.0.9 install another pinned KiCad 9.0.x (KiCad must be closed)
# -ConfigureUserKiCad OPT-IN (default off): also change your own GUI KiCad preferences and install the GUI plugin (table above)
# -ReplaceUserKiCad OPT-IN (default off): allow replacing an existing per-user KiCad 9.0.x of another patch version
# -WithAtopile also build the atopile 0.15.9 probe venv (crashes on this CPU)
```

The installer is written to be idempotent. It exits 1 with `INSTALL_FAILED: <reason>` on any failure, and prints
`INSTALL_OK` last. First, the comparison with the lock: KiCad commit, pcbnew
version, Java 25.0.4.1+1, jar sha, and each venv's Python 3.12.13, imports and `uv pip check`.
Second, unless `-SkipSelfTest` is given, the experimental self-test: `TestBoard1LedPCB\build.py --selftest`
(writes only `TestBoard1LedPCB\results\<stamp>\`; skipped with a message when `lib\Echoes_FAB.pretty` was not fetched) plus `pcbsys gate run G0 --design CapabilityDemoPCB`
(through `system\pcbsys\boot.py`; writes a G0 record and `run_state.json` in the board and takes its
writer lock). G0 is reported, and a G0 that is not PASS does not fail the install (table above). The last line is
`SELFTEST PASS` (build ran, G0 PASS), `SELFTEST INCOMPLETE` (build skipped or G0 not PASS) or `SELFTEST FAIL` (the
build ran and failed; exit 1).

**`-VerifyOnly`** (after a repo move or an engine rename, or as a health check) installs nothing and
touches no user location: no network or disk checks, no KiCad install (a KiCad other than the pin
FAILs), no `%APPDATA%\kicad\9.0` writes and no `kicad_quiet.py` (those need `-ConfigureUserKiCad` in a full install anyway), no downloads, no `uv python install`,
no `uv pip sync`. It resolves the installed tools, re-seeds the headless lib tables and `ECHOES_FAB_3D`
(`headless_kicad_config.py`, prints `HEADLESS_CFG_OK` with `no change` when nothing moved) and
`.tools\paths.json`, verifies against the lock, and runs the self-test unless `-SkipSelfTest`. Intended
result (not run from this repository): `-VerifyOnly -SkipSelfTest` ends `INSTALL_OK` (exit 0).
Every download goes to `<file>.part`, is SHA256-checked, and only then is moved into place.
The full header of `install_tools.ps1` lists every step and every location it writes.

Prerequisites (checked; each failure gives a clear message): 64-bit x64 Windows 10 1809+ or 11,
Windows PowerShell 5.1+, git on PATH, >= 12 GB free on the `%LOCALAPPDATA%` drive and >= 4 GB on
the repo drive, github.com reachable, safe destination paths (the repository not under `C:\c`, every `UV_*` value inside `pcb\.tools`), KiCad closed when KiCad must be (re)installed. An existing
per-user KiCad 9.0.x of another patch version stops the installer unless `-ReplaceUserKiCad` is given.
winget is not needed. KiCad comes from the official GitHub release asset, which is what winget
fetches, and winget has no 9.0.9 manifest. Other KiCad installs are reported and left alone: a
machine-wide KiCad in Program Files, or KiCad 10 under `Programs\KiCad\10.0`.

Fresh machine or another repo location: the lock's `tools.*.path` values are this machine's
absolute paths and are descriptive only. pcbsys resolves tools from `.tools\paths.json` (written for
this repo location) or the lock's `portable_paths` templates, compares sha256 and the KiCad commit,
and checks that the seeded headless lib tables point at this repo (SYSTEM_DESIGN 12a; a relocated
checkout passes G0 in `pcbsys/tests/test_portable_env.py`). After moving the repo, run the installer
with `-VerifyOnly` before any gate.

| Step | Pinned | Where |
| --- | --- | --- |
| KiCad (symbols, footprints, 3D models, kicad-cli, bundled pcbnew Python 3.11.5) | the lock's `tools.kicad.version` (today 9.0.8; 9.0.9 prepared) from the official GitHub release exe, `/S /currentuser` | `%LOCALAPPDATA%\Programs\KiCad\9.0` |
| KiCad global `sym-lib-table` / `fp-lib-table` if missing (full install, only with `-ConfigureUserKiCad`) | KiCad's template | `%APPDATA%\kicad\9.0` |
| Headless KiCad config home (use `KICAD_CONFIG_HOME`; also `-VerifyOnly`) | template tables + global `echoes_fab` entries (`system\libs\fab`) + `ECHOES_FAB_3D` | `pcb\.tools\kicad_config\9.0` |
| KiCad GUI prompts off (`kicad_quiet.py`), only while KiCad is closed (full install, only with `-ConfigureUserKiCad`; default off) | data-collection and update prompts suppressed, not opted in; update checks off | `%APPDATA%\kicad\9.0\kicad_common.json`, `kicad.json` |
| uv (standalone) | 0.11.28 | `pcb\.tools\uv` |
| Temurin JRE (portable) | 25.0.4.1+1 | `pcb\.tools\jre` |
| Freerouting | 2.4.1 jar | `pcb\.tools\freerouting` |
| Fabrication Toolkit (bennymeg) | 5.3.1 | `pcb\.tools\fabtoolkit` (the pipeline uses `pcb\.tools\fabtoolkit\plugins\fabrication_toolkit`); `Documents\KiCad\9.0\scripting\plugins\fabrication_toolkit` only with `-ConfigureUserKiCad` |
| CPython (uv, `--no-registry`) | 3.12.13 | `pcb\.tools\uv-python` |
| venv `circuit` | `requirements-circuit.lock.txt` (94 pkgs, hashed): SKiDL 2.3.0, kicad-sch-api 0.5.6, pymupdf 1.26.4, jsonschema 4.26.0, easyeda2kicad 1.0.1 | `pcb\.tools\venvs\circuit` |
| venv `step` | `requirements-step.lock.txt` (13 pkgs, hashed): cadquery-ocp 7.8.1.1.post1 | `pcb\.tools\venvs\step` |
| venv `pcbsys` (driver + checkers) | `requirements-pcbsys.lock.txt` (12 pkgs, hashed): jsonschema 4.26.0, pytest 9.1.1 | `pcb\.tools\venvs\pcbsys` |

Venvs are installed with `uv pip sync --require-hashes --build-constraints build-constraints.txt`
(skidl is sdist-only; setuptools/wheel build pins). The `requirements-*.txt` files are the top-level
inputs; to change a pin, edit one, then regenerate its lock with
`uv pip compile requirements-X.txt --python-version 3.12 --python-platform x86_64-pc-windows-msvc --generate-hashes -o requirements-X.lock.txt`
(run from `setup\` in PowerShell with the absolute `UV_*` env of the lock), re-run the demo, and update the lock.

`pcb/**/.tools/` is git-ignored. Existing Python 3.10/3.11, Java 17/21, PlatformIO (and its
uv) and Fusion are untouched.

## Verify

Read-only first (any agent; PowerShell):

```powershell
$PCB = "<REPO>\pcb"
$py = "$PCB\.tools\venvs\pcbsys\Scripts\python.exe"
$env:KICAD_CONFIG_HOME = "$PCB\.tools\kicad_config"
$env:ECHOES_FAB_3D = "$PCB\system\libs\fab\echoes_fab.3dshapes"
Test-Path 'C:\c' # unchanged from before the run (the installer fails if the run created it)
& $py -I -B -X utf8 "$PCB\system\pcbsys\boot.py" tools # last line "toolchain.lock.json: consistent"
powershell -NoProfile -ExecutionPolicy Bypass -File "$PCB\system\setup\install_tools.ps1" -VerifyOnly -SkipSelfTest # INSTALL_OK
```

The pcbsys test suite (563 tests collected; the quick set, 449 of them, takes about 3.5 min, everything about 11 min; writes only temp dirs):

```powershell
Push-Location "$PCB\system"; & $py -B -m pytest pcbsys\tests -q -p no:cacheprovider -m "slow or not slow"; Pop-Location   # without -m: the quick set only
```

Evidence-writing builds (environment owner only; each writes a new `results\<stamp>\`). All three set
`KICAD_CONFIG_HOME` and `ECHOES_FAB_3D` themselves:

```powershell
& "$PCB\.tools\venvs\circuit\Scripts\python.exe" "$PCB\CapabilityDemoPCB\run_demo.py" # S0 demo, 37 steps, ~45 s; a G0 input: stales every design's G0
& "$PCB\.tools\venvs\circuit\Scripts\python.exe" "$PCB\TestBoard1LedPCB\build.py" --selftest # test board, 41 steps, results only
& "$PCB\.tools\venvs\circuit\Scripts\python.exe" "$PCB\TestBoard1LedPCB\build.py" # full test board, ~2 min: DELETES and rewrites kicad\ and review\
& "$PCB\.tools\venvs\circuit\Scripts\python.exe" "$PCB\system\pcbsys\tests\fixtures\multiunit_lm393\run_fixture.py" # multi-unit schematic fixture
```

Before the next FULL test-board build, move `TestBoard1LedPCB\kicad\testboard_1led-backups\` out of `kicad\`: the
build `rmtree`s `kicad\`, and that folder holds the zip the current `.kicad_pro` was restored from after a KiCad GUI
rewrite.

## Moving KiCad to 9.0.9 (prepared, not done)

The 9.0.9 installer is downloaded and verified (`.tools\downloads\kicad-9.0.9-x86_64.exe`,
sha256 `7f1d315c...6132`, commit `92e7567e`). Installing over a running KiCad is refused. Steps:
1. Close KiCad, and make sure no pipeline run is using kicad-cli or KiCad's python.
2. `install_tools.ps1 -KiCadVersion 9.0.9` (replaces 9.0.8 in the same per-user folder).
3. An agent re-runs the evidence-writing verify builds and then moves `tools.kicad` in the lock to 9.0.9
   (the installer's final check fails until the lock names 9.0.9, by design).

## Gotchas found during setup

- **Nothing may ever be written under `C:\c`.** Windows uv treats a Git-Bash path (`/c/Users/...`)
  or a relative `UV_*` value as `C:\c\...`. Prevention: the lock's `UV_*` values are absolute Windows
  paths, and the installer refuses any value that starts with `/` or resolves outside `pcb\.tools`. It also
  refuses a repository that itself lies under `C:\c`, and fails if the run creates `C:\c`. An existing
  `C:\c` folder is left untouched. Run uv only from PowerShell, or `cygpath -w` every path in Bash.
- `kicad-cli sch erc` segfaults (exit 139 / 0xC0000005) when the config home has no
  `sym-lib-table`, for example on a fresh install that never opened the GUI, or with an unseeded
  `KICAD_CONFIG_HOME`. The installer seeds the headless home (and your GUI config only with `-ConfigureUserKiCad`).
- Headless pcbnew/kicad-cli rewrite `kicad_common.json` in the config home (e.g. `system.working_dir`).
  Headless runs therefore set `KICAD_CONFIG_HOME=pcb\.tools\kicad_config`. This was verified:
  the user's `%APPDATA%\kicad\9.0\kicad_common.json` was not modified.
- Freerouting 2.4.x needs Java 25 (class version 69). The system Java 21 fails.
- Freerouting keeps settings in `%APPDATA%\freerouting\freerouting.json`, and its persisted default
  is `allow_telemetry: true`. Every run passes `--profile.allow_telemetry=false
  --usage_and_diagnostic_data.disable_analytics=true`.
- PowerShell 5.1 split an absolute lock-file path containing `<user>` when passing it to
  `uv pip sync`. The installer passes lock files by relative name from `setup\`.
- PowerShell 5.1 with `$ErrorActionPreference='Stop'` turns redirected native stderr
  (e.g. `java -version 2>&1`) into a terminating error. The installer captures it with a local
  `Continue`.
- `uv python install` registers Pythons in HKCU (PEP 514) unless `--no-registry` /
  `UV_PYTHON_INSTALL_REGISTRY=0` is used; the installer now does. Keys created earlier
  (`HKCU\Software\Python\Astral\CPython3.12.13`, `CPython3.14.6`) are harmless; removing them is the owner's call.
- atopile 0.15.8/0.15.9 wheels crash on this CPU (0xC000001D). See the lock's `circuit_authority_decision`.

## Gotchas found later

- **After a repo move.** The headless config and `.tools\paths.json` hold absolute engine paths: after any move
  run `install_tools.ps1 -VerifyOnly` before a gate, or G0 FAILs on the seeded lib tables. If your own KiCad
  Preferences define `ECHOES_FAB_3D` or an `echoes_fab` library, point them at this checkout yourself (agents never
  edit `%APPDATA%\kicad`).
- **KiCad GUI rewrites what it opens.** Opening a `.kicad_pro` in the GUI rewrote it (full default settings)
  and added `.kicad_prl` and `*-backups\` - for both the board working project and the test
  board. Those per-user files are git-ignored; the rewritten `.kicad_pro` is a real change. The owner therefore
  opens only a `pcbsys preview checkout` copy (`CONVENTIONS.md` 4), never a working project.
- **Long test paths.** The suite passes with a 205-character `--basetemp`; at 218 characters git's own
  "Filename too long" in fixture `git init` calls fails 9 tests (a test-environment limit).
