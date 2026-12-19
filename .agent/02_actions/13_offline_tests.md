# Action: run offline tests (no Fusion)

Offline tests are the cheapest check there is: seconds, no driver, no queue. Run them
before every live build and again before reporting.

## Commands

| Scope | Command (from) | Needs |
|---|---|---|
| Driver, CLI, client, `hello_box` sync | `python -m unittest discover -s tests/driver -t .` (repo root) | Standard library only |
| `te_sign` | `python -m pytest -q` (in `families/te_sign/05_tests`) | The packages listed in `families/te_sign/README.md` (numpy, shapely, ezdxf, reportlab, pypdfium2, Pillow, pytest, matplotlib). One test group needs a data file that is not in the repository; the README names it |
| `icefinder` | `python -B -X utf8 05_tests/test_icefinder_v0_layout.py` and the other three `test_icefinder_v0_*.py` (in `families/icefinder`) | numpy, jsonschema |

On Windows, `py -3.13` in place of `python` if `python` is not on PATH.

## What belongs offline

| Put it in an offline test | Leave it for the verify payload |
|---|---|
| Intent table = schema = component defaults | Body count, `isSolid` |
| Pure geometry math: stack heights, offsets, hole positions, polygon areas | Bounding boxes of built bodies |
| Input validation: bad parameters raise the right message | Material / void probes |
| Data integrity: hashes, contract files, point lists closed and non-self-crossing | Interference, clearances |
| Nesting, cut lists, cost, file generation | Anything that needs the real modelling kernel |
| That payload text compiles (`compile(code, name, "exec")`) | That the payload passes |

The more of a design that lives in **pure Python functions** (no `adsk` import), the
more you can test in seconds. Structure components so the math is in plain functions
and the Fusion calls are a thin layer over them (`te_sign_v3_stack.py` and
`te_sign_v3_walls.py` are examples).

## How the driver tests fake Fusion

`tests/driver/harness.py` installs stand-in `adsk` modules so family and ops code
imports in plain Python. A test can then import a model module and call
`get_model_schema()`, or start the real HTTP server on a free port. What only live
Fusion can answer (real geometry, the event wiring, the palette) is not covered.

## A sync test for a new family

Model it on `tests/driver/test_hello_box_and_palette.py`: load the schema, load the
component's `DEFAULTS`, parse the parameter table in `intent.md`, assert all three are
equal key by key.

## Reporting

State the command, the count that passed, and any test you could not run with the
reason (missing package, missing data file). "Tests pass" without the command is not a
result.
