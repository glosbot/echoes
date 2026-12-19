"""Run with KiCad's bundled python: board_nets.py <board.kicad_pcb> <out.json>

Writes {net_name: sorted ["REF.PAD",...]} for every pad with a net. Read-only on the board.
"""

import json
import sys

import pcbnew


def main(argv):
    board = pcbnew.LoadBoard(argv[1])
    nets = {}
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        for pad in fp.Pads():
            name = pad.GetNetname()
            num = pad.GetNumber()
            if not name or not num:
                continue
            nets.setdefault(name, []).append("%s.%s" % (ref, num))
    out = {k: sorted(set(v)) for k, v in sorted(nets.items())}
    with open(argv[2], "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
