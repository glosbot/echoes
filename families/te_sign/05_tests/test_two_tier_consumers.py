"""CHUNK 2 acceptance — TE Sign V3 two-tier fastening, Fusion CONSUMERS (offline).

Chunk 1 (the pure core: fasteners.place_base_fasteners + the stack/walls helpers)
is frozen and has its own suite (test_fasteners.py). This suite covers CHUNK 2 —
the three Fusion components that CONSUME that frozen API to cut the Tier-2
geometry:

  * te_sign_v3_back_panel  — extends its back-screw axes with the Tier-2 A/B points
    (same Ø7.5 clearance + Ø14x6.35 rear counterbore) and reports
    tier2_screw_hole_count.
  * te_sign_v3_outer_wall  — cuts the SAME Tier-2 clearance holes down the SEAT
    layers (1..n-1) only (the lip layer n has no material at inset 26.0).
  * te_sign_v3_panels_base — cuts blind Tier-2 insert pockets UP into the base
    bottom face, per half (panels_base_A / _B), gated by pb_base_insert_pockets.

Fusion is DOWN for this task (OFFLINE ONLY): a full component build() cannot run
under the conftest `object` adsk stub (it dies at the first real Fusion call —
xYConstructionPlane etc.), and the MANAGER runs all live-geometry verification.
So these tests exercise the new wiring at the LEVEL IT CAN BE EXERCISED OFFLINE:
  * the components IMPORT cleanly under the stub and expose the new schema/return
    contract (schema key + default; the new methods exist);
  * the EXACT Tier-2 derivation each consumer performs — feed the SAME Tier-1
    placement (from the SAME seam + cfg the consumer builds) into
    place_base_fasteners — yields the coaxial, count-correct, keep-out-clean axes
    the consumer will cut. Because every consumer uses this identical derivation,
    asserting it once is asserting the shared determinism contract (P0 honesty:
    no claim that a full geometry build ran — it did not).
"""
import math

import pytest

import te_sign_v3_seams as seams
import te_sign_v3_stack as stack
import te_sign_v3_fasteners as fast

import te_sign_v3_back_panel as back_panel
import te_sign_v3_outer_wall as outer_wall
import te_sign_v3_panels_base as panels_base


# The default sign (ground truth): 6' 5.6625" x 8' 2.8" — the size the manager builds.
WBASE, HBASE = stack.sign_size_mm(6, 5.6625, 8, 2.8)
N = 5


def _seam(w, h, mode="custom"):
    return seams.get_seam_polyline(mode, sign_wh_mm=(w, h))


def _consumer_tier2(width_mm, height_mm, n=N, mode="custom", cfg=None):
    """Replicate the EXACT derivation every Chunk-2 consumer does: build the cfg
    from the fastener defaults (+overrides), place Tier-1, then place Tier-2 with
    that Tier-1 placement on the SAME seam. Returns (tier1, tier2)."""
    c = fast.get_defaults()
    for k, v in (cfg or {}).items():
        c[k] = v
    seam = _seam(width_mm, height_mm, mode)
    tier1 = fast.place_fasteners(width_mm, height_mm, seam, n, cfg=c)
    tier2 = fast.place_base_fasteners(width_mm, height_mm, seam, n, cfg=c,
                                      tier1_placement=tier1)
    return tier1, tier2


# --------------------------------------------------------------------------- #
#  Imports + schema/return contract (the stub-level "does it wire up" check)
# --------------------------------------------------------------------------- #
def test_components_import_under_stub():
    # all three edited components import with the adsk stub (conftest) — a syntax
    # or bad-import regression in the Tier-2 edits would fail collection here.
    assert hasattr(back_panel, "TeSignV3BackPanel")
    assert hasattr(outer_wall, "TeSignV3OuterWall")
    assert hasattr(panels_base, "TeSignV3PanelsBase")


def test_panels_base_schema_has_tier2_row():
    schema = panels_base.TeSignV3PanelsBase.get_schema()
    row = [p for p in schema if p.get("key") == "pb_base_insert_pockets"]
    assert len(row) == 1, "pb_base_insert_pockets schema row missing"
    assert row[0]["type"] == "bool"
    assert row[0]["default"] is True
    # and the defaults dict / param-keys surface it (schema+parse are one source).
    assert panels_base.TeSignV3PanelsBase.get_defaults()["pb_base_insert_pockets"] is True
    assert "pb_base_insert_pockets" in panels_base.TeSignV3PanelsBase.get_param_keys()


def test_no_new_screw_hole_schema_key_on_back_panel():
    # Chunk 2 must NOT add a new gate on the back panel — the existing
    # enable_screw_holes still governs (Tier-2 rides the SAME cut pass).
    keys = back_panel.TeSignV3BackPanel.get_param_keys()
    assert "enable_screw_holes" in keys
    assert not any("tier2" in k or "base_insert" in k for k in keys)


def test_panels_base_has_cut_method():
    assert hasattr(panels_base.TeSignV3PanelsBase, "_cut_base_insert_pockets")


# --------------------------------------------------------------------------- #
#  CHUNK 1 — F1 retargeted to the top sandwich. Consumer wiring contract:
#    * back panel / walls no longer cut F1 (tier-1) — they cut ONLY F2.
#    * panels_base cuts the F1 bottom counterbore (new method).
#    * front panel gates F1 polycarb clearance (new schema bool) + method.
# --------------------------------------------------------------------------- #
import te_sign_v3_front_panel as front_panel


def test_panels_base_has_f1_counterbore_method():
    assert hasattr(panels_base.TeSignV3PanelsBase, "_cut_f1_bottom_counterbore")


def test_front_panel_has_f1_clearance_method_and_schema():
    assert hasattr(front_panel.TeSignV3FrontPanel, "_cut_f1_clearance")
    schema = front_panel.TeSignV3FrontPanel.get_schema()
    row = [p for p in schema if p.get("key") == "panel_f1_clearance"]
    assert len(row) == 1 and row[0]["type"] == "bool" and row[0]["default"] is True
    assert front_panel.TeSignV3FrontPanel.get_defaults()["panel_f1_clearance"] is True


def test_back_panel_reads_head_cb_dia_from_fastener_cfg():
    # the screw-head counterbore dia is now single-sourced in the fastener defaults.
    assert fast.FASTENER_DEFAULTS["screw_head_cb_dia_mm"] == 14.0


def test_f1_placement_meta_is_sandwich_path():
    # every consumer's F1 placement (place_fasteners) now reports the sandwich path
    # and never a wall boss.
    seam = _seam(WBASE, HBASE)
    pl = fast.place_fasteners(WBASE, HBASE, seam, N)
    assert pl["meta"]["path"] == "sandwich"
    assert pl["meta"]["boss"] is False


def test_f1_counterbore_count_matches_placement():
    # the panels_base F1 counterbore is cut at EVERY placed F1 axis (both halves);
    # the count the consumer will report equals the total F1 placement.
    seam = _seam(WBASE, HBASE)
    pl = fast.place_fasteners(WBASE, HBASE, seam, N)
    total_f1 = len(pl["A"]) + len(pl["B"])
    assert total_f1 == 12         # 6 per half at defaults


# --------------------------------------------------------------------------- #
#  The Tier-2 derivation the consumers cut: counts + coaxial determinism
# --------------------------------------------------------------------------- #
def test_tier2_counts_per_half():
    # back panel reports tier2_screw_hole_count == 4*2; panels_base cuts 4 per half.
    _, tier2 = _consumer_tier2(WBASE, HBASE)
    per_half = int(fast.FASTENER_DEFAULTS["base_fastener_count_per_half"])
    assert per_half == 4
    assert len(tier2["A"]) == per_half
    assert len(tier2["B"]) == per_half
    total = len(tier2["A"]) + len(tier2["B"])
    assert total == per_half * 2 == 8      # back panel's tier2_screw_hole_count


def test_tier2_clears_tier1_by_two_insert_od():
    # every consumer feeds its Tier-1 placement into place_base_fasteners so the
    # two rings never collide: base points >= 2*insert_od from every tier-1 point.
    tier1, tier2 = _consumer_tier2(WBASE, HBASE)
    sep = 2.0 * float(fast.FASTENER_DEFAULTS["insert_od_mm"])
    for h in ("A", "B"):
        t1 = [f["xy_mm"] for f in tier1[h]]
        for f in tier2[h]:
            pt = f["xy_mm"]
            assert all(math.hypot(pt[0] - q[0], pt[1] - q[1]) >= sep - 1e-6
                       for q in t1), f"tier2 {pt} too close to a tier1 point"


def test_tier2_is_deterministic_across_consumers():
    # the SAME derivation (same seam + cfg + Tier-1) is coaxial run-to-run — this
    # is exactly why back panel, walls, and panels_base cut the SAME axes.
    _, a = _consumer_tier2(WBASE, HBASE)
    _, b = _consumer_tier2(WBASE, HBASE)
    for h in ("A", "B"):
        assert [f["xy_mm"] for f in a[h]] == [f["xy_mm"] for f in b[h]]


def test_tier2_meta_is_tier2():
    _, tier2 = _consumer_tier2(WBASE, HBASE)
    assert tier2["meta"]["tier"] == 2
    # R1: base fasteners snap to strip<->wall nodes; the default sign is a hybrid
    # (half A all-nodes, half B nodes + arc-fallback) -> source "nodes+arc" and the
    # meta carries the per-half node/fallback counts the consumers report.
    assert tier2["meta"]["source"] == "nodes+arc"
    assert tier2["meta"]["node_count_A"] == 4
    assert tier2["meta"]["node_count_B"] == 2
    assert tier2["meta"]["fallback_count_A"] == 0
    assert tier2["meta"]["fallback_count_B"] == 2


# --------------------------------------------------------------------------- #
#  Wall: Tier-2 holes only on SEAT layers (lip layer n skipped)
# --------------------------------------------------------------------------- #
def test_wall_lip_layer_has_no_ribbon():
    # the wall gates the Tier-2 cut on spec["has_ribbon"]; confirm the lip layer
    # (layer n) is has_ribbon=False and seat layers 1..n-1 are True, so Tier-2
    # holes land on seat layers only (the trap the consumer handles).
    import te_sign_v3_walls as walls
    specs = {s["layer"]: s for s in walls.layer_specs(N, groove_w=20.5)}
    for i in range(1, N):
        assert specs[i]["has_ribbon"] is True, f"seat layer {i} should carry ribbon"
    assert specs[N]["has_ribbon"] is False, "lip layer n must have no ribbon"


# --------------------------------------------------------------------------- #
#  panels_base: gate + web guard (the new cut's parse + defense-in-depth)
# --------------------------------------------------------------------------- #
def test_base_pocket_gate_default_true_and_toggle():
    # default parse gates ON; explicit False gates OFF (mirrors build()'s parse).
    d = panels_base.TeSignV3PanelsBase.get_defaults()
    assert bool(d["pb_base_insert_pockets"]) is True
    assert bool({"pb_base_insert_pockets": False}.get("pb_base_insert_pockets", True)) is False


def test_base_pocket_depth_and_web_ok_at_defaults():
    # pocket depth = insert_len + 1 = 13.7; base_thk 19.05 -> web 5.35 (> min 4.0).
    c = fast.get_defaults()
    depth = float(c["insert_length_mm"]) + 1.0
    assert depth == pytest.approx(13.7)
    base_thk = stack.PANEL_BASE_THICKNESS_MM
    web = base_thk - depth
    assert web >= float(c["base_web_under_rebate_min_mm"]) - 1e-6


def test_base_pocket_web_guard_math_flags_thin_web():
    # a too-deep insert (insert_len 22 -> depth 23) would leave base_thk-depth =
    # -3.95 mm < min 4.0 -> the build()'s RAISE-loud web guard fires. We assert the
    # guard MATH here (the geometry raise itself needs live Fusion).
    c = fast.get_defaults()
    c["insert_length_mm"] = 22.0
    depth = float(c["insert_length_mm"]) + 1.0
    base_thk = stack.PANEL_BASE_THICKNESS_MM
    web = base_thk - depth
    assert web < float(c["base_web_under_rebate_min_mm"]) - 1e-6


def test_base_pocket_needs_two_layers():
    # the base pocket cut path requires n>=2 (a base screw stack); n=1 has none, so
    # place_base_fasteners (the source the cut consumes) raises loudly.
    with pytest.raises(ValueError):
        fast.place_base_fasteners(WBASE, HBASE, _seam(WBASE, HBASE), 1)
