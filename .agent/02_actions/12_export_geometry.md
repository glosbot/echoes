# Action: export geometry

There is **no CLI export command** and no driver helper for exports. What exists:

| Output | How | Status in this repository |
|---|---|---|
| STEP of a component | Fusion API in an exec payload (below) | No family export is current: the IceFinder operator's `export` command is disabled (its manifest predates contract 0.4) |
| STL | Fusion API in an exec payload (below) | Not used by any family here; unverified through this driver |
| DXF / SVG / PDF cut files, nesting | Offline Python from the family's own data | `families/te_sign/04_cnc/` |
| G-code, slicer projects, CAM | Not implemented | |

Export only as part of a [manufacturing release](../01_operations/06_manufacturing_release.md)
or when the person asks for a file.

## STEP of one component (exec payload)

```python
import os, json
OUT = r"<absolute path>/families/<family>/out/release/<stamp>"   # fill in; forward slashes are fine
os.makedirs(OUT, exist_ok=True)
info = driver.ensure_scratch("<family>_verify")           # the document that holds the verified build
design = driver.scratch_design(info)                       # the active design, proven to be that document
root = design.rootComponent
em = design.exportManager
written = []
for occ in root.allOccurrences:
    comp = occ.component
    if comp.bRepBodies.count == 0 or comp.name.startswith("MOCK_"):
        continue                                           # skip empty and non-manufactured components
    path = os.path.join(OUT, comp.name.replace(" ", "_") + ".step")
    if not em.execute(em.createSTEPExportOptions(path, comp)) or not os.path.isfile(path):
        raise RuntimeError("STEP export failed: %s" % path)
    written.append(path)
_result = {"written": written}
print(json.dumps(_result))
```

Adapt the filter to the family's naming (which components are made, which are mocks or
tools). A STEP export writes the component in **its own coordinates**; if the part must
arrive in a manufacturing pose, build or move it into that pose first and say so in the
release README.

## STL of one body (exec payload, unverified here)

```python
opts = em.createSTLExportOptions(body, path)      # body, occurrence or component
opts.meshRefinement = adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
if not em.execute(opts) or not os.path.isfile(path):
    raise RuntimeError("STL export failed: %s" % path)
```

Prefer STEP for hand-over: it keeps exact geometry and the slicer or shop picks the
mesh quality.

## Flat patterns for sheet parts

Do **not** derive cut files by exporting sketches from Fusion. A sheet design should
keep its outlines as plain data in the family (points in mm) and generate both the
Fusion bodies and the DXF/SVG from that same data, offline. `te_sign` does this:

```
cd families/te_sign
python -c "import sys; sys.path.insert(0,'04_cnc'); import te_sign_v3_cnc_export as ex; ex.export('custom','out/cnc')"
python 04_cnc/te_sign_v3_make_handover.py --out out/handover --zip out/handover.zip
```

(needs the offline dependencies listed in `families/te_sign/README.md`).

## After any export

- [ ] File exists and is not empty (the payload above raises otherwise)
- [ ] sha256 recorded in the release manifest
- [ ] Units stated (STEP from Fusion carries its units; DXF often does not: state mm)
- [ ] For fit-critical parts: re-import the STEP into a scratch document and compare
      bounding box and volume with the source body
- [ ] Output is under `out/`, never in the source tree, never committed
