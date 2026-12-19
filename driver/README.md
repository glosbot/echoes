# Echoes Driver (engine)

The part that runs inside Fusion 360 and the part that talks to it.

| Folder | What |
|---|---|
| `addin/EchoesDriver/` | Fusion add-in (entry, manifest, icon, palette). Copied into Fusion's AddIns folder by `echoes install` (re-run it after editing the add-in, then restart Fusion, or run `echoes reload`, below). See "Install and uninstall" below |
| `server/echoes_driver_server.py` | HTTP server and job queue |
| `server/echoes_families.py` | Model discovery, module reload, schema cache, parameter object |
| `ops/` | Geometry helpers families import by bare name: `base_model`, `sketch_ops`, `design_ops`, `constraint_ops`, `transform_ops`, `component_ops`, `document_ops`, `focus_ops` |
| `client/echoes_client.py` | Stdlib-only client and config helpers used by the CLI and by test sessions |

## Install and uninstall

`echoes` here means `python cli/echoes.py` from the repo root (or `echoes` in the
activated `.venv`).

`echoes install` copies `addin/EchoesDriver/` to `<AddIns>/EchoesDriver` and writes
`.echoes-driver-install.json` into it: the source, and a manifest of every file it wrote
(relative path and sha256).

Before `install` replaces that folder, or `uninstall` removes it:

| The installed folder | What happens |
|---|---|
| Matches the manifest exactly | deleted (or kept, if already current) |
| A file changed, added or missing; a link inside it; or no manifest (older install) | moved, never deleted, to `<AddIns>/../EchoesDriver-backups/EchoesDriver-<date>-<time>/`; the output prints the path |
| No marker file at all | not ours: refused, exit code 1, nothing changes |

The only extra files tolerated are Python's own caches of manifest files:
`<dir>/__pycache__/<stem>.<tag>.pyc` (or `.<tag>.opt-1.pyc` / `.<tag>.opt-2.pyc`) where
`<dir>/<stem>.py` is in the manifest and `<tag>` is an interpreter cache tag (`cpython-313`,
`pypy310`). Any other `__pycache__` content (e.g. `EchoesDriver.orig.pyc`) counts as an added file.

Deleting is two steps: the folder is first renamed out of AddIns to
`<AddIns>/../EchoesDriver-removing-<date>-<time>/`, then that folder is deleted. If the rename
fails, nothing was touched. If the delete fails, the output names that folder (Fusion no
longer loads it) so you can delete it by hand.

Links inside the folder are never followed. The backup sits outside the AddIns folder so
Fusion does not load it. `uninstall --purge` also deletes the driver's own files in the config
directory (`config.json`, `server.json`, `logs/addin.log`, `logs/job_*.txt`, `renders/render_*.png`)
and removes the directory only if it is then empty. Anything else is left and listed; links are
never followed. It refuses a config directory that is a link, a filesystem root, your home
directory or the repository root. Backups are not deleted.

## Configuration

`config.json` in the config directory (Windows `%APPDATA%\EchoesDriver`, macOS
`~/Library/Application Support/EchoesDriver`, otherwise `~/.config/EchoesDriver`;
override with `ECHOES_DRIVER_CONFIG_DIR`). Written by `echoes install`:

```json
{"repo_root": "...", "families_roots": ["<repo>/families"], "port": 18195,
 "render_dir": "<config dir>/renders", "allow_exec": true}
```

Boolean keys (`allow_exec`) must be real JSON booleans. A value such as `"false"` in
quotes, `0` or `null` is refused: the server does not start (the reason is in
`<config dir>/logs/addin.log`) and `echoes doctor` fails its `config` check, naming the key.

### Exec is an explicit choice

`POST /api/exec` runs Python that the caller sends, inside Fusion's process, with your
user's full permissions. It is not sandboxed. **Anything that can read the token in
`server.json` can therefore run arbitrary Python inside Fusion** while exec is on: files,
network, your open designs. `echoes verify`, `echoes exec` and the agent workflow need
it, so the installer turns it on, and says so:

| Command | Effect |
|---|---|
| `echoes install` (first time) | writes `"allow_exec": true` and prints that exec is enabled and how to turn it off |
| `echoes install --no-exec` | writes `"allow_exec": false`: `/api/exec` answers 403; `echoes exec` and `echoes verify` stop with an error naming `"allow_exec"`; schema-driven `echoes generate` still works |
| `echoes install --exec` | writes `"allow_exec": true` again |
| `echoes install` (later runs) | keeps the choice already in `config.json` |
| `echoes doctor` | the `exec` check reports the current state |

Restart Fusion after changing it (the server reads the config once, at start). Exec runs
only on an explicit `true`: a config without the key leaves it off. Turn it off on a
machine where you only want schema-driven builds, or where other software running as
your user is not trusted with your Fusion session. See also `SECURITY.md`.

At startup the server writes `server.json` (`{"port", "token", "pid"}`, user-only
permissions where the OS allows) and removes it on stop. `ECHOES_DRIVER_PORT` overrides the
port. Per-job logs go to `<config dir>/logs/job_<id>.txt`; the add-in log is `<config dir>/logs/addin.log`.

## Your own designs (design libraries)

The repository ships only its example families. To work on your own designs without
putting them (or their names) in this repository, add their folder as a *design library*:
open the palette, press **My designs**, choose **Add a folder**, pick the folder that
holds your design folders (or one design folder), tick the designs to show, and save.

The list is stored in `config.json` in the driver's config directory on that machine:

```json
"libraries": [{"root": "/path/to/my/designs", "families": ["Lamp", "Pot"]}],
"extra_paths": ["/path/to/shared/helper/modules"]
```

A library's designs use the same layout as `families/` and build through the same driver
and `driver/ops` helpers, so nothing is copied. `extra_paths` (optional) lists folders of
shared helper modules your designs import by bare name. A model id can be shown once: if
two designs define the same id, the first wins and `echoes doctor` reports the hidden one.

## HTTP API (127.0.0.1 only)

Every route except `GET /api/health` needs header `X-Echoes-Token`. POST bodies must be
`application/json`. Errors are JSON `{"ok": false, "error": "..."}`.

Limits (constants at the top of `server/echoes_driver_server.py`):

| Limit | Value | When exceeded |
|---|---|---|
| POST body | 8 MiB | 413 |
| Socket read timeout, per connection | 15 s | the connection is dropped (408 if the headers had arrived) |
| Requests handled at once | 32 | 503 `server busy` |
| Jobs waiting in the queue | 64 | 429 `job queue is full`; nothing is queued |

The `Host` header and the token are checked from the request headers before any POST
body is read, so a caller without the token cannot make the server buffer a body. Each
connection serves one request.

| Route | Purpose |
|---|---|
| `GET /api/health` | `{ok, name, version, pending}`; no token |
| `GET /api/queue` | `{ok, queued, running: {job_id, type, seconds} or null, stats}`; answered off the main thread, so it responds while a build is running |
| `GET /api/models`, `GET /api/schema/<id>` | discovery (schema is cached until a source file changes). Each model has `generate`: false when its model file declares `GENERATE_UNSUPPORTED`, then also `generate_hint` (that text) and `generate_command`. When the family ships a verify payload (the rule of `echoes verify`), also `build`: "verify" and `build_command`. The palette offers `generate` models with sliders, `build` models with one Build button, and leaves out the rest |
| `POST /api/reload`, `GET /api/reload` | developer reload (below): 403 unless `allow_exec` is `true`, 409 while a job runs or waits; GET reads `start_id` and the last reload's report |
| `POST /api/exec` `{code, wait, timeout}` | run Python on Fusion's main thread (403 unless `allow_exec` is `true`) |
| `POST /api/generate` `{model_id, <schema keys>..., wait, timeout}` | build in the active document; 409 unless that document is driver-owned; unknown keys are reported as `ignored_keys`; 501 for a family whose model declares `GENERATE_UNSUPPORTED` (the message names what to run instead; `icefinder_v0` is one) |
| `POST /api/clear` `{model_id?}` | empty the active document; 409 unless that document is driver-owned |
| `POST /api/measure`, `POST /api/export_render`, `GET /api/introspect` | measurement, viewport PNG, scene summary |
| `GET/POST /api/documents` | list / `ensure` / `close` driver-owned scratch documents. `ensure` and `close` find a document only by owner attribute plus driver mark on an unsaved document, need exactly one match, and answer 409 otherwise; `ensure` also answers 409 when Fusion does not activate the document |
| `GET /api/focus` | read the focus state of the active document (any document; changes nothing) |
| `POST /api/focus` | switch a focus area, an overlay, a component, the ghost value, or Off. 409 unless the active document is driver-owned: every switch, Off included, changes body opacity or visibility, and an area switch also adds review bodies and a named view |
| `GET /api/result/<job_id>` | poll a job |

### Developer reload: `echoes reload`

Reloads the add-in inside a running Fusion, without a Fusion restart:

1. refreshes `<AddIns>/EchoesDriver` from `addin/EchoesDriver/` (the `install` copy step and its
   rules: a changed or unknown folder is never deleted);
2. `POST /api/reload` answers at once, then fires the add-in's own CustomEvent. On Fusion's main
   thread, outside the job queue, the add-in stops its server, menu entry, command, palette and
   job event; drops the cached modules under `driver/`, the families roots and the libraries;
   executes its own file again into the same module (Fusion loads it without an import spec, so
   `importlib.reload` cannot be used); and runs again. An open palette is reopened;
3. the CLI waits until `GET /api/reload`, sent with the new token from `server.json`, answers a new
   `start_id` (default deadline 60 s), and prints old and new start id, the palette and the add-in
   log since the reload.

Refused, with nothing changed: exec off (403), a job running or queued (409), code under `driver/`
or the add-in file that does not compile. A failure after the old server stopped leaves the driver
stopped (never two servers) and logs what to do: stop and run EchoesDriver in Utilities > Add-Ins,
or restart Fusion. A Fusion start is still needed for the first install, for an add-in that
predates `reload`, and after `install --exec` / `--no-exec`.

### Your documents are never built into, cleared, re-styled or closed

A build clears the root component of the active design first. So `generate`, `clear`,
every focus switch (`POST /api/focus`, Off included) and the `ensure` / `close` actions
of `/api/documents` act only on a document the driver created and tagged. The tag is two
attributes on the root component: `<group>/owner = <token>` and the driver's own mark
`echoes_driver/created_by_driver = <group>`. An attribute called `owner` alone is not
ownership; another add-in may have written it. For any other document these routes answer
409 and change nothing. **There is no override**: a `force` key in a `generate` or `clear`
request is rejected with 400. The palette lists the models it can build. A model file with `GENERATE_UNSUPPORTED`
whose family ships `05_tests/verify_<family>.py` gets one **Build** button: ONE `scratch_build` job that runs that payload
exactly as `echoes verify <family>` sends it (same header and exec globals; the payload makes its own driver-owned
scratch document), reports `progress()` and reads the payload's `VERIFY:` line into a short result. Build is refused
unless `allow_exec` is `true`, and a second Build of the same design is refused while one is queued or running. An
optional string literal `PANEL_BUILD_NOTE` in the model file words the panel's note. Any other model with
`GENERATE_UNSUPPORTED` is left out of the palette. Its Generate first opens (or reuses) the model's
own scratch document, the same one `echoes generate` uses, and builds there; its Clear acts
only on that document. Both and any focus request it sends follow the same rule (a refusal
appears in the palette's status line).

`ensure` activates the document and then checks that Fusion really made it the active
one. If activation fails, the request fails and nothing after it runs.

Reading is open on any document: `GET /api/documents`, `GET /api/focus`,
`GET /api/introspect`, `POST /api/measure`. `POST /api/export_render` saves a picture of
whatever is in the viewport. `POST /api/exec` runs the Python you send it and is not
restricted by these checks; that is why it is a separate switch (`allow_exec`).

To build, get a driver-owned document first:

- `echoes generate <model_id>` creates (once) and activates the scratch document
  `echoes_<model_id>`, then builds there;
- `POST /api/documents` `{"action": "ensure", "name": "<name>", "token": "<your token>"}`
  creates or reuses one and activates it; then `POST /api/generate`;
- in an exec payload, `driver.ensure_scratch("<name>")`.

`echoes generate --here` skips the scratch document and builds in the active one, which
must already be driver-owned.

A driver-owned scratch document is an unsaved document the driver created. Once you save
one it is yours: the driver never builds into, clears or closes a saved document, and the
next `ensure` creates a fresh scratch document instead (a value that cannot be read counts
as saved).

Jobs run one at a time on Fusion's main thread. `timeout` bounds only the HTTP wait,
never the job; there is no cancellation. Submit slow work with `wait: false` and poll.

## Verification payload convention

A family ships `05_tests/verify_<family>.py`, a payload that `echoes verify <family>` runs
inside Fusion. It must:

1. get a driver-owned scratch document and its design:
   `design = driver.scratch_design(driver.ensure_scratch("<family>_verify"))`
   (`ensure_scratch` wraps `document_ops.ensure_owned_document` and raises if Fusion does
   not activate the document; `scratch_design` returns the active design only after
   proving it is that document); never touch or clear a user's document;
2. reload modules and get the model class: `mod, cls = driver.load_model("<id>")`;
3. take parameters from the schema defaults: `driver.make_params("<id>", key=override)`;
4. build with `cls(root).build_artifact(params)`;
5. check body count, `isSolid`, bounding boxes against the parameters, and
   `pointContainment` probes (material where it must be, void where it must stay open,
   and the neighbours of the feature under test);
6. print exactly one line `VERIFY:{"pass": true|false, "errors": [...]}`.

Injected globals in `exec` payloads: `app`, `adsk`, `adsk_core`, `adsk_fusion`, `driver`
(the server object), `log(msg)`, `progress(msg, pct=None)`, `ops_dir`, `families_roots`.
Set `_result` to return a value. `families/hello_box/05_tests/verify_hello_box.py` is the
reference.

## Tests

```
py -3.13 -m unittest discover -s tests/driver -t .
```

They run offline against a fake `adsk`; the server tests start the real HTTP server on an
ephemeral port. What only live Fusion can answer (CustomEvent wiring, palette bridge,
how Fusion's add-in loader registers the copied add-in, real geometry) is not covered by them.
