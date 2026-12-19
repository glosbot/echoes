"""Fine-pitch rule-area fixture for fab_4l_fine_1oz_v1 (KiCad 9 bundled python):
fine_pitch_case.py <case> <out.kicad_pcb> [<area name>, default FP_A1]

4-layer 1.2 mm 20x20 board, board-setup minimums lowered to the FP values (as a fine-pitch board's.kicad_pro must be),
a rule area FP_A1 over x 0..10 (no keep-out flags). Two nets N1 / N2 with fine copper:
  0.10 mm tracks 0.12 mm apart + one 0.45 / 0.20 N1 via 0.30 mm (edge) from the N2 track.
  inside   fine copper at x 2..8 (inside FP_A1)   -> 0 errors with the fine rules
  outside  the same copper at x 12..18 (outside)  -> track_width, clearance, via_diameter, drill, annular errors
"""
import sys

import pcbnew


def mm(v):
    return pcbnew.FromMM(v)


def pt(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def main(case, out, area="FP_A1"):
    b = pcbnew.BOARD()
    b.SetCopperLayerCount(4)
    ds = b.GetDesignSettings()
    ds.SetBoardThickness(mm(1.2))
    ds.m_TrackMinWidth = mm(0.1)
    ds.m_MinClearance = mm(0.1)
    ds.m_ViasMinSize = mm(0.45)
    ds.m_MinThroughDrill = mm(0.2)
    ds.m_ViasMinAnnularWidth = mm(0.125)
    ds.m_HoleClearance = mm(0.2)
    ds.m_HoleToHoleMin = mm(0.25)
    for (x0, y0), (x1, y1) in (((0, 0), (20, 0)), ((20, 0), (20, 20)), ((20, 20), (0, 20)), ((0, 20), (0, 0))):
        s = pcbnew.PCB_SHAPE(b)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetStart(pt(x0, y0))
        s.SetEnd(pt(x1, y1))
        s.SetWidth(mm(0.1))
        b.Add(s)
    z = pcbnew.ZONE(b)
    z.SetIsRuleArea(True)
    z.SetZoneName(area)
    z.SetDoNotAllowTracks(False)
    z.SetDoNotAllowVias(False)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    z.SetDoNotAllowCopperPour(False)
    ls = pcbnew.LSET()
    for L in (pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.B_Cu):
        ls.AddLayer(L)
    z.SetLayerSet(ls)
    o = z.Outline()
    o.NewOutline()
    for x, y in ((0.5, 0.5), (10, 0.5), (10, 19.5), (0.5, 19.5)):
        o.Append(mm(x), mm(y))
    b.Add(z)
    n1, n2 = pcbnew.NETINFO_ITEM(b, "N1"), pcbnew.NETINFO_ITEM(b, "N2")
    b.Add(n1)
    b.Add(n2)
    x0 = 2.0 if case == "inside" else 12.0
    for net, y in ((n1, 9.0), (n2, 9.22)):        # 0.10 tracks, centres 0.22 apart -> 0.12 edge gap
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(pt(x0, y))
        t.SetEnd(pt(x0 + 6, y))
        t.SetWidth(mm(0.1))
        t.SetLayer(pcbnew.F_Cu)
        t.SetNet(net)
        b.Add(t)
    v = pcbnew.PCB_VIA(b)
    v.SetPosition(pt(x0 + 3, 9.22 + 0.05 + 0.30 + 0.225))   # 0.30 edge gap to the N2 track (hole edge 0.425)
    v.SetWidth(mm(0.45))
    v.SetDrill(mm(0.2))
    v.SetNet(n1)
    b.Add(v)
    pcbnew.SaveBoard(out, b)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], *sys.argv[3:4])
