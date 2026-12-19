"""Minimal STEP geometry reader for calibration: bbox of all CARTESIAN_POINTs (mm).

usage: python step_bbox.py <file.step> -> prints JSON {min, max, points, products}.
Only meaningful for a board-only STEP (bare board body) or as a coarse whole-assembly bbox;
a qualified reader (OCC) is a pipeline G10 item, not claimed here.
"""
import json
import re
import sys

txt = open(sys.argv[1], encoding="utf-8", errors="replace").read()
pts = [tuple(float(v) for v in m.group(1).split(","))
       for m in re.finditer(r"CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(([^)]*)\)\s*\)", txt)]
pts = [p for p in pts if len(p) == 3]
mn = [round(min(p[i] for p in pts), 4) for i in range(3)]
mx = [round(max(p[i] for p in pts), 4) for i in range(3)]
units = "MILLI" if ".MILLI." in txt else "UNKNOWN"
print(json.dumps({"min": mn, "max": mx, "points": len(pts), "length_unit": units,
                  "products": len(re.findall(r"=\s*PRODUCT\s*\(", txt))}))
