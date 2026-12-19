"""Board probe for the layout gates G4 / G5 / G9 (KiCad 9 bundled python, import pcbnew). Read-only on its input.

  probe <board> <request.json> <out.json> [<refilled.kicad_pcb>]

Loads the board, records the zone fill as stored, refills every copper zone in memory with pcbnew's ZONE_FILLER and
compares (a stored fill that differs from the refill, or an unfilled zone, is `stale`), optionally saves the
REFILLED board to a scratch path (the gates DRC that copy: refill before check), then reports from the refilled
board:
  board        copper layer count and names, thickness, aux origin, KiCad version
  outline      Edge.Cuts polygon set (outer contours + holes, mm)
  footprints   ref, library id, value, side, pose, attributes (smd / tht / board_only / exclude_from_bom /
               exclude_from_pos / dnp), pad -> net map, courtyard presence per side
  copper       counts of tracks / arcs / vias / zones; net classes (name, track width) per net
  unconnected  pcbnew connectivity after the refill
  critical     every track / arc / via on request["critical_nets"] (net, layer(s), class, geometry, width, locked)
               and the per-net routed length; footprint poses (for the pre-route vs routed comparison)
  regions      request["regions"] ([{id, polygon (KiCad mm), layers, forbids, copper_margin_mm,
               component_margin_mm}]): every copper item (tracks, arcs, vias, pads, pours, copper graphics) on a
               listed layer and every courtyard of a forbidden side that intersects the region grown by its margin
               (area > 1e-6 mm^2), with SHAPE_POLY_SET booleans (holes in pours respected)
  overhang     request["outline"] (KiCad mm, inset by request["outline_inset_mm"]) + request["allowances"]
               ([{id, polygon, side, refs}]): per footprint the courtyard area outside the (inset) outline, the part
               of it no allowance for that ref and side covers, and the outside residual's vertices (the driver
               measures how far they reach)
Anything the probe cannot evaluate is listed in `problems` (the gate FAILs on it), never skipped.
"""
import hashlib
import json
import sys

import pcbnew

MAX_ERR = pcbnew.FromMM(0.002)
AREA_EPS_NM2 = 1e6            # 1e-6 mm^2
CAP = 60                      # listed intrusions per region (the count is always complete)


def mm(v):
    return pcbnew.FromMM(v)


def tomm(v):
    return round(pcbnew.ToMM(v), 4)


def poly(pts):
    ps = pcbnew.SHAPE_POLY_SET()
    ps.NewOutline()
    for x, y in pts:
        ps.Append(mm(x), mm(y))
    return ps


def grown(ps, margin_mm):
    g = pcbnew.SHAPE_POLY_SET(ps)
    if margin_mm and margin_mm > 0:
        g.Inflate(mm(margin_mm), pcbnew.CORNER_STRATEGY_ROUND_ALL_CORNERS, MAX_ERR)
    return g


def area(ps):
    return abs(ps.Area())


def inter_area(a, b):
    i = pcbnew.SHAPE_POLY_SET(a)
    i.BooleanIntersection(b)
    return area(i)


def contours(ps):
    out = []
    for i in range(ps.OutlineCount()):
        o = ps.Outline(i)
        holes = []
        for h in range(ps.HoleCount(i)):
            hc = ps.Hole(i, h)
            holes.append([[tomm(hc.CPoint(j).x), tomm(hc.CPoint(j).y)] for j in range(hc.PointCount())])
        out.append({"outer": [[tomm(o.CPoint(j).x), tomm(o.CPoint(j).y)] for j in range(o.PointCount())],
                    "holes": holes})
    return out


def fill_hash(b):
    out = {}
    for z in b.Zones():
        if z.GetIsRuleArea():
            continue
        h = hashlib.sha256()
        for layer in z.GetLayerSet().Seq():
            if not z.HasFilledPolysForLayer(layer):
                continue
            polys = z.GetFilledPolysList(layer)
            for i in range(polys.OutlineCount()):
                o = polys.Outline(i)
                for j in range(o.PointCount()):
                    p = o.CPoint(j)
                    h.update(("%d,%d;" % (p.x, p.y)).encode())
        key = "%s@%s#%s" % (z.GetNetname(), ",".join(b.GetLayerName(l) for l in z.GetLayerSet().Seq()),
                            z.m_Uuid.AsString())
        out[key] = {"filled": bool(z.IsFilled()), "hash": h.hexdigest()}
    return out


def item_poly(item, layer):
    ps = pcbnew.SHAPE_POLY_SET()
    item.TransformShapeToPolygon(ps, layer, 0, MAX_ERR, pcbnew.ERROR_INSIDE)
    return ps


def side_of(fp):
    return "top" if fp.GetLayer() == pcbnew.F_Cu else "bottom"


def courtyard(fp, side):
    return fp.GetCourtyard(pcbnew.F_CrtYd if side == "top" else pcbnew.B_CrtYd)


def main(board_path, req_path, out_path, refilled=None):
    req = json.load(open(req_path, encoding="utf-8"))
    b = pcbnew.LoadBoard(board_path)
    if b is None:
        raise RuntimeError("LoadBoard failed: %s" % board_path)
    problems = []
    before = fill_hash(b)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    after = fill_hash(b)
    stale = sorted(k for k in after if before.get(k, {}).get("hash") != after[k]["hash"]
                   or not before.get(k, {}).get("filled"))
    if refilled:
        if not pcbnew.SaveBoard(refilled, b):
            raise RuntimeError("SaveBoard failed: %s" % refilled)
    b.BuildConnectivity()
    cu = [l for l in b.GetEnabledLayers().CuStack()]
    cu_names = [b.GetLayerName(l) for l in cu]
    ds = b.GetDesignSettings()
    ns = ds.m_NetSettings
    res = {"kicad": pcbnew.GetBuildVersion(), "board": board_path,
           "copper_layers": b.GetCopperLayerCount(), "copper_layer_names": cu_names,
           "thickness_mm": tomm(ds.GetBoardThickness()),
           "aux_origin_mm": [tomm(ds.GetAuxOrigin().x), tomm(ds.GetAuxOrigin().y)],
           "zones": {"before": before, "after": after, "stale": stale}}

    # outline ----------------------------------------------------------------------------------------------------
    ops = pcbnew.SHAPE_POLY_SET()
    ok = b.GetBoardPolygonOutlines(ops)
    res["outline"] = {"ok": bool(ok), "contours": contours(ops)}

    # footprints -------------------------------------------------------------------------------------------------
    fps = list(b.GetFootprints())
    rows = []
    for fp in fps:
        fp.BuildCourtyardCaches()
        side = side_of(fp)
        pads = {}
        for p in fp.Pads():
            n = p.GetNumber()
            if n:
                prev = pads.get(n)
                net = p.GetNetname()
                pads[n] = ("CONFLICT(%s|%s)" % (prev, net)) if (prev is not None and prev != net) else net
        attrs = fp.GetAttributes()
        cy = courtyard(fp, side)
        other = courtyard(fp, "bottom" if side == "top" else "top")
        pos = fp.GetPosition()
        rows.append({"ref": fp.GetReference(), "fpid": str(fp.GetFPID().GetUniStringLibId()),
                     "value": fp.GetValue(), "side": side, "layer": b.GetLayerName(fp.GetLayer()),
                     "pos_mm": [tomm(pos.x), tomm(pos.y)], "rot_deg": round(fp.GetOrientationDegrees() % 360, 4),
                     "attrs": {"smd": bool(attrs & pcbnew.FP_SMD), "tht": bool(attrs & pcbnew.FP_THROUGH_HOLE),
                               "board_only": bool(fp.IsBoardOnly()), "exclude_from_bom": bool(fp.IsExcludedFromBOM()),
                               "exclude_from_pos": bool(fp.IsExcludedFromPosFiles()), "dnp": bool(fp.IsDNP())},
                     "pad_count": len(list(fp.Pads())), "pads": {k: v for k, v in pads.items() if v},
                     "courtyard_mm2": {"own_side": round(area(cy) / 1e12, 4), "other_side": round(area(other) / 1e12, 4)}})
    res["footprints"] = rows

    # copper summary, net classes, connectivity ------------------------------------------------------------------
    tracks = list(b.GetTracks())
    res["copper"] = {"tracks": sum(1 for t in tracks if t.GetClass() == "PCB_TRACK"),
                     "arcs": sum(1 for t in tracks if t.GetClass() == "PCB_ARC"),
                     "vias": sum(1 for t in tracks if t.GetClass() == "PCB_VIA"),
                     "zones": sum(1 for z in b.Zones() if not z.GetIsRuleArea())}
    classes = {}
    for name in b.GetNetsByName().keys():
        name = str(name)
        if name:
            nc = ns.GetEffectiveNetClass(name)
            classes[name] = [nc.GetName(), tomm(nc.GetTrackWidth())]
    res["net_classes"] = classes
    res["unconnected"] = b.GetConnectivity().GetUnconnectedCount(False)

    # critical copper + poses ------------------------------------------------------------------------------------
    crit = set(req.get("critical_nets") or [])       # source net names; the board may prefix KiCad's "/"
    citems, lengths = [], {}
    for t in tracks:
        net = t.GetNetname().lstrip("/") if not t.GetNetname().startswith("Net-(") else t.GetNetname()
        if net not in crit:
            continue
        cls = t.GetClass()
        s, e = t.GetStart(), t.GetEnd()
        row = {"net": net, "class": cls, "start": [tomm(s.x), tomm(s.y)], "end": [tomm(e.x), tomm(e.y)],
               "locked": bool(t.IsLocked())}
        if cls == "PCB_VIA":
            row.update(layers=[b.GetLayerName(l) for l in cu if t.IsOnLayer(l)], width=tomm(t.GetWidth(pcbnew.F_Cu)),
                       drill=tomm(t.GetDrillValue()))
        else:
            row.update(layer=b.GetLayerName(t.GetLayer()), width=tomm(t.GetWidth()))
            if cls == "PCB_ARC":
                m = t.GetMid()
                row["mid"] = [tomm(m.x), tomm(m.y)]
            lengths[net] = lengths.get(net, 0.0) + pcbnew.ToMM(t.GetLength())
        citems.append(row)
    res["critical"] = {"items": sorted(citems, key=lambda r: json.dumps(r, sort_keys=True)),
                       "length_mm": {k: round(v, 4) for k, v in lengths.items()}}
    res["poses"] = {r["ref"]: [r["pos_mm"][0], r["pos_mm"][1], r["rot_deg"], r["layer"]] for r in rows}

    # regions ----------------------------------------------------------------------------------------------------

    drawings = [d for d in b.GetDrawings() if pcbnew.IsCopperLayer(d.GetLayer())]
    fp_graphics = [(fp, g) for fp in fps for g in fp.GraphicalItems() if pcbnew.IsCopperLayer(g.GetLayer())]
    out_regions = []
    for r in req.get("regions") or []:
        base = poly(r["polygon"])
        cg = grown(base, r.get("copper_margin_mm") or 0.0)
        pg = grown(base, r.get("component_margin_mm") or 0.0)
        forbids = set(r.get("forbids") or [])
        hits, count = [], 0

        def hit(kind, what, layer, a):
            nonlocal count
            count += 1
            if len(hits) < CAP:
                hits.append({"kind": kind, "what": what, "layer": layer, "area_mm2": round(a / 1e12, 6)})
        for lname in r.get("layers") or []:
            lid = b.GetLayerID(lname)
            if lid < 0 or lid not in cu:
                problems.append("region %s: layer %s is not a copper layer of this board" % (r["id"], lname))
                continue
            if forbids & {"copper", "tracks"}:
                for t in tracks:
                    if t.GetClass() in ("PCB_TRACK", "PCB_ARC") and t.GetLayer() == lid:
                        a = inter_area(item_poly(t, lid), cg)
                        if a > AREA_EPS_NM2:
                            hit("track", t.GetNetname(), lname, a)
            if forbids & {"copper", "vias"}:
                for t in tracks:
                    if t.GetClass() == "PCB_VIA" and t.IsOnLayer(lid):
                        a = inter_area(item_poly(t, lid), cg)
                        if a > AREA_EPS_NM2:
                            hit("via", t.GetNetname(), lname, a)
            if forbids & {"copper", "pours"}:
                for z in b.Zones():
                    if z.GetIsRuleArea() or not z.IsOnLayer(lid):
                        continue
                    a = inter_area(pcbnew.SHAPE_POLY_SET(z.GetFilledPolysList(lid)), cg)
                    if a > AREA_EPS_NM2:
                        hit("pour", z.GetNetname(), lname, a)
            if "copper" in forbids:
                for fp in fps:
                    for p in fp.Pads():
                        if p.IsOnLayer(lid):
                            a = inter_area(item_poly(p, lid), cg)
                            if a > AREA_EPS_NM2:
                                hit("pad", "%s.%s" % (fp.GetReference(), p.GetNumber()), lname, a)
                for d in drawings:
                    if d.GetLayer() == lid:
                        try:
                            a = inter_area(item_poly(d, lid), cg)
                        except Exception as exc:                    # noqa: BLE001 - listed, never skipped
                            problems.append("region %s: board copper graphic not evaluable: %s" % (r["id"], exc))
                            continue
                        if a > AREA_EPS_NM2:
                            hit("copper_graphic", d.GetClass(), lname, a)
                for fp, g in fp_graphics:
                    if g.GetLayer() == lid:
                        try:
                            a = inter_area(item_poly(g, lid), cg)
                        except Exception as exc:                    # noqa: BLE001
                            problems.append("region %s: %s copper graphic not evaluable: %s"
                                            % (r["id"], fp.GetReference(), exc))
                            continue
                        if a > AREA_EPS_NM2:
                            hit("copper_graphic", fp.GetReference(), lname, a)
        for side in ("top", "bottom"):
            if "components_" + side not in forbids:
                continue
            for fp in fps:
                if side_of(fp) != side:
                    continue
                cy = courtyard(fp, side)
                shape = cy
                if cy.OutlineCount() == 0:
                    bb = fp.GetBoundingBox(False, False)
                    shape = poly([[pcbnew.ToMM(bb.GetLeft()), pcbnew.ToMM(bb.GetTop())],
                                  [pcbnew.ToMM(bb.GetRight()), pcbnew.ToMM(bb.GetTop())],
                                  [pcbnew.ToMM(bb.GetRight()), pcbnew.ToMM(bb.GetBottom())],
                                  [pcbnew.ToMM(bb.GetLeft()), pcbnew.ToMM(bb.GetBottom())]])
                a = inter_area(shape, pg)
                if a > AREA_EPS_NM2:
                    hit("component_" + side, fp.GetReference() + ("" if cy.OutlineCount() else " (no courtyard: "
                                                                   "bounding box used)"), None, a)
        out_regions.append({"id": r["id"], "intrusions": count, "listed": hits})
    res["regions"] = out_regions

    # overhang ---------------------------------------------------------------------------------------------------
    over = []
    if req.get("outline"):
        op = poly(req["outline"])
        if req.get("outline_inset_mm"):             # worst-case margin: the courtyard must clear the edge by it
            op.Inflate(-mm(req["outline_inset_mm"]), pcbnew.CORNER_STRATEGY_ROUND_ALL_CORNERS, MAX_ERR)
        allow = [(a, poly(a["polygon"])) for a in req.get("allowances") or []]
        for fp in fps:
            side = side_of(fp)
            cy = courtyard(fp, side)
            if cy.OutlineCount() == 0:
                continue
            out_ = pcbnew.SHAPE_POLY_SET(cy)
            out_.BooleanSubtract(op)
            if area(out_) <= AREA_EPS_NM2:
                continue
            rest = pcbnew.SHAPE_POLY_SET(out_)
            used = []
            for a, ap in allow:
                if a["side"] == side and fp.GetReference() in (a.get("refs") or []):
                    rest.BooleanSubtract(ap)
                    used.append(a["id"])
            pts = [p for c in contours(out_) for p in c["outer"]]
            over.append({"ref": fp.GetReference(), "side": side, "outside_mm2": round(area(out_) / 1e12, 6),
                         "unallowed_mm2": round(area(rest) / 1e12, 6), "allowances": used, "outside_points": pts})
    res["overhang"] = over
    res["problems"] = problems
    json.dump(res, open(out_path, "w", encoding="utf-8"), indent=1, sort_keys=True)


if __name__ == "__main__":
    import os
    if len(sys.argv) < 5 or sys.argv[1] != "probe":
        raise SystemExit("usage: board_probe.py probe <board> <request.json> <out.json> [<refilled.kicad_pcb>]")
    main(*sys.argv[2:6])
    sys.stdout.flush()
    sys.stderr.flush()
    # KiCad 9.0.8's python teardown can segfault after boards with custom net classes (fixture4l.py,);
    # the output is written and flushed, so exit without running destructors.
    os._exit(0)
