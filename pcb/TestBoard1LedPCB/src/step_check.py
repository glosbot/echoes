"""STEP geometry check for testboard_1led, from pcbsys step_z.py JSON (OCP reader) outputs.

check(board_only, full, radius, thickness, placement) -> {"pass": bool,...}
  * board-only STEP: one solid, XY bbox == +-radius (0.02 mm), Z 0.. thickness-0.09
    (KiCad 9 dielectric top, per pcbsys calibration system/calibration/*_step_z.json)
  * full STEP: the board solid is found again; every other solid rises above the board top
    (all parts are top side; THT legs may pass through the board), and every assembled part's CAD (x, y) lies inside at least one
    component solid's XY bbox (its 3D model really made it into the STEP at the right place).
"""


def check(bo, full, radius, thickness, placement=None):
    errs = []
    top_expected = round(thickness - 0.09, 3)
    if len(bo["solids"]) != 1:
        errs.append(f"board-only STEP has {len(bo['solids'])} solids")
    b = bo["solids"][0]["bbox"]
    for i, v in enumerate((-radius, -radius, 0.0, radius, radius, top_expected)):
        if abs(b[i] - v) > 0.02:
            errs.append(f"board-only bbox[{i}] = {b[i]} expected {v}")
    board = [s for s in full["solids"] if all(abs(s["bbox"][i] - b[i]) < 0.05 for i in range(6))]
    if len(board) != 1:
        errs.append(f"board solid not uniquely found in full STEP ({len(board)})")
    comps = [s for s in full["solids"] if s not in board]
    low = min((s["bbox"][2] for s in comps), default=None)   # THT legs/pegs may go below
    below = [s["index"] for s in comps if s["bbox"][5] <= top_expected + 0.01]
    if not comps:
        errs.append("no component solids in the full STEP")
    if below:
        errs.append(f"component solids {below} do not rise above the board top {top_expected} "
                    "(a bottom-side or sunk part)")
    located = {}
    for ref, p in (placement or {}).get("parts", {}).items():
        if not p.get("assembled"):
            continue
        x, y = p["cad"]["x"], p["cad"]["y"]
        hit = [s["index"] for s in comps if s["bbox"][0] - 0.3 <= x <= s["bbox"][3] + 0.3
               and s["bbox"][1] - 0.3 <= y <= s["bbox"][4] + 0.3]
        located[ref] = hit[:5]
        if not hit:
            errs.append(f"{ref}: no 3D solid over its CAD position ({x}, {y})")
    return {"pass": not errs, "errors": errs, "board_bbox": b, "board_top_z": b[5],
            "component_solids": len(comps), "lowest_component_z": low, "parts_located": located}
