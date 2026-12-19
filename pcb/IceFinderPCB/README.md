# IceFinderPCB

Limits inputs of the `brain` board of the CAD family `families/icefinder` (the other board is `../IceFinderLightPCB/`).
This folder holds only `01_limits/pcb_side_inputs.json`: the board-side choices the limits export needs (contract
path and board, fab profile, clearances, tolerances, anchors; values marked EST are estimates). There is no intent,
circuit or layout here, and no generated limits file: `pcbsys limits --design IceFinderPCB` writes one once the repository
has a commit.

How the CAD contract, these inputs and the placement data fit together, the commands, and the mismatches that are
open today: [`../docs/cad-pcb-round-trip.md`](../docs/cad-pcb-round-trip.md). Not validated on hardware.
