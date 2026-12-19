# <Design name>

> Model id: `<model_id>` · Family folder: `families/<family>/`

## 1. Purpose

<One paragraph: what the object is, what it is for, and what "good" looks like.>

## 2. Parts and assembly

| Part | Process / material | Notes |
|---|---|---|
| <part> | <FDM PETG, 18 mm plywood, ...> | <role> |

Assembly order:

1. <first step>
2. <next step>

## 3. Requirements

Tag every number: `[GT]` measured ground truth, `[D]` designer default, `[EST]` estimate.

- R1. <requirement> — <value> `[GT]`
- R2. <requirement> — <value> `[D]`

## 4. Parameters

Must match `get_model_schema()` exactly: same keys, defaults, ranges and steps.

| Key | Default | Range | Step | Meaning |
|---|---|---|---|---|
| `<key>` | <default> | <min>–<max> | <step> | <meaning, with units> |

## 5. Interfaces

<Everything that has to fit something else, with dimensions and clearances.>

## 6. Fabrication

<Process, material, orientation, tolerances, sheet sizes, post-processing.>

## 7. Verification

| Check | Where | Proves |
|---|---|---|
| <offline test> | `05_tests/<file>` | <what> |
| Verify payload | `05_tests/verify_<model_id>.py` | <body count, bounding boxes, probes> |

## 8. Status and known gaps

- Built in CAD: <yes / partly / no>
- Checks passing: <which>
- Physically made: <yes / no>
- Tested in use: <yes / no>
- Open items: <list>

## 9. Locks

<Parts that must not change without the owner's explicit decision, with date and reason.>
