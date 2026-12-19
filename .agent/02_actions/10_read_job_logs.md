# Action: read job results and logs

## A job's result

```
echoes result <job_id>
echoes result <job_id> --json
```

Works for running jobs too (partial `stdout`, current `progress`). Exit code is 0 only
for `status: done`.

Fields of the job view (`--json` puts it under `job`):

| Field | Holds |
|---|---|
| `status` | `queued`, `running`, `done`, `error` |
| `type` | `exec`, `generate`, `schema`, `document`, `clear`, `measure`, `export_render`, `introspect`, `focus` |
| `stdout` | Everything the job printed, including `PROGRESS:` and `VERIFY:` lines. On error it ends with `[API ERROR]` and the traceback |
| `error` | The traceback or error message, `null` on success |
| `result` | The job's return value (`_result` of an exec payload; `{"model_id", "built", "ignored_keys"?}` of a generate) |
| `logs` | Lines from `log(...)` and from the ops logger (`EchoesLogger`), e.g. what `BaseModel` cleared and created |
| `progress` | Last `{"msg", "pct"}` set by `progress(...)` |
| `log_file` | Path of the per-job log file |
| `created`, `finished` | Unix times; the difference is queue wait plus run time |

## The per-job log file

Every finished job writes `<config dir>/logs/job_<id>.txt` containing the status, the
submitted code (exec jobs), the error, the full stdout and the log lines. The config
directory is `%APPDATA%\EchoesDriver` on Windows and
`~/Library/Application Support/EchoesDriver` on macOS; take the exact path from
`log_file` rather than building it.

Use the file when the CLI output scrolled away, or to see exactly which code ran.

## The add-in log

`<config dir>/logs/addin.log`: start-up, the port, handler errors, queue wake-up
problems. Look here when the driver does not come up or stops taking jobs.

## Limits

- The driver keeps the newest 200 finished jobs; older ones answer
  `HTTP 404 job ... not found` and their log files are deleted. Copy what you need into
  your report while the job is recent.
- Job ids do not survive a Fusion restart.

## First things to look for

| In the output | Means |
|---|---|
| `Traceback` with a path under `families/` | Your family code raised; the last frame names the line |
| `Traceback` with `<echoes-exec>` | The payload itself raised |
| `Model: Failed to create component ..., using Root (Part Mode)` in `logs` | The model fell back to building in the root component; names and occurrence structure differ from the normal case |
| `[component_ops] WARNING ... produced NO timeline features` | A component built nothing. Almost always a build that silently did nothing |
| `ignored_keys` in `result` | A parameter name was not in the schema; the default was used |
| No `VERIFY:` line | The payload ended before printing it |
