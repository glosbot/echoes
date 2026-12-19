"""Board-side helpers run with KiCad 9's bundled python.exe (import pcbnew).

  manifest   <board> <out.json>                        board pad->net map (read from the.kicad_pcb)
  verify     <board> <placement.json> <out.json>       D4 pose + pad-1 read-back after a fresh load
  models     <board> <out.json> <kicad_3dmodel_dir>     every assembled footprint has an existing 3D model
  dsn        <board> <out.dsn>                          pcbnew ExportSpecctraDSN
  ses        <board> <in.ses> <out.kicad_pcb>           pcbnew ImportSpecctraSES + SaveBoard
  stats      <board> <out.json>                         track/via counts, per-net routed state
  break_drc  <board> <out.kicad_pcb>                    negative fixture: add a VBUS track across a GND pad
  break_conn <board> <out.kicad_pcb>                    negative fixture: move R1 pad 1 from CC1 to GND
Exit 0 on success; any mismatch in `verify` exits 1 after writing the report.
"""
import json
import math
import sys

import pcbnew


def load(path):
    b = pcbnew.LoadBoard(path)
    if b is None:
        raise RuntimeError(f"LoadBoard failed: {path}")
    return b


def manifest(board_path, out):
    b = load(board_path)
    m = {}
    for fp in b.GetFootprints():
        ref = fp.GetReference()
        pins = {}
        for p in fp.Pads():
            n = p.GetNetname()
            if not p.GetNumber():
                continue
            prev = pins.get(p.GetNumber())
            if prev is not None and prev != n:
                pins[p.GetNumber()] = f"CONFLICT({prev}|{n})"  # same-number pads on different nets
            else:
                pins[p.GetNumber()] = n
        m[ref] = {"footprint": str(fp.GetFPID().GetUniStringLibId()),
                  "exclude_from_bom": bool(fp.IsExcludedFromBOM()),
                  "exclude_from_pos": bool(fp.IsExcludedFromPosFiles()),
                  "layer": b.GetLayerName(fp.GetLayer()),
                  "pins": {k: v for k, v in pins.items() if v}}
    json.dump(m, open(out, "w", encoding="utf-8"), indent=1, sort_keys=True)


def verify(board_path, placement_path, out):
    b = load(board_path)
    rec = json.load(open(placement_path, encoding="utf-8"))
    ox, oy = rec["origin_offset_mm"]
    rows, errs = {}, []
    aux = b.GetDesignSettings().GetAuxOrigin()
    if (round(pcbnew.ToMM(aux.x), 4), round(pcbnew.ToMM(aux.y), 4)) != (ox, oy):
        errs.append(f"aux origin {pcbnew.ToMM(aux.x)},{pcbnew.ToMM(aux.y)} != {ox},{oy}")
    for fp in b.GetFootprints():
        ref = fp.GetReference()
        exp = rec["parts"][ref]
        pos = fp.GetPosition()
        got = {"x": round(pcbnew.ToMM(pos.x), 4), "y": round(pcbnew.ToMM(pos.y), 4),
               "rot": round(fp.GetOrientationDegrees() % 360, 4),
               "layer": b.GetLayerName(fp.GetLayer())}
        ke = exp["kicad_expected"]
        for k in ("x", "y", "rot", "layer"):
            if (abs(got[k] - ke[k]) > 1e-3) if k != "layer" else got[k] != ke[k]:
                errs.append(f"{ref}.{k}: got {got[k]} expected {ke[k]}")
        row = {"kicad": got, "expected": ke, "cad": exp["cad"]}
        # Independent prediction of EVERY pad in the CAD frame (seen from +Z), from the
        # library-local offsets (lx, ly; KiCad Y-down) and the CAD pose only:
        #   top:    pad_cad = pos_cad + Rccw(rot_cad). (lx, -ly)
        #   bottom: pad_cad = pos_cad + Rccw(-rot_cad). (lx,  ly)
        # i.e. a bottom part is the library pattern mirrored about the CAD X axis, with
        # rot_k = (-rot_cad) mod 360 (CONVENTIONS 8). Established empirically on KiCad 9.0.8
        # (FOOTPRINT.Flip(LEFT_RIGHT) then SetOrientationDegrees(rot_k)) at G0.
        c = exp["cad"]
        pads = {}
        board_pads = {}
        for p in fp.Pads():
            pp = p.GetPosition()
            board_pads.setdefault(p.GetNumber(), []).append(
                (round(pcbnew.ToMM(pp.x) - ox, 4), round(-(pcbnew.ToMM(pp.y) - oy), 4)))
        worst = 0.0
        for num, lx, ly in exp["pads_local_mm"]:
            if c["side"] == "top":
                vx, vy, t = lx, -ly, math.radians(c["rot"])
            else:
                vx, vy, t = lx, ly, math.radians(-c["rot"])
            pred = (round(c["x"] + vx * math.cos(t) - vy * math.sin(t), 4),
                    round(c["y"] + vx * math.sin(t) + vy * math.cos(t), 4))
            d = min(max(abs(q[0] - pred[0]), abs(q[1] - pred[1])) for q in board_pads.get(num, [(1e9, 1e9)]))
            worst = max(worst, d)
            pads.setdefault(num, {"predicted_cad_mm": pred, "error_mm": round(d, 5)})
            if d > 1e-3:
                errs.append(f"{ref} pad {num}: no board pad within 1 um of predicted {pred} (off {d:.4f})")
        row["pads_checked"] = len(exp["pads_local_mm"])
        row["worst_pad_error_mm"] = round(worst, 6)
        row["pads"] = pads
        rows[ref] = row
    res = {"pass": not errs, "errors": errs, "parts": rows}
    json.dump(res, open(out, "w", encoding="utf-8"), indent=1)
    print("VERIFY", "PASS" if not errs else "FAIL", errs)
    sys.exit(0 if not errs else 1)


def models(board_path, out, kicad_3d_dir):
    """Every assembled footprint (not excluded from BOM) must reference >= 1 existing 3D model."""
    import os
    b = load(board_path)
    proj = os.path.dirname(os.path.abspath(board_path))
    rows, errs = {}, []
    for fp in b.GetFootprints():
        ref = fp.GetReference()
        files = []
        for m in fp.Models():
            f = m.m_Filename
            f = f.replace("${KICAD9_3DMODEL_DIR}", kicad_3d_dir).replace("${KIPRJMOD}", proj)
            files.append({"ref": m.m_Filename, "resolved": f, "exists": os.path.isfile(f),
                          "show": bool(m.m_Show)})
        assembled = not fp.IsExcludedFromBOM()
        ok = any(x["exists"] and x["show"] for x in files)
        rows[ref] = {"assembled": assembled, "models": files, "has_model": ok}
        if assembled and not ok:
            errs.append(f"{ref} ({fp.GetFPID().GetUniStringLibId()}) has no existing 3D model")
    res = {"pass": not errs, "errors": errs, "footprints": rows}
    json.dump(res, open(out, "w", encoding="utf-8"), indent=1)
    print("MODELS", "PASS" if not errs else "FAIL", errs)
    sys.exit(0 if not errs else 1)


def dsn(board_path, out):
    b = load(board_path)
    if not pcbnew.ExportSpecctraDSN(b, out):
        raise RuntimeError("ExportSpecctraDSN returned False")


def ses(board_path, ses_path, out):
    b = load(board_path)
    if not pcbnew.ImportSpecctraSES(b, ses_path):
        raise RuntimeError("ImportSpecctraSES returned False")
    if not pcbnew.SaveBoard(out, b):
        raise RuntimeError("SaveBoard failed")


def stats(board_path, out):
    b = load(board_path)
    tracks = [t for t in b.GetTracks() if t.GetClass() == "PCB_TRACK"]
    vias = [t for t in b.GetTracks() if t.GetClass() == "PCB_VIA"]
    b.BuildConnectivity()
    unrouted = b.GetConnectivity().GetUnconnectedCount(False)
    res = {"tracks": len(tracks), "vias": len(vias), "unconnected": unrouted,
           "track_length_mm": round(sum(pcbnew.ToMM(t.GetLength()) for t in tracks), 3)}
    json.dump(res, open(out, "w", encoding="utf-8"), indent=1)
    print("STATS", res)


def break_drc(board_path, out):
    b = load(board_path)
    fps = {f.GetReference(): f for f in b.GetFootprints()}
    vbus = [p for p in fps["C1"].Pads() if p.GetNumber() == "1"][0]
    gnd = [p for p in fps["C1"].Pads() if p.GetNumber() == "2"][0]
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(vbus.GetPosition())
    t.SetEnd(gnd.GetPosition())  # VBUS copper straight onto a GND pad: short + clearance
    t.SetWidth(pcbnew.FromMM(0.25))
    t.SetLayer(pcbnew.F_Cu)
    t.SetNet(vbus.GetNet())
    b.Add(t)
    if not pcbnew.SaveBoard(out, b):
        raise RuntimeError("SaveBoard failed")


def break_conn(board_path, out):
    b = load(board_path)
    r1 = [f for f in b.GetFootprints() if f.GetReference() == "R1"][0]
    pad = [p for p in r1.Pads() if p.GetNumber() == "1"][0]
    gnd = b.FindNet("/GND") or b.FindNet("GND")
    if gnd is None:
        raise RuntimeError("no GND net")
    pad.SetNet(gnd)
    if not pcbnew.SaveBoard(out, b):
        raise RuntimeError("SaveBoard failed")


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    {"manifest": manifest, "verify": verify, "dsn": dsn, "models": models, "ses": ses, "stats": stats,
     "break_drc": break_drc, "break_conn": break_conn}[cmd](*args)
