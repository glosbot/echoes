# Operation: onboard a fresh machine

Goal: from "Fusion is installed" to `VERIFY:{"pass": true, ...}` for `hello_box`.
Source of truth: [`AGENTS.md`](../../AGENTS.md) section 1. Every step is safe to repeat.

Run every command from the repo root. On Windows (PowerShell) `python` below may be
`py -3.13` (any 3.10 or newer); on macOS use `python3`. Elsewhere in these guides,
`echoes <command>` means `python cli/echoes.py <command>` (the short form works inside the
activated `.venv` that bootstrap creates).

## Steps

| # | Run | Expect | If not |
|---|---|---|---|
| 1 | Windows: `powershell -ExecutionPolicy Bypass -File setup/bootstrap.ps1`<br>macOS: `bash setup/bootstrap.sh` | Exit code 0, `bootstrap ok`, last line is JSON from `doctor --pre-install` with `"blocking": []`. It creates `.venv` in the repo and installs the CLI there | `bootstrap FAILED: ...` and a nonzero exit code: do what the message says (no Python 3.10+: install it; pip failed: network; a blocking check: run its `fix`), re-run |
| 2 | `python cli/echoes.py doctor --json` | `checks`: a list of `{name, ok, detail, fix}` | Run the `fix` text of each failed check, in order |
| 3 | `python cli/echoes.py install` | `config written: ...`, a line stating that exec is ENABLED and how to turn it off, and `add-in installed: ...`. If the installed copy had been changed, a line naming the backup folder it was moved to | "AddIns folder not found": Fusion has never been started; ask the person to start it once |
| 4 | **Human step**: start Fusion, or restart it if it was open | Fusion is running, signed in | Ask the person; never launch or click it yourself |
| 5 | `python cli/echoes.py health --wait 120` | `ok: echoes-driver v..., 0 pending job(s)` | Ask the person to enable `EchoesDriver` once in Utilities > Add-Ins, then repeat |
| 6 | `python cli/echoes.py verify hello_box` | `VERIFY:{"pass": true, "errors": []}`, exit code 0 | [Debug operation](04_debug_failing_build.md) |

## What the doctor checks

`os`, `python`, `addins_dir`, `addin_install`, `addin_single`, `config`, `exec`,
`server`, `token`, `families`, `model_ids`. The JSON also sorts the failed checks into
two lists: `setup_pending` (expected until `echoes install` has run and Fusion is
started: for example `addin_install`, `config`, `exec`, `server`, `token`) and
`blocking` (a real problem). `echoes doctor --pre-install` exits 0 when `blocking` is
empty; plain `echoes doctor` exits 0 only when every check passes.

| Failed check | Meaning | Fix |
|---|---|---|
| `addin_install`: "is a link" | An older install linked the folder; Fusion then lists the add-in twice | Person closes Fusion, then `echoes install` |
| `addin_install`: "out of date" | `driver/addin/` changed since the copy was made | `echoes install`, then restart Fusion |
| `addin_install`: "was not installed by this tool" | A foreign folder with the same name | Ask the person to move it away; do not delete it |
| `addin_single` | Fusion remembers the add-in at another path too | Person closes Fusion, then `echoes install` (it prunes the stale entries and keeps a backup) |
| `server` | Nothing is listening | Fusion is not running or the add-in did not start |
| `config`: "malformed driver config" | A boolean key such as `allow_exec` is not a JSON `true` / `false` (for example `"false"` in quotes). The driver refuses to start on it | The owner fixes the value, or runs `echoes install --exec` or `--no-exec` |
| `exec` | Passes with either explicit choice and says which is active (ENABLED / DISABLED). Fails when `allow_exec` is missing or malformed | `echoes install` (first install enables exec and says so) |
| `families` | No `02_models/*_model.py` found in the families roots | `echoes install --families-root <dir>` then restart Fusion |

## What you may ask the person for

Signing in to Fusion; starting or restarting Fusion; enabling the add-in once. Nothing
else, and never by controlling the desktop.

## Facts worth knowing

- The driver listens on `127.0.0.1:18195` (override: `--port` at install, or the
  `ECHOES_DRIVER_PORT` environment variable). Do not hardcode the port or the token; the
  CLI and `driver/client/echoes_client.py` read `server.json` from the config directory.
- Config, token and logs live in the per-user config directory (Windows
  `%APPDATA%\EchoesDriver`, macOS `~/Library/Application Support/EchoesDriver`).
- `echoes install` **copies** the add-in. After editing anything under `driver/addin/`,
  run `echoes install` again and have Fusion restarted. Edits under `driver/server/`
  also need a Fusion restart (the server module is loaded once when the add-in starts).
  Edits under `driver/ops/` and in a family do not: they are reloaded on the next build.
- `echoes install` and `echoes uninstall` delete the installed copy only when every file
  still matches the manifest written at install time. A changed, added or unlisted file
  (or an older install without a manifest) moves the whole folder to
  `<Fusion API folder>/EchoesDriver-backups/EchoesDriver-<date>-<time>/`; nothing is lost.
- Exec is an explicit choice. A first `echoes install` writes `"allow_exec": true` and
  prints that it did (anything that holds the token can then run Python inside Fusion).
  `echoes install --no-exec` writes `false`; then `echoes exec` and `echoes verify` fail
  with an error naming `"allow_exec"` and only schema-driven `echoes generate` works.
  `echoes install --exec` turns it back on. A later plain `echoes install` keeps the
  current choice. Each change needs a Fusion restart. Without the key, exec is off.
- Security model: [`SECURITY.md`](../../SECURITY.md). The driver runs family code and
  exec payloads with the user's full permissions. Only load families you trust.

## Done when

`echoes verify hello_box` prints a passing `VERIFY:` line. Report that line.
