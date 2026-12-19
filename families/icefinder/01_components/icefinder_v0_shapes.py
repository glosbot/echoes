"""IceFinder_v0 - analytic tool shapes: ONE definition used twice.

* member(p, eps)  pure python: is point p (mm) inside the shape by at least eps?  (offline tests: removal tools vs
                  kept base features, probe expectations)
* build()         Fusion TemporaryBRep solid (icefinder_v0_fx, adsk inside), mm in / cm inside
* spec()          JSON-able description for the job metrics / reports

Frames: radial frame at `deg` (r along the ray, s = CCW normal), drawer frame = radial frame at 60 deg (d, t).
"""
import math

import icefinder_v0_fx as FX


def _rs(deg, x, y):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return x * c + y * s, -x * s + y * c


class Shape(object):
    kind = "shape"

    def member(self, p, eps=0.0):
        raise NotImplementedError

    def bbox(self):
        raise NotImplementedError

    def build(self):
        raise NotImplementedError

    def spec(self):
        d = {"kind": self.kind}
        d.update({k: v for k, v in self.__dict__.items() if not k.startswith("_")})
        return d


class BoxRS(Shape):
    """r0..r1 along the ray at deg, s0..s1 across, z0..z1; optional clip to Rmin <= hypot(x, y) <= Rmax."""
    kind = "box_rs"

    def __init__(self, deg, r, s, z, clip_R=None):
        self.deg, self.r, self.s, self.z = float(deg), [float(v) for v in r], [float(v) for v in s], [float(v) for v in z]
        self.clip_R = [float(v) for v in clip_R] if clip_R else None
        if not (self.r[1] > self.r[0] and self.s[1] > self.s[0] and self.z[1] > self.z[0]):
            raise ValueError("BoxRS: empty %r" % (self.spec(),))

    def member(self, p, eps=0.0):
        r, s = _rs(self.deg, p[0], p[1])
        if not (self.r[0] + eps <= r <= self.r[1] - eps and self.s[0] + eps <= s <= self.s[1] - eps
                and self.z[0] + eps <= p[2] <= self.z[1] - eps):
            return False
        if self.clip_R:
            R = math.hypot(p[0], p[1])
            return self.clip_R[0] + eps <= R <= self.clip_R[1] - eps
        return True

    def corners(self):
        return [FX.rs_xyz(self.deg, r, s, 0.0)[:2] for r, s in ((self.r[0], self.s[0]), (self.r[1], self.s[0]),
                                                                 (self.r[1], self.s[1]), (self.r[0], self.s[1]))]

    def bbox(self):
        c = self.corners()
        return [min(q[0] for q in c), min(q[1] for q in c), self.z[0], max(q[0] for q in c), max(q[1] for q in c), self.z[1]]

    def build(self):
        b = FX.box_rs(self.deg, self.r[0], self.r[1], self.s[0], self.s[1], self.z[0], self.z[1])
        if self.clip_R:
            lo, hi = self.clip_R
            if lo > 0.0:
                ring = FX.annulus(lo, hi, self.z[0] - 1.0, self.z[1] + 1.0)
            else:
                ring = FX.cyl_z(0.0, 0.0, self.z[0] - 1.0, self.z[1] + 1.0, hi)
            FX.boolean(b, ring, "intersection")
        return b


class BoxDT(BoxRS):
    kind = "box_dt"

    def __init__(self, d, t, z):
        BoxRS.__init__(self, FX.DRAWER_DEG, d, t, z)


class BoxRect(Shape):
    """A rectangle polygon (any orientation) extruded z0..z1."""
    kind = "box_rect"

    def __init__(self, poly, z):
        self.poly = [[float(a), float(b)] for a, b in poly]
        self.z = [float(v) for v in z]
        FX.rect_obb(self.poly)

    def member(self, p, eps=0.0):
        c, u, v, L, W = FX.rect_obb(self.poly)
        dx, dy = p[0] - c[0], p[1] - c[1]
        a, b = dx * u[0] + dy * u[1], dx * v[0] + dy * v[1]
        return abs(a) <= L / 2 - eps and abs(b) <= W / 2 - eps and self.z[0] + eps <= p[2] <= self.z[1] - eps

    def bbox(self):
        return [min(q[0] for q in self.poly), min(q[1] for q in self.poly), self.z[0],
                max(q[0] for q in self.poly), max(q[1] for q in self.poly), self.z[1]]

    def build(self):
        return FX.box_rect(self.poly, self.z[0], self.z[1])


class CylZ(Shape):
    kind = "cyl_z"

    def __init__(self, xy, r, z):
        self.xy, self.rad, self.z = [float(v) for v in xy], float(r), [float(v) for v in z]

    def member(self, p, eps=0.0):
        return (math.hypot(p[0] - self.xy[0], p[1] - self.xy[1]) <= self.rad - eps
                and self.z[0] + eps <= p[2] <= self.z[1] - eps)

    def bbox(self):
        return [self.xy[0] - self.rad, self.xy[1] - self.rad, self.z[0], self.xy[0] + self.rad, self.xy[1] + self.rad, self.z[1]]

    def build(self):
        return FX.cyl_z(self.xy[0], self.xy[1], self.z[0], self.z[1], self.rad)


class Annulus(Shape):
    kind = "annulus"

    def __init__(self, R, z):
        self.R, self.z = [float(v) for v in R], [float(v) for v in z]

    def member(self, p, eps=0.0):
        R = math.hypot(p[0], p[1])
        return self.R[0] + eps <= R <= self.R[1] - eps and self.z[0] + eps <= p[2] <= self.z[1] - eps

    def bbox(self):
        return [-self.R[1], -self.R[1], self.z[0], self.R[1], self.R[1], self.z[1]]

    def build(self):
        return FX.annulus(self.R[0], self.R[1], self.z[0], self.z[1])


class AnnSector(Shape):
    """Annular sector R0..R1 between the rays a0 < a1 (deg, span < 90: two quadrant boxes), z0..z1."""
    kind = "ann_sector"

    def __init__(self, R, deg, z):
        self.R, self.deg, self.z = [float(v) for v in R], [float(v) for v in deg], [float(v) for v in z]
        if not (0.0 < self.deg[1] - self.deg[0] < 90.0):
            raise ValueError("AnnSector: span %r" % (self.deg,))

    def member(self, p, eps=0.0):
        R = math.hypot(p[0], p[1])
        if not (self.R[0] + eps <= R <= self.R[1] - eps and self.z[0] + eps <= p[2] <= self.z[1] - eps):
            return False
        _, s0 = _rs(self.deg[0], p[0], p[1])     # left of ray a0: s0 >= 0
        _, s1 = _rs(self.deg[1], p[0], p[1])     # right of ray a1: s1 <= 0
        r0, _ = _rs(self.deg[0], p[0], p[1])
        return s0 >= eps and s1 <= -eps and (r0 > 0 or _rs(self.deg[1], p[0], p[1])[0] > 0)

    def bbox(self):
        return [-self.R[1], -self.R[1], self.z[0], self.R[1], self.R[1], self.z[1]]

    def build(self):
        ring = FX.annulus(self.R[0], self.R[1], self.z[0], self.z[1])
        H = 2.0 * self.R[1] + 10.0
        FX.boolean(ring, FX.box_rs(self.deg[0], 0.0, H, 0.0, H, self.z[0] - 1.0, self.z[1] + 1.0), "intersection")
        FX.boolean(ring, FX.box_rs(self.deg[1], 0.0, H, -H, 0.0, self.z[0] - 1.0, self.z[1] + 1.0), "intersection")
        return ring


class RadialCyl(Shape):
    """Cylinder along the ray at deg from r0 to r1, lateral offset s0, axis height z_axis, radius rad."""
    kind = "radial_cyl"

    def __init__(self, deg, r, z_axis, rad, s0=0.0):
        self.deg, self.r, self.z_axis, self.rad, self.s0 = float(deg), [float(v) for v in r], float(z_axis), float(rad), float(s0)

    def member(self, p, eps=0.0):
        r, s = _rs(self.deg, p[0], p[1])
        return self.r[0] + eps <= r <= self.r[1] - eps and math.hypot(s - self.s0, p[2] - self.z_axis) <= self.rad - eps

    def bbox(self):
        pts = [FX.rs_xyz(self.deg, r, s, 0.0) for r in self.r for s in (self.s0 - self.rad, self.s0 + self.rad)]
        return [min(q[0] for q in pts), min(q[1] for q in pts), self.z_axis - self.rad,
                max(q[0] for q in pts), max(q[1] for q in pts), self.z_axis + self.rad]

    def build(self):
        return FX.cyl_axis(FX.rs_xyz(self.deg, self.r[0], self.s0, self.z_axis), FX.rs_xyz(self.deg, self.r[1], self.s0, self.z_axis),
                           self.rad)


class Diff(Shape):
    """base minus tools."""
    kind = "diff"

    def __init__(self, base, tools):
        self.base, self.tools = base, list(tools)

    def member(self, p, eps=0.0):
        return self.base.member(p, eps) and not any(t.member(p, -eps) for t in self.tools)

    def bbox(self):
        return self.base.bbox()

    def build(self):
        b = self.base.build()
        for t in self.tools:
            FX.boolean(b, t.build(), "difference")
        return b

    def spec(self):
        return {"kind": "diff", "base": self.base.spec(), "tools": [t.spec() for t in self.tools]}


class DBoss(Shape):
    """base-style D boss on the shell OD (re-implemented in this family): in every constant-r section the D =
    |s| <= Dr from z0 up to the centre zc(r), a half circle Dr above it; zc(r) = zc + k (R1 - r) (the 45-deg chamfer
    of the +Z face, the overhang of the front-down print); r R0..R1 (R0 inside the wall); the face's tangential edges
    rounded rr (axis Z)."""
    kind = "d_boss"

    def __init__(self, deg, R0, R1, Dr, zc, z0, chamfer_deg, rr):
        self.deg, self.R0, self.R1, self.Dr, self.zc, self.z0 = float(deg), float(R0), float(R1), float(Dr), float(zc), float(z0)
        self.chamfer_deg, self.rr = float(chamfer_deg), float(rr)

    def _k(self):
        return math.tan(math.radians(self.chamfer_deg))

    def member(self, p, eps=0.0):
        r, s = _rs(self.deg, p[0], p[1])
        z = p[2]
        if not (self.R0 + eps <= r <= self.R1 - eps and abs(s) <= self.Dr - eps and z >= self.z0 + eps):
            return False
        zc = self.zc + self._k() * (self.R1 - r)
        if not (z <= zc or math.hypot(s, z - zc) <= self.Dr - eps):
            return False
        rr = self.rr
        if rr > 0.0 and r > self.R1 - rr and abs(s) > self.Dr - rr:
            return math.hypot(r - (self.R1 - rr), abs(s) - (self.Dr - rr)) <= rr - eps
        return True

    def z_top(self, r):
        return self.zc + self._k() * (self.R1 - r) + self.Dr

    def bbox(self):
        pts = [FX.rs_xyz(self.deg, r, s, 0.0) for r in (self.R0, self.R1) for s in (-self.Dr, self.Dr)]
        return [min(q[0] for q in pts), min(q[1] for q in pts), self.z0,
                max(q[0] for q in pts), max(q[1] for q in pts), self.z_top(self.R0)]

    def build(self):
        er, et = FX.frame(self.deg)
        k = self._k()
        nk = math.hypot(k, 1.0)
        R0, R1, Dr, zc, z0 = self.R0, self.R1, self.Dr, self.zc, self.z0
        z_hi = zc + Dr + k * (R1 - R0) + 1.0
        flank = FX.box_rs(self.deg, R0, R1, -Dr, Dr, z0, z_hi)
        # cut everything above the plane z = zc + k (R1 - r)
        FX.boolean(flank, FX.halfspace((er[0] * R1, er[1] * R1, zc), (k * er[0] / nk, k * er[1] / nk, 1.0 / nk)), "difference")
        ext = Dr + 2.0
        pa = (er[0] * (R1 + ext), er[1] * (R1 + ext), zc - k * ext)
        pb = (er[0] * (R0 - ext), er[1] * (R0 - ext), zc + k * (R1 - R0 + ext))
        top = FX.ellip_cyl(pa, Dr, Dr / nk, pb, et)
        FX.boolean(top, FX.box_rs(self.deg, R0, R1, -Dr - 1.0, Dr + 1.0, z0, z_hi), "intersection")
        FX.boolean(flank, top, "union")
        rr = self.rr
        if rr > 0.0:
            fp = FX.box_rs(self.deg, R0 - 1.0, R1, -(Dr - rr), Dr - rr, z0 - 1.0, z_hi + 1.0)
            FX.boolean(fp, FX.box_rs(self.deg, R0 - 1.0, R1 - rr, -Dr - 0.01, Dr + 0.01, z0 - 1.0, z_hi + 1.0), "union")
            for sg in (-1.0, 1.0):
                c = FX.rs_xyz(self.deg, R1 - rr, sg * (Dr - rr), 0.0)
                FX.boolean(fp, FX.cyl_z(c[0], c[1], z0 - 1.0, z_hi + 1.0, rr), "union")
            FX.boolean(flank, fp, "intersection")
        return flank


class USlot(Shape):
    """Rear-open U-slot along the ray at deg: |s| <= hw from z_bottom to za + the half circle hw about (s 0, za);
    r ra..rb; a 45-deg lead-in c at the face R_face (a cone around the crown + flank wedges), base style."""
    kind = "u_slot"

    def __init__(self, deg, ra, rb, hw, za, z_bottom, R_face, leadin):
        self.deg, self.ra, self.rb, self.hw, self.za, self.z_bottom = float(deg), float(ra), float(rb), float(hw), float(za), float(z_bottom)
        self.R_face, self.leadin = float(R_face), float(leadin)

    def _w(self, r):
        return self.hw + max(0.0, r - (self.R_face - self.leadin)) if self.leadin > 0 else self.hw

    def member(self, p, eps=0.0):
        r, s = _rs(self.deg, p[0], p[1])
        z = p[2]
        if not (self.ra + eps <= r <= self.rb - eps and z >= self.z_bottom + eps):
            return False
        w = self._w(r)
        if z <= self.za:
            return abs(s) <= w - eps
        return math.hypot(s, z - self.za) <= w - eps

    def bbox(self):
        w = self._w(self.rb)
        pts = [FX.rs_xyz(self.deg, r, s, 0.0) for r in (self.ra, self.rb) for s in (-w, w)]
        return [min(q[0] for q in pts), min(q[1] for q in pts), self.z_bottom,
                max(q[0] for q in pts), max(q[1] for q in pts), self.za + w]

    def build(self):
        er, et = FX.frame(self.deg)
        hw, c, za = self.hw, self.leadin, self.za
        tool = FX.box_rs(self.deg, self.ra, self.rb, -hw, hw, self.z_bottom, za)
        FX.boolean(tool, FX.cyl_axis(FX.rs_xyz(self.deg, self.ra, 0.0, za), FX.rs_xyz(self.deg, self.rb, 0.0, za), hw), "union")
        if c > 0.0:
            r_c = self.R_face - c
            if self.rb <= r_c:
                raise ValueError("USlot: rb %.3f does not reach the lead-in start %.3f" % (self.rb, r_c))
            FX.boolean(tool, FX.cyl_axis(FX.rs_xyz(self.deg, r_c, 0.0, za), FX.rs_xyz(self.deg, self.rb, 0.0, za),
                                         hw, hw + (self.rb - r_c)), "union")
            q2 = 0.5 ** 0.5
            for sg in (-1.0, 1.0):
                lo, hi = sorted((sg * hw, sg * (hw + (self.rb - r_c) + 0.1)))
                w_ = FX.box_rs(self.deg, r_c - 0.01, self.rb, lo, hi, self.z_bottom, za)
                p0 = FX.rs_xyz(self.deg, r_c, sg * hw, za)
                n_ = (q2 * (er[0] - sg * et[0]), q2 * (er[1] - sg * et[1]), 0.0)
                FX.boolean(w_, FX.halfspace(p0, n_), "intersection")
                FX.boolean(tool, w_, "union")
        return tool


class Union(Shape):
    kind = "union"

    def __init__(self, parts):
        self.parts = list(parts)
        if not self.parts:
            raise ValueError("Union: no parts")

    def member(self, p, eps=0.0):
        return any(q.member(p, eps) for q in self.parts)

    def bbox(self):
        bs = [q.bbox() for q in self.parts]
        return [min(b[i] for b in bs) for i in range(3)] + [max(b[i] for b in bs) for i in range(3, 6)]

    def build(self):
        b = self.parts[0].build()
        for q in self.parts[1:]:
            FX.boolean(b, q.build(), "union")
        return b

    def spec(self):
        return {"kind": "union", "parts": [q.spec() for q in self.parts]}


class Rod(Shape):
    """Polyline rod (wires): cylinders + joint spheres."""
    kind = "rod"

    def __init__(self, points, rad):
        self.points, self.rad = [[float(v) for v in q] for q in points], float(rad)

    def member(self, p, eps=0.0):
        r = self.rad - eps
        for a, b in zip(self.points[:-1], self.points[1:]):
            ab = [b[i] - a[i] for i in range(3)]
            L2 = sum(v * v for v in ab)
            u = 0.0 if L2 == 0 else max(0.0, min(1.0, sum((p[i] - a[i]) * ab[i] for i in range(3)) / L2))
            q = [a[i] + u * ab[i] for i in range(3)]
            if math.dist(p, q) <= r:
                return True
        return False

    def bbox(self):
        r = self.rad
        return ([min(q[i] for q in self.points) - r for i in range(3)] + [max(q[i] for q in self.points) + r for i in range(3)])

    def build(self):
        return FX.rod(self.points, self.rad)


class PolyPrism(Shape):
    """A general polygon extruded z0..z1 (the mock D-board plate).  Built by a sketch + extrude in a component
    (icefinder_v0_fx.prism_poly), not by TBM: build() is not available, use build_in(comp, name)."""
    kind = "poly_prism"

    def __init__(self, poly, z):
        self.poly, self.z = [[float(a), float(b)] for a, b in poly], [float(v) for v in z]

    def member(self, p, eps=0.0):
        if not (self.z[0] + eps <= p[2] <= self.z[1] - eps):
            return False
        x, y = p[0], p[1]
        inside = False
        n = len(self.poly)
        j = n - 1
        for i in range(n):
            xi, yi = self.poly[i]
            xj, yj = self.poly[j]
            if (yi > y) != (yj > y) and x < xi + (y - yi) * (xj - xi) / (yj - yi):
                inside = not inside
            j = i
        if not inside or eps <= 0.0:
            return inside
        for i in range(n):
            a, b = self.poly[i], self.poly[(i + 1) % n]
            dx, dy = b[0] - a[0], b[1] - a[1]
            L2 = dx * dx + dy * dy or 1e-12
            u = max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / L2))
            if math.hypot(x - (a[0] + u * dx), y - (a[1] + u * dy)) < eps:
                return False
        return True

    def bbox(self):
        return [min(q[0] for q in self.poly), min(q[1] for q in self.poly), self.z[0],
                max(q[0] for q in self.poly), max(q[1] for q in self.poly), self.z[1]]

    def build(self):
        raise RuntimeError("PolyPrism is built with build_in(comp, name) (sketch + extrude)")

    def build_in(self, comp, name):
        return FX.prism_poly(comp, [tuple(q) for q in self.poly], self.z[0], self.z[1], name)


class HalfCut(Shape):
    """base intersected with the half-space {p : (p - p0) . n >= 0} (n unit, mm frame): 45-deg underside chamfers."""
    kind = "half_cut"

    def __init__(self, base, p0, n):
        self.base, self.p0, self.n = base, [float(v) for v in p0], [float(v) for v in n]

    def member(self, p, eps=0.0):
        return self.base.member(p, eps) and sum((p[i] - self.p0[i]) * self.n[i] for i in range(3)) >= eps

    def bbox(self):
        return self.base.bbox()

    def build(self):
        b = self.base.build()
        FX.boolean(b, FX.halfspace(self.p0, self.n), "intersection")
        return b

    def spec(self):
        return {"kind": "half_cut", "base": self.base.spec(), "p0": self.p0, "n": self.n}


class ConeZ(Shape):
    """Vertical cone frustum: radius r0 at z0 -> r1 at z1 (lead-in chamfers)."""
    kind = "cone_z"

    def __init__(self, xy, r0, r1, z):
        self.xy, self.r0, self.r1, self.z = [float(v) for v in xy], float(r0), float(r1), [float(v) for v in z]

    def member(self, p, eps=0.0):
        if not (self.z[0] + eps <= p[2] <= self.z[1] - eps):
            return False
        u = (p[2] - self.z[0]) / (self.z[1] - self.z[0])
        return math.hypot(p[0] - self.xy[0], p[1] - self.xy[1]) <= self.r0 + u * (self.r1 - self.r0) - eps

    def bbox(self):
        r = max(self.r0, self.r1)
        return [self.xy[0] - r, self.xy[1] - r, self.z[0], self.xy[0] + r, self.xy[1] + r, self.z[1]]

    def build(self):
        return FX.cyl_z(self.xy[0], self.xy[1], self.z[0], self.z[1], self.r0, self.r1)
