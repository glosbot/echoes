# PCB: agent guide

> **Status: not validated.** This folder has not been run end to end from this repository (see
> the Status section of `README.md`). Expect to find and report problems on the first real run.

This folder is a code-first PCB system. You drive it through one command-line driver, `pcbsys`, and a thin runner,
`pcbrun`. You never open the KiCad GUI on a working project and you never hand-write evidence.

Specs that win over this file: `system/CONVENTIONS.md` (paths, stage / gate / review ids, statuses, invocation),
`system/SYSTEM_DESIGN.md` (the design), `system/setup/INTERFACE.md` (executables and environment),
`system/toolchain.lock.json` (pins and hashes). Live state comes only from the driver: run
`pcbsys status <Design>` first, every session. Prose, including this file, is a snapshot.

If the specs, this file and the driver's behaviour disagree, do not act on the stale side. Stop, name the conflict to
the owner, and fix the document that is wrong.

## The mandatory shell preamble

```powershell
$PCB    = "<REPO>\pcb"
$py     = "$PCB\.tools\venvs\pcbsys\Scripts\python.exe"
$pcbsys = @('-I', '-B', '-X', 'utf8', "$PCB\system\pcbsys\boot.py")      # isolated launcher
$env:KICAD_CONFIG_HOME       = "$PCB\.tools\kicad_config"                 # the repo's headless KiCad config
$env:ECHOES_FAB_3D           = "$PCB\system\libs\fab\echoes_fab.3dshapes"
$env:PYTHONDONTWRITEBYTECODE = '1'
& $py @pcbsys status <Design>
```

`pcbsys <command>` in every doc means `& $py @pcbsys <command>`. Keep the array splat: a PowerShell function wrapper
drops a bare `--` argument that `preview create` needs. Pass absolute paths for every path argument.

## Laws

1. **Evidence or it did not happen.** A gate is `PASS` only with a `pcbsys` record bound to its current inputs. Missing
   evidence is `NOT_RUN`, an incomplete check is `BLOCKED`, a changed input makes it `STALE`. Never hand-write a PASS,
   copy an old record forward, edit a record, a seal or `run_state.json`, or weaken a checker to advance a stage.
2. **No silent fallbacks.** A missing tool, input or record fails loudly with a reason.
3. **The owner's checkpoints pause dependent work.** RG-schematic blocks placement, RG-placement blocks routing,
   RG-layout blocks assembly checks, RG-prefab blocks any order. An agent review, a green DRC or elapsed time is not an
   approval. Independent work continues while a review waits.
4. **Never invent an owner quote or decision.** A waiver or ruling exists only in the owner's own words, recorded by
   the runner from the actual message. A draft is marked non-binding. A failing G8 never becomes a workflow pass.
5. **The board never edits CAD.** A needed CAD change is a numbered K-request (what, numbers, why, the failing check,
   the cheapest CAD-side alternative); the owner decides.
6. **Previews and reviews only through pcbsys.** Make a preview with `pcbsys preview create`, record a review with
   `pcbsys review record`. The owner opens only a `pcbsys preview checkout` copy in KiCad, never a working project and
   never a sealed `native/` folder: the GUI rewrites what it opens, which stales gates or breaks the seal.
7. **Headless KiCad never touches the owner's GUI config.** Every `kicad-cli` / `pcbnew` process runs with
   `KICAD_CONFIG_HOME` and `ECHOES_FAB_3D` as above. `pcbsys` sets both itself; a direct call must too.
8. **Pinned, hash-checked, user-scope installs only.** A lock / runtime mismatch is a G0 FAIL, not "try anyway".
   Freerouting runs only on the pinned JRE with telemetry disabled.
9. **Absolute Windows paths only** for uv, pip, Python and tool environment variables (never `/c/...` or a relative
   `UV_*` value; they once created a stray `C:\c` tree). Never write under `C:\c`.
10. **Never order, pay or commit** without the owner's explicit word. Never commit credentials or account responses.
11. **Single writer per file set.** Agree on ownership before editing; reviewers read and report. The per-design writer
    lock is `run_state.lock/`; never delete it while its pid lives.
12. **Scratch goes outside the design tree.** SKiDL drops `*.erc`, `*.log` and `*_sklib.py` into the working
    directory, so never run circuit scripts with the working directory inside the repo.

## Commands that only read

`pcbsys status <D>`, `gate show <G> --design <D>`, `review show <RG> --design <D>`, `tools`,
`limits-validate --design <D>`, `limits-diff <old> <new>`, `limits --design <D> --dry-run`,
`preview verify <abs folder> --design <D>`, `pcbrun state --design <D>`. Exit codes: `gate show` and `gate run` exit 0
only for PASS (read `"status"` in the JSON); the 0 / 1 / 3 / 4 checker codes belong to `check <G>`.

## Commands that write (only the owner of the target runs them)

`limits`, `gate run`, `preview create|seal|checkout`, `review record`, `flow`, `parts-snapshot`, `lib-import`,
`step-cal`, and the runner's `verify`, `preview`, `report`, `decide`. Long runs (`flow --route`, KiCad gates,
`preview create --native`, the test suites) go in the background; record the expected duration. After the same
error set repeats three times, stop that branch.

## Working loop for a design change

1. `pcbsys status <D>`; read the design's intent in `<D>/00_intent/`.
2. Edit the source (`02_circuit/`, `03_layout/`, ...). Editing a shared input (rules, lock, pcbsys, calibration) stales
   every gate that consumes it on every design; that design's writer re-runs the gates, nobody edits the old record.
3. Re-run the affected gates with `pcbsys gate run <G> --design <D>`; read the printed JSON, not just the exit code.
4. At a checkpoint, make a sealed preview, present it, and wait for the owner. Do not mark anything approved.
5. Report what ran and its exit code. A command that did not run is not evidence.

## Where things are

See `docs/architecture.md` (data flow, runtimes), `docs/run-the-pipeline.md` (recipes), `docs/owner-approval.md`,
`docs/new-board.md` (design folder layout, adding a board), `docs/troubleshooting.md`,
`docs/cad-pcb-round-trip.md` (who publishes which CAD / PCB file, `pcbsys cad-roundtrip`, open mismatches),
`docs/your-own-fab-and-supplier.md` (fab profile and parts supplier are configuration; nothing is built in).
