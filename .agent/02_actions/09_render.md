# Action: render (viewport picture)

Render when looks, orientation or a person's review matter. Probes stay the primary
verification; a picture proves nothing about a dimension.

## 1. Set the camera (exec payload)

`echoes render` saves the viewport as it is. Set the view first. Set eye, target and up
**explicitly**; orientation presets can silently do nothing.

```python
# camera.py : coordinates in centimetres (raw Fusion API)
info = driver.ensure_scratch("hello_box_verify") # the document you want pictured, now active
driver.scratch_design(info)                      # raises unless that document is really in front
vp = app.activeViewport
cam = vp.camera
cam.isSmoothTransition = False
cam.cameraType = adsk.core.CameraTypes.OrthographicCameraType
cam.target = adsk.core.Point3D.create(0, 0, 0)
cam.eye = adsk.core.Point3D.create(20, -30, 25)  # direction target -> eye is what matters before fit()
cam.upVector = adsk.core.Vector3D.create(0, 0, 1)
vp.camera = cam
vp.fit()
```

```
echoes exec --file camera.py
```

Eye offsets for standard views (relative to the target, then `fit()`):

| View | Eye offset | Up |
|---|---|---|
| Isometric | `(1, -1, 1)` scaled | `(0, 0, 1)` |
| Top | `(0, 0, 1)` | `(0, 1, 0)` |
| Front | `(0, -1, 0)` | `(0, 0, 1)` |
| Right | `(1, 0, 0)` | `(0, 0, 1)` |
| Underside | `(0, 0, -1)` | `(0, 1, 0)` |

## 2. Save the picture

```
echoes render                              # into the driver's render folder
echoes render --dir families/<family>/out/renders
echoes render --json
```

Prints the PNG path (`render_<milliseconds>.png`). The default folder is `render_dir`
from the driver config (`<config dir>/renders`). Read the PNG to inspect it.

For a fixed image size, save from the payload instead:
`vp.saveAsImageFile(path, 1600, 1200)` (the CLI saves at the viewport's current size).

## 3. Look at it critically

- [ ] The right document was in front (the name is in the `ensure_scratch` result)
- [ ] The whole object is in frame, nothing clipped
- [ ] Construction planes and sketches are not cluttering the view
      (`component_ops.end_component` hides them per component)
- [ ] Take at least two directions; one view hides whatever is behind it

## Focus views (optional)

A document can declare named focus areas (ghosting everything except the bodies of
interest, with a stored camera). `GET /api/focus` lists them and `POST /api/focus`
switches (`{"area": "<name>"}`, `{"area": "off"}`, `{"ghost": 0.0 to 0.6}`,
`{"component": "<name>"}`). A switch changes body opacity and visibility and an area
switch adds review bodies and a named view; it never changes the design's own geometry.
Every `POST /api/focus`, `{"area": "off"}` included, runs only in a driver-owned document
(409 otherwise); `GET /api/focus` reads any document. Only documents
whose family wrote a declaration have areas; see `driver/ops/focus_ops.py` and
`families/icefinder/01_components/icefinder_v0_focus.py`.

## Rules

- Renders are session output. Keep them under `out/` or the driver's render folder;
  they are gitignored. Name them in the report, do not rely on them being kept.
- A render shows the **active** document. If a person is working in Fusion, their
  document may be in front; `ensure_scratch` brings yours forward, which also changes
  what they see. Do it only when a picture is needed.
- Photorealistic rendering is not implemented; this is a viewport capture.
