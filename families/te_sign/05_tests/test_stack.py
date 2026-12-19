"""T1 acceptance — te_sign_v3_stack.py layered-wall z-math (pure)."""
import math

import pytest

import te_sign_v3_stack as stack


TOL = 1e-6


def approx(a, b, tol=TOL):
    return abs(a - b) <= tol


# --------------------------------------------------------------------------- #
#  The authoritative default z-table (V3 stack z-math, n=5)
# --------------------------------------------------------------------------- #
def test_wall_z1_default_n5():
    assert approx(stack.wall_z1_mm(5), 114.3)


def test_flush_top_equals_wall_z1_n5():
    assert approx(stack.flush_top_z_mm(5), 114.3)
    assert approx(stack.flush_top_z_mm(5), stack.wall_z1_mm(5))


def test_wall_groove_z0_n5():
    assert approx(stack.wall_groove_z0_mm(5), 95.25)
    # groove z0 == top of layer n-1
    assert approx(stack.wall_groove_z0_mm(5), stack.wall_z1_mm(4))


def test_wall_groove_span_n5():
    z0, z1 = stack.wall_groove_z_span_mm(5)
    assert approx(z0, 95.25)
    assert approx(z1, 114.3)
    assert approx(z1 - z0, stack.WALL_LAYER_THICKNESS_MM)  # depth == one layer


def test_panels_base_span_n5():
    z0, z1 = stack.panel_base_z_span_mm(5)
    assert approx(z0, 95.25)
    assert approx(z1, 114.3)


def test_polycarb_rebate_n5():
    # polycarb top == flush 114.3, bottom == 107.95 (6.35 thick)
    z0, z1 = stack.panel_rebate_z(5)
    assert approx(z1, 114.3)
    assert approx(z0, 107.95)


def test_top_design_span_n5():
    z0 = stack.top_design_v3_z0_mm(5)
    z1 = stack.top_design_z1_mm(n=5)  # 3/4" default
    assert approx(z0, 114.3)
    assert approx(z1, 133.35)


def test_total_depth_n5():
    assert approx(stack.total_depth(5), 133.35)


def test_assert_flush_returns_flush_plane_n5():
    assert approx(stack.assert_flush(5), 114.3)


def test_one_constant_owns_the_stack():
    assert stack.WALL_LAYER_THICKNESS_MM == 19.05
    assert approx(stack.PANEL_BASE_THICKNESS_MM, stack.WALL_LAYER_THICKNESS_MM)


# --------------------------------------------------------------------------- #
#  n-parameterization sweep (1..6)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 6])
def test_wall_z1_scales_with_n(n):
    assert approx(stack.wall_z1_mm(n), 19.05 + n * 19.05)


@pytest.mark.parametrize("n", [2, 3, 4, 5, 6])
def test_groove_is_one_layer_below_top(n):
    assert approx(stack.flush_top_z_mm(n) - stack.wall_groove_z0_mm(n), 19.05)


def test_layer_spans_are_contiguous():
    n = 5
    prev_z1 = stack.WALL_Z0
    for i in range(1, n + 1):
        z0, z1 = stack.wall_layer_z_span_mm(i, n)
        assert approx(z0, prev_z1)
        assert approx(z1 - z0, 19.05)
        prev_z1 = z1
    assert approx(prev_z1, stack.flush_top_z_mm(n))


# --------------------------------------------------------------------------- #
#  Fastener helpers (validation matrix row 1)
# --------------------------------------------------------------------------- #
def test_screw_stack_n5():
    assert approx(stack.screw_stack_mm(5), 114.3)


def test_screw_engagement_n5_default():
    # legacy full-stack path (retired): stack(5)=114.3; a 120.65 mm screw + cb 6.35
    # -> engagement 12.7 (formula-true against the new 19.05 layer stack).
    assert approx(stack.screw_engagement_mm(5, 120.65, 6.35), 12.7)


def test_screw_engagement_n6_negative():
    # n=6 (stack 133.35): a short 95.25 mm screw no longer reaches -> engagement < 0.
    assert stack.screw_engagement_mm(6, 95.25, 6.35) < 0.0


# --------------------------------------------------------------------------- #
#  TWO-TIER fastening — Tier-2 base screw stack + engagement, both tiers' lengths
# --------------------------------------------------------------------------- #
def test_base_screw_stack_n5():
    # back panel + (n-1) seat layers = 19.05 + 4*19.05 = 95.25 (== groove floor)
    assert approx(stack.base_screw_stack_mm(5), 95.25)
    assert approx(stack.base_screw_stack_mm(5), stack.wall_z1_mm(4))


@pytest.mark.parametrize("n", [2, 3, 4, 5, 6])
def test_base_screw_stack_scales_with_n(n):
    assert approx(stack.base_screw_stack_mm(n), 19.05 + (n - 1) * 19.05)


@pytest.mark.parametrize("n", [2, 3, 4, 5, 6])
def test_recommended_lengths_identity(n):
    # 2026-07-17: Tier-1 / F1 = CONSTANT 25.4 (1" BHCS), n-INDEPENDENT (sandwich path);
    # Tier-2 / F2 = base_screw_stack_mm(n)+6.35 = 19.05*n+6.35 (off-the-shelf lengths).
    assert approx(stack.recommended_screw_length_mm(1, n), 25.4)
    assert approx(stack.recommended_screw_length_mm(2, n), 19.05 * n + 6.35)


# --------------------------------------------------------------------------- #
#  F1 v2 SANDWICH stack + engagement (CHUNK 1) — n-INDEPENDENT
# --------------------------------------------------------------------------- #
def test_sandwich_screw_stack_is_base_thickness():
    # the F1 sandwich stack is just the panels_base thickness (19.05), n-INDEPENDENT.
    assert approx(stack.sandwich_screw_stack_mm(), 19.05)
    assert approx(stack.sandwich_screw_stack_mm(), stack.PANEL_BASE_THICKNESS_MM)


def test_sandwich_engagement_default():
    # 1" BHCS (25.4), counterbore 4.0 -> engagement 10.35 (in the [7.62, 12.7] band).
    assert approx(stack.sandwich_screw_engagement_mm(25.4, 4.0), 10.35)


@pytest.mark.parametrize("n", [2, 3, 4, 5, 6])
def test_sandwich_engagement_is_n_independent(n):
    # the sandwich engagement does not take n at all — the same at every layer count.
    # (n is only exercised here to prove independence: the value never changes.)
    assert approx(stack.sandwich_screw_engagement_mm(25.4, 4.0), 10.35)


def test_sandwich_engagement_nonpositive_length_raises():
    with pytest.raises(ValueError):
        stack.sandwich_screw_engagement_mm(0.0, 6.35)


def test_sandwich_engagement_negative_counterbore_raises():
    with pytest.raises(ValueError):
        stack.sandwich_screw_engagement_mm(31.75, -1.0)


def test_recommended_tier1_is_constant_25_4():
    # 1" BHCS (25.4) at every n — the n-independence guarantee.
    for n in (2, 3, 4, 5, 6):
        assert approx(stack.recommended_screw_length_mm(1, n), 25.4)


@pytest.mark.parametrize("n", [2, 3, 4, 5, 6])
def test_engagement_in_bounds_at_stock_lengths(n):
    # At the stock lengths — Tier-1 / F1 = 1" BHCS (n-INDEPENDENT, cb 4.0 -> e1 10.35),
    # Tier-2 / F2 = 19.05*n+6.35 (cb 6.35 -> e2 12.7). Both in [0.6*12.7, 12.7].
    insert_len = 12.7
    cb1, cb2 = 4.0, 6.35
    lo = 0.6 * insert_len
    e1 = stack.sandwich_screw_engagement_mm(
        stack.recommended_screw_length_mm(1, n), cb1)
    e2 = stack.base_screw_engagement_mm(n, stack.recommended_screw_length_mm(2, n), cb2)
    assert approx(e1, 10.35)
    assert approx(e2, 12.7)
    assert lo - 1e-6 <= e1 <= insert_len + 1e-6
    assert lo - 1e-6 <= e2 <= insert_len + 1e-6


def test_base_screw_engagement_n5_default():
    # 4" base screw (101.6), counterbore 6.35 -> engagement 12.7
    assert approx(stack.base_screw_engagement_mm(5, 101.6, 6.35), 12.7)


def test_base_screw_engagement_short_screw_negative():
    # n=6 (base stack 114.3) with a short 95.25 mm base screw no longer reaches -> < 0
    assert stack.base_screw_engagement_mm(6, 95.25, 6.35) < 0.0


def test_recommended_screw_length_bad_tier_raises():
    with pytest.raises(ValueError):
        stack.recommended_screw_length_mm(3, 5)


def test_base_screw_engagement_nonpositive_length_raises():
    with pytest.raises(ValueError):
        stack.base_screw_engagement_mm(5, 0.0, 6.35)


def test_base_screw_stack_out_of_range_raises():
    with pytest.raises(ValueError):
        stack.base_screw_stack_mm(7)


# --------------------------------------------------------------------------- #
#  Each validator raises on its breach (P0 loud validation)
# --------------------------------------------------------------------------- #
def test_wall_layer_count_out_of_range_raises():
    with pytest.raises(ValueError):
        stack.wall_z1_mm(0)
    with pytest.raises(ValueError):
        stack.wall_z1_mm(7)


def test_wall_layer_count_non_int_raises():
    with pytest.raises(ValueError):
        stack.wall_z1_mm(2.5)


def test_wall_groove_needs_two_layers():
    with pytest.raises(ValueError):
        stack.wall_groove_z0_mm(1)


def test_wall_layer_index_out_of_range_raises():
    with pytest.raises(ValueError):
        stack.wall_layer_z_span_mm(6, 5)
    with pytest.raises(ValueError):
        stack.wall_layer_z_span_mm(0, 5)


def test_panel_rebate_poly_ge_base_raises():
    # rebate depth must be strictly < base thickness
    with pytest.raises(ValueError):
        stack.panel_rebate_z(5, poly_thickness_mm=30.0, base_thickness_mm=25.4)


def test_panel_rebate_nonpositive_poly_raises():
    with pytest.raises(ValueError):
        stack.panel_rebate_z(5, poly_thickness_mm=0.0)


def test_panel_base_nonpositive_raises():
    with pytest.raises(ValueError):
        stack.panel_base_z_span_mm(5, base_thickness_mm=0.0)


def test_top_design_thickness_out_of_range_raises():
    with pytest.raises(ValueError):
        stack.top_design_thickness_mm(10.0)   # below 3/4" (19.05)
    with pytest.raises(ValueError):
        stack.top_design_thickness_mm(50.0)   # above 1.5"


def test_screw_engagement_nonpositive_length_raises():
    with pytest.raises(ValueError):
        stack.screw_engagement_mm(5, 0.0, 6.35)


def test_screw_engagement_negative_counterbore_raises():
    with pytest.raises(ValueError):
        stack.screw_engagement_mm(5, 152.4, -1.0)


# --------------------------------------------------------------------------- #
#  Retired fixed constants fail LOUD at access (no silent stale plane)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", [
    "FLUSH_TOP_Z_MM", "OUTER_WALL_Z1_MM", "OUTER_WALL_HEIGHT_MM",
    "WALL_GROOVE_DEPTH_MM", "WALL_GROOVE_Z0_MM", "WALL_GROOVE_Z1_MM",
    "PANEL_BASE_Z0_MM", "PANEL_BASE_Z1_MM", "PANEL_POLY_Z0_MM",
    "PANEL_POLY_Z1_MM", "TOP_DESIGN_Z0_MM", "TOP_DESIGN_Z1_MM",
    "TOTAL_DEPTH_MM", "FRONT_PANEL_Z0_MM",
])
def test_retired_constant_raises(name):
    with pytest.raises(AttributeError):
        getattr(stack, name)
