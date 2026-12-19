"""
TE Sign Build Book — LINT (single-source drift guard).

After the composer runs, re-read the SAME data JSON it consumed and assert that
every count / number the book is BUILT FROM is internally consistent and that the
composer's own emitted COMPOSE summary agrees with the data. This kills hardcode
drift permanently (the P0 single-source guardrail): if a future edit hardcodes a
count in the composer that disagrees with the extractor, the lint fails loudly.

The lint is DATA-side (it does not re-parse the PDF pixels — the main session
proof-reviews the rasterized pages). It checks:
  - schema == te_sign_v3_build_book/5 + every required section present,
  - CHUNK 3: layers[] one per bom layer, hole_schedule.counts has D1/F1/F2/T1/T2,
    hardware has the F1/F2 screw + insert rows,
  - panel count == len(panel table rows) == the BOM polycarb qty == part-ID P## count,
  - back / holder / top halves each == 2, brace/splice counts consistent between
    the split records, the part-ID scheme, and the hardware BOM,
  - the seam halves both fit 5x10 and match the split-record bboxes,
  - stack z is the v3.1 panelized flush stack (flush plane = wall top = wall_base
    + n*19.05, n-dependent; panels/holder/wall tops coplanar; total depth = top z1
    - back z0),
  - wall groove width == border + fit clearance, depth == 19.05,
  - BOM total part_count == Σ qty, wall board count == wall cut list rows,
  - segment count / GT extents,
  - (optional) the composer's COMPOSE:{...} JSON, if piped in via --compose-json,
    matches the data (pages > 0, part_count, panels, segments, seam_mode, schema).

Usage:
  python te_sign_v3_book_lint.py --data out/te_sign_v3_build_book_data.json \
      [--compose-json '<the COMPOSE line JSON>']
Emits one machine line:  LINT:{"pass": ..., "checks": N, "errors": [...]}; nonzero
exit on failure.
"""
import argparse
import json
import os
import sys

SCHEMA_EXPECTED = "te_sign_v3_build_book/5"
# Flush plane is n-DEPENDENT (layered wall): flush = wall_base + n * WALL_LAYER.
# It is NOT a fixed constant — the retired single-height 2x6 wall's 158.75 is dead.
# Derived per-data from the wall stack; see flush computation in lint_data().
WALL_LAYER_MM = 19.05    # 3/4" Baltic birch (2026-07-17 all-wood-to-3/4")
GROOVE_DEPTH_MM = 19.05
SHEET_5x10 = (1524.0, 3048.0)
GT_TOL_MM = 0.2


class Lint:
    def __init__(self):
        self.errors = []
        self.checks = 0

    def chk(self, cond, msg):
        self.checks += 1
        if not cond:
            self.errors.append(msg)

    def approx(self, a, b, tol, msg):
        self.checks += 1
        try:
            if abs(float(a) - float(b)) > tol:
                self.errors.append(f"{msg}: {a} != {b} (tol {tol})")
        except (TypeError, ValueError):
            self.errors.append(f"{msg}: non-numeric {a!r} / {b!r}")


def lint_data(D, compose=None):
    L = Lint()

    # --- schema + sections ---------------------------------------------------
    L.chk(D.get("schema") == SCHEMA_EXPECTED, f"schema {D.get('schema')} != {SCHEMA_EXPECTED}")
    L.chk(D.get("design") == "te_sign", f"design {D.get('design')} != te_sign")
    required = ("gt", "footprint", "outline_polygon_mm", "stack", "stock", "seam",
                "wall_groove", "panels_base", "back_panel", "top_design", "bom",
                "part_count", "part_ids", "hardware", "rib_cut_list", "wall",
                "wall_cut_list", "panels", "latches", "segment_cut_list", "leds",
                "layers", "hole_schedule")
    for k in required:
        L.chk(k in D, f"missing section '{k}'")
    if L.errors:
        return L  # bail early — downstream indexing would just error noisily

    # --- panel count: table rows == table.count == BOM qty == part-ID P## ----
    tbl = D["panels"]["table"]
    n_panel = tbl["count"]
    L.chk(len(tbl["rows"]) == n_panel, f"panel table rows {len(tbl['rows'])} != count {n_panel}")
    L.chk(D["panels"]["count"] == n_panel, f"panels.count {D['panels']['count']} != table {n_panel}")
    poly_bom = [b for b in D["bom"] if b.get("layer") == "front_panel"]
    L.chk(len(poly_bom) == 1 and poly_bom[0]["qty"] == n_panel,
          f"BOM polycarb qty != panel count {n_panel}")
    p_ids = [i for g in D["part_ids"] for i in g["ids"] if i[:1] == "P" and i[1:].isdigit()]
    L.chk(len(p_ids) == n_panel, f"part-ID P## count {len(p_ids)} != panel count {n_panel}")
    L.chk(all(f"P{i+1:02d}" in p_ids for i in range(n_panel)), "part-ID P## not contiguous P01..P##")
    # every table row fits 4x8, sheet is the 4x8
    L.chk(tbl["all_fit_4x8"] is True, "panel table reports a panel NOT fitting 4x8")
    L.chk(tbl["sheet_4x8_mm"][0] < tbl["sheet_4x8_mm"][1], "4x8 sheet dims look swapped")

    # --- halves == 2 each; brace/splice counts consistent -------------------
    bp = D["back_panel"]
    L.chk(bp.get("piece_count", len(bp.get("halves", {}))) == 2, "back panel not 2 pieces")
    L.chk(set(bp.get("halves", {}).keys()) == {"A", "B"}, "back panel halves not A/B")
    pb = D["panels_base"]
    L.chk(set(pb.get("halves", {}).keys()) == {"A", "B"}, "holder halves not A/B")
    td = D["top_design"]
    L.chk(set(td.get("halves", {}).keys()) == {"A", "B"}, "top halves not A/B")

    brace_count = bp.get("brace_count", 0)
    L.chk(len(bp.get("braces", [])) == brace_count, "back brace records != brace_count")
    splice_count = pb.get("splice_count", 0)
    L.chk(len(pb.get("splices", [])) == splice_count, "holder splice records != splice_count")
    # part-ID scheme braces/splices
    all_ids = [i for g in D["part_ids"] for i in g["ids"]]
    L.chk(sum(1 for i in all_ids if i.startswith("back_brace_")) == brace_count,
          "part-ID back_brace count != brace_count")
    L.chk(sum(1 for i in all_ids if i.startswith("pb_splice_")) == splice_count,
          "part-ID pb_splice count != splice_count")
    # hardware qty scales with brace/splice counts (6 per plate, matches extractor)
    hw = {r["item"]: r for r in D["hardware"]}
    if brace_count:
        L.chk("Back splice screws" in hw and hw["Back splice screws"]["qty"] == brace_count * 6,
              "back splice screw qty != 6*brace_count")
    if splice_count:
        L.chk("Holder splice screws" in hw and hw["Holder splice screws"]["qty"] == splice_count * 6,
              "holder splice screw qty != 6*splice_count")

    # --- seam halves fit 5x10 + match split-record bboxes -------------------
    seam = D["seam"]
    L.chk(seam["mode"] == D["seam_mode"], "seam.mode != top-level seam_mode")
    L.chk(seam["halves_fit_5x10"] is True, "seam halves do not fit 5x10")
    for side in ("A", "B"):
        w, h = seam["half_bbox_mm"][side]
        fits = (w <= SHEET_5x10[0] + 1 and h <= SHEET_5x10[1] + 1) or \
               (w <= SHEET_5x10[1] + 1 and h <= SHEET_5x10[0] + 1)
        L.chk(fits, f"seam half {side} bbox {w}x{h} exceeds 5x10")
    # custom + jagged are node-path seams (explicit polyline); vertical/horizontal
    # are straight cuts with no interior nodes. Mirror te_sign_v3_seams.SEAM_MODES.
    if seam["mode"] in ("jagged", "custom"):
        L.chk(seam["num_cut_nodes"] >= 2, f"{seam['mode']} seam < 2 cut nodes")
        L.chk(len(seam["cut_nodes_mm"]) == seam["num_cut_nodes"], "seam cut-node list mismatch")
    else:
        L.chk(seam["num_cut_nodes"] == 0, f"{seam['mode']} seam should have 0 cut nodes")

    # --- v3.1 panelized stack (flush plane; coplanar tops) ------------------
    st = D["stack"]
    # Flush plane is n-DEPENDENT: wall top = wall_base + n*WALL_LAYER. Derive the
    # expected plane from the layered wall itself (n must be a clean integer count
    # of 19.05 mm layers), then assert every panelized top is coplanar with it.
    wall_base, wall_top = st["outer_wall_z"]
    n_layers = (wall_top - wall_base) / WALL_LAYER_MM
    L.chk(abs(n_layers - round(n_layers)) < 1e-6 and round(n_layers) >= 1,
          f"wall height {wall_top - wall_base} not an integer x {WALL_LAYER_MM} mm layers")
    flush = wall_top
    L.approx(st["flush_plane_z_mm"], flush, 0.01, "flush plane")
    L.approx(st["panels_base_z"][1], flush, 0.01, "holder top not flush")
    L.approx(st["front_panel_z"][1], flush, 0.01, "panel top not flush")
    L.approx(st["top_design_z"][0], flush, 0.01, "top design does not start at flush plane")
    L.approx(st["total_depth_mm"], st["top_design_z"][1] - st["back_panel_z"][0], 0.02,
             "total depth != top z1 - back z0")
    # holder / back-panel live z consistency with split records
    L.approx(pb["z1_mm"], flush, 0.01, "panels_base z1 not flush")

    # --- wall groove: width == border + fit; depth == 19.05 -----------------
    wg = D["wall_groove"]
    L.approx(wg["depth_mm"], GROOVE_DEPTH_MM, 0.01, "wall groove depth != 19.05")
    border = pb.get("border_width_mm")
    if border is not None:
        # groove width reconciled to border + a small fit clearance (<= 3 mm)
        L.chk(wg["width_mm"] >= border - 0.01, "groove width < border width")
        L.chk(wg["width_mm"] - border <= 3.01, "groove width - border > 3 mm (fit clearance too big)")
    L.approx(wg["z_span_mm"][1], flush, 0.01, "groove z1 not flush")
    L.approx(wg["z_span_mm"][1] - wg["z_span_mm"][0], GROOVE_DEPTH_MM, 0.01, "groove z span != depth")

    # --- BOM total; wall boards; segments -----------------------------------
    total_qty = sum(int(b.get("qty", 1)) for b in D["bom"])
    L.chk(total_qty == D["part_count"], f"part_count {D['part_count']} != Σ BOM qty {total_qty}")
    wc = D["wall_cut_list"]
    L.chk(len(wc["rows"]) == wc["count"], "wall cut list rows != count")
    L.approx(wc["total_run_mm"], D["wall"]["run_mm"], 1.0, "wall total run != perimeter")
    seg = D["segment_cut_list"]
    L.chk(len(seg["rows"]) == seg["count"], "segment rows != count")
    L.chk(seg["count"] > 0, "no segments")
    # GT extents vs segments
    xs = [r["x1_mm"] for r in seg["rows"]] + [r["x2_mm"] for r in seg["rows"]]
    ys = [r["y1_mm"] for r in seg["rows"]] + [r["y2_mm"] for r in seg["rows"]]
    L.approx(max(xs) - min(xs), D["gt"]["width_mm"], GT_TOL_MM, "segment width extent != GT")
    L.approx(max(ys) - min(ys), D["gt"]["height_mm"], GT_TOL_MM, "segment height extent != GT")

    # --- stock strings reflect the PANELIZED fixture ------------------------
    L.chk(D["stock"]["front_panel"]["material"].startswith('1/4"'),
          "polycarb stock string not 1/4\"")
    L.chk("panel" in D["stock"]["front_panel"]["material"].lower(),
          "polycarb stock string should say PANELS")
    L.chk(D["stock"]["panels_base"]["material"].startswith('1"'), "holder stock string not 1\"")
    L.chk(D["stock"]["top_design"]["material"].startswith('1"'), "top stock string not 1\"")

    # --- latches ------------------------------------------------------------
    lc = D["latches"]["count"]
    L.chk(len(D["latches"]["positions"]) == lc, "latch positions != count")

    # --- CHUNK 3: per-layer walk-through present + one per bom layer ----------
    layers = D.get("layers") or []
    L.chk(len(layers) >= 1, "layers list is empty")
    bom_layers = {b.get("layer") for b in D["bom"]}
    layer_ids = {L2.get("id") for L2 in layers}
    for lid in bom_layers:
        # every material layer in the BOM should have a walk-through page (the
        # brace/splice pseudo-layers back_brace/pb_splice ride their parent layer).
        if lid in ("back_brace", "pb_splice"):
            continue
        L.chk(lid in layer_ids, f"bom layer '{lid}' has no walk-through record in layers[]")
    for L2 in layers:
        L.chk(bool(L2.get("purpose")), f"layer '{L2.get('id')}' has no purpose prose")
        L.chk(isinstance(L2.get("part_ids"), list), f"layer '{L2.get('id')}' part_ids not a list")

    # --- CHUNK 3: hole schedule has the 5 tags -------------------------------
    hs = D.get("hole_schedule") or {}
    hs_counts = hs.get("counts") or {}
    for tag in ("D1", "F1", "F2", "T1", "T2"):
        L.chk(tag in hs_counts, f"hole_schedule.counts missing tag '{tag}'")
    # F1<->T1 and F2<->T2 share an axis -> equal counts (coaxial by construction).
    if "F1" in hs_counts and "T1" in hs_counts:
        L.chk(hs_counts["F1"] == hs_counts["T1"], "hole_schedule F1 count != T1 count (not coaxial)")
    if "F2" in hs_counts and "T2" in hs_counts:
        L.chk(hs_counts["F2"] == hs_counts["T2"], "hole_schedule F2 count != T2 count (not coaxial)")

    # --- CHUNK 3: hardware has the F1/F2 screw + insert rows ------------------
    hw_items = {r["item"] for r in D["hardware"]}
    for needed in ("F1 sandwich screws", "F1 top-design inserts",
                   "F2 base-to-wall screws", "F2 panels_base inserts"):
        L.chk(needed in hw_items, f"hardware BOM missing '{needed}' row")
    # the F1/F2 screw quantities equal the hole-schedule clearance counts.
    hw_by_item = {r["item"]: r for r in D["hardware"]}
    if "F1 sandwich screws" in hw_by_item and "F1" in hs_counts:
        L.chk(hw_by_item["F1 sandwich screws"]["qty"] == hs_counts["F1"],
              "F1 screw qty != hole-schedule F1 count")
    if "F2 base-to-wall screws" in hw_by_item and "F2" in hs_counts:
        L.chk(hw_by_item["F2 base-to-wall screws"]["qty"] == hs_counts["F2"],
              "F2 screw qty != hole-schedule F2 count")

    # --- optional: composer COMPOSE summary must agree with the data --------
    if compose is not None:
        L.chk(compose.get("schema") == D.get("schema"), "COMPOSE schema != data schema")
        L.chk(compose.get("seam_mode") == D.get("seam_mode"), "COMPOSE seam_mode != data")
        L.chk(compose.get("part_count") == D.get("part_count"), "COMPOSE part_count != data")
        L.chk(compose.get("panels") == D["panels"]["count"], "COMPOSE panels != data")
        L.chk(compose.get("segments") == D["segment_cut_list"]["count"], "COMPOSE segments != data")
        L.chk(compose.get("pass") is True, "COMPOSE did not pass")
        L.chk(int(compose.get("pages", 0)) > 0, "COMPOSE pages not > 0")

    return L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--compose-json", default=None,
                    help="the composer's COMPOSE:{...} JSON (the part after 'COMPOSE:')")
    args = ap.parse_args()
    if not os.path.isfile(args.data):
        print("LINT:" + json.dumps({"pass": False, "errors": [f"data not found: {args.data}"]}))
        sys.exit(1)
    with open(args.data, "r", encoding="utf-8") as f:
        D = json.load(f)
    compose = None
    if args.compose_json:
        try:
            compose = json.loads(args.compose_json)
        except json.JSONDecodeError as e:
            print("LINT:" + json.dumps({"pass": False, "errors": [f"bad --compose-json: {e}"]}))
            sys.exit(1)
    L = lint_data(D, compose)
    result = {"pass": not L.errors, "checks": L.checks, "errors": L.errors,
              "schema": D.get("schema"), "seam_mode": D.get("seam_mode"),
              "part_count": D.get("part_count"), "panels": D.get("panels", {}).get("count")}
    print("LINT:" + json.dumps(result))
    sys.exit(0 if not L.errors else 1)


if __name__ == "__main__":
    main()
