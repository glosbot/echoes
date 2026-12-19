"""KiCad-python test board: cal_board.py <out.kicad_pcb> [track_mm]. Env: PCBSYS_BOARD_THICKNESS_MM,
PCBSYS_BOARD_LAYERS, PCBSYS_FLIP=<ref> (put that footprint on the bottom). 20x20 mm, R1/R2 two-pad parts."""
import sys, pcbnew
b = pcbnew.BOARD()
import os
if os.environ.get('PCBSYS_BOARD_LAYERS'):
    b.SetCopperLayerCount(int(os.environ['PCBSYS_BOARD_LAYERS']))
if os.environ.get('PCBSYS_BOARD_THICKNESS_MM'):
    b.GetDesignSettings().SetBoardThickness(pcbnew.FromMM(float(os.environ['PCBSYS_BOARD_THICKNESS_MM'])))
def mm(v): return pcbnew.FromMM(v)
pts=[(0,0),(20,0),(20,20),(0,20)]
for i in range(4):
    s=pcbnew.PCB_SHAPE(b); s.SetShape(pcbnew.SHAPE_T_SEGMENT); s.SetLayer(pcbnew.Edge_Cuts)
    a,c=pts[i],pts[(i+1)%4]; s.SetStart(pcbnew.VECTOR2I(mm(a[0]),mm(a[1]))); s.SetEnd(pcbnew.VECTOR2I(mm(c[0]),mm(c[1]))); s.SetWidth(mm(0.1)); b.Add(s)
n1=pcbnew.NETINFO_ITEM(b,"N1"); b.Add(n1); n2=pcbnew.NETINFO_ITEM(b,"N2"); b.Add(n2)
for ref,x in (("R1",5),("R2",15)):
    fp=pcbnew.FOOTPRINT(b); fp.SetReference(ref); fp.SetPosition(pcbnew.VECTOR2I(mm(x),mm(10)))
    for num,dy,net in (("1",-2,n1),("2",2,n2)):
        p=pcbnew.PAD(fp); p.SetNumber(num); p.SetShape(pcbnew.PAD_SHAPE_RECT); p.SetSize(pcbnew.VECTOR2I(mm(1),mm(1)))
        p.SetAttribute(pcbnew.PAD_ATTRIB_SMD); p.SetLayerSet(p.SMDMask()); p.SetPosition(pcbnew.VECTOR2I(mm(x),mm(10+dy))); p.SetNet(net); fp.Add(p)
    if os.environ.get('PCBSYS_FLIP') == ref:
        fp.Flip(fp.GetPosition(), False)
    b.Add(fp)
if len(sys.argv) > 2:  # optional N1 track of the given width (mm) between R1.1 and R2.1
    t = pcbnew.PCB_TRACK(b); t.SetStart(pcbnew.VECTOR2I(mm(5), mm(8))); t.SetEnd(pcbnew.VECTOR2I(mm(15), mm(8)))
    t.SetWidth(mm(float(sys.argv[2]))); t.SetLayer(pcbnew.F_Cu); t.SetNet(n1); b.Add(t)
b.Save(sys.argv[1]); print("ok")
