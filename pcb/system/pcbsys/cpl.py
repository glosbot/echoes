"""CPL rotation/offset correction from fab_rules/rotations.json (SYSTEM_DESIGN 8.2, G6 input).

apply(rows, rotations) takes CPL rows {designator, supplier_pn, footprint, x, y, rot, side} in the CAD/KiCad
frame and returns corrected rows with a per-line `correction` status: VERIFIED (entry applied) or
NOT_VERIFIED (no verified evidence; the KiCad rotation is passed through unchanged and G6 cannot
PASS). Nothing is guessed.
"""

import json
import math
import pathlib

from .limits_validate import schema_validator
from .util import SYS_REL, load_json, repo_root


class RotationsError(ValueError):
    pass


def load_rotations(path=None, root=None):
    root = pathlib.Path(root or repo_root())
    path = pathlib.Path(path or root / SYS_REL / "fab_rules/rotations.json")
    doc = load_json(path)
    schema = load_json(root / SYS_REL / "schemas/rotations.schema.json")
    errs = [e.message for e in schema_validator(schema).iter_errors(doc)]
    if errs:
        raise RotationsError("rotations.json invalid: %s" % errs[:5])
    index = {}
    for e in doc["entries"]:
        key = (e["supplier_pn"], e["footprint"])
        if key in index:
            raise RotationsError("duplicate rotations entry %s" % (key,))
        index[key] = e
    return index


def _fp_name(footprint):
    return footprint.split(":", 1)[-1]


def apply(rows, index):
    out = []
    for r in rows:
        key = (r["supplier_pn"], _fp_name(r["footprint"]))
        e = index.get(key)
        row = dict(r)
        if e is None or e["status"] != "VERIFIED":
            row["correction"] = "NOT_VERIFIED"
            row["cpl_rot"] = r["rot"] % 360
            row["cpl_x"], row["cpl_y"] = r["x"], r["y"]
            out.append(row)
            continue
        off = e["rotation_offset_deg"]
        if r["side"] == "bottom" and e.get("rotation_offset_bottom_deg") is not None:
            off = e["rotation_offset_bottom_deg"]
        dx, dy = e["offset_xy_mm"]
        a = math.radians(r["rot"])
        if r["side"] == "bottom":
            dx = -dx                      # footprint is mirrored in X on the bottom
        row["cpl_x"] = round(r["x"] + dx * math.cos(a) - dy * math.sin(a), 4)
        row["cpl_y"] = round(r["y"] + dx * math.sin(a) + dy * math.cos(a), 4)
        row["cpl_rot"] = round((r["rot"] + off) % 360, 4)
        row["correction"] = "VERIFIED"
        row["evidence"] = e["evidence"]
        out.append(row)
    return out


def summary(rows):
    nv = [r["designator"] for r in rows if r["correction"] != "VERIFIED"]
    return {"lines": len(rows), "not_verified": nv, "all_verified": not nv}
