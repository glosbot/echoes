"""4-layer constrained-routing fixture and board probes (KiCad 9 bundled python, import pcbnew).

  build     <out.kicad_pcb> <fp_dir> [--no-lock]   4-layer 1.2 mm 40x30 mm board: USB-like pair
            USB_DP/USB_DN pre-routed on F.Cu (0.20 mm, locked, net class USB), GND plane on In1,
            +3V3 plane on In2, an all-layer keepout rule area (antenna-style corner), an NPTH hole,
            SMD LDO/caps/LED on top; other nets unrouted. Zones are NOT filled by `build`.
  fill      <in> <out>                             ZONE_FILLER on every zone, save
  signature <board> <out.json>                     locked/critical copper, footprint poses, per-net
            track widths, keepout intrusions, zone fill state
  fillstale <board> <out.json>                     refill a copy in memory; report whether any zone fill changed
  tamper    <in> <out>                             negative fixture: move one locked USB track by 0.1 mm
  canary    <in> <out>                             add net PCBSYS_CANARY with a 1.0 mm F.Cu track (DRU sentinel)
"""
import hashlib
import json
import sys

import pcbnew

OX, OY = 100.0, 100.0
W, H = 40.0, 30.0
KEEPOUT = (125.0, 100.5, 139.5, 108.0)       # x0, y0, x1, y1 (KiCad frame, mm)
USB_W = 0.20
CRITICAL = ("USB_DP", "USB_DN")


def mm(v):
    return pcbnew.FromMM(v)


def pt(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def load(path):
    b = pcbnew.LoadBoard(path)
    if b is None:
        raise RuntimeError("LoadBoard failed: %s" % path)
    return b


def fp_load(fp_dir, lib, name):
    fp = pcbnew.FootprintLoad("%s/%s.pretty" % (fp_dir, lib), name)
    if fp is None:
        raise RuntimeError("footprint %s:%s not found" % (lib, name))
    return fp


def set_rect_outline(zone, x0, y0, x1, y1):
    """Fill the zone's own outline in place (ZONE::SetOutline takes ownership of a raw pointer,
    which double-frees a python-created SHAPE_POLY_SET and crashed SaveBoard in 9.0.8)."""
    o = zone.Outline()
    o.RemoveAllContours()
    o.NewOutline()
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        o.Append(mm(x), mm(y))


def build(out, fp_dir, lock="1"):
    b = pcbnew.BOARD()
    b.SetCopperLayerCount(4)
    ds = b.GetDesignSettings()
    ds.SetBoardThickness(mm(1.2))
    ds.SetAuxOrigin(pt(OX, OY))
    ns = ds.m_NetSettings
    dflt = ns.GetDefaultNetclass()
    dflt.SetTrackWidth(mm(0.25))
    dflt.SetClearance(mm(0.2))
    dflt.SetViaDiameter(mm(0.7))
    dflt.SetViaDrill(mm(0.3))
    usb = pcbnew.NETCLASS("USB")
    usb.SetTrackWidth(mm(USB_W))
    usb.SetClearance(mm(0.2))
    usb.SetDiffPairWidth(mm(USB_W))
    usb.SetDiffPairGap(mm(0.2))
    usb.SetViaDiameter(mm(0.7))
    usb.SetViaDrill(mm(0.3))
    ns.SetNetclass("USB", usb)
    ns.SetNetclassPatternAssignment("USB_D*", "USB")
    for (x0, y0), (x1, y1) in (((0, 0), (W, 0)), ((W, 0), (W, H)), ((W, H), (0, H)), ((0, H), (0, 0))):
        s = pcbnew.PCB_SHAPE(b)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetStart(pt(OX + x0, OY + y0))
        s.SetEnd(pt(OX + x1, OY + y1))
        s.SetWidth(mm(0.1))
        b.Add(s)
    nets = {}
    for n in ("VBUS", "GND", "+3V3", "USB_DP", "USB_DN", "LED_A"):
        nets[n] = pcbnew.NETINFO_ITEM(b, n)
        b.Add(nets[n])
    parts = [
        ("J1", "Connector_PinHeader_2.54mm", "PinHeader_1x04_P2.54mm_Vertical", 104.0, 110.0,
         {"1": "VBUS", "2": "USB_DP", "3": "USB_DN", "4": "GND"}),
        ("J2", "Connector_PinHeader_2.54mm", "PinHeader_1x04_P2.54mm_Vertical", 136.0, 110.0,
         {"1": "+3V3", "2": "USB_DP", "3": "USB_DN", "4": "GND"}),
        ("U1", "Package_TO_SOT_SMD", "SOT-23-5", 116.0, 125.0, {"1": "VBUS", "2": "GND", "3": "VBUS", "5": "+3V3"}),
        ("C1", "Capacitor_SMD", "C_0603_1608Metric", 110.0, 125.0, {"1": "VBUS", "2": "GND"}),
        ("C2", "Capacitor_SMD", "C_0603_1608Metric", 122.0, 125.0, {"1": "+3V3", "2": "GND"}),
        ("R1", "Resistor_SMD", "R_0603_1608Metric", 127.0, 125.0, {"1": "+3V3", "2": "LED_A"}),
        ("D1", "LED_SMD", "LED_0603_1608Metric", 132.0, 125.0, {"1": "GND", "2": "LED_A"}),
        ("H1", "MountingHole", "MountingHole_2.2mm_M2", 136.0, 126.0, {}),
    ]
    for ref, lib, name, x, y, pins in parts:
        fp = fp_load(fp_dir, lib, name)
        fp.SetReference(ref)
        fp.SetPosition(pt(x, y))
        b.Add(fp)
        for p in fp.Pads():
            if p.GetNumber() in pins:
                p.SetNet(nets[pins[p.GetNumber()]])
    fps = {f.GetReference(): f for f in b.GetFootprints()}
    for num, net in (("2", "USB_DP"), ("3", "USB_DN")):
        a = [p for p in fps["J1"].Pads() if p.GetNumber() == num][0].GetPosition()
        c = [p for p in fps["J2"].Pads() if p.GetNumber() == num][0].GetPosition()
        t = pcbnew.PCB_TRACK(b)
        t.SetStart(a)
        t.SetEnd(c)
        t.SetWidth(mm(USB_W))
        t.SetLayer(pcbnew.F_Cu)
        t.SetNet(nets[net])
        t.SetLocked(lock == "1")
        b.Add(t)
    for layer, net in ((pcbnew.In1_Cu, "GND"), (pcbnew.In2_Cu, "+3V3")):
        z = pcbnew.ZONE(b)
        z.SetLayer(layer)
        z.SetNet(nets[net])
        set_rect_outline(z, OX + 0.3, OY + 0.3, OX + W - 0.3, OY + H - 0.3)
        z.SetLocalClearance(mm(0.3))
        z.SetMinThickness(mm(0.2))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        b.Add(z)
    k = pcbnew.ZONE(b)
    k.SetIsRuleArea(True)
    ls = pcbnew.LSET()
    for layer in (pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.B_Cu):
        ls.AddLayer(layer)
    k.SetLayerSet(ls)
    k.SetDoNotAllowTracks(True)
    k.SetDoNotAllowVias(True)
    k.SetDoNotAllowCopperPour(True)
    k.SetDoNotAllowPads(True)
    k.SetDoNotAllowFootprints(False)
    k.SetZoneName("ANTENNA_KEEPOUT")
    set_rect_outline(k, *KEEPOUT)
    b.Add(k)
    if not pcbnew.SaveBoard(out, b):
        raise RuntimeError("SaveBoard failed")


def fill(inp, out):
    b = load(inp)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    if not pcbnew.SaveBoard(out, b):
        raise RuntimeError("SaveBoard failed")


def _fill_hash(b):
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
        out["%s@%s" % (z.GetNetname(), b.GetLayerName(z.GetLayer()))] = {
            "filled": bool(z.IsFilled()), "area_mm2": round(z.CalculateFilledArea() / 1e12, 3), "hash": h.hexdigest()}
    return out


def _in_keepout(x, y):
    x0, y0, x1, y1 = KEEPOUT
    return x0 <= x <= x1 and y0 <= y <= y1


def signature(board_path, out):
    b = load(board_path)
    b.BuildConnectivity()
    locked, widths, intrusions, critical, neck = [], {}, [], [], []
    ns = b.GetDesignSettings().m_NetSettings
    pads = {}
    for fp in b.GetFootprints():
        for p in fp.Pads():
            pads.setdefault(p.GetNetname(), []).append(p)
    for t in b.GetTracks():
        cls = t.GetClass()
        s, e = t.GetStart(), t.GetEnd()
        sx, sy, ex, ey = (round(pcbnew.ToMM(v), 4) for v in (s.x, s.y, e.x, e.y))
        w = round(pcbnew.ToMM(t.GetWidth(pcbnew.F_Cu) if cls == "PCB_VIA" else t.GetWidth()), 4)
        if t.IsLocked():
            locked.append({"net": t.GetNetname(), "layer": b.GetLayerName(t.GetLayer()), "class": cls,
                           "start": [sx, sy], "end": [ex, ey], "width": w})
        if t.GetNetname() in CRITICAL:
            critical.append({"net": t.GetNetname(), "layer": b.GetLayerName(t.GetLayer()), "class": cls,
                             "start": [sx, sy], "end": [ex, ey], "width": w, "locked": bool(t.IsLocked())})
        if cls == "PCB_TRACK":
            widths.setdefault(t.GetNetname(), set()).add(w)
            cw = round(pcbnew.ToMM(ns.GetEffectiveNetClass(t.GetNetname()).GetTrackWidth()), 4)
            if w < cw - 1e-6:
                on_pad = any(p.HitTest(s) or p.HitTest(e) for p in pads.get(t.GetNetname(), []))
                if not on_pad:
                    neck.append({"net": t.GetNetname(), "width": w, "class_width": cw, "start": [sx, sy], "end": [ex, ey]})
        pts_ = [(sx, sy), (ex, ey), ((sx + ex) / 2, (sy + ey) / 2)]
        if any(_in_keepout(x, y) for x, y in pts_):
            intrusions.append({"net": t.GetNetname(), "class": cls, "start": [sx, sy], "end": [ex, ey]})
    poses = {}
    for fp in b.GetFootprints():
        p = fp.GetPosition()
        poses[fp.GetReference()] = [round(pcbnew.ToMM(p.x), 4), round(pcbnew.ToMM(p.y), 4),
                                    round(fp.GetOrientationDegrees() % 360, 4), b.GetLayerName(fp.GetLayer())]
    net_class = {}
    for name, net in b.GetNetsByName().items():
        if str(name):
            nc = ns.GetEffectiveNetClass(str(name))
            net_class[str(name)] = [nc.GetName(), round(pcbnew.ToMM(nc.GetTrackWidth()), 4)]
    res = {"copper_layers": b.GetCopperLayerCount(),
           "thickness_mm": round(pcbnew.ToMM(b.GetDesignSettings().GetBoardThickness()), 4),
           "locked_copper": sorted(locked, key=lambda r: (r["net"], r["start"], r["end"])),
           "all_critical": sorted(critical, key=lambda r: (r["net"], r["class"], r["start"], r["end"])),
           "neckdowns_off_pad": neck,
           "footprint_poses": poses, "track_widths": {k: sorted(v) for k, v in widths.items()},
           "net_classes": net_class, "keepout_intrusions": intrusions,
           "tracks": sum(1 for t in b.GetTracks() if t.GetClass() == "PCB_TRACK"),
           "vias": sum(1 for t in b.GetTracks() if t.GetClass() == "PCB_VIA"),
           "unconnected": b.GetConnectivity().GetUnconnectedCount(False),
           "zones": _fill_hash(b)}
    json.dump(res, open(out, "w", encoding="utf-8"), indent=1, sort_keys=True)


def fillstale(board_path, out):
    b = load(board_path)
    before = _fill_hash(b)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    after = _fill_hash(b)
    changed = sorted(k for k in after if before.get(k, {}).get("hash") != after[k]["hash"]
                     or not before.get(k, {}).get("filled"))
    json.dump({"stale_zones": changed, "before": before, "after": after}, open(out, "w", encoding="utf-8"), indent=1)


def tamper(inp, out):
    b = load(inp)
    for t in b.GetTracks():
        if t.IsLocked() and t.GetNetname() == "USB_DP":
            e = t.GetEnd()
            t.SetEnd(pcbnew.VECTOR2I(e.x, e.y + mm(0.1)))
            break
    if not pcbnew.SaveBoard(out, b):
        raise RuntimeError("SaveBoard failed")


def canary(inp, out):
    b = load(inp)
    n = pcbnew.NETINFO_ITEM(b, "PCBSYS_CANARY")
    b.Add(n)
    t = pcbnew.PCB_TRACK(b)
    bb = b.GetBoardEdgesBoundingBox()
    x, y = bb.GetX() + mm(1.0), bb.GetY() + mm(1.0)
    t.SetStart(pcbnew.VECTOR2I(x, y))
    t.SetEnd(pcbnew.VECTOR2I(x + mm(1.0), y))
    t.SetWidth(mm(1.0))
    t.SetLayer(pcbnew.F_Cu)
    t.SetNet(n)
    b.Add(t)
    if not pcbnew.SaveBoard(out, b):
        raise RuntimeError("SaveBoard failed")


if __name__ == "__main__":
    import os
    cmd, args = sys.argv[1], sys.argv[2:]
    {"build": build, "fill": fill, "signature": signature, "fillstale": fillstale, "tamper": tamper,
     "canary": canary}[cmd](*args)
    sys.stdout.flush()
    sys.stderr.flush()
    # KiCad 9.0.8's python teardown can segfault after a board with custom net classes was built
    # (observed); the work is complete and flushed, so exit without running destructors.
    os._exit(0)
