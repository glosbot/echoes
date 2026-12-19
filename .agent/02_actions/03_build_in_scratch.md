# Action: build a model in a scratch document

Schema-driven build: defaults from `get_model_schema()`, plus your overrides.

```
echoes generate hello_box
echoes generate hello_box --set width=80 --set lid_enabled=false
echoes generate hello_box --params-json "{\"width\": 80, \"wall\": 3}"
```

What it does:

1. Ensures a driver-owned scratch document named `echoes_<model_id>` exists and is
   active (created once, reused afterwards).
2. Queues the build without blocking and polls until the job ends (default deadline
   900 s).
3. Prints `job <id>: done` or `job <id>: error` plus the job's output.

`--set` values are parsed as JSON when they parse (`80`, `2.5`, `true`, `"text"`),
otherwise taken as a string.

## Long builds

```
echoes generate te_sign_v3 --no-wait        # prints: queued job <id>
echoes result <id>                          # status + output so far; repeat at a relaxed interval
echoes generate te_sign_v3 --deadline 1200  # or wait longer in one call
```

`--deadline` only bounds how long the CLI waits. On `timeout: job ... still 'running'`
the job keeps running in Fusion; look at it once with `echoes result <id>`, do not
submit it again.

## Read the result

```
echoes generate hello_box --set widht=80 --json
```

Check `job.result.ignored_keys`. An unknown key (the typo `widht` above) is **not an
error**: the build runs with the default and lists the key there. Treat a non-empty
`ignored_keys` as a failure.

## A flag you should almost never use

| Flag | Effect | Use |
|---|---|---|
| `--here` | Build in the active document; refused with 409 unless it is driver-owned | Only to rebuild in a scratch document you activated on purpose |

There is no way to build into a document a person owns: building clears the root
component, so the driver refuses it and offers no override. There is no `--force` flag,
and a `force` key in the request is answered with `HTTP 400`.

## What a build proves

Only that the code ran without raising for those parameters. It checks no dimension.
For that, run the family verify ([action 05](05_run_verify.md)) or your own probes
([action 07](07_probe_geometry.md)).

## Raw route

`POST /api/generate` with `{"model_id": "...", "<key>": <value>, "wait": false}` returns
`{"job_id": ...}`; poll `GET /api/result/<job_id>`. The route itself does **not**
create a scratch document; it answers 409 when the active document is not driver-owned,
and 400 when the body carries a `force` key. Create the document first
(`POST /api/documents` with `{"action": "ensure", "name": "...", "token": "..."}`), or
prefer the CLI, which does that for you.
