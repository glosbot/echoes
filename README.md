# Echoes

**Design real things in code. Let an agent build and prove them.**

![IceFinder pendant, built and checked from code](docs/assets/icefinder.jpg)

Echoes lets a person or an AI agent design physical parts in Fusion 360 by editing Python
instead of clicking. Every change ends in one line:

```
VERIFY:{"pass": true, "errors": []}
```

Overview with pictures: [docs/index.html](docs/index.html) · [Intro](docs/intro.html) · [Get started](docs/start.html) · [Why](docs/why.html) · Roadmap: [docs/roadmap.html](docs/roadmap.html) · [Inventory](docs/inventory/index.html)

## Filament inventory

Open [Inventory](docs/inventory/index.html) in a browser. Start with an empty shelf, add a colour or import your own library. Edits stay in this tab until you save a browser copy or a JSON backup; nothing auto-saves. Keep backups outside the checkout. See the [inventory guide](docs/inventory/guide.html).

## What is in the box

| Part | Where | State |
|---|---|---|
| **Echoes Driver**: Fusion add-in, local server, parameter panel | `driver/` | builds and verifies in Fusion (Windows) |
| **CLI**: `echoes doctor · install · reload · generate · verify · render …` | `cli/echoes.py` | 299 driver tests pass (Windows) |
| **Example designs**: `hello_box`, `te_sign`, `icefinder` | `families/` | see each README |
| **Agent manual**: operations, actions, skills, templates | `AGENTS.md`, `.agent/` | commands checked against code |
| **PCB pipeline**: boards as code, gates, owner approvals | `pcb/` | **not validated**, preview only |

## Quick start

You need Fusion 360 and Python 3.10 or newer. Nothing else.

Windows (PowerShell), from the cloned folder:

```powershell
python cli/echoes.py doctor             # names a fix for anything that is wrong
python cli/echoes.py install            # copies the add-in into Fusion and enables /api/exec (it says so; --no-exec turns it off)
# start or restart Fusion 360
python cli/echoes.py health --wait 120
python cli/echoes.py verify hello_box   # expect VERIFY:{"pass": true, ...}
```

If `python` is not found, use `py -3.13` in its place (any 3.10 or newer).

macOS (Terminal), from the cloned folder:

```bash
python3 cli/echoes.py doctor
python3 cli/echoes.py install
# start or restart Fusion 360
python3 cli/echoes.py health --wait 120
python3 cli/echoes.py verify hello_box
```

Before `install` and Fusion start, `doctor` lists the add-in, config and server checks as
`todo`; that is expected. Re-run `install` and restart Fusion after changing anything under
`driver/addin/`; with Fusion running, the developer tool `echoes reload` does both in place (it
needs exec on, refuses while a job runs; the first install still needs a Fusion start). If you changed files inside the installed add-in copy, `install` and
`uninstall` move that copy to a dated backup folder next to Fusion's AddIns folder instead
of deleting it, and print where.

Optional: `setup/bootstrap.ps1` (Windows) or `setup/bootstrap.sh` (macOS) creates `.venv`
with a short `echoes` command. After activating it (`.venv\Scripts\Activate.ps1` or
`source .venv/bin/activate`), `echoes <command>` is the same as `python cli/echoes.py <command>`.
The CLI runs from a checkout only.

## The loop

`echoes` below means `python cli/echoes.py` (or `echoes` in the activated `.venv`).

| Step | Command |
|---|---|
| See a design's parameters | `echoes schema <model_id>` |
| Build it | `echoes generate <model_id> --set key=value` |
| Prove it | `echoes verify <family>` |
| Look at it | `echoes render` |

`generate` builds `hello_box` and `te_sign_v3`. `icefinder_v0` is a fixed design built by its own
build and checks: `echoes verify icefinder`, or one click on **Build** in the panel (several minutes).
The plan files it reads ship with the repository; re-run
`python -B -X utf8 families/icefinder/05_tests/make_verify_snapshots.py` (needs numpy) only after
changing its layout, contract or board inputs (the build refuses stale ones and says so).
`echoes generate icefinder_v0` fails and says so; `echoes models` marks it. The panel lists the designs
it can build: parametric ones with sliders and Generate, fixed ones with one Build button.

Start with [families/hello_box](families/hello_box/README.md): one component, six parameters,
five minutes. To add your own designs without putting them in this repository, use
**My designs** in the panel ([driver/README.md](driver/README.md)).

## Safety

- Listens on `127.0.0.1` only; every call that changes something needs a token that is new at each start.
- Builds only in unsaved documents the driver created. Its build, clear, focus and close routes refuse your own documents, including a scratch document once you save it; there is no override. Python sent to `exec` is not restricted by this.
- `/api/exec` runs Python inside Fusion with your permissions. It is a stated choice at install; `echoes install --no-exec` turns it off.
- `install` may also remove a stale duplicate registration of the add-in from Fusion's script list. It does that only while Fusion is closed (while it runs, `install` stops and asks you to close it) and writes a `.echoes-backup` copy of each edited file first.
- Only load design families you trust. Details: [SECURITY.md](SECURITY.md).

## Tests

```
python tools/check.py                    # about 20 seconds, no Fusion, no dependencies
python tools/check_integrity.py          # hash-bound files are intact
```

Each family has its own offline tests under `families/<name>/05_tests/`. Geometry is proven
inside Fusion with `echoes verify`.

## Status

| Area | State |
|---|---|
| Driver and CLI | tested on Windows; bootstrap scripts run on Windows; macOS untested |
| `hello_box` | verified in Fusion |
| `icefinder` | `echoes verify icefinder` passed in Fusion on Windows on 2026-12-15 against contract `4616af7f7e6f` (54 passing gates; one report-only antenna-cable overlap of 2.31 mm³ is open; scope in the [intent](families/icefinder/intent.md), section 8). R4, R7 and R8 diverge from the requirements and R9 and R11 remain open (section 3.1) |
| `te_sign` | 358 offline tests pass; back panel verified in Fusion; full build not re-run for this release |
| PCB pipeline | **not validated**: offline tests only. See [pcb/README.md](pcb/README.md) |
| CI (GitHub Actions) | workflow runs on every push to main and every pull request (ubuntu) |

## Licence

Code AGPL-3.0-or-later, designs CERN-OHL-S-2.0, docs and pictures CC-BY-SA-4.0.
Which path is which: [LICENSING.md](LICENSING.md). Third-party parts: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
