# Operation: new family from a brief

Goal: a person describes an object; you deliver a family that builds, verifies, and has
an intent a stranger can read. Reference to copy: `families/hello_box/`.

## Phase 0: intake (no code yet)

1. Fill [`../04_templates/design_brief_intake.md`](../04_templates/design_brief_intake.md)
   from what the person said. Ask only for what blocks geometry: mating parts and their
   measured sizes, the manufacturing process and machine limits, what is already made.
2. Sort every number: `[GT]` measured or stated by the owner, `[D]` your default,
   `[EST]` a stand-in for a measurement not taken. Never invent a `[GT]`.
3. Decide the process per part **now** ([skills 06 to 09](../03_skills/06_dfm_printing.md)).
   The process sets wall thickness, hole sizes, corner radii and how parts split.
4. Decide the assembly sequence and write it down. If you cannot say in what order the
   parts go together, the design is not ready to model
   ([skill 10](../03_skills/10_assemblies_and_mechanisms.md)).

## Phase 1: intent first

Create `families/<family>/intent.md` from
[`templates/design_intent.md`](../../templates/design_intent.md). Rules:
[`docs/design-intent.md`](../../docs/design-intent.md) and
[skill 11](../03_skills/11_design_intent.md). Write the geometry rules as formulas in
the parameters (as `hello_box/intent.md` does), so the verify payload can compute the
expected numbers.

## Phase 2: files

```
families/<family>/
├── intent.md
├── 01_components/<name>.py        geometry builder(s)
├── 02_models/<model_id>_model.py  assembler + get_model_schema()
└── 05_tests/verify_<family>.py    payload run by `echoes verify <family>`
```

Naming rules the driver enforces (`driver/server/echoes_families.py`):

| Rule | Detail |
|---|---|
| Model id | The filename minus `_model.py`; letters, digits and `_` only. First root that defines an id wins |
| Model class | A subclass of `base_model.BaseModel` defined in the model module, with `build_artifact(params)` |
| Schema | `get_model_schema()` on the class (staticmethod) or at module level |
| Imports | Modules import each other and the ops by **bare name** (`import sketch_ops`). So module names must be unique across the family: prefix them with the family name |
| Reload scope | Top-level `.py` files in `01_components/`, `02_models/` and `driver/ops/`. Code in sub-folders or `05_tests/` is not tracked for reload |

A family placed under an existing families root is discovered on the next request; no
restart. A new families root needs `echoes install --families-root <dir>` and a Fusion
restart.

## Phase 3: schema, component, model

Schema shape (see `families/hello_box/02_models/hello_box_model.py`):

```python
{"model_name": "...", "components": [{
    "id": "...", "name": "...", "enabled_by_default": True,
    "param_key_enable": "enable_<id>",
    "params": [{"key": "width", "label": "Width / mm", "type": "float",
                "default": 60.0, "min": 20.0, "max": 200.0, "step": 1.0}]}]}
```

Checklist:

- [ ] One `DEFAULTS` dict in the component equals the schema defaults and the intent table.
- [ ] The component **validates** its inputs and raises with a clear message. The driver
      does not enforce `min` / `max`, and it does not reject unknown keys (it lists them
      as `ignored_keys` in the job result).
- [ ] `build_artifact` calls `self.start_generation("<Name>")`, builds into the returned
      component, calls `self.finish_generation()`, returns `True`.
- [ ] Every body that a test or a person must find has a stable `name`.
- [ ] No dialogs, no bare `except`, no leftover tool bodies.
- [ ] Units follow [skill 01](../03_skills/01_modelling_conventions.md).

## Phase 4: verify payload

Copy `families/hello_box/05_tests/verify_hello_box.py` and change the checks. Required
shape: [`AGENTS.md`](../../AGENTS.md) "Writing a verify payload". Design the checks with
[skill 03](../03_skills/03_verification_design.md): expected numbers computed from the
parameters, probes on the feature and on its neighbours, at least one non-default
configuration.

Add an offline test that the intent table, the schema and `DEFAULTS` agree
(`tests/driver/test_hello_box_and_palette.py` does this for `hello_box`).

## Phase 5: build loop

| Step | Command | Pass |
|---|---|---|
| 1 | `echoes health` | `ok` |
| 2 | `echoes models` | Your model id is listed |
| 3 | `echoes schema <model_id>` | Keys, defaults, ranges match the intent table |
| 4 | `echoes verify <family>` | `VERIFY:{"pass": true, ...}` |
| 5 | `echoes generate <model_id> --set <key>=<edge value>` for each range end that matters | `job ...: done`, no `ignored_keys` |
| 6 | One invalid input | Fails with your validation message, not a Fusion traceback |
| 7 | Render if looks matter ([action 09](../02_actions/09_render.md)) | Looks as intended |

## Phase 6: DFM and hand-over

Run a [DFM review](05_dfm_review.md) before calling the design ready to make. Then fill
intent section "Status and known gaps" honestly and
[report](../03_skills/12_reporting.md).

## Done when

- [ ] `intent.md` complete; every number tagged
- [ ] intent table = schema = component defaults (offline test proves it)
- [ ] `echoes verify <family>` passes; the line is in your report
- [ ] A family `README.md` states the normal build time once the build takes more than
      a few seconds
- [ ] Open items and untested claims are listed
