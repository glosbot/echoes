# DFM review: <family> (`<model_id>`)

How to run it: [`../01_operations/05_dfm_review.md`](../01_operations/05_dfm_review.md).

- Source reviewed: <commit or "working tree">, parameters: <defaults / overrides>
- Verify line at review time: `VERIFY:{...}` (command: `<command>`)
- Reviewed against machine limits: <known `[GT]` / assumed `[EST]`>

## 1. Parts

| Part (body name) | Process | Material | Manufacturing pose | Envelope in pose (mm) | Machine limit (mm) | Fits |
|---|---|---|---|---|---|---|
| | | | | | | yes / no |

## 2. Findings

Severity: **Blocker** (cannot be made or assembled) / **Risk** (likely failure or hand
fitting) / **Cost** (wasteful) / **Note**.

| # | Severity | Part / interface | Finding | Evidence (measured value, or "reasoned") | Proposed fix | Status |
|---|---|---|---|---|---|---|
| 1 | | | | | | open / fixed + verified / accepted by owner |

## 3. Minimum features

| Part | Thinnest wall (mm) | Smallest hole / slot (mm) | Smallest inside radius (mm) | Process minimum | OK |
|---|---|---|---|---|---|
| | | | | | |

## 4. Fits

| Interface | Fit class | Designed clearance per side (mm) | Tag | Measured in CAD (mm) | Stack-up concern |
|---|---|---|---|---|---|
| | loose / sliding / location / press | | `[GT]` / `[D]` / `[EST]` | | |

## 5. Fasteners and hardware

| Item | Standard / size / length | Qty | Hole and boss checked | Tool access checked | Selected or placeholder |
|---|---|---|---|---|---|
| | | | | | |

## 6. Assembly

| Step | Part added | Direction | Held by | Insertion path clear (how checked) | Tool access |
|---|---|---|---|---|---|
| 1 | | | | | |

Moving parts: <travel, guide, stops, retention; sweep step and result>

## 7. Interference

- Bodies checked: <n>, method: <analysis / pairwise overlap volume>, threshold: <mm³>
- Unplanned collisions: <0 / list>
- Designed contacts (allowed, with reason): <list>

## 8. Material and cost

| Material | Sheets or mass | Yield / print time | Note |
|---|---|---|---|
| | | | |

## 9. Measured and not measured

- Measured in CAD: <list>
- Reasoned only (no tool in the driver): <overhangs, bridges, tear-out, ...>
- Needs a made part: <fit feel, strength, kerf, ...>

## 10. Decisions for the owner

| Question | Options | Cost of each | Recommendation |
|---|---|---|---|
| | | | |

## 11. Result

- Blockers open: <n>
- Ready for a manufacturing release: <yes / no, because>
