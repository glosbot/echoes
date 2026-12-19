# hello_box: the smallest example

A box with an optional lid. It exists to show the whole loop on something you can read in
five minutes: an intent, one component, a schema, and a verify payload.

| File | What it is |
|---|---|
| [intent.md](intent.md) | what the box must do, and the parameter table |
| `01_components/hello_box.py` | the geometry: builds the bodies with the shared ops helpers |
| `02_models/hello_box_model.py` | the model and `get_model_schema()`, the contract the palette, the API and the tests all read |
| `05_tests/` | the verify payload that runs inside Fusion |

## Try it

With Fusion open and the Echoes Driver add-in running:

```
echoes doctor
echoes generate hello_box
echoes generate hello_box --set width=80 --set lid_enabled=false
echoes verify hello_box
```

`echoes verify hello_box` finds the single `verify_*.py` file in `05_tests/`, runs it inside
Fusion, and prints one line: `VERIFY:{"pass": true, "errors": []}`. If a family has more
than one verify file, the command lists them and asks you to name one.

## Change it

1. Edit the rule in `intent.md` first.
2. Change the component and, if you add a parameter, add it to `get_model_schema()` with the
   same default.
3. Add a probe to the verify payload that proves the change (material where it must be,
   empty space where an opening must stay open).
4. Run `echoes verify hello_box` again.

The offline side of this family is tested in `tests/driver/test_hello_box_and_palette.py`.
