# Echoes Driver: agent guide

Echoes Driver lets you design physical parts in code. You edit Python and a written
design intent; a driver running **inside** Fusion 360 builds the geometry and reports
back. You never click in the Fusion window.

This file is the entry guide for any agent. Section 1 sets up a machine. Section 2 is
the daily work loop. Section 3 is the rules. Section 4 is what goes wrong.

For the deeper manual, read [the agent folder's map](.agent/README.md): end-to-end
operations (new family, design change, debugging, manufacturability review, release),
copy-paste actions, and the design and manufacturing skills.

---

## 1. Set up this machine

Prerequisite: Autodesk Fusion is installed. Nothing else is assumed.
Every step is one command, is safe to run twice, and ends in a checkable result.

Run every command from the repo root. On Windows (PowerShell) `python` below may be
`py -3.13` (any 3.10 or newer); on macOS use `python3`.

| # | Run | Expect |
|---|---|---|
| 1 | Windows: `powershell -ExecutionPolicy Bypass -File setup/bootstrap.ps1`<br>macOS: `bash setup/bootstrap.sh` | Exit code 0 and `bootstrap ok`. It creates `.venv` in the repo and installs the CLI there. Last line is JSON from `doctor --pre-install`: `"blocking": []`; the checks in `"setup_pending"` (add-in, config, exec, server, token) are expected to fail until steps 3 and 4. A nonzero exit code is a real failure: read the `bootstrap FAILED:` line |
| 2 | `python cli/echoes.py doctor --json` | A list of checks, each `{name, ok, detail, fix}`. Run the `fix` of any failed check |
| 3 | `python cli/echoes.py install` | The add-in is copied into Fusion's AddIns folder and `config.json` exists. The output states that exec is ENABLED (see below). A changed installed copy is moved to a backup, never deleted; the output names the folder |
| 4 | Start Fusion (or restart it if it was already open) | **Human step:** the user signs in if Fusion asks. The driver add-in starts with Fusion |
| 5 | `python cli/echoes.py health --wait 120` | `ok: true` |
| 6 | `python cli/echoes.py verify hello_box` | A line `VERIFY:{"pass": true, ...}` and exit code 0 |

`echoes <command>` in the rest of this guide is the same as `python cli/echoes.py <command>`.
The short form works inside the activated `.venv` (`.venv\Scripts\Activate.ps1`, macOS:
`source .venv/bin/activate`). The CLI works from a checkout only; a plain `pip install`
stops with a message saying so.

**Exec.** `echoes install` enables `POST /api/exec` (`"allow_exec": true` in
`config.json`) because `echoes verify` and the work loop need it, and prints that it did.
It means anything that holds the driver's token can run Python inside Fusion. The owner
can turn it off with `echoes install --no-exec` (back on: `--exec`; restart Fusion after
either). `echoes doctor` reports the state in its `exec` check. If `verify` or `exec`
answers `exec is disabled ... "allow_exec"`, ask the owner; do not change it yourself.

What you may ask the human for: signing in to Fusion, starting or restarting Fusion,
and enabling the `EchoesDriver` add-in once in *Utilities → Add-Ins* if it did not start
by itself. Ask for nothing else, and do not try to do these through the GUI yourself.

Where things live (resolved by the CLI; do not hardcode them):

| Item | Windows | macOS |
|---|---|---|
| Fusion AddIns folder | `%APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns` | `~/Library/Application Support/Autodesk/Autodesk Fusion 360/API/AddIns` |
| Driver config, token, logs | `%APPDATA%\EchoesDriver` | `~/Library/Application Support/EchoesDriver` |

---

## 2. The work loop

1. **Read the intent.** `families/<family>/intent.md` is the source of truth for what
   the design must do. Read it and the component code before changing anything.
2. **Edit.** Geometry lives in `families/<family>/01_components/`. Parameters are
   declared in `02_models/<id>_model.py` → `get_model_schema()`.
3. **Keep three things in sync.** A parameter or geometry rule changes in the intent,
   in the component defaults, and in the schema, in the same change.
4. **Build and verify.** `echoes verify <family>` runs the family's verify payload inside
   Fusion and prints one line: `VERIFY:{"pass": true|false, "errors": [...]}`.
5. **Report.** Say what you changed, the exact `VERIFY:` line, and what you did not test.

Useful commands:

```
echoes health                 is the driver up
echoes models                 list model ids found in the families roots
echoes schema <model_id>      the parameter contract
echoes generate <model_id> --set key=value ...
echoes exec --file payload.py submit Python to run inside Fusion, poll for the result
echoes result <job_id>
echoes reload                 developer tool: reload the add-in inside the running Fusion (needs exec)
```

### How execution works

Requests become jobs. Fusion runs each job on its main thread, one at a time. A
`timeout` only limits how long the HTTP call waits, not the job; a job cannot be
cancelled. So:

- Submit anything slow without waiting, then poll the result. The CLI does this for you.
- A large family can take minutes to build. Know the family's normal build time (its
  README states it) before deciding something is wrong.
- If the driver stops answering, **stop**. Do one status check, then tell the user.
  Do not retry in a loop: each stuck request makes it worse. Recovery is restarting Fusion.

### Writing a verify payload

A payload is Python that runs inside Fusion. It must:

1. Work in a driver-owned scratch document (`document_ops`), never the user's document.
2. `importlib.reload` the family's modules. Fusion caches Python aggressively.
3. Build parameters from `get_model_schema()` defaults, then override what the test needs.
4. Build, then check body count, `isSolid`, bounding boxes against expected math, and
   `pointContainment` probes: material where it must exist, void where an opening must
   stay open. Probe the feature **and** its neighbours.
5. Print exactly one `VERIFY:{...}` line.

When iterating on one component of a large family, build that component alone, then
run the full build once at the end to catch cross-part effects.

---

## 3. Rules

- **Never drive the Fusion GUI.** No clicking, no screenshots-and-mouse. Use the API.
- **Never destroy the user's work.** Do not clear, close or save a document the driver
  did not create. The driver enforces this on its own routes: `generate`, `clear`, focus
  switches and document `close` refuse any document it does not own (409), there is no
  override, and a `force` key is an error (400). Code you send to `exec` is not checked:
  that part is on you. Build through `echoes generate` or after `driver.ensure_scratch("<name>")`.
- **No modal dialogs in code.** `ui.messageBox` freezes Fusion when called through the
  API. Raise an exception or print a traceback instead.
- **No silent fallbacks.** If an input is missing or a check cannot run, fail loudly.
- **The schema is the contract.** The palette, the API and the tests all read
  `get_model_schema()`. Defaults in component code must match it.
- **Units.** Helpers ending in `_mm` take millimetres. The raw Fusion API uses
  centimetres.
- **Scratch output** goes in a family's `out/` folder or the OS temp folder, never in
  the source tree.
- **Report only what ran.** Never say a check passed if it did not run.
- **One Fusion.** Do not launch a second Fusion instance.

---

## 4. Known traps

- **`participantBodies` needs a plain Python list** of bodies. Use the ops helpers; a
  swallowed error there makes a cut affect every body.
- **Do not guess a sketch plane's axes.** On the XZ and YZ planes, sketch (u, v) does
  not map to model axes the way you expect. Convert points with
  `sketch.modelToSketchSpace()`.
- **A cut that lands in empty space does not fail.** The feature reports healthy with
  zero faces. This is why probes must check neighbours too.
- **Overlapping sketch shapes fragment into many profiles** and slow booleans. Draw one
  closed outline per shape.
- **Bounding boxes include add-on features** such as rails and bosses.
