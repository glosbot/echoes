# Action: run a Python payload inside Fusion

The main tool for anything the schema-driven build cannot express: isolated builds,
probes, measurements, camera, exports.

## Commands

```
echoes exec --file path/to/payload.py            # submit, poll, print output (deadline 900 s)
echoes exec --file payload.py --no-wait          # prints: queued job <id>
echoes exec --file payload.py --deadline 1200
echoes exec --code "print(app.activeDocument.name)"
echoes exec --file -                             # read the payload from stdin
echoes result <id>                               # status, output so far, error
echoes exec --file payload.py --json             # one JSON object: {"job": {...}, "ok": ...}
```

Keep payload files in the family's `out/` folder or the OS temp folder, never in the
source tree (reusable ones belong in `05_tests/`).

## What the payload sees

| Global | Is |
|---|---|
| `app` | The Fusion `Application` |
| `adsk`, `adsk_core`, `adsk_fusion` | The Fusion API modules |
| `driver` | The server object: `driver.ensure_scratch(name)`, `driver.scratch_design(info)`, `driver.load_model(model_id)`, `driver.make_params(model_id, **overrides)`, `driver.pump()` |
| `log(msg)` | Append a line to the job's `logs` |
| `progress(msg, pct=None)` | Set the job's progress, print a `PROGRESS:` line, let Fusion repaint |
| `ops_dir`, `families_roots` | Paths of `driver/ops` and the configured families roots |
| `_result` | Assign it to return a JSON-able value as the job's `result` |

`print()` goes to the job's `stdout`.

## Skeleton (copy this)

```python
import json, traceback
errors = []
try:
    info = driver.ensure_scratch("my_task")             # driver-owned document, now active
    design = driver.scratch_design(info)                # the active design, proven to be that document
    root = design.rootComponent
    mod, model_cls = driver.load_model("hello_box")     # sys.path + reload of changed modules
    params = driver.make_params("hello_box", width=80)  # schema defaults + overrides
    if params.unknown_keys:
        raise ValueError("unknown parameter(s): %s" % params.unknown_keys)
    progress("building", 10)
    if model_cls(root).build_artifact(params) is not True:
        errors.append("build_artifact did not return True")
    progress("checking", 80)
    # ... checks: see 07_probe_geometry.md ...
except Exception:
    errors.append("exception: " + traceback.format_exc())
print("VERIFY:" + json.dumps({"pass": not errors, "errors": errors}))
```

## Rules for payload code

| Rule | Reason |
|---|---|
| Call `driver.ensure_scratch(...)` before anything that builds or clears | Model builds clear the root component of the active design |
| Take the design from `driver.scratch_design(info)`, never from `app.activeProduct` | It raises unless the active document is exactly the scratch document, so a refused or lost activation cannot send the build into a person's design |
| Call `driver.load_model(...)` before importing family modules | It puts the family folders and `driver/ops` on `sys.path` and reloads edited modules |
| Parameters only from `driver.make_params(...)` | Never hand-roll defaults; the schema is the contract |
| No `ui.messageBox`, no `input()`, no dialog of any kind | It blocks Fusion's main thread and the driver with it |
| No `time.sleep` loops, no network waits | The whole of Fusion is frozen while your payload runs |
| Print **one** `VERIFY:` line if the payload is a check | The CLI rejects output with more than one |
| Call `progress(...)` between long stages | You can then see the stage with `echoes result <id>`; it also keeps the window alive |
| Do not close, save or rename documents | Not yours to manage ([action 11](11_scratch_documents.md)) |

## Behaviour to know

- Jobs run one at a time on Fusion's main thread. There is no cancellation.
- `progress()` lets Fusion handle input. If someone switches the active document at
  that moment the job stops with `409 the active document changed ...` instead of
  building into the wrong document. Ask the person not to switch documents during a
  run, then resubmit once.
- An uncaught exception ends the job with `status: error` and the traceback in `error`
  and at the end of `stdout`.
- Output is capped at 1,000,000 characters; print summaries, not dumps.
- The payload source is limited to 8 MB.
- Exec runs only when the driver config holds `"allow_exec": true` (a real JSON
  boolean). Otherwise this action answers `HTTP 403` and the CLI prints an error naming
  `"allow_exec"`. `echoes doctor` shows the state in its `exec` check. Turning it on is
  the owner's decision (`echoes install --exec`), not yours.
- `HTTP 429 job queue is full`: 64 jobs are already waiting. Do not retry in a loop.

## Raw route

`POST /api/exec` with `{"code": "...", "wait": false}` → `{"job_id": ...}`; then
`GET /api/result/<job_id>`. In Python use `driver/client/echoes_client.py`:
`ec.submit_exec(code)`, `ec.wait_result(job_id)`, `ec.parse_verify(res["stdout"])`.
