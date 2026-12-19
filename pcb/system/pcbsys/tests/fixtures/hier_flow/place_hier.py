"""Place the 2-sheet sch_hier fixture from KiCad's netlist of the hierarchy (KiCad 9 bundled python, import pcbnew).

usage: <KiCad python> place_hier.py <sch.net> <out.kicad_pcb> <placement.json> <fp_dir>

2-layer 56 x 44 mm board, parts on a 4 x 3 grid on top, footprint KIID paths = the netlist sheet path + symbol uuid
(so `kicad-cli pcb drc --schematic-parity` matches every symbol of every sheet), Sheetname / Sheetfile from the
netlist, and a GND pour on B.Cu filled at placement (routing makes that fill stale; the flow's R3b refills it).
"""
import json
import os
import sys

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "boardkit"))  # pcbsys/boardkit
from check_connectivity import _find, _parse, _tokens  # noqa: E402  (pure-python s-expr reader)

OX, OY = 100.0, 100.0
W, H = 56.0, 44.0
PITCH, COLS = 12.0, 4
ORDER = ["J1", "U1", "C1", "C2", "R1", "R2", "R3", "U2", "C3", "R4", "J2"]


def mm(v):
    return pcbnew.FromMM(v)


def pt(x, y):
    return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))


def prop(comp, name):
    for p in _find(comp, "property"):
        if _find(p, "name")[0][1] == name:
            return _find(p, "value")[0][1]
    return None


def main():
    net_path, out_pcb, out_json, fp_dir = sys.argv[1:5]
    root = _parse(_tokens(open(net_path, encoding="utf-8").read()))[0][0]
    board = pcbnew.NewBoard(out_pcb)
    board.SetCopperLayerCount(2)
    ds = board.GetDesignSettings()
    nc = ds.m_NetSettings.GetDefaultNetclass()
    nc.SetTrackWidth(mm(0.25))
    nc.SetClearance(mm(0.2))
    nc.SetViaDiameter(mm(0.6))
    nc.SetViaDrill(mm(0.3))
    ds.SetAuxOrigin(pt(0, 0))
    corners = [(0, 0), (W, 0), (W, H), (0, H)]
    for a, b in zip(corners, corners[1:] + corners[:1]):
        s = pcbnew.PCB_SHAPE(board)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(pt(*a))
        s.SetEnd(pt(*b))
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(mm(0.1))
        board.Add(s)
    nets = {}
    for net in _find(_find(root, "nets")[0], "net"):
        name = _find(net, "name")[0][1]
        board.Add(pcbnew.NETINFO_ITEM(board, name))
        nets[name] = [(_find(n, "ref")[0][1], _find(n, "pin")[0][1]) for n in _find(net, "node")]
    comps = {_find(c, "ref")[0][1]: c for c in _find(_find(root, "components")[0], "comp")}
    if sorted(comps) != sorted(ORDER):
        raise RuntimeError("netlist parts %s != fixture parts %s" % (sorted(comps), sorted(ORDER)))
    fps, record = {}, {"board_mm": [W, H], "parts": {}}
    for i, ref in enumerate(ORDER):
        comp = comps[ref]
        lib, name = _find(comp, "footprint")[0][1].split(":")
        fp = pcbnew.FootprintLoad(os.path.join(fp_dir, lib + ".pretty"), name)
        if fp is None:
            raise RuntimeError("footprint %s:%s not found" % (lib, name))
        fp.SetFPID(pcbnew.LIB_ID(lib, name))
        fp.SetReference(ref)
        fp.SetValue(_find(comp, "value")[0][1])
        sheet = _find(comp, "sheetpath")[0]
        sheet_ts = _find(sheet, "tstamps")[0][1]
        fp.SetPath(pcbnew.KIID_PATH(sheet_ts.rstrip("/") + "/" + _find(comp, "tstamps")[0][1]))
        fp.SetSheetfile(prop(comp, "Sheetfile") or "")
        fp.SetSheetname(prop(comp, "Sheetname") or "")
        supplier_pn = prop(comp, "SUPPLIER_PN")
        if supplier_pn:
            fp.SetField("SUPPLIER_PN", supplier_pn)
            fp.GetFieldByName("SUPPLIER_PN").SetVisible(False)
        board.Add(fp)
        x, y = 8.0 + PITCH * (i % COLS), 10.0 + PITCH * (i // COLS)
        fp.SetPosition(pt(x, y))
        fps[ref] = fp
        record["parts"][ref] = {"x": x, "y": y, "path": sheet_ts + _find(comp, "tstamps")[0][1]}
    for name, nodes in nets.items():
        ni = board.FindNet(name)
        for ref, pin in nodes:
            pads = [p for p in fps[ref].Pads() if p.GetNumber() == pin]
            if not pads:
                raise RuntimeError("%s has no pad %s for net %s" % (ref, pin, name))
            for p in pads:
                p.SetNet(ni)
    z = pcbnew.ZONE(board)
    z.SetLayer(pcbnew.B_Cu)
    z.SetNet(board.FindNet("GND"))
    o = z.Outline()
    o.NewOutline()
    for x, y in ((0.5, 0.5), (W - 0.5, 0.5), (W - 0.5, H - 0.5), (0.5, H - 0.5)):
        o.Append(mm(OX + x), mm(OY + y))
    z.SetLocalClearance(mm(0.3))
    z.SetMinThickness(mm(0.2))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    board.Add(z)
    if not pcbnew.SaveBoard(out_pcb, board):
        raise RuntimeError("SaveBoard failed")
    b = pcbnew.LoadBoard(out_pcb)                    # fill on the saved board (project + rules loaded like a user's)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    if not pcbnew.SaveBoard(out_pcb, b):
        raise RuntimeError("SaveBoard after fill failed")
    json.dump(record, open(out_json, "w", encoding="utf-8"), indent=1)
    print("PLACE_OK", out_pcb)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
