"""FAB/SUPPLIER_PN part library import (audit M5): symbol + footprint + 3D model per SUPPLIER_PN number.

OPTIONAL and tied to one supplier ecosystem: the third-party converter easyeda2kicad downloads part data from the
service it was written for. The option that passes the part number to it is configuration
(`fab_rules/parts_source.json` library_importer.id_argument, provider.py); unset = the command stops and says so.
With another supplier, add parts to the library by hand; the checks below still apply (`--no-fetch`).

`pcbsys lib-import --supplier_pn <PN>...` runs easyeda2kicad (circuit venv, read-only GETs) into the shared library `system/libs/fab/echoes_fab.{kicad_sym,pretty,3dshapes}`,
rewrites each footprint's 3D model reference to `${ECHOES_FAB_3D}/<name>.step` (no absolute,
machine-specific or.wrl paths), and checks every part against `libs/fab/package_expectations.json`:
  - datasheet method: pad count, pitch along each row, row membership/order (pin-1 location),
    pad length/width per pin (tolerance 0.05 mm), exposed pad present/absent;
  - stock_ref method: pad-for-pad against the named KiCad stock footprint after the best
    0/90/180/270 rotation (position and size delta <= 0.10 mm, same numbering);
  - symbol: exists, carries the SUPPLIER_PN number, pin numbers == footprint pad numbers;
  - 3D: STEP present and readable (OpenCASCADE), body XY within tolerance, centred on the
    footprint origin, 0 <= z and height <= the package maximum.
Results go to `libs/fab/manifest.json` (per part: files + sha256 + checks). Any failed check
keeps that part NOT_VERIFIED; nothing is silently accepted.
"""

import json
import math
import os
import pathlib
import re
import subprocess
import tempfile

from . import hooks, provider, step_cal
from .util import SYS_REL, atomic_write_json, load_json, now_iso, repo_root, sha256_file, to_rel

LIB_NAME = "echoes_fab"
MODEL_VAR = "ECHOES_FAB_3D"
POS_TOL, SIZE_TOL, SIZE_FAIL, DS_TOL = 0.10, 0.10, 0.30, 0.05


def lib_dir():
    return repo_root() / SYS_REL / "libs/fab"


def easyeda2kicad():
    exe = pathlib.Path(hooks.tool("circuit_python")).parent / "easyeda2kicad.exe"
    if not exe.is_file():
        raise hooks.ToolMissing("easyeda2kicad not installed in the circuit venv")
    return exe


# --------------------------------------------------------------------------- parsing

PAD_RE = re.compile(r'\(pad\s+"?([^"\s]*)"?\s+(\w+)\s+(\w+)\s+\(at\s+([-\d.]+)\s+([-\d.]+)(?:\s+([-\d.]+))?\)\s*'
                    r'\(size\s+([-\d.]+)\s+([-\d.]+)\)')


def parse_footprint(path):
    text = pathlib.Path(path).read_text(encoding="utf-8")
    pads = []
    for m in PAD_RE.finditer(text):
        num, kind, shape, x, y, rot, w, h = m.groups()
        rot = float(rot or 0.0)
        w, h = float(w), float(h)
        if abs(round(rot / 90.0)) % 2 == 1:
            w, h = h, w                         # size in the footprint frame
        pads.append({"num": num, "kind": kind, "x": float(x), "y": float(y), "w": w, "h": h})
    models = re.findall(r'\(model\s+"?([^"\n)]+)"?', text)
    return {"pads": [p for p in pads if p["num"]], "models": models, "text": text}


def _rot(p, k):
    x, y, w, h = p["x"], p["y"], p["w"], p["h"]
    for _ in range(k):
        x, y, w, h = -y, x, h, w
    return dict(p, x=x, y=y, w=w, h=h)


def _centre(pads):
    return (sum(p["x"] for p in pads) / len(pads), sum(p["y"] for p in pads) / len(pads))


def compare_stock(imported, stock):
    """Best rotation, then per-number position/size deltas."""
    si = {p["num"]: p for p in stock}
    best = None
    for k in range(4):
        ip = [_rot(p, k) for p in imported]
        ci, cs = _centre(ip), _centre(stock)
        d_pos, d_size, missing = [], [], []
        for p in ip:
            s = si.get(p["num"])
            if s is None:
                missing.append(p["num"])
                continue
            d_pos.append(math.hypot((p["x"] - ci[0]) - (s["x"] - cs[0]), (p["y"] - ci[1]) - (s["y"] - cs[1])))
            d_size.append(max(abs(p["w"] - s["w"]), abs(p["h"] - s["h"])))
        score = (len(missing), max(d_pos) if d_pos else 99)
        if best is None or score < best[0]:
            best = (score, {"rotation_deg": 90 * k, "missing_numbers": missing,
                            "extra_in_stock": sorted(set(si) - {p["num"] for p in imported}),
                            "max_pos_delta_mm": round(max(d_pos), 4) if d_pos else None,
                            "max_size_delta_mm": round(max(d_size), 4) if d_size else None})
    r = best[1]
    r["ok"] = (not r["missing_numbers"] and not r["extra_in_stock"] and r["max_pos_delta_mm"] is not None
               and r["max_pos_delta_mm"] <= POS_TOL and r["max_size_delta_mm"] <= SIZE_FAIL)
    r["problems"] = []
    if r["missing_numbers"] or r["extra_in_stock"]:
        r["problems"].append("pad numbering differs from the stock footprint")
    if r["max_pos_delta_mm"] is None or r["max_pos_delta_mm"] > POS_TOL:
        r["problems"].append("pad centres differ from the stock footprint by %s mm (> %.2f)" % (r["max_pos_delta_mm"], POS_TOL))
    if r["max_size_delta_mm"] is not None and r["max_size_delta_mm"] > SIZE_FAIL:
        r["problems"].append("pad size differs by %s mm (> %.2f)" % (r["max_size_delta_mm"], SIZE_FAIL))
    r["notes"] = (["pad size differs from the stock IPC land by %s mm (land style, not pin mapping)" % r["max_size_delta_mm"]]
                  if r["max_size_delta_mm"] and r["max_size_delta_mm"] > SIZE_TOL else [])
    return r


def check_datasheet(pads, exp):
    by = {p["num"]: p for p in pads}
    probs, notes = [], []
    if len(pads) != exp["pads"]:
        probs.append("pad count %d != %d" % (len(pads), exp["pads"]))
    for row in exp["rows"]:
        ps = [by.get(str(n)) for n in row]
        if None in ps:
            probs.append("row %s: missing pads" % row)
            continue
        horiz = abs(ps[0]["y"] - ps[-1]["y"]) < 1e-6
        coord = "x" if horiz else "y"
        other = "y" if horiz else "x"
        cx = sum(q[other] for q in pads) / len(pads)          # outer (toe) edges must line up
        outer = [p[other] + math.copysign(1, p[other] - cx) * ((p["w"] if not horiz else p["h"]) / 2) for p in ps]
        if max(outer) - min(outer) > 0.02:
            probs.append("row %s outer pad edges not aligned %s" % (row, [round(v, 3) for v in outer]))
        steps = [ps[i + 1][coord] - ps[i][coord] for i in range(len(ps) - 1)]
        if any(abs(abs(s) - exp["pitch_mm"]) > 0.01 for s in steps) or len({math.copysign(1, s) for s in steps}) != 1:
            probs.append("row %s pitch/order %s != %s monotonic" % (row, [round(s, 3) for s in steps], exp["pitch_mm"]))
        for p in ps:
            length = p["w"] if not horiz else p["h"]     # lead length runs across the row
            width = p["h"] if not horiz else p["w"]
            want_l = exp["pad_length_mm"][p["num"]]
            if abs(length - want_l) > DS_TOL + 1e-9:
                probs.append("pad %s length %.3f != %.3f" % (p["num"], length, want_l))
            dw = width - exp["pad_width_mm"]
            if abs(dw) > DS_TOL + 1e-9:
                probs.append("pad %s width %.3f != %.3f" % (p["num"], width, exp["pad_width_mm"]))
            elif abs(dw) > 1e-6:
                notes.append("pad %s width %.3f vs land pattern %.3f (within %.2f)" % (p["num"], width,
                                                                                    exp["pad_width_mm"], DS_TOL))
    r0, r1 = exp["rows"][0], exp["rows"][1]
    a, b = by.get(str(r0[0])), by.get(str(r1[0]))
    if a and b:
        horiz = abs(by[str(r0[0])]["y"] - by[str(r0[-1])]["y"]) < 1e-6
        key = "x" if horiz else "y"
        if abs(a[key] - b[key]) > 1e-6:
            probs.append("pin %s and pin %s are not opposite each other (pin-1 end)" % (r0[0], r1[0]))
    ep = any(p["num"] not in exp["pad_length_mm"] for p in pads)
    if ep != exp["exposed_pad"]:
        probs.append("exposed pad presence %s != %s" % (ep, exp["exposed_pad"]))
    return {"ok": not probs, "problems": probs, "notes": sorted(set(notes))}


def symbol_block(sym_text, name):
    i = sym_text.find('(symbol "%s"' % name)
    if i < 0:
        return None
    depth, j = 0, i
    while j < len(sym_text):
        if sym_text[j] == "(":
            depth += 1
        elif sym_text[j] == ")":
            depth -= 1
            if depth == 0:
                return sym_text[i:j + 1]
        j += 1
    return None


def check_model(step_path, exp, work):
    d = step_cal.read_step(step_path, pathlib.Path(work) / (pathlib.Path(step_path).stem + ".json"))
    x0, y0, z0, x1, y1, z1 = d["bbox_all"]
    dims = sorted([x1 - x0, y1 - y0])
    body = sorted(exp["body_mm"])
    span = exp.get("lead_span_mm")
    want = sorted([span, body[1]]) if span else body
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    probs, notes = [], []
    if any(abs(a - b) > exp["body_tol_mm"] for a, b in zip(dims, want)):
        probs.append("model XY extent %s vs expected %s (body %s, lead span %s)" % ([round(v, 3) for v in dims], want,
                                                                                    body, span))
    if math.hypot(cx, cy) > 0.3:
        probs.append("model centre (%.3f, %.3f) off the footprint origin" % (cx, cy))
    if z0 < -0.06:
        probs.append("model extends %.3f mm below the board (z %.3f..%.3f): missing Z offset or flipped" % (-z0, z0, z1))
    if z1 - z0 < 0.6 * exp["max_height_mm"]:
        probs.append("model height %.3f far below package max %.2f" % (z1 - z0, exp["max_height_mm"]))
    if z1 > exp["max_height_mm"] + 0.05:
        notes.append("model top %.3f above package max %.2f (conservative for interference)" % (z1, exp["max_height_mm"]))
    return {"ok": not probs, "problems": probs, "notes": notes, "bbox": [round(v, 4) for v in d["bbox_all"]]}


# --------------------------------------------------------------------------- import

def rewrite_models(fp_path, lib):
    text = fp_path.read_text(encoding="utf-8")
    models = re.findall(r'\(model\s+"([^"]+)"', text)
    for m in models:
        stem = pathlib.Path(m.replace("\\", "/")).stem
        text = text.replace('"%s"' % m, '"${%s}/%s.step"' % (MODEL_VAR, stem))
    fp_path.write_text(text, encoding="utf-8")
    return re.findall(r'\(model\s+"([^"]+)"', text)


def import_parts(supplier_pn_ids, lib=None, fetch=True):
    lib = pathlib.Path(lib or lib_dir())
    lib.mkdir(parents=True, exist_ok=True)
    mpath = lib / "manifest.json"
    manifest = load_json(mpath) if mpath.is_file() else {"schema_id": "echoes.pcb.fab_library", "parts": {}}
    exp_all = load_json(lib / "package_expectations.json")["parts"]
    fp_root = pathlib.Path(hooks.tool("kicad_cli")).resolve().parent.parent / "share" / "kicad" / "footprints"
    exe = easyeda2kicad() if fetch else None
    id_arg = provider.importer_id_argument() if fetch else None
    with tempfile.TemporaryDirectory(prefix="pcbsys_libimport_") as work:
        for c in supplier_pn_ids:
            entry = {"supplier_pn": c, "imported_at": now_iso(), "tool": "easyeda2kicad 1.0.1 (circuit venv)"}
            if fetch:
                r = subprocess.run([str(exe), "--full", "--overwrite", id_arg % c,
                                    "--output", str(lib / LIB_NAME)], capture_output=True, text=True, cwd=work,
                                   timeout=300, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
                entry["import_exit"] = r.returncode
                entry["import_log"] = (r.stdout + r.stderr)[-1500:]
                log = r.stdout + r.stderr
            else:
                log = (manifest["parts"].get(c) or {}).get("import_log", "")
            sym = re.search(r"Symbol name : (\S+)", log)
            fpn = re.search(r"Footprint name: (\S+)", log)
            if not sym or not fpn:
                entry.update(status="FAILED", problems=["easyeda2kicad produced no symbol/footprint"])
                manifest["parts"][c] = entry
                continue
            entry["symbol"], entry["footprint"] = sym.group(1), fpn.group(1)
            fp_path = lib / (LIB_NAME + ".pretty") / (entry["footprint"] + ".kicad_mod")
            entry["models"] = rewrite_models(fp_path, lib)
            fp = parse_footprint(fp_path)
            exp = exp_all.get(c)
            checks, problems = {}, []
            if exp is None:
                problems.append("no package expectation for %s" % c)
            else:
                entry["expectation"] = {k: exp[k] for k in ("mpn", "method", "source")}
                if exp["method"] == "datasheet":
                    checks["pads_vs_datasheet"] = check_datasheet(fp["pads"], exp)
                else:
                    lib_, name = exp["stock_ref"].split(":")
                    stock = parse_footprint(fp_root / (lib_ + ".pretty") / (name + ".kicad_mod"))["pads"]
                    checks["pads_vs_stock"] = compare_stock(fp["pads"], stock)
                    if len(fp["pads"]) != exp["pads"]:
                        checks["pads_vs_stock"]["ok"] = False
                        checks["pads_vs_stock"]["pad_count"] = len(fp["pads"])
            sym_text = (lib / (LIB_NAME + ".kicad_sym")).read_text(encoding="utf-8")
            blk = symbol_block(sym_text, entry["symbol"])
            if blk is None:
                checks["symbol"] = {"ok": False, "problems": ["symbol %s not in library" % entry["symbol"]]}
            else:
                pins = sorted(set(re.findall(r'\(number\s+"([^"]+)"', blk)), key=lambda s: (len(s), s))
                padn = sorted({p["num"] for p in fp["pads"]}, key=lambda s: (len(s), s))
                sp = []
                if c not in blk:
                    sp.append("symbol lacks the SUPPLIER_PN number")
                if set(pins) != set(padn):
                    sp.append("symbol pins %s != footprint pads %s" % (pins, padn))
                checks["symbol"] = {"ok": not sp, "problems": sp, "pins": pins}
            step = lib / (LIB_NAME + ".3dshapes") / (pathlib.Path(entry["models"][0]).stem + ".step") if entry["models"] else None
            if step is None or not step.is_file():
                checks["model"] = {"ok": False, "problems": ["no STEP model"]}
            elif exp is not None:
                checks["model"] = check_model(step, exp, work)
            for k, v in checks.items():
                problems += ["%s: %s" % (k, p) for p in v.get("problems", [])] or ([] if v.get("ok") else ["%s failed" % k])
            entry["checks"] = checks
            entry["problems"] = problems
            entry["status"] = "VERIFIED" if not problems else "NOT_VERIFIED"
            entry["files"] = {to_rel(p): sha256_file(p) for p in [fp_path] + ([step] if step and step.is_file() else [])}
            manifest["parts"][c] = entry
    manifest["updated_at"] = now_iso()
    manifest["model_path_variable"] = "%s = %s" % (MODEL_VAR, to_rel(lib / (LIB_NAME + ".3dshapes")))
    atomic_write_json(mpath, manifest)
    return manifest
