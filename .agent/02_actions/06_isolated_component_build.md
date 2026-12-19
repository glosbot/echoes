# Action: isolated single-component build

When a family has several components, building all of them to test one edit wastes
minutes per iteration. Build the one you are editing, alone, in a scratch document.
On a large layered design this turns a multi-minute loop into a loop of seconds.

## If the family already offers it

`te_sign` has it built into its verify payload:

```
echoes verify te_sign --define ISOLATED_LAYER=back_panel
```

Look for such a switch at the top of the family's `05_tests/verify_*.py` first.

## Generic payload

Save as `families/<family>/out/iso_<component>.py` and run with
`echoes exec --file <that file>`. The example builds the `HelloBox` component directly,
bypassing the model's `build_artifact`.

```python
import json, traceback
errors = []
try:
    info = driver.ensure_scratch("hello_box_iso")       # own document; never a person's
    design = driver.scratch_design(info)                # the active design, proven to be that document
    root = design.rootComponent
    driver.load_model("hello_box")                      # sys.path + reload edited modules
    import base_model, hello_box
    if base_model.BaseModel(root).clear_all() is False: # empty the scratch document
        raise RuntimeError("clear_all failed")
    p = driver.make_params("hello_box", lid_enabled=False)
    if p.unknown_keys:
        raise ValueError("unknown parameter(s): %s" % p.unknown_keys)

    out = hello_box.HelloBox(root, **p.to_dict()).build()   # the component alone
    base = out["base"]

    def check(cond, msg):
        if not cond:
            errors.append(msg)

    bb = base.boundingBox
    size = [(bb.maxPoint.x - bb.minPoint.x) * 10, (bb.maxPoint.y - bb.minPoint.y) * 10,
            (bb.maxPoint.z - bb.minPoint.z) * 10]
    check(base.isSolid, "base is not solid")
    check(abs(size[0] - p.width) < 0.01, "width %.3f != %.3f" % (size[0], p.width))
    _result = {"size_mm": size, "volume_mm3": base.volume * 1000.0}
except Exception:
    errors.append("exception: " + traceback.format_exc())
print("VERIFY:" + json.dumps({"pass": not errors, "errors": errors}))
```

## Adapting it

| Step | Rule |
|---|---|
| Scratch name | One per task (`<family>_iso`), so it does not fight the family's verify document |
| Clear | `BaseModel(root).clear_all()` in the scratch document only. It deletes everything in the design it is given, which is why `root` comes from `driver.scratch_design(info)` |
| Parameters | From `driver.make_params(model_id, ...)`. Pass `p.to_dict()` if the component takes `**kwargs`; otherwise pass the attributes it needs |
| Prerequisites | If the component cuts into or joins onto another body, build the minimum stand-in first (often the one upstream component), or pick a different isolation boundary |
| Checks | The same kind the full verify uses: names, `isSolid`, bounding box, probes, volume |
| Baseline | Compare volume and bounding box with the value from the last full build of that component, not just "it ran" |

## What isolation cannot see

- Interference with other components.
- Flush planes and alignment across components.
- A cut from a later component that reaches into this one.
- Parameters shared across components that only one of them reads correctly.

So: iterate isolated, then run the full verify **once** before you report
([action 05](05_run_verify.md)). The isolated result is never the reported result.

## If an edit seems not to run

`driver.load_model` reloads when a top-level file in `01_components/`, `02_models/` or
`driver/ops/` changed. For a module elsewhere, drop it from `sys.modules` at the top of
the payload before importing it
([debug, section F](../01_operations/04_debug_failing_build.md)).
