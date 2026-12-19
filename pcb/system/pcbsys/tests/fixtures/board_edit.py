"""Test-only board edits for the layout-gate negatives (KiCad 9 bundled python, import pcbnew). Tests only: never
part of the pcbsys package fingerprint. Net names match with or without KiCad's leading "/".

  remove_fp   <in> <out> <ref>
  move_fp     <in> <out> <ref> <x_mm> <y_mm>                          absolute KiCad frame
  add_track   <in> <out> <net> <layer> <x0> <y0> <x1> <y1> <width_mm> [locked 0|1]
  del_net     <in> <out> <net>                                         delete the net's tracks, arcs and vias
  lock_route  <in> <out> <net> <width_mm>                              delete the net's copper, then chain its pads
                                                                       with straight LOCKED tracks on the pads' layer
  set_lock    <in> <out> <net> <0|1>
  tamper      <in> <out> <net>                                         move the end of the net's first track 0.1 mm
  add_zone    <in> <out> <net> <layer> <x0> <y0> <x1> <y1>             an UNFILLED copper zone
"""
import os
import sys

import pcbnew


def mm(v):
    return pcbnew.FromMM(float(v))


def same(a, b):
    return a.lstrip("/") == b.lstrip("/")


def net_of(b, name):
    for k, n in b.GetNetsByName().items():
        if str(k) and same(str(k), name):
            return n
    raise RuntimeError("net %s not on the board" % name)


def copper(b, name):
    return [t for t in b.GetTracks() if same(t.GetNetname(), name)]


KEEP = []          # removed items stay referenced until os._exit: a freed proxy crashes the next board iteration


def main(cmd, inp, out, *a):
    b = pcbnew.LoadBoard(inp)
    if cmd == "remove_fp":
        f = [f for f in b.GetFootprints() if f.GetReference() == a[0]][0]
        KEEP.append(f)
        b.Remove(f)
    elif cmd == "move_fp":
        f = [f for f in b.GetFootprints() if f.GetReference() == a[0]][0]
        f.SetPosition(pcbnew.VECTOR2I(mm(a[1]), mm(a[2])))
    elif cmd == "add_track":
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pcbnew.VECTOR2I(mm(a[2]), mm(a[3])))
        t.SetEnd(pcbnew.VECTOR2I(mm(a[4]), mm(a[5])))
        t.SetWidth(mm(a[6]))
        t.SetLayer(b.GetLayerID(a[1]))
        t.SetNet(net_of(b, a[0]))
        t.SetLocked(len(a) > 7 and a[7] == "1")
        b.Add(t)
    elif cmd in ("del_net", "lock_route"):
        for t in copper(b, a[0]):
            KEEP.append(t)
            b.Remove(t)
        if cmd == "lock_route":
            pads = sorted((p for f in b.GetFootprints() for p in f.Pads() if same(p.GetNetname(), a[0])),
                          key=lambda p: (p.GetParentFootprint().GetReference(), p.GetNumber()))
            for p, q in zip(pads, pads[1:]):
                t = pcbnew.PCB_TRACK(b)
                t.SetStart(p.GetPosition())
                t.SetEnd(q.GetPosition())
                t.SetWidth(mm(a[1]))
                t.SetLayer(pcbnew.F_Cu if p.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu)
                t.SetNet(p.GetNet())
                t.SetLocked(True)
                b.Add(t)
    elif cmd == "set_lock":
        for t in copper(b, a[0]):
            t.SetLocked(a[1] == "1")
    elif cmd == "tamper":
        t = [t for t in copper(b, a[0]) if t.GetClass() == "PCB_TRACK"][0]
        e = t.GetEnd()
        t.SetEnd(pcbnew.VECTOR2I(e.x, e.y + mm(0.1)))
    elif cmd == "add_zone":
        z = pcbnew.ZONE(b)
        z.SetLayer(b.GetLayerID(a[1]))
        z.SetNet(net_of(b, a[0]))
        o = z.Outline()
        o.RemoveAllContours()
        o.NewOutline()
        x0, y0, x1, y1 = (mm(v) for v in a[2:6])
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            o.Append(x, y)
        z.SetMinThickness(mm(0.2))
        b.Add(z)
    else:
        raise SystemExit("unknown command %s" % cmd)
    if not pcbnew.SaveBoard(out, b):
        raise RuntimeError("SaveBoard failed")


if __name__ == "__main__":
    main(*sys.argv[1:])
    sys.stdout.flush()
    os._exit(0)
