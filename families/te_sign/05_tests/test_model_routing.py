"""O1/O2 acceptance — model-level param routing (PURE, offline under the adsk stub).

Guards these gaps:

  #1/#3/#3b — the global wall_layer_count (n) and the cross-layer params
  (dowel_spacing_mm, pb_poly_thickness_mm) reach EVERY layer that needs them.
  Before the fix the model filtered each layer's params by that class's own
  schema keys, so n (declared only in outer_wall's schema) never reached
  back_panel/panels_base/top_design/front_panel/latch_guides — they silently
  built at the default n=5 and VERIFY still passed.

  #2 — the fastener/stack cross-validator (validate_fastener_configs) is now
  called LOUD, pre-geometry: an invalid combo (e.g. a 6" screw with n=6, which
  can't reach the insert) RAISES instead of building a bad fixture.

These tests exercise the PURE seams the model exposes for exactly this reason:
  * te_sign_v3_model.compute_layer_params(...)  — the value-only injection map
    (no Fusion bodies), and te_sign_v3_model.STACK_DEPENDENT_LAYERS.
  * a small helper mirroring build_artifact's pre-geometry validation overlay
    so the raise/pass behavior is testable without a live Fusion build.

conftest.py wires the adsk stub + 01_components + driver/ops onto sys.path at
collection time. The MODEL lives in 02_models, which conftest does NOT wire, so
this module adds 02_models itself (idempotent) before importing the model.
"""
import os
import sys

import pytest

# --- Wire 02_models (conftest only wires 01_components + driver/ops) --------
_HERE = os.path.dirname(os.path.abspath(__file__))
_MODELS_DIR = os.path.normpath(os.path.join(_HERE, "..", "02_models"))
if _MODELS_DIR not in sys.path:
    sys.path.insert(0, _MODELS_DIR)

import te_sign_v3_model as model            # noqa: E402  (path wired above)
import te_sign_v3_stack as stack            # noqa: E402
import te_sign_v3_fasteners as fasteners    # noqa: E402
import te_sign_v3_seams as seams            # noqa: E402
import te_sign_v3_back_panel as back_panel  # noqa: E402
import te_sign_v3_ribs as ribs              # noqa: E402
import te_sign_v3_outer_wall as outer_wall  # noqa: E402
import te_sign_v3_panels_base as panels_base  # noqa: E402
import te_sign_v3_front_panel as front_panel  # noqa: E402
import te_sign_v3_top_design as top_design  # noqa: E402
import te_sign_v3_latch_guides as latch_guides  # noqa: E402


# Component class per layer id (matches build_artifact's layer_specs).
_CLS_BY_LAYER = {
    "back_panel": back_panel.TeSignV3BackPanel,
    "ribs": ribs.TeSignV3Ribs,
    "outer_wall": outer_wall.TeSignV3OuterWall,
    "panels_base": panels_base.TeSignV3PanelsBase,
    "front_panel": front_panel.TeSignV3FrontPanel,
    "top_design": top_design.TeSignV3TopDesign,
    "latch_guides": latch_guides.TeSignV3LatchGuides,
}


# Default GT size the model resolves (te_sign_v3_stack.sign_size_mm defaults).
_GT_WH_MM = stack.sign_size_mm(6, 5.6625, 8, 2.8)


def _validate_like_build_artifact(p):
    """Mirror build_artifact's O1 n-resolution + O2 pre-geometry fastener
    validation on a flat params dict `p`, WITHOUT a live Fusion build. Mirrors the
    TWO-TIER (chunk 3) model behavior: the base (Tier-2) screw length TRACKS n
    (recommended_screw_length_mm(2, n)) unless overridden; BOTH tier placements are
    computed pre-geometry; validate_tier2=True so rows 12/13 fire and row 14 (tier
    separation) is enforced. Uses the SAME generic overlay (copy defaults, overlay
    any key present in the flat params). Raises exactly as the model would; returns
    (n, cfg, validate_return) on success."""
    n = stack._validate_wall_layer_count(
        p.get("wall_layer_count", stack.WALL_LAYER_COUNT_DEFAULT))
    cfg = fasteners.get_defaults()
    for k in list(cfg.keys()):
        if k in p:
            cfg[k] = p[k]
    # base screw length tracks n unless the user explicitly overrode it.
    if "base_screw_length_mm" not in p:
        cfg["base_screw_length_mm"] = stack.recommended_screw_length_mm(2, n)
    w, h = _GT_WH_MM
    seam = seams.get_seam_polyline(str(p.get("seam_mode", "custom")),
                                   sign_wh_mm=(w, h))
    t1 = fasteners.place_fasteners(w, h, seam, n, cfg=cfg)
    t2 = fasteners.place_base_fasteners(w, h, seam, n, cfg=cfg,
                                        tier1_placement=t1)
    ret = fasteners.validate_fastener_configs(
        cfg, n, wood_cost_usd=None, width_mm=w, height_mm=h, seam=seam,
        placement=t1, base_placement=t2, validate_tier2=True)
    return n, cfg, ret


# --------------------------------------------------------------------------- #
#  (a) wall_layer_count reaches every stack-dependent layer                    #
# --------------------------------------------------------------------------- #
def test_stack_dependent_layers_constant_is_the_expected_set():
    # The routing test reads CODE, not comments: the constant must name exactly
    # the six layers whose geometry depends on n.
    assert model.STACK_DEPENDENT_LAYERS == frozenset({
        "back_panel", "panels_base", "top_design",
        "front_panel", "latch_guides", "outer_wall",
    })


@pytest.mark.parametrize("layer_id", sorted(model.STACK_DEPENDENT_LAYERS))
def test_n_injected_into_every_stack_dependent_layer(layer_id):
    # A non-default n MUST reach each stack-dependent layer's resolved params
    # (this is the gap #1/#3 fix: the schema filter would otherwise drop it).
    n = 4
    lp = model.compute_layer_params(layer_id, _CLS_BY_LAYER[layer_id],
                                    {"wall_layer_count": n}, n)
    assert lp.get("wall_layer_count") == n


def test_n_not_injected_into_non_stack_layer():
    # ribs is NOT stack-dependent — it must NOT receive wall_layer_count
    # (guards the constant from silently swelling to include everything).
    lp = model.compute_layer_params("ribs", _CLS_BY_LAYER["ribs"],
                                    {"wall_layer_count": 3}, 3)
    assert "wall_layer_count" not in lp


# --------------------------------------------------------------------------- #
#  (b) pb_poly_thickness_mm -> front_panel                                      #
#  (dowel_spacing_mm was RETIRED — dowels are now <=3 per cut piece, so there   #
#   is no spacing knob to route; see test_dowels for the cap.)                  #
# --------------------------------------------------------------------------- #
def test_pb_poly_thickness_reaches_front_panel_default():
    # front_panel's schema does NOT declare pb_poly_thickness_mm; it reads it via
    # kwargs.get. Inject it so the panel rebate depth matches the holder.
    lp = model.compute_layer_params("front_panel", _CLS_BY_LAYER["front_panel"],
                                    {}, 5)
    expected = panels_base.TeSignV3PanelsBase.get_defaults()["pb_poly_thickness_mm"]
    assert lp["pb_poly_thickness_mm"] == pytest.approx(float(expected))


def test_pb_poly_thickness_reaches_front_panel_override():
    lp = model.compute_layer_params("front_panel", _CLS_BY_LAYER["front_panel"],
                                    {"pb_poly_thickness_mm": 5.0}, 5)
    assert lp["pb_poly_thickness_mm"] == pytest.approx(5.0)


@pytest.mark.parametrize("layer_id", sorted(model._FASTENER_CONSUMING_LAYERS))
def test_tier2_keys_injected_into_every_fastener_consuming_layer(layer_id):
    # Two-tier chunk 3: every fastener-consuming layer must resolve the IDENTICAL
    # Tier-2 cfg (coaxial base holes can't drift under a UI override). The shared
    # Tier-2 keys + the n-tracked base screw length are injected in compute_layer_params.
    n = 4
    lp = model.compute_layer_params(layer_id, _CLS_BY_LAYER[layer_id],
                                    {"wall_layer_count": n}, n)
    fdefs = fasteners.get_defaults()
    for k in model._TIER2_SHARED_KEYS:
        assert lp[k] == fdefs[k], f"{layer_id} missing shared Tier-2 key {k}"
    # base screw length tracks n = recommended(2, n).
    assert lp["base_screw_length_mm"] == pytest.approx(
        stack.recommended_screw_length_mm(2, n))


def test_tier2_base_screw_length_override_respected_in_layer_params():
    # An explicit base_screw_length_mm override reaches the consumer unchanged.
    # (101.6 is now the n=5 DEFAULT, so it can't prove the override path; 98.425
    # is a legal non-default length: e2 = 98.425+6.35-95.25 = 9.525 in [7.62,12.7].)
    lp = model.compute_layer_params(
        "outer_wall", _CLS_BY_LAYER["outer_wall"],
        {"wall_layer_count": 5, "base_screw_length_mm": 98.425}, 5)
    assert lp["base_screw_length_mm"] == pytest.approx(98.425)


def test_tier2_keys_not_injected_into_non_fastener_layer():
    # top_design is stack-dependent but NOT a fastener consumer — it must not get
    # the Tier-2 base keys.
    lp = model.compute_layer_params("top_design", _CLS_BY_LAYER["top_design"],
                                    {"wall_layer_count": 5}, 5)
    for k in model._TIER2_SHARED_KEYS:
        assert k not in lp
    assert "base_screw_length_mm" not in lp


def test_seam_mode_injected_only_into_split_layers():
    for lid in ("back_panel", "panels_base", "top_design", "outer_wall"):
        lp = model.compute_layer_params(lid, _CLS_BY_LAYER[lid],
                                        {"seam_mode": "vertical"}, 5)
        assert lp.get("seam_mode") == "vertical"
    # latch_guides / ribs / front_panel are NOT seam-split layers.
    lp = model.compute_layer_params("latch_guides", _CLS_BY_LAYER["latch_guides"],
                                    {"seam_mode": "vertical"}, 5)
    assert "seam_mode" not in lp


# --------------------------------------------------------------------------- #
#  (c) pre-geometry fastener validation raises for a bad combo, passes at n=5   #
# --------------------------------------------------------------------------- #
def test_pre_geometry_validation_passes_at_n6_after_sandwich_fix():
    # The F1 (Tier-1) screw is n-INDEPENDENT — it fastens ONLY the top sandwich
    # (19.05 mm stack), so the default 1" BHCS engages 10.35 mm at n=6 too. With
    # the base screw tracking n (4-3/4" for Tier-2 via the helper), the
    # pre-geometry validation PASSES at n=6 (the retired full-stack path raised
    # here on the old row-1 breach; the sandwich path removes that per-n failure).
    got_n, cfg, ret = _validate_like_build_artifact({"wall_layer_count": 6})
    assert got_n == 6
    assert abs(ret["engagement_mm"] - 10.35) < 1e-6     # F1 sandwich engagement
    assert abs(ret["base_engagement_mm"] - 12.7) < 1e-6  # F2 (tracked base screw)


@pytest.mark.parametrize("n", [2, 3, 4, 5])
def test_pre_geometry_validation_passes_n2_through_n5_with_tracked_base_len(n):
    # Two-tier chunk 3: with the base screw length TRACKING n
    # (recommended_screw_length_mm(2, n) = 19.05*n+6.35) and validate_tier2=True,
    # the O2 validation passes for every n in 2..5. The Tier-1 screw is the
    # n-INDEPENDENT 1" BHCS (the recommended length is the same 25.4 at every n;
    # supplying it explicitly at n<5 keeps the intent readable).
    p = {"wall_layer_count": n}
    if n != stack.WALL_LAYER_COUNT_DEFAULT:
        p["screw_length_mm"] = stack.recommended_screw_length_mm(1, n)
    got_n, cfg, ret = _validate_like_build_artifact(p)
    assert got_n == n
    # the base screw length the model injects IS recommended(2, n) = 19.05*n+6.35.
    assert cfg["base_screw_length_mm"] == pytest.approx(
        stack.recommended_screw_length_mm(2, n))
    # rows 12/13 are ENFORCED (not deferred) and report the base engagement = 12.7.
    assert "deferred" not in ret["row12"]
    assert "deferred" not in ret["row13"]
    assert ret["base_engagement_mm"] == pytest.approx(12.7, abs=1e-6)
    # row 14 (tier1<->tier2 separation) is re-asserted, not deferred.
    assert "re-asserted" in ret["row14"]


def test_pre_geometry_validation_passes_for_defaults_at_n5():
    # Defaults (n=5, 1" BHCS Tier-1 screw / 4" SHCS Tier-2 base screw) are valid.
    n, cfg, ret = _validate_like_build_artifact({})
    assert n == stack.WALL_LAYER_COUNT_DEFAULT == 5
    # n=5 -> Tier-2 base screw is the off-the-shelf 4" (101.6 mm).
    assert cfg["base_screw_length_mm"] == pytest.approx(101.6)
    assert cfg["base_screw_length_mm"] == pytest.approx(
        stack.recommended_screw_length_mm(2, 5))


def test_model_injects_recommended_base_screw_length_matches_core():
    # The n-tracked base screw length the model injects is exactly the FROZEN core
    # helper's value at each n (19.05*n+6.35), not a hand-rolled constant. (Supply
    # the recommended Tier-1 length so the O2 validation passes at n<5.)
    for n in (2, 3, 4, 5):
        p = {"wall_layer_count": n}
        if n != stack.WALL_LAYER_COUNT_DEFAULT:
            p["screw_length_mm"] = stack.recommended_screw_length_mm(1, n)
        _, cfg, _ = _validate_like_build_artifact(p)
        assert cfg["base_screw_length_mm"] == pytest.approx(19.05 * n + 6.35)


def test_explicit_base_screw_length_override_is_respected():
    # A user override of base_screw_length_mm is NOT clobbered by the n-tracked
    # default (the model injects recommended(2, n) UNLESS base_screw_length_mm is
    # explicitly in p). 101.6 (4") is now the n=5 DEFAULT, so use a legal
    # NON-default: e2 must land in [7.62, 12.7] -> length in [96.52, 101.6];
    # 98.425 gives e2 = 98.425+6.35-95.25 = 9.525.
    _, cfg, _ = _validate_like_build_artifact(
        {"wall_layer_count": 5, "base_screw_length_mm": 98.425})
    assert cfg["base_screw_length_mm"] == pytest.approx(98.425)


def test_pre_geometry_overlay_is_generic():
    # A flat param that also exists in the fastener config (pb_poly_thickness_mm)
    # must flow through the generic overlay into the validated cfg. Push it above
    # the panels_base thickness so row (poly < base) fires -> ValueError.
    base_thk = stack.PANEL_BASE_THICKNESS_MM
    with pytest.raises(ValueError):
        _validate_like_build_artifact({"pb_poly_thickness_mm": base_thk + 5.0})
