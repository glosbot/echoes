"""IceFinder_v0 - pure-python 2D/3D geometry helpers (no adsk, no numpy at import).

Frame (inherited from the base parts, see 00_contract/base_reference.json):
  mm; origin on the pendant axis; +Z toward the Face; angles in degrees CCW seen from the FRONT,
  0 = +X = 3 o'clock, 90 = +Y = top loop.  Drawer frame: d along the 60-deg mouth ray, t toward 150 deg:
  x = 0.5 d - 0.86603 t,  y = 0.86603 d + 0.5 t.
Polygons are lists of (x, y) tuples, counter-clockwise, not closed (last != first).
"""
import math

C60, S60 = 0.5, math.sqrt(3.0) / 2.0


def dt2xy(d, t):
    return (C60 * d - S60 * t, S60 * d + C60 * t)


def xy2dt(x, y):
    return (C60 * x + S60 * y, -S60 * x + C60 * y)


def pol(r, deg):
    a = math.radians(deg)
    return (r * math.cos(a), r * math.sin(a))


def ang_of(x, y):
    return math.degrees(math.atan2(y, x)) % 360.0


def rs2xy(deg, r, s):
    """Radial frame at angle deg: r along the ray, s along the CCW normal."""
    a = math.radians(deg)
    ux, uy = math.cos(a), math.sin(a)
    return (r * ux - s * uy, r * uy + s * ux)


def xy2rs(deg, x, y):
    a = math.radians(deg)
    ux, uy = math.cos(a), math.sin(a)
    return (x * ux + y * uy, -x * uy + y * ux)


def rect(cx, cy, L, W, rot_deg=0.0):
    """Rectangle centred (cx, cy), side L along rot_deg, W across; CCW."""
    a = math.radians(rot_deg)
    ux, uy = math.cos(a), math.sin(a)
    vx, vy = -uy, ux
    pts = []
    for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        pts.append((cx + su * L / 2 * ux + sv * W / 2 * vx, cy + su * L / 2 * uy + sv * W / 2 * vy))
    return pts


def rs_box(deg, r0, r1, s0, s1):
    """Box in the radial frame of angle deg (r0..r1 along the ray, s0..s1 across); CCW."""
    return [rs2xy(deg, r0, s0), rs2xy(deg, r1, s0), rs2xy(deg, r1, s1), rs2xy(deg, r0, s1)]


def dt_box(d0, d1, t0, t1):
    return [dt2xy(d0, t0), dt2xy(d1, t0), dt2xy(d1, t1), dt2xy(d0, t1)]


def circle(cx, cy, r, n=48):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def arc_pts(cx, cy, r, a0, a1, step_deg=1.0, include_end=True):
    """Points on a circle from angle a0 to a1 (deg); direction follows the sign of a1 - a0."""
    span = a1 - a0
    n = max(1, int(math.ceil(abs(span) / step_deg)))
    pts = []
    for i in range(n + (1 if include_end else 0)):
        a = math.radians(a0 + span * i / n)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def annular_sector(r0, r1, a0, a1, step=1.0):
    outer = arc_pts(0, 0, r1, a0, a1, step)
    inner = arc_pts(0, 0, r0, a1, a0, step)
    return outer + inner


def area(poly):
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def centroid(poly):
    a = area(poly)
    cx = cy = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        c = x1 * y2 - x2 * y1
        cx += (x1 + x2) * c
        cy += (y1 + y2) * c
    return (cx / (6 * a), cy / (6 * a))


def bbox(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return (min(xs), min(ys), max(xs), max(ys))


def point_in_poly(pt, poly):
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            xc = xi + (y - yi) * (xj - xi) / (yj - yi)
            if x < xc:
                inside = not inside
        j = i
    return inside


def _seg_pt_dist(p, a, b):
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return math.hypot(px - ax, py - ay)
    u = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + u * dx), py - (ay + u * dy))


def _orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def seg_intersect(a, b, c, d, eps=1e-12):
    o1, o2, o3, o4 = _orient(a, b, c), _orient(a, b, d), _orient(c, d, a), _orient(c, d, b)
    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and ((o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)):
        return True
    return False


def _seg_seg_dist(a, b, c, d):
    if seg_intersect(a, b, c, d):
        return 0.0
    return min(_seg_pt_dist(a, c, d), _seg_pt_dist(b, c, d), _seg_pt_dist(c, a, b), _seg_pt_dist(d, a, b))


def _bb_gap(p, q):
    a, b = bbox(p), bbox(q)
    gx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    gy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return math.hypot(gx, gy)


def poly_dist(p, q, cap=None):
    """Signed-ish min distance: 0 if the polygons overlap / touch / one contains the other.
    Returns a negative value (-depth estimate) when they overlap: -(min distance from an inside
    vertex to the other boundary), so callers can report penetration depth."""
    if cap is not None and _bb_gap(p, q) > cap:
        return _bb_gap(p, q)
    pen = 0.0
    for v in p:
        if point_in_poly(v, q):
            pen = max(pen, min(_seg_pt_dist(v, q[j], q[(j + 1) % len(q)]) for j in range(len(q))))
    for v in q:
        if point_in_poly(v, p):
            pen = max(pen, min(_seg_pt_dist(v, p[j], p[(j + 1) % len(p)]) for j in range(len(p))))
    crossing = False
    best = float("inf")
    n, m = len(p), len(q)
    for i in range(n):
        a, b = p[i], p[(i + 1) % n]
        for j in range(m):
            c, d = q[j], q[(j + 1) % m]
            if seg_intersect(a, b, c, d):
                crossing = True
                best = 0.0
                break
            dd = _seg_seg_dist(a, b, c, d)
            if dd < best:
                best = dd
        if crossing:
            break
    if pen > 0 or crossing:
        return -pen if pen > 0 else 0.0
    return best


def inset_clearance(inner, outer):
    """Min distance from the boundary of `inner` to the boundary of `outer`, negative if any
    vertex of inner lies outside outer or the boundaries cross (i.e. inner is not contained)."""
    for v in inner:
        if not point_in_poly(v, outer):
            # depth outside
            return -min(_seg_pt_dist(v, outer[j], outer[(j + 1) % len(outer)]) for j in range(len(outer)))
    best = float("inf")
    for i in range(len(inner)):
        a, b = inner[i], inner[(i + 1) % len(inner)]
        for j in range(len(outer)):
            c, d = outer[j], outer[(j + 1) % len(outer)]
            if seg_intersect(a, b, c, d):
                return 0.0
            best = min(best, _seg_seg_dist(a, b, c, d))
    return best


def is_simple(poly):
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-9:
            return False
        for j in range(i + 1, n):
            if j == i or (j + 1) % n == i or (i + 1) % n == j:
                continue
            c, d = poly[j], poly[(j + 1) % n]
            if seg_intersect(a, b, c, d):
                return False
    return True


def circle_line_t(cx, cy, r, t_line):
    """In the drawer frame: intersections of circle (centre given in dt) with the line t = t_line."""
    dy = t_line - cy
    if abs(dy) > r:
        return []
    h = math.sqrt(r * r - dy * dy)
    return [cx - h, cx + h]


def circles_intersect(c1, r1, c2, r2):
    (x1, y1), (x2, y2) = c1, c2
    d = math.hypot(x2 - x1, y2 - y1)
    if d > r1 + r2 or d < abs(r1 - r2) or d == 0:
        return []
    a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
    h = math.sqrt(max(0.0, r1 * r1 - a * a))
    xm, ym = x1 + a * (x2 - x1) / d, y1 + a * (y2 - y1) / d
    return [(xm + h * (y2 - y1) / d, ym - h * (x2 - x1) / d), (xm - h * (y2 - y1) / d, ym + h * (x2 - x1) / d)]


def fillet_concave(poly, r, min_turn_deg=20.0, step_deg=10.0):
    """Routed-outline model: every CONCAVE corner of a CCW polygon (a right turn sharper than min_turn_deg) is
    replaced by the arc a round cutter of radius r leaves there (material grows into the waste corner).
    Polygonized arcs (small turns) are left alone: they are already routable if their radius >= r.
    Returns (new_poly, report). A radius that does not fit the adjacent edges is reduced and reported."""
    n = len(poly)
    thr = math.radians(min_turn_deg)
    turns = []
    for i in range(n):
        a, v, b = poly[i - 1], poly[i], poly[(i + 1) % n]
        u1 = (v[0] - a[0], v[1] - a[1])
        u2 = (b[0] - v[0], b[1] - v[1])
        l1, l2 = math.hypot(*u1), math.hypot(*u2)
        u1 = (u1[0] / l1, u1[1] / l1)
        u2 = (u2[0] / l2, u2[1] / l2)
        turns.append(math.atan2(u1[0] * u2[1] - u1[1] * u2[0], u1[0] * u2[0] + u1[1] * u2[1]))
    out, rep = [], []
    for i in range(n):
        a, v, b = poly[i - 1], poly[i], poly[(i + 1) % n]
        th = turns[i]
        if th >= -thr:
            out.append(v)
            continue
        l1, l2 = math.hypot(v[0] - a[0], v[1] - a[1]), math.hypot(b[0] - v[0], b[1] - v[1])
        u1 = ((v[0] - a[0]) / l1, (v[1] - a[1]) / l1)
        u2 = ((b[0] - v[0]) / l2, (b[1] - v[1]) / l2)
        phi = math.pi - abs(th)                      # opening angle of the waste wedge
        tl = r / math.tan(phi / 2.0)
        lim1 = l1 / 2.0 if turns[i - 1] < -thr else l1 * 0.999
        lim2 = l2 / 2.0 if turns[(i + 1) % n] < -thr else l2 * 0.999
        rr = r
        if tl > min(lim1, lim2):
            tl = min(lim1, lim2)
            rr = tl * math.tan(phi / 2.0)
        t1 = (v[0] - u1[0] * tl, v[1] - u1[1] * tl)
        t2 = (v[0] + u2[0] * tl, v[1] + u2[1] * tl)
        bx, by = u2[0] - u1[0], u2[1] - u1[1]
        bl = math.hypot(bx, by)
        c = (v[0] + bx / bl * rr / math.sin(phi / 2.0), v[1] + by / bl * rr / math.sin(phi / 2.0))
        a0 = math.atan2(t1[1] - c[1], t1[0] - c[0])
        a1 = math.atan2(t2[1] - c[1], t2[0] - c[0])
        while a1 > a0:
            a1 -= 2.0 * math.pi
        k = max(2, int(math.ceil(abs(a1 - a0) / math.radians(step_deg))))
        for j in range(k + 1):
            aa = a0 + (a1 - a0) * j / k
            out.append((c[0] + rr * math.cos(aa), c[1] + rr * math.sin(aa)))
        rep.append({"corner_xy": [round(v[0], 3), round(v[1], 3)], "turn_deg": round(math.degrees(th), 2), "r": round(rr, 3),
                    "reduced": rr < r - 1e-9})
    clean = []
    for q in out:
        if not clean or math.hypot(q[0] - clean[-1][0], q[1] - clean[-1][1]) > 1e-6:
            clean.append(q)
    if math.hypot(clean[0][0] - clean[-1][0], clean[0][1] - clean[-1][1]) < 1e-6:
        clean.pop()
    return clean, rep


def path3d_filleted(wps, radii, step=0.2):
    """3-D polyline through waypoints wps [(x, y, z)], every inner corner rounded with radii[i] (len = len(wps) - 2).
    Returns (samples, report): samples every <= step mm along the rounded path; report per corner (turn, tangent length,
    fits).  A corner whose tangent lengths do not fit the adjacent segments is flagged (fits False), not silently shrunk."""
    def sub(a, b):
        return (a[0] - b[0], a[1] - b[1], a[2] - b[2])

    def add(a, b, k=1.0):
        return (a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2])

    def nrm(a):
        L_ = math.sqrt(a[0] ** 2 + a[1] ** 2 + a[2] ** 2)
        return (a[0] / L_, a[1] / L_, a[2] / L_), L_

    segs = [nrm(sub(wps[i + 1], wps[i])) for i in range(len(wps) - 1)]
    tls, rep = [], []
    for i in range(1, len(wps) - 1):
        u1, u2 = segs[i - 1][0], segs[i][0]
        cosang = max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1] + u1[2] * u2[2]))
        th = math.acos(cosang)
        r = radii[i - 1]
        tl = r * math.tan(th / 2.0) if th > 1e-9 else 0.0
        tls.append((tl, th, r))
    for i in range(1, len(wps) - 1):
        tl, th, r = tls[i - 1]
        before = tls[i - 2][0] if i >= 2 else 0.0
        after = tls[i][0] if i < len(wps) - 2 else 0.0
        fits = tl + before <= segs[i - 1][1] + 1e-9 and tl + after <= segs[i][1] + 1e-9
        rep.append({"wp": i, "turn_deg": round(math.degrees(th), 2), "r": r, "tangent": round(tl, 3), "fits": fits})
    pts = []
    cur = wps[0]
    for i in range(len(wps) - 1):
        u, L_ = segs[i]
        t_in = tls[i - 1][0] if i >= 1 else 0.0
        t_out = tls[i][0] if i < len(wps) - 2 else 0.0
        a = add(wps[i], u, t_in)
        b = add(wps[i + 1], u, -t_out)
        seg_len = max(0.0, L_ - t_in - t_out)
        k = max(1, int(math.ceil(seg_len / step)))
        for j in range(k + 1):
            pts.append(add(a, sub(b, a), j / k))
        if i < len(wps) - 2 and t_out > 1e-9:
            tl, th, r = tls[i]
            u2 = segs[i + 1][0]
            T1, T2 = b, add(wps[i + 1], u2, tl)
            bis, _ = nrm(sub(u2, u))
            C = add(wps[i + 1], bis, r / math.cos(th / 2.0))
            va, vb = sub(T1, C), sub(T2, C)
            kk = max(2, int(math.ceil(r * th / step)))
            for j in range(1, kk):
                f = j / kk
                s0, s1 = math.sin((1 - f) * th) / math.sin(th), math.sin(f * th) / math.sin(th)
                pts.append(add(C, (s0 * va[0] + s1 * vb[0], s0 * va[1] + s1 * vb[1], s0 * va[2] + s1 * vb[2])))
        cur = b
    length = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    return pts, rep, length


def rnd(v, n=3):
    if isinstance(v, (list, tuple)):
        return [rnd(x, n) for x in v]
    if isinstance(v, dict):
        return {k: rnd(x, n) for k, x in v.items()}
    if isinstance(v, float):
        return round(v, n)
    return v
