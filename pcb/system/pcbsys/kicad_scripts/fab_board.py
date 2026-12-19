"""Board using a part from the shared echoes_fab library (KiCad 9 bundled python, pcbnew).

  fab_board.py <lib.pretty dir> <footprint name> <out.kicad_pcb>

Loads the footprint from the echoes_fab.pretty directory, sets its library id to
`echoes_fab:<name>` (so KiCad resolves it through the headless fp-lib-table), places it on a
20x20 mm 4-layer 1.2 mm board at (10, 10) and saves. Used to prove the seeded lib tables and
the ${ECHOES_FAB_3D} model variable work headless.
"""
import os
import sys

import pcbnew


def mm(v):
    return pcbnew.FromMM(v)


def main(pretty, name, out):
    b = pcbnew.BOARD()
    b.SetCopperLayerCount(4)
    b.GetDesignSettings().SetBoardThickness(mm(1.2))
    for (x0, y0), (x1, y1) in (((0, 0), (20, 0)), ((20, 0), (20, 20)), ((20, 20), (0, 20)), ((0, 20), (0, 0))):
        s = pcbnew.PCB_SHAPE(b)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetStart(pcbnew.VECTOR2I(mm(x0), mm(y0)))
        s.SetEnd(pcbnew.VECTOR2I(mm(x1), mm(y1)))
        s.SetWidth(mm(0.1))
        b.Add(s)
    fp = pcbnew.FootprintLoad(pretty, name)
    if fp is None:
        raise SystemExit("footprint %s not found in %s" % (name, pretty))
    fp.SetFPID(pcbnew.LIB_ID("echoes_fab", name))
    fp.SetReference("U1")
    fp.SetPosition(pcbnew.VECTOR2I(mm(10), mm(10)))
    b.Add(fp)
    if not pcbnew.SaveBoard(out, b):
        raise RuntimeError("SaveBoard failed")


if __name__ == "__main__":
    main(*sys.argv[1:4])
    sys.stdout.flush()
    os._exit(0)
