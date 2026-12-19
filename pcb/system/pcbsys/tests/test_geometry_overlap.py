"""limits_contract.polygons_overlap: interiors overlap, touching does not (pure geometry, no files)."""

import pytest

import math

from pcbsys.limits_contract import dist_to_boundary, max_dist_to_boundary, polygons_overlap


def sq(x, y, s=1.0):
    return [(x, y), (x + s, y), (x + s, y + s), (x, y + s)]


CASES = [
    ("identical", sq(0, 0), sq(0, 0), True),
    ("identical, other winding and start vertex", sq(0, 0), [(1, 1), (1, 0), (0, 0), (0, 1)], True),
    ("plus sign: edges cross, no vertex inside the other", [(-2, -0.5), (2, -0.5), (2, 0.5), (-2, 0.5)],
     [(-0.5, -2), (0.5, -2), (0.5, 2), (-0.5, 2)], True),
    ("partial overlap", sq(0, 0), sq(0.5, 0.5), True),
    ("contained", sq(0, 0, 4), sq(1, 1), True),
    ("contained, sharing one edge", sq(0, 0, 4), sq(0, 1), True),
    ("same width, half overlapping (collinear edges, no proper crossing)", sq(0, 0), [(0.5, 0), (1.5, 0), (1.5, 1),
                                                                                    (0.5, 1)], True),
    ("crossing through vertices only (square and its diamond)", sq(-1, -1, 2), [(1, 0), (0, 1), (-1, 0), (0, -1)], True),
    ("touching along a whole edge", sq(0, 0), sq(1, 0), False),
    ("touching along part of an edge", sq(0, 0), sq(1, 0.5), False),
    ("touching at one corner", sq(0, 0), sq(1, 1), False),
    ("disjoint", sq(0, 0), sq(3, 3), False),
    ("vertex of one on an edge of the other, outside", sq(0, 0), [(1, 0.5), (2, 0), (2, 1)], False),
    ("L-shape notch holds the square without overlap", [(0, 0), (3, 0), (3, 1), (1, 1), (1, 3), (0, 3)], sq(1, 1), False),
    ("L-shape overlapped inside its arm", [(0, 0), (3, 0), (3, 1), (1, 1), (1, 3), (0, 3)], sq(0, 0), True),
]


@pytest.mark.parametrize("name,a,b,want", CASES, ids=[c[0] for c in CASES])
def test_polygons_overlap(name, a, b, want):
    assert polygons_overlap(a, b) is want
    assert polygons_overlap(b, a) is want                       # symmetric
    assert polygons_overlap(list(reversed(a)), b) is want       # winding does not matter


def test_max_dist_to_boundary_equals_the_plain_maximum():
    """The pruned search returns exactly what the brute-force maximum returns (two offset 90-gons, a square)."""
    ring = [(10 * math.cos(2 * math.pi * i / 90), 10 * math.sin(2 * math.pi * i / 90)) for i in range(90)]
    other = [(0.3 + 10.02 * math.cos(2 * math.pi * i / 77), 9.9 * math.sin(2 * math.pi * i / 77)) for i in range(77)]
    for pts, poly in ((ring, other), (other, ring), (sq(-3, -3, 6), ring), (ring, sq(-3, -3, 6))):
        assert max_dist_to_boundary(pts, poly) == max(dist_to_boundary(p, poly) for p in pts)
