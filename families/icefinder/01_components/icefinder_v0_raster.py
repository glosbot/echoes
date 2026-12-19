"""IceFinder_v0 - raster helpers for the packing study (numpy, imported lazily by the plan).

Only used for (a) free-area budgets and (b) the deterministic greedy packing of small parts.
Grid step 0.1 mm; a cell is 'bad' if a part courtyard may not cover it.
"""
import math

import numpy as np


def poly_signed_dist(px, py, poly):
    """Vectorised signed distance from points (px, py arrays) to a polygon: > 0 outside, < 0 inside."""
    P = np.asarray(poly, dtype=float)
    n = len(P)
    d = np.full(np.shape(px), np.inf)
    inside = np.zeros(np.shape(px), dtype=bool)
    for k in range(n):
        ax, ay = P[k]
        bx, by = P[(k + 1) % n]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy or 1e-12
        u = np.clip(((px - ax) * dx + (py - ay) * dy) / L2, 0.0, 1.0)
        d = np.minimum(d, np.hypot(px - (ax + u * dx), py - (ay + u * dy)))
        if ay != by:
            cond = (ay > py) != (by > py)
            xc = ax + (py - ay) * (bx - ax) / (by - ay)
            inside ^= cond & (px < xc)
    return np.where(inside, -d, d)


def prism_dist(pts, poly, z0, z1):
    """Distance from 3-D points (N x 3 array) to a prism (XY polygon x [z0, z1]); <= 0 means inside / touching."""
    pts = np.asarray(pts, dtype=float)
    sd = poly_signed_dist(pts[:, 0], pts[:, 1], poly)
    dz = np.maximum(np.maximum(z0 - pts[:, 2], pts[:, 2] - z1), 0.0)
    dxy = np.maximum(sd, 0.0)
    out = np.hypot(dxy, dz)
    inside = (sd < 0) & (pts[:, 2] >= z0) & (pts[:, 2] <= z1)
    pen = np.minimum(np.minimum(-sd, pts[:, 2] - z0), z1 - pts[:, 2])
    return np.where(inside, -pen, out)


class Raster:
    def __init__(self, x0, y0, x1, y1, step=0.1):
        self.step = step
        self.x0, self.y0 = x0, y0
        self.nx = int(math.ceil((x1 - x0) / step))
        self.ny = int(math.ceil((y1 - y0) / step))
        xs = x0 + (np.arange(self.nx) + 0.5) * step
        ys = y0 + (np.arange(self.ny) + 0.5) * step
        self.X, self.Y = np.meshgrid(xs, ys)

    def poly_mask(self, poly):
        xs = [q[0] for q in poly]
        ys = [q[1] for q in poly]
        i0 = max(0, int((min(xs) - self.x0) / self.step) - 1)
        i1 = min(self.nx, int((max(xs) - self.x0) / self.step) + 2)
        j0 = max(0, int((min(ys) - self.y0) / self.step) - 1)
        j1 = min(self.ny, int((max(ys) - self.y0) / self.step) + 2)
        m = np.zeros((self.ny, self.nx), dtype=bool)
        if i1 <= i0 or j1 <= j0:
            return m
        X = self.X[j0:j1, i0:i1]
        Y = self.Y[j0:j1, i0:i1]
        inside = np.zeros(X.shape, dtype=bool)
        n = len(poly)
        for k in range(n):
            xa, ya = poly[k]
            xb, yb = poly[(k + 1) % n]
            if ya == yb:
                continue
            cond = (ya > Y) != (yb > Y)
            xc = xa + (Y - ya) * (xb - xa) / (yb - ya)
            inside ^= cond & (X < xc)
        m[j0:j1, i0:i1] = inside
        return m

    def dilate(self, mask, r):
        k = int(round(r / self.step))
        if k <= 0:
            return mask.copy()
        out = mask.copy()
        for dj in range(-k, k + 1):
            for di in range(-k, k + 1):
                if di * di + dj * dj > k * k or (di == 0 and dj == 0):
                    continue
                sh = np.zeros_like(mask)
                ys = slice(max(0, dj), mask.shape[0] + min(0, dj))
                yd = slice(max(0, -dj), mask.shape[0] + min(0, -dj))
                xs = slice(max(0, di), mask.shape[1] + min(0, di))
                xd = slice(max(0, -di), mask.shape[1] + min(0, -di))
                sh[ys, xs] = mask[yd, xd]
                out |= sh
        return out

    def erode(self, mask, r):
        return ~self.dilate(~mask, r)

    def area(self, mask):
        return float(mask.sum()) * self.step * self.step

    # ---- placement of rotated rectangles with summed-area tables -------------------------------
    def feasible_centres(self, bad, L, W, angle_deg, cx0=-17.0, cy0=10.0, half=26.0):
        """All centres (x, y) where an L x W rectangle at angle_deg covers no bad cell."""
        s = self.step
        a = math.radians(angle_deg)
        ca, sa = math.cos(a), math.sin(a)
        n = int(2 * half / s)
        u = (np.arange(n) + 0.5) * s - half
        U, V = np.meshgrid(u, u)
        X = cx0 + U * ca - V * sa
        Y = cy0 + U * sa + V * ca
        ix = np.floor((X - self.x0) / s).astype(int)
        iy = np.floor((Y - self.y0) / s).astype(int)
        valid = (ix >= 0) & (ix < self.nx) & (iy >= 0) & (iy < self.ny)
        B = np.ones(U.shape, dtype=np.int32)
        B[valid] = bad[iy[valid], ix[valid]].astype(np.int32)
        S = np.zeros((n + 1, n + 1), dtype=np.int64)
        S[1:, 1:] = B.cumsum(0).cumsum(1)
        kl = int(math.ceil(L / s)) + 1
        kw = int(math.ceil(W / s)) + 1
        if kl >= n or kw >= n:
            return []
        tot = S[kw:, kl:] - S[:-kw, kl:] - S[kw:, :-kl] + S[:-kw, :-kl]
        jj, ii = np.nonzero(tot == 0)
        uc = (ii + kl / 2.0) * s - half
        vc = (jj + kw / 2.0) * s - half
        xc = cx0 + uc * ca - vc * sa
        yc = cy0 + uc * sa + vc * ca
        return list(zip(xc.tolist(), yc.tolist()))
