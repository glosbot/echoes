"""DRC rule-severity policy of a board project (G4 / G5): what a `.kicad_pro` may carry (CONVENTIONS 3a G4, G5).

KiCad DRC reports only what the project's `board.design_settings.rule_severities` leave enabled, and
`board.design_settings.drc_exclusions` hides individual violations. Either silently narrows G4 / G5 the way the ERC
project section narrows G3 (erc_policy.py), so the same rule applies: every entry must be at least KiCad's own
default, no exclusion is accepted, and a rule name KiCad 9 does not know is a violation (it cannot be ranked).
There is no allowlist. Changing this file changes the pcbsys package, which stales every gate.

KICAD9_DRC_DEFAULTS: the `board.design_settings.rule_severities` KiCad 9.0.8 (commit b09c98053a) writes for a new
board project, captured from the pcbnew-saved `CapabilityDemoPCB/results/20250923_121337/work/release/demo.kicad_pro`
(61 rules). A missing `.kicad_pro` means these defaults.
"""

import json
import pathlib

RANK = {"ignore": 0, "warning": 1, "error": 2}

KICAD9_DRC_DEFAULTS = {
    "annular_width": "error", "clearance": "error", "connection_width": "warning", "copper_edge_clearance": "error",
    "copper_sliver": "warning", "courtyards_overlap": "error", "creepage": "error",
    "diff_pair_gap_out_of_range": "error", "diff_pair_uncoupled_length_too_long": "error",
    "drill_out_of_range": "error", "duplicate_footprints": "warning", "extra_footprint": "warning",
    "footprint": "error", "footprint_filters_mismatch": "ignore", "footprint_symbol_mismatch": "warning",
    "footprint_type_mismatch": "ignore", "hole_clearance": "error", "hole_to_hole": "warning",
    "holes_co_located": "warning", "invalid_outline": "error", "isolated_copper": "warning",
    "item_on_disabled_layer": "error", "items_not_allowed": "error", "length_out_of_range": "error",
    "lib_footprint_issues": "warning", "lib_footprint_mismatch": "warning", "malformed_courtyard": "error",
    "microvia_drill_out_of_range": "error", "mirrored_text_on_front_layer": "warning", "missing_courtyard": "ignore",
    "missing_footprint": "warning", "net_conflict": "warning", "nonmirrored_text_on_back_layer": "warning",
    "npth_inside_courtyard": "ignore", "padstack": "warning", "pth_inside_courtyard": "ignore",
    "shorting_items": "error", "silk_edge_clearance": "warning", "silk_over_copper": "warning",
    "silk_overlap": "warning", "skew_out_of_range": "error", "solder_mask_bridge": "error",
    "starved_thermal": "error", "text_height": "warning", "text_on_edge_cuts": "error", "text_thickness": "warning",
    "through_hole_pad_without_hole": "error", "too_many_vias": "error", "track_angle": "error",
    "track_dangling": "warning", "track_segment_length": "error", "track_width": "error",
    "tracks_crossing": "error", "unconnected_items": "error", "unresolved_variable": "error",
    "via_dangling": "warning", "zones_intersect": "error",
}


def evaluate(pro_path):
    """{"project", "violations": [...], "raised": {rule: sev}, "exclusions": n}. No project file = KiCad defaults
    (no violation). An unreadable project, a malformed section, a severity below the default, an unknown rule
    name or any exclusion is a violation."""
    p = pathlib.Path(pro_path) if pro_path else None
    out = {"project": p.name if p else None, "violations": [], "raised": {}, "exclusions": 0}
    if p is None or not p.is_file():
        out["note"] = "no .kicad_pro next to the board: KiCad 9 default severities apply"
        return out
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        out["violations"].append("unreadable project file: %s" % exc)
        return out
    ds = ((doc.get("board") or {}) if isinstance(doc, dict) else {}).get("design_settings") or {}
    if not isinstance(ds, dict):
        out["violations"].append("board.design_settings is not an object")
        return out
    sev = ds.get("rule_severities") or {}
    exc_ = ds.get("drc_exclusions") or []
    if not isinstance(sev, dict):
        out["violations"].append("rule_severities is not an object")
        sev = {}
    if not isinstance(exc_, list):
        out["violations"].append("drc_exclusions is not a list")
        exc_ = []
    for rule, level in sorted(sev.items()):
        if level not in RANK:
            out["violations"].append("%s: unknown severity %r" % (rule, level))
        elif rule not in KICAD9_DRC_DEFAULTS:
            out["violations"].append("%s: rule unknown to KiCad 9.0.8 (cannot be ranked against a default)" % rule)
        elif RANK[level] < RANK[KICAD9_DRC_DEFAULTS[rule]]:
            out["violations"].append("%s lowered to %s (KiCad default %s)" % (rule, level, KICAD9_DRC_DEFAULTS[rule]))
        elif RANK[level] > RANK[KICAD9_DRC_DEFAULTS[rule]]:
            out["raised"][rule] = level
    out["exclusions"] = len(exc_)
    if exc_:
        out["violations"].append("%d DRC exclusion(s): G4/G5 accept none (first: %s)" % (len(exc_), str(exc_[0])[:120]))
    return out
