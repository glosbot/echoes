# Action: run a family's verify payload

```
echoes verify hello_box
echoes verify hello_box --json
echoes verify <family> --deadline 1200
echoes verify <family> --define NAME=VALUE --define OTHER=VALUE
```

What it does: finds `families/<family>/05_tests/verify_<family>.py` (or, when there is
exactly one `verify_*.py` in that folder, that file), runs it inside Fusion, and prints
the one `VERIFY:{...}` line. Exit code 0 only when the job finished **and**
`"pass": true`.

It injects the global `ECHOES_FAMILY_DIR` (absolute path of the family folder) and one
global per `--define` (value parsed as JSON when it parses, else a string).

## The three families

| Family | Command | Normal time | Notes |
|---|---|---|---|
| `hello_box` | `echoes verify hello_box` | seconds | The reference payload |
| `te_sign` | `echoes verify te_sign --deadline 1200` | about 8 minutes | The payload file is `verify_te_sign_v3.py`; it is the only `verify_*.py` in the folder, which is how the CLI resolves it. Equivalent: `echoes exec --file families/te_sign/05_tests/verify_te_sign_v3.py --deadline 1200` |
| `te_sign`, one layer | `echoes verify te_sign --define ISOLATED_LAYER=back_panel` | seconds to a minute | One of `back_panel`, `ribs`, `outer_wall`, `panels_base`, `top_design`, `latch_guides`. Parameter overrides: `--define "PARAM_OVERRIDES={\"key\": value}"` |
| `icefinder` | `echoes verify icefinder --deadline 1800` | several minutes | Once before the first run, and after any layout, contract or input change: `python -B -X utf8 families/icefinder/05_tests/make_verify_snapshots.py` (host side, needs numpy) |

## Reading the result

| Output | Meaning |
|---|---|
| `VERIFY:{"pass": true, "errors": []}` | Every check in the payload passed |
| `VERIFY:{"pass": false, "errors": [...]}` | Each entry names one failed check and the numbers |
| `no VERIFY line in the payload output` + traceback | The payload died before printing; fix the payload, not the model |
| `expected exactly one VERIFY line, found N` | Something printed a second line |
| `timeout: job <id> still 'running' after ...s` | The CLI stopped waiting; the job continues. `echoes result <id>` once; do not rerun |
| `no 05_tests/verify_<family>.py found` | Wrong family name (use the folder name, not the model id), or two `verify_*.py` files and none named after the family |

## What a pass does and does not mean

- It means: the checks **in that payload** hold for the parameter sets it builds.
- It does not mean: the design is right, fits, or can be made. Read the payload (and the
  intent's "Verification" section) to know what was proven.
- A pass on an isolated layer is not a pass of the family. Run the full payload once
  before reporting.

## Report it

Paste the exact line. If you changed the payload in the same change, say so: a check
you just wrote and a check that has been guarding the design for a while are different
kinds of evidence.
