# TE_Sign_v3 Ground Truth

These files are the GT (ground truth) for the TE_Sign_v3 family. The code in
`01_components/te_sign_v3.py` is derived from them; if they change, the
embedded `GT_SEGMENTS_SVG` data and the schema defaults must be regenerated.

| File | What it is |
|---|---|
| `te_logo.svg` | Source artwork of the TE iceberg sign (viewBox 0 0 762 999, stroke centerlines, 3 paths / 73 unique segments). Original: `TE Logo.svg` (owner-supplied artwork). |
| `te_sign_v3_gt_measurements.svg` | The field sizing drawing recreated as SVG: the artwork wrapped with the measured overall dimensions. |

## GT measurements (measured sign extents)

| Axis | Feet-inches | Inches | mm |
|---|---|---|---|
| Width (left-right) | 6'-9 3/4" | 81.75 | 2076.45 |
| Height (up-down) | 8'-8" | 104.00 | 2641.60 |

The measurements bound the **artwork extents** (bbox x 19.0..757.502,
y 47.0..992.0 in SVG units = 738.502 x 945.0 units), not the SVG viewBox.
Artwork aspect 0.7815 vs measured aspect 0.7861 — 0.6% off, so X and Y are
scaled independently to hit the GT numbers exactly.
