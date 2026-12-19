# Action: health check and queue inspection

Run from the repo root. If `echoes` is not on PATH use `python cli/echoes.py`.

## Health (always first)

```
echoes health
echoes health --wait 120      # poll up to 120 s, e.g. right after Fusion starts
echoes health --json          # {"ok": true, "name": "echoes-driver", "version": "...", "pending": 0}
```

`pending` = queued jobs plus the one running. Exit code is nonzero when the driver is
not reachable.

## Machine check

```
echoes doctor
echoes doctor --json
```

Use when health fails. Each failed check carries its own `fix` text
([onboarding](../01_operations/01_onboard_machine.md)).

## Queue state (what is running, for how long)

There is no CLI command for the queue. Call the route through the bundled client, which
finds the port and adds the token:

```
python -c "import sys, json; sys.path.insert(0, 'driver/client'); import echoes_client as ec; print(json.dumps(ec.call('GET', '/api/queue'), indent=2))"
```

Answer:

```json
{"ok": true, "queued": 0, "max_queued": 64,
 "running": {"job_id": "1a2b3c4d", "type": "exec", "seconds": 41.2},
 "stats": {"fires": 12, "fire_errors": 0, "events": 12, "last_fire_error": null}}
```

This route is answered on the HTTP thread without calling Fusion, so it still works
while a long job runs.

| Field | Read it as |
|---|---|
| `running` | The job on Fusion's main thread now; `seconds` counts from when it was queued. `null` = idle |
| `queued` | Jobs waiting behind it. Jobs run strictly one at a time |
| `max_queued` | The limit for `queued` (64). A request that would exceed it gets `HTTP 429 job queue is full` and queues nothing |
| `stats.fires` | Wake-ups the server sent to Fusion's main thread |
| `stats.events` | Wake-ups the add-in received. If `fires` grows and `events` does not while `running` is `null`, Fusion is not taking jobs (dialog open, or busy elsewhere) |
| `stats.fire_errors`, `last_fire_error` | The wake-up call itself failed; the text says why |

## Rules

- One health or queue look after a deadline is fine. **A retry loop is not.**
- If the driver refuses connections after it had been working, Fusion is frozen or
  closed. Stop and tell the person
  ([debug, section B](../01_operations/04_debug_failing_build.md)).
- Never start, restart or click Fusion yourself.
