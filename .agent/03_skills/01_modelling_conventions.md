# Skill: parametric modelling conventions

## Family anatomy

```
families/<family>/
├── intent.md                         what and why (source of truth)
├── 01_components/<name>.py           geometry builders: the real work
├── 02_models/<model_id>_model.py     assembler + get_model_schema()
├── 05_tests/verify_<family>.py       payload run inside Fusion
└── out/                              generated output (gitignored)
```

Larger families add their own numbered folders (`00_gt/` ground truth data,
`00_contract/` interface contract, `04_cnc/` fabrication export). Follow the family you
are in.

| Layer | Owns | Must not |
|---|---|---|
| Component (`01_components`) | Sketches, features, bodies; input validation; body names | Read files outside the family; open dialogs; clear the document |
| Model (`02_models`) | The schema; which components run and in what order; `start_generation` / `finish_generation` | Contain geometry math that a test would want to call |
| Verify payload (`05_tests`) | Scratch document, build, checks, one `VERIFY:` line | Re-implement the component's math by copy; import the expected values from the family's pure functions instead |

## Units: the single most common bug

The raw Fusion API works in **centimetres** (and radians). Design values are
millimetres. Only helpers whose name ends in `_mm` (or whose docstring says mm) convert.

| Helper (`driver/ops`) | Unit it takes |
|---|---|
| `SketchOps.create_on_xy(name, z_offset)` | `z_offset` in **mm** |
| `SketchOps.rectangle_center_mm`, `circle_mm` | **mm** |
| `SketchOps.rectangle`, `circle`, `line`, `arc_by_3_points`, `point` | cm |
| `DesignOps.extrude_mm` | **mm** |
| `DesignOps.extrude`, `extrude_cut`, `extrude_join`, `extrude_cut_two_sides` | cm |
| `DesignOps.fillet`, `chamfer` | cm |
| `DesignOps.stack_bodies(upper, lower, offset_mm)` | **mm** |
| `adsk.core.Point3D.create`, `ValueInput.createByReal`, `Matrix3D` translations | cm |
| `body.boundingBox`, `measureMinimumDistance(...).value` | cm |
| `body.volume`, `.area` | cm³, cm² |

Rules:

- Keep every design value in mm in your own variables. Convert at the call, visibly:
  `dz.extrude_cut(profile, depth_mm / 10.0, ...)`.
- A result that is off by exactly 10× (or 100× for area, 1000× for volume) is a unit bug.
- `hello_box.py` shows the pattern: `extrude_mm(...)` for the mm helper,
  `(self.height - self.wall + 1.0) / 10.0` for the cm helper.

## Parameters

- One `DEFAULTS` dict per component; it equals the schema defaults and the intent table.
- Components take `**kwargs`, read only the keys they know, coerce types
  (`float(value)`, `bool(value)`), then **validate** and raise with a message that names
  the parameter and the limit.
- Derived values are computed in one place (a pure function), used by both the builder
  and the verify payload.
- Booleans that switch a feature off must leave a valid part.

## Naming

- Name every body that matters (`body.name = "hello_box_base"`). Tests, exports and
  people find things by name.
- Name sketches and features after what they are (`"base_cavity"`), so a failed feature
  can be found in the timeline.
- Give non-manufactured bodies (mock hardware, tools, references) a common prefix so
  exports and checks can filter them.
- Module names are imported bare and must be unique: prefix with the family name.

## Component structure (`component_ops`)

```python
import component_ops
ctx = component_ops.begin_component(parent_comp, "cover")
# build sketches and features into ctx.comp
component_ops.end_component(ctx)      # one collapsed timeline group per part
```

One sub-component per physical part keeps bodies, sketches and timeline readable, makes
per-part export possible, and lets a part be moved as an occurrence. `begin_component`
raises if the component cannot be created; `end_component` refuses to nest groups and
warns loudly if the part produced no features.

## Build order

| Rule | Why |
|---|---|
| Build the body that receives features before the features | A cut needs a target |
| A cut that must touch only one body names it: `participant_bodies=[body]` | Without it, a cut affects every body it passes through |
| Later bodies cannot be damaged by earlier cuts | Order bodies so that tools that must not reach a body run before it exists, or scope them |
| Joins overlap the target slightly (for example 0.2 mm) | Faces that only touch can leave a seam or two lumps |
| Cuts run past the surface they exit (for example 1 mm) | A cut that ends exactly on a face can leave a zero-thickness skin |
| Remove tool bodies before `finish_generation` | Leftover cutters end up in exports and interference results |
| Fillets and chamfers last | They depend on edges that earlier features create or destroy |

## `participant_bodies`

Pass a plain Python list of bodies to the `design_ops` helpers
(`participant_bodies=[base]`). The helpers normalise it. Do not set
`extInput.participantBodies` by hand: the API wants a list, and an error swallowed
there turns a scoped cut into one that hits everything.

## Model skeleton

```python
class HelloBoxModel(base_model.BaseModel):
    get_model_schema = staticmethod(get_model_schema)

    def build_artifact(self, params):
        values = dict(params) if isinstance(params, dict) else vars(params).copy()
        if not values.get("enable_hello_box", True):
            return True
        target, _is_assembly = self.start_generation("HelloBox")   # clears, makes a component
        hello_box.HelloBox(target, **values).build()
        self.finish_generation()
        return True
```

`start_generation` **clears the whole root component** first. That is why every build
happens in a driver-owned scratch document.

## Helpers that do not fail loudly (handle with care)

These `driver/ops` helpers return a default instead of raising. Check their result.

| Helper | Quiet behaviour | Guard |
|---|---|---|
| `SketchOps.get_profile(i)` | Returns `None` if the sketch has fewer profiles | `if profile is None: raise ...` |
| `SketchOps.get_ring_profile()` | Falls back to the first profile if no two-loop profile exists | Assert `profile.profileLoops.count == 2` |
| `DesignOps.create_component(name)` | Falls back to the parent component | Prefer `component_ops.begin_component`, which raises |
| `DesignOps.stack_bodies(...)` | Logs and continues on failure | Check the bounding box afterwards |
| `BaseModel.start_generation` | Falls back to building in the root component | Check the job `logs` for "Part Mode" |

Related: [sketch and feature traps](02_sketch_and_feature_traps.md),
[verification design](03_verification_design.md).
