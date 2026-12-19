# Work report: <task in a few words>

Rules: [`../03_skills/12_reporting.md`](../03_skills/12_reporting.md). Lead with the
result. Quote evidence exactly. Delete sections that do not apply; never delete
"Not verified".

## Result

<One or two sentences: what is now true, and whether it is verified.>

## Request

<What was asked, in one line. Quote the person where wording matters.>

## Changes

| File | Change |
|---|---|
| `families/<family>/intent.md` | |
| `families/<family>/01_components/<name>.py` | |
| `families/<family>/02_models/<id>_model.py` | |
| `families/<family>/05_tests/verify_<family>.py` | |

Parameters added / changed / removed:

| Key | Old | New | Tag | In intent, schema, component |
|---|---|---|---|---|
| | | | | yes |

## Verification

| Check | Command | Result | Ran after the last edit |
|---|---|---|---|
| Offline tests | `python -m unittest discover -s tests/driver -t .` | <n passed / failed> | yes / no |
| Family offline tests | | | |
| Isolated build | | | |
| Full verify | `echoes verify <family>` | `VERIFY:{...}` | |
| Other configurations | `echoes generate <id> --set ...` | | |
| Interference / clearance | | | |
| Baseline of untouched bodies | | identical / differs: | |
| Render | | `<file name>` | |

Measured numbers that matter:

| Quantity | Expected | Got |
|---|---|---|
| | | |

## Not verified

- <What did not run, and why. What only a made part can show.>

## Failed attempts (only those that change future decisions)

| Tried | Result | Evidence | Lesson |
|---|---|---|---|
| | | | |

## Open items and decisions for the owner

- <Question, options, cost of each, recommendation.>

## State left behind

- Scratch documents created: <names>
- Generated files: <paths under `out/`>
- Intent status lines updated: yes / no
- Nothing committed unless asked: yes
