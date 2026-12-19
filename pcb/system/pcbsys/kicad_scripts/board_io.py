"""Board-side helpers, run with KiCad 9's bundled python.exe (import pcbnew). Ported from the S0
demo's board_tool.py (now pcbsys/boardkit/board_tool.py); the gate checkers use this copy.

  manifest   <board> <out.json>              {ref: {footprint, pins: {pad: net}}} read from the board
  dsn        <board> <out.dsn>               pcbnew ExportSpecctraDSN
  ses        <board> <in.ses> <out.kicad_pcb> pcbnew ImportSpecctraSES + SaveBoard
  stats      <board> <out.json>              tracks, vias, unconnected count
  break_conn <board> <out.kicad_pcb> <ref> <pad> <net>   negative fixture: move one pad to another net
"""
import json
import sys

import pcbnew


def load(path):
    b = pcbnew.LoadBoard(path)
    if b is None:
        raise RuntimeError("LoadBoard failed: %s" % path)
    return b


def manifest(board_path, out):
    b = load(board_path)
    m = {}
    for fp in b.GetFootprints():
        pins = {}
        for p in fp.Pads():
            num, n = p.GetNumber(), p.GetNetname()
            if not num:
                continue
            prev = pins.get(num)
            pins[num] = ("CONFLICT(%s|%s)" % (prev, n)) if (prev is not None and prev != n) else n
        m[fp.GetReference()] = {"footprint": str(fp.GetFPID().GetUniStringLibId()),
                                "pins": {k: v for k, v in pins.items() if v}}
    json.dump(m, open(out, "w", encoding="utf-8"), indent=1, sort_keys=True)


def dsn(board_path, out):
    if not pcbnew.ExportSpecctraDSN(load(board_path), out):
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
    res = {"tracks": len(tracks), "vias": len(vias),
           "unconnected": b.GetConnectivity().GetUnconnectedCount(False)}
    json.dump(res, open(out, "w", encoding="utf-8"), indent=1)


def break_conn(board_path, out, ref, pad_num, net):
    b = load(board_path)
    fp = [f for f in b.GetFootprints() if f.GetReference() == ref][0]
    pad = [p for p in fp.Pads() if p.GetNumber() == pad_num][0]
    target = b.FindNet(net)
    if target is None:
        raise RuntimeError("net %s not on board" % net)
    pad.SetNet(target)
    if not pcbnew.SaveBoard(out, b):
        raise RuntimeError("SaveBoard failed")


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    {"manifest": manifest, "dsn": dsn, "ses": ses, "stats": stats, "break_conn": break_conn}[cmd](*args)
