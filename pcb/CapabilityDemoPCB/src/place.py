"""Demo D4: build + place the board from the KiCad netlist with KiCad 9's bundled pcbnew Python.

usage: <KiCad>\\bin\\python.exe place.py <netlist.net> <out.kicad_pcb> <placement.json> <fp_dir>

Frames (CONVENTIONS.md 8): CAD X right / Y up / mm; x_k = x_cad + OX, y_k = -y_cad + OY with
(OX, OY) = (100, 100) also set as the aux (drill/place) origin. Top rot_k = rot_cad;
bottom rot_k = (-rot_cad) mod 360 with the footprint flipped (left/right) to B.*.
Writes placement.json: the intended CAD poses + every pad's library-local offset.
Footprint symbol links (KIID path = /<schematic symbol uuid>) are set from the netlist so
`kicad-cli pcb drc --schematic-parity` can compare against the schematic.
"""
import json
import os
import sys

import pcbnew

OX, OY = 100.0, 100.0
BOARD_W, BOARD_H = 36.0, 28.0  # CAD extents, centred on the CAD origin

# ref: (x_cad, y_cad, rot_cad, side) -- rotation/side fixture: every angle 0/90/180/270 on both
# sides; J1 (top) and U1 (bottom) have 2-D asymmetric pad patterns (all pads are checked).
POSES = {
    "J1": (-12.0, 0.0, 90.0, "top"),
    "R1": (-2.0, -8.0, 0.0, "top"),
    "C1": (-2.0, 7.0, 180.0, "top"),
    "C2": (12.0, -6.0, 270.0, "top"),
    "U1": (8.0, 4.0, 180.0, "bottom"),
    "R2": (-2.0, -1.0, 270.0, "bottom"),
    "R3": (4.0, -8.0, 0.0, "bottom"),
    "D1": (10.0, -10.0, 90.0, "bottom"),
}

# the s-expr reader is engine-owned (pcb/system/pcbsys/boardkit); pcb/ is found by walking up
_p = os.path.dirname(os.path.abspath(__file__))
while os.path.basename(_p) != "pcb":
    if os.path.dirname(_p) == _p:
        raise SystemExit("pcb/ not found above %s" % __file__)
    _p = os.path.dirname(_p)
sys.path.insert(0, os.path.join(_p, "system", "pcbsys", "boardkit"))
from check_connectivity import _find, _parse, _tokens  # noqa: E402  (pure-python s-expr reader)


def mm(v):
    return pcbnew.FromMM(v)


def to_kicad(x, y):
    return pcbnew.VECTOR2I(mm(x + OX), mm(-y + OY))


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
    ds.SetAuxOrigin(pcbnew.VECTOR2I(mm(OX), mm(OY)))

    # outline
    hw, hh = BOARD_W / 2, BOARD_H / 2
    corners = [(-hw, hh), (hw, hh), (hw, -hh), (-hw, -hh)]
    for a, b in zip(corners, corners[1:] + corners[:1]):
        seg = pcbnew.PCB_SHAPE(board)
        seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
        seg.SetStart(to_kicad(*a))
        seg.SetEnd(to_kicad(*b))
        seg.SetLayer(pcbnew.Edge_Cuts)
        seg.SetWidth(mm(0.1))
        board.Add(seg)

    nets = {}
    for net in _find(_find(root, "nets")[0], "net"):
        name = _find(net, "name")[0][1]
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        nets[name] = [(_find(n, "ref")[0][1], _find(n, "pin")[0][1]) for n in _find(net, "node")]

    record = {"origin_offset_mm": [OX, OY], "board_cad_mm": [BOARD_W, BOARD_H], "parts": {}}
    fps = {}
    for comp in _find(_find(root, "components")[0], "comp"):
        ref = _find(comp, "ref")[0][1]
        lib, name = _find(comp, "footprint")[0][1].split(":")
        fp = pcbnew.FootprintLoad(os.path.join(fp_dir, lib + ".pretty"), name)
        if fp is None:
            raise RuntimeError(f"footprint {lib}:{name} not found")
        fp.SetFPID(pcbnew.LIB_ID(lib, name))  # FootprintLoad drops the library nickname
        # library-local pad offsets (KiCad footprint frame, Y down) before any transform
        local_pads = [[p.GetNumber(), pcbnew.ToMM(p.GetFPRelativePosition().x),
                       pcbnew.ToMM(p.GetFPRelativePosition().y)] for p in fp.Pads()]
        fp.SetReference(ref)
        fp.SetValue(_find(comp, "value")[0][1])
        for prop in _find(comp, "property"):
            if _find(prop, "name")[0][1] == "SUPPLIER_PN":
                fp.SetField("SUPPLIER_PN", _find(prop, "value")[0][1])
                fp.GetFieldByName("SUPPLIER_PN").SetVisible(False)  # data field, not silkscreen
        tstamp = _find(comp, "tstamps")[0][1]
        fp.SetPath(pcbnew.KIID_PATH("/" + tstamp))
        fp.SetSheetfile("demo.kicad_sch")
        fp.SetSheetname("")
        board.Add(fp)
        x, y, rot, side = POSES[ref]
        fp.SetPosition(to_kicad(x, y))
        if side == "bottom":
            fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
            fp.SetOrientationDegrees((-rot) % 360)
        else:
            fp.SetOrientationDegrees(rot % 360)
        fps[ref] = fp
        record["parts"][ref] = {
            "cad": {"x": x, "y": y, "rot": rot, "side": side},
            "kicad_expected": {"x": x + OX, "y": -y + OY,
                               "rot": (rot % 360) if side == "top" else ((-rot) % 360),
                               "layer": "F.Cu" if side == "top" else "B.Cu"},
            "pads_local_mm": local_pads,
        }

    for name, nodes in nets.items():
        ni = board.FindNet(name)
        for ref, pin in nodes:
            pads = [p for p in fps[ref].Pads() if p.GetNumber() == pin]
            if not pads:
                raise RuntimeError(f"{ref} has no pad {pin} for net {name}")
            for p in pads:
                p.SetNet(ni)

    if not pcbnew.SaveBoard(out_pcb, board):
        raise RuntimeError("SaveBoard failed")
    json.dump(record, open(out_json, "w", encoding="utf-8"), indent=1)
    print("PLACE_OK", out_pcb)


if __name__ == "__main__":
    main()
