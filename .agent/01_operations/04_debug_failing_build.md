# Operation: debug a failing build

Rule zero: **know the family's normal build time before deciding something is wrong.**
`hello_box` builds in seconds; `te_sign_v3` takes about eight minutes; `icefinder_v0`
takes several minutes. The family README states it.

## Triage

| Symptom | Likely cause | Go to |
|---|---|---|
| `cannot reach ...` / `no server.json` | Fusion or the add-in is not running | A |
| `HTTP 401` | Stale token (Fusion was restarted mid-session, or env override) | A |
| `timeout: job ... still 'running' after ...s` | The job is slow, or Fusion is wedged | B |
| `job ...: error` with a Python traceback | Your code | C |
| `HTTP 409 refusing to generate / clear` | Active document is not driver-owned | D |
| `HTTP 409 the active document changed while the job was running` | Someone switched documents during a `progress()` pump | D |
| `no VERIFY line in the payload output` | Payload crashed before printing, or printed two lines | C |
| `VERIFY:{"pass": false, ...}` | Geometry is wrong, or the expectation is | E |
| Build passes, part is wrong | A check is missing | E |
| Edit has no effect | Module not reloaded | F |
| `exec is disabled ... "allow_exec"` (HTTP 403) | `allow_exec` is not `true` in `config.json` | Ask the owner; do not flip it yourself. The owner's fix: `echoes install --exec`, restart Fusion |
| `HTTP 400 'force' is not supported` | A request carried a `force` key | D |
| `HTTP 429 job queue is full` | Too many jobs are waiting (limit 64) | Stop submitting; look at `GET /api/queue` once, wait for the running job |
| `HTTP 503 server busy` | Too many requests are open at once (limit 32) | Stop; you are polling or waiting in parallel. One request at a time |
| Server does not start; `addin.log` says `malformed driver config` | A boolean key in `config.json` is not a JSON `true` / `false` (for example `"false"` in quotes) | `echoes doctor` names the key; the owner fixes it or runs `echoes install --exec` / `--no-exec` |

## A. Driver not reachable

1. `echoes health` once.
2. `echoes doctor` and read the failed checks.
3. If Fusion is not running or needs a restart: **ask the person.** Do not loop.

## B. Slow or wedged

1. Do **not** resubmit. The first job is still running; a second one only queues behind it.
2. One look at the queue ([action 01](../02_actions/01_health_and_queue.md)). It is
   answered without touching Fusion, so it works while a job runs.

| Queue says | Meaning | Do |
|---|---|---|
| `running` with `seconds` within the family's normal time | Just slow | Wait; poll `echoes result <job_id>` at a relaxed interval |
| `running` far past normal time | Runaway feature or infinite loop | Stop. Tell the person; recovery is restarting Fusion |
| `running: null`, `queued > 0`, `stats.fires` grows but `stats.events` does not | Fusion's main thread is not taking wake-ups (a dialog is open, or Fusion is busy outside the driver) | Stop. Ask the person to look at the Fusion window |
| Connection refused after it worked | Fusion is frozen or gone | Stop. Ask the person |

3. `echoes result <job_id>` shows the partial stdout of a running job, including
   `PROGRESS:` lines. That tells you which step it is in.

## C. Python error in the job

1. Read the error: `echoes result <job_id>` or the log file
   ([action 10](../02_actions/10_read_job_logs.md)).
2. Common causes:

| Error text | Cause |
|---|---|
| `ModuleNotFoundError` for a family module | Payload did not call `driver.load_model(...)` first (it puts the family folders on `sys.path`) |
| `'NoneType' object has no attribute ...` right after `get_profile(...)` | The sketch has no such profile: open loop, or wrong index ([skill 02](../03_skills/02_sketch_and_feature_traps.md)) |
| `participantBodies` type error | Passed an `ObjectCollection`; use the `design_ops` helpers |
| Feature fails "no target body" | Join or cut found nothing to act on: wrong plane, wrong direction, or wrong units |
| `expected exactly one VERIFY line, found N` | The payload, or a module it runs, prints a second `VERIFY:` line |
| `build_artifact returned False` | The model swallowed an exception; look at the job log lines |

3. Reproduce on the smallest case: one component, default parameters
   ([action 06](../02_actions/06_isolated_component_build.md)).

## D. Wrong document

Builds clear the root component, so the driver refuses a document it did not create.
Use `echoes generate` without `--here` (it makes its own scratch document), or call
`info = driver.ensure_scratch("<name>")` first in a payload and build into
`driver.scratch_design(info)`, never `app.activeProduct`. There is no override: a `force`
key or flag is rejected (`HTTP 400 'force' is not supported`), by design.

## E. Geometry is wrong

Work from coarse to fine; stop at the first level that is wrong.

| Level | Check | Typical finding |
|---|---|---|
| 1 | Body count and names | A join made one body of two; a cut split one |
| 2 | `isSolid`, volume > 0 | Open surface body |
| 3 | Bounding box against the formula | Factor of 10 (mm passed where cm is expected), wrong plane, add-on feature not counted |
| 4 | Probe at the feature | Feature missing or shifted |
| 5 | Probe at the neighbours and the mirrored/rotated positions | Cut landed on another plane or axis |
| 6 | Feature health: `feature.faces.count > 0` | A cut in empty space reports healthy with zero faces |
| 7 | Sketch: profile count and each profile's area against the closed form | Open loop, crossed loop, fragmented profiles |
| 8 | A render from two directions | Confirms what the numbers said |

Bisect by feature: comment out the later features, build, probe; add them back one at a
time. With a named body per stage this takes a few short isolated builds.

## F. Edits do not run

- `driver.load_model("<id>")` reloads the family when a top-level file in
  `01_components/`, `02_models/` or `driver/ops/` changed. Files in sub-folders and in
  `05_tests/` are not watched: a helper imported from there stays cached. Drop it
  yourself at the top of the payload:
  `for m in [m for m in list(sys.modules) if m.startswith("<prefix>_")]: sys.modules.pop(m, None)`.
- Edited `driver/server/` or `driver/addin/`? Those need `echoes install` (add-in) and a
  Fusion restart.
- Edited the copy in another checkout? The driver reads the `repo_root` and
  `families_roots` written in `config.json`. `echoes doctor` prints them.

## Always

- One hypothesis, one small build, one result. Write down what each attempt showed.
- Record failed attempts that change what should be tried next
  ([skill 12](../03_skills/12_reporting.md)).
- Never "fix" a failure by removing the check that found it.
