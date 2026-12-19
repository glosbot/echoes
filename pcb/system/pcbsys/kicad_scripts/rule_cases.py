"""Per-rule DRC fixtures (KiCad 9 bundled python): rule_cases.py <case> <out.kicad_pcb>

Base: 4-layer 1.2 mm 20x20 board, R1/R2 0603 at (5,10)/(15,10), N1 (pads 1, y 8) and N2
(pads 2, y 12) each routed with a 0.20 mm F.Cu track -> clean under fab_4l_std_1oz_v1.
Cases add exactly one offending item:
  base         nothing (positive: exit 0, 0 violations, 0 unconnected)
  track_width  0.10 mm N1 track                      -> 'fab4l track width'
  clearance    N2 track 0.12 mm edge-to-edge from N1 -> 'fab4l clearance'
  via_drill    N1 via 0.60 / 0.20                    -> 'fab4l via drill'
  via_diameter N1 via 0.55 / 0.30                    -> 'fab4l via diameter'
  annular      N1 via 0.65 / 0.35 (ring 0.15)        -> 'fab4l annular ring'
  hole_to_hole two N1 vias 0.70 mm apart (0.40 gap)  -> 'fab4l hole to hole'
  edge         N1 track 0.20 mm from the board edge  -> 'fab4l copper to edge'
  canary       1.0 mm track on net PCBSYS_CANARY     -> 'pcbsys canary sentinel'
"""
import os
import sys

import pcbnew


def mm(v):
    return pcbnew.FromMM(v)


def pt(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def track(b, net, x0, y0, x1, y1, w):
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pt(x0, y0))
    t.SetEnd(pt(x1, y1))
    t.SetWidth(mm(w))
    t.SetLayer(pcbnew.F_Cu)
    t.SetNet(net)
    b.Add(t)


def via(b, net, x, y, dia, drill):
    v = pcbnew.PCB_VIA(b)
    v.SetPosition(pt(x, y))
    v.SetWidth(mm(dia))
    v.SetDrill(mm(drill))
    v.SetNet(net)
    b.Add(v)


def main(case, out):
    b = pcbnew.BOARD()
    b.SetCopperLayerCount(4)
    b.GetDesignSettings().SetBoardThickness(mm(1.2))
    for (x0, y0), (x1, y1) in (((0, 0), (20, 0)), ((20, 0), (20, 20)), ((20, 20), (0, 20)), ((0, 20), (0, 0))):
        s = pcbnew.PCB_SHAPE(b)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetStart(pt(x0, y0))
        s.SetEnd(pt(x1, y1))
        s.SetWidth(mm(0.1))
        b.Add(s)
    n1, n2 = pcbnew.NETINFO_ITEM(b, "N1"), pcbnew.NETINFO_ITEM(b, "N2")
    b.Add(n1)
    b.Add(n2)
    for ref, x in (("R1", 5.0), ("R2", 15.0)):
        fp = pcbnew.FOOTPRINT(b)
        fp.SetReference(ref)
        fp.SetPosition(pt(x, 10))
        for num, dy, net in (("1", -2, n1), ("2", 2, n2)):
            p = pcbnew.PAD(fp)
            p.SetNumber(num)
            p.SetShape(pcbnew.PAD_SHAPE_RECT)
            p.SetSize(pcbnew.VECTOR2I(mm(1), mm(1)))
            p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
            p.SetLayerSet(p.SMDMask())
            p.SetPosition(pt(x, 10 + dy))
            p.SetNet(net)
            fp.Add(p)
        b.Add(fp)
    track(b, n1, 5, 8, 15, 8, 0.20)
    track(b, n2, 5, 12, 15, 12, 0.20)
    if case == "track_width":
        track(b, n1, 7, 8, 7, 6, 0.10)
    elif case == "clearance":
        track(b, n2, 7, 8.32, 13, 8.32, 0.20)
    elif case == "via_drill":
        via(b, n1, 10, 8, 0.60, 0.20)
    elif case == "via_diameter":
        via(b, n1, 10, 8, 0.55, 0.30)
    elif case == "annular":
        via(b, n1, 10, 8, 0.65, 0.35)
    elif case == "hole_to_hole":
        via(b, n1, 9.65, 8, 0.70, 0.30)
        via(b, n1, 10.35, 8, 0.70, 0.30)
    elif case == "edge":
        track(b, n1, 5, 8, 5, 0.3, 0.20)
    elif case == "canary":
        n = pcbnew.NETINFO_ITEM(b, "PCBSYS_CANARY")
        b.Add(n)
        track(b, n, 2, 16, 3, 16, 1.0)
    elif case != "base":
        raise SystemExit("unknown case %s" % case)
    if not pcbnew.SaveBoard(out, b):
        raise RuntimeError("SaveBoard failed")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
    sys.stdout.flush()
    os._exit(0)
