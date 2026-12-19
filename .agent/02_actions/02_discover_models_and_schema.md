# Action: discover models and read a schema

## List models

```
echoes models
echoes models --json
```

Output: one line per model, `<model_id>  (<family>)`. In this repository:
`hello_box (hello_box)`, `icefinder_v0 (icefinder)`, `te_sign_v3 (te_sign)`.

The **model id** (filename of `02_models/<id>_model.py` minus `_model.py`) is what
`generate` and `schema` take. The **family** (folder name) is what `verify` takes.

## Read the parameter contract

```
echoes schema hello_box
echoes schema hello_box --json
```

Shape:

```json
{"model_name": "Hello Box",
 "components": [{"id": "hello_box", "name": "Box and lid",
                 "enabled_by_default": true, "param_key_enable": "enable_hello_box",
                 "params": [{"key": "width", "label": "Width / mm", "type": "float",
                             "default": 60.0, "min": 20.0, "max": 200.0, "step": 1.0}]}]}
```

| Field | Meaning |
|---|---|
| `param_key_enable` | A boolean parameter that switches the whole component on or off |
| `key` | The name you pass to `--set key=value` and read as `params.<key>` |
| `default` | Must equal the component's parsed default and the intent table |
| `min` / `max` / `step` | Used by the palette. **Not enforced by the driver**: the component must validate |

## Without Fusion

Both commands need the driver. Offline, read
`families/<family>/02_models/<id>_model.py` directly, or import it in a test with a
stubbed `adsk` (see `tests/driver/harness.py` and
`tests/driver/test_hello_box_and_palette.py`).

## Notes

- The schema is cached by the driver until a source file of the family or of
  `driver/ops/` changes; an edit is picked up on the next call.
- A model id that does not exist answers `HTTP 404` with the list of ids found.
