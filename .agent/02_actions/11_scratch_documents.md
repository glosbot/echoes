# Action: scratch documents

A **driver-owned** document is one the driver created and tagged (on its root component:
an `owner` attribute plus the driver's mark `echoes_driver/created_by_driver`; an `owner`
attribute alone is not ownership). Builds clear the root component, so they are only allowed there.
Everything else belongs to a person and is off-limits.

## Get one (the normal way)

| From | How | Document |
|---|---|---|
| CLI build | `echoes generate <model_id>` | `echoes_<model_id>`, created once and reused |
| A payload | `info = driver.ensure_scratch("<name>")` | Created once per name and reused; activated; returns `{created, token, name, group, activated, design_type, ...}` |
| A family with its own tag group | `driver.ensure_scratch("<name>", group="<GROUP>")` | As `families/icefinder/05_tests/verify_icefinder.py` does |

`ensure_scratch` is idempotent: the same name always finds the same document, so
repeated runs do not pile up windows. Use one name per purpose
(`<family>_verify`, `<family>_iso`).

## List open documents and who owns them

```
python -c "import sys, json; sys.path.insert(0, 'driver/client'); import echoes_client as ec; print(json.dumps(ec.call('GET', '/api/documents', timeout=70), indent=2))"
```

Each row: `index`, `name`, `is_active`, `design_type`, `owner_group`, `owner_token`,
`created`. `owner_token: null` means a person's document.

## Empty the active scratch document

```
python -c "import sys, json; sys.path.insert(0, 'driver/client'); import echoes_client as ec; print(json.dumps(ec.call('POST', '/api/clear', {}, timeout=70), indent=2))"
```

Answers `409` unless the active document is driver-owned, and `400` if the body has a
`force` key: there is no override. Inside a payload the
equivalent is `base_model.BaseModel(root).clear_all()` with `root = driver.scratch_design(info).rootComponent`. You
rarely need either: a model's `build_artifact` starts by clearing.

## Close one (only when the person asks)

```
python -c "import sys, json; sys.path.insert(0, 'driver/client'); import echoes_client as ec; print(json.dumps(ec.call('POST', '/api/documents', {'action': 'close', 'token': '<owner_token from the list>', 'group': '<owner_group>'}, timeout=70), indent=2))"
```

It refuses any document that does not carry that token. It closes without saving.

## Rules

| Do | Do not |
|---|---|
| Build only into `driver.scratch_design(info)` after `ensure_scratch` (or through `echoes generate`) | Look for a way past a 409: there is none (`force` is rejected with 400), on purpose |
| Leave scratch documents open at the end, showing the last full build | Close, save, rename or delete any document on your own initiative |
| Use the list to confirm which document is active before a render | Assume the active document is yours |
| Tell the person which scratch documents you created | Touch a row whose `owner_token` is `null` |

## Notes

- A new scratch document is unsaved; Fusion usually refuses to rename it,
  so the requested name lives on the root component and in the tag. `rename_note` in
  the result says so. This is expected.
- Scratch documents are parametric by default (`design_type="parametric"`). A direct
  design has no timeline, so timeline groups and feature-level checks do not apply.
- `progress()` compares the active document before and after letting Fusion handle
  input; if it changed, the job stops with a 409 rather than build into the wrong one.
