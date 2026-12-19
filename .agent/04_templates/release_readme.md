# <Design name>: manufacturing release <stamp>

How this is prepared:
[`../01_operations/06_manufacturing_release.md`](../01_operations/06_manufacturing_release.md).
Keep it short. Design reasoning lives in the family's `intent.md`; point to it.

## What this is

- Design: <name>, model id `<model_id>`, family `families/<family>/`
- Source: <commit or description of the working tree>
- Parameters: <"schema defaults" or the list of overrides>
- Verification at release: `VERIFY:{...}` from `<command>`
- Design intent: `families/<family>/intent.md`, sections <n>
- Units: millimetres. Reference dimension to check scale: <part, dimension, value>

## Status (each line is a separate claim)

- Builds in CAD: yes
- Checks pass: <which>
- Reviewed by a person: <who, when / no>
- Made before: <yes, which release / no>
- Tested in use: <yes, what / no>

## Files

| File | Part | Qty | Process | Material | New / changed / unchanged since <previous release> |
|---|---|---|---|---|---|
| | | | | | |

Hashes are in `manifest.json` (one sha256 per file).

## How to make each part

### Printed parts

| Part | Material | Nozzle / layer | Face on the bed | Supports | Walls / infill | After printing |
|---|---|---|---|---|---|---|
| | | | | none / where | | inserts, drilling |

### Sheet parts (CNC router / laser)

| File | Sheet material | Thickness assumed (measured?) | Bit or kerf assumed | Layers: through cut / pocket + depth / drill + diameter / engrave | Show face, grain |
|---|---|---|---|---|---|
| | | | | | |

Lines are the finished edge / the tool path: <which>. Dog-bones drawn in the file:
<yes / no>. Tabs: <drawn / operator>.

### Purchased parts

| Item | Standard / size | Qty | Selected part or placeholder |
|---|---|---|---|
| | | | |

## Assembly

1. <step>
2. <step>

Fits to expect: <which interfaces are loose, sliding, press>.

## Assumed, temporary, not tested

- <Estimated dimensions, placeholder prices, unselected hardware.>
- <What has not been physically tested: fit, strength, kerf, ...>

## Not included

- <Mock hardware bodies, tool bodies, slicer projects, toolpaths.>
