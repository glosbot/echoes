"""G3 ERC rule policy: which project rule-severity changes a schematic may carry (CONVENTIONS 3a G3).

KiCad ERC only reports what the project's `.kicad_pro` `erc.rule_severities` leave enabled, so a rule set to
`ignore` (or an error downgraded to a warning) silently narrows the check. G3 therefore compares every entry with
KiCad's own default and FAILs any weakening that is not on the ALLOWLIST below, each with a written reason.
Changing the allowlist changes this checker file, which stales every G3 record (it is a declared checker input).

KICAD9_DEFAULTS: the `erc.rule_severities` KiCad 9.0.8 (commit b09c98053a) writes for a new project, captured
from the KiCad-saved `CapabilityDemoPCB/results/20250922_194716/work/release/demo.kicad_pro` (43 rules).

The pin-conflict matrix (`erc.pin_map`, round-2 G3b) narrows ERC the same way: a 12 x 12 matrix of 0 OK / 1 warning /
2 error for every pair of electrical pin types. KICAD9_PIN_MAP is KiCad's default, captured from the same KiCad-saved
project; an absent `pin_map` means that default. Any entry below it, a malformed matrix, or any other key in the
project's `erc` section than KNOWN_ERC_KEYS is a violation (no allowlist: G3 accepts no lowered pin conflict).
"""

RANK = {"ignore": 0, "warning": 1, "error": 2}

KICAD9_DEFAULTS = {
    "bus_definition_conflict": "error", "bus_entry_needed": "error", "bus_to_bus_conflict": "error",
    "bus_to_net_conflict": "error", "different_unit_footprint": "error", "different_unit_net": "error",
    "duplicate_reference": "error", "duplicate_sheet_names": "error", "endpoint_off_grid": "warning",
    "extra_units": "error", "footprint_filter": "ignore", "footprint_link_issues": "warning",
    "four_way_junction": "ignore", "global_label_dangling": "warning", "hier_label_mismatch": "error",
    "label_dangling": "error", "label_multiple_wires": "warning", "lib_symbol_issues": "warning",
    "lib_symbol_mismatch": "warning", "missing_bidi_pin": "warning", "missing_input_pin": "warning",
    "missing_power_pin": "error", "missing_unit": "warning", "multiple_net_names": "warning",
    "net_not_bus_member": "warning", "no_connect_connected": "warning", "no_connect_dangling": "warning",
    "pin_not_connected": "error", "pin_not_driven": "error", "pin_to_pin": "warning",
    "power_pin_not_driven": "error", "same_local_global_label": "warning", "similar_label_and_power": "warning",
    "similar_labels": "warning", "similar_power": "warning", "simulation_model_issue": "ignore",
    "single_global_label": "ignore", "unannotated": "error", "unconnected_wire_endpoint": "warning",
    "undefined_netclass": "error", "unit_value_mismatch": "error", "unresolved_variable": "error",
    "wire_dangling": "error",
}

PIN_TYPES = ("input", "output", "bidirectional", "tri_state", "passive", "free", "unspecified", "power_in",
             "power_out", "open_collector", "open_emitter", "no_connect")
KICAD9_PIN_MAP = [
    [0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 2],
    [0, 2, 0, 1, 0, 0, 1, 0, 2, 2, 2, 2],
    [0, 0, 0, 0, 0, 0, 1, 0, 1, 0, 1, 2],
    [0, 1, 0, 0, 0, 0, 1, 1, 2, 1, 1, 2],
    [0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 2],
    [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2],
    [1, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 2],
    [0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 2],
    [0, 2, 1, 2, 0, 0, 1, 0, 2, 2, 2, 2],
    [0, 2, 0, 1, 0, 0, 1, 0, 2, 0, 0, 2],
    [0, 2, 1, 1, 0, 0, 1, 0, 2, 0, 0, 2],
    [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
]
PIN_LEVEL = {0: "ok", 1: "warning", 2: "error"}
KNOWN_ERC_KEYS = ("erc_exclusions", "meta", "pin_map", "rule_severities")
ABSENT = object()

# rule -> (the one severity it may be lowered to, written reason). Nothing else may be ignored or downgraded.
ALLOWLIST = {
    "global_label_dangling": (
        "ignore",
        "pcbsys.sch_hier gives every sheet-local net ONE global label so that each KiCad net name equals the SKiDL "
        "source name (a local label in a sub-sheet would become /<sheet>/NET); KiCad reports every such single-use "
        "label as dangling. G3's pin-for-pin proof (source manifest == SKiDL netlist == KiCad schematic netlist, "
        "pcbsys.connectivity) replaces this check: a mistyped or dangling label changes a pin's net name and fails "
        "that proof."),
}
for _rule, (_sev, _why) in ALLOWLIST.items():
    assert _sev in RANK and len(_why.strip()) > 40, "allowlist entry %s needs a severity and a written reason" % _rule


def evaluate_pin_map(pin_map=ABSENT):
    """Violations of a project's erc.pin_map against KICAD9_PIN_MAP (absent = KiCad's default = no violation)."""
    if pin_map is ABSENT:
        return []
    n = len(PIN_TYPES)
    if not (isinstance(pin_map, list) and len(pin_map) == n and all(isinstance(r, list) and len(r) == n for r in pin_map)):
        return ["pin_map is not a %d x %d matrix (KiCad's pin-conflict table): %r" % (n, n, str(pin_map)[:80])]
    out = []
    for i, row in enumerate(pin_map):
        for j, v in enumerate(row):
            if isinstance(v, bool) or v not in PIN_LEVEL:
                out.append("pin_map[%s][%s] = %r is not 0/1/2" % (PIN_TYPES[i], PIN_TYPES[j], v))
            elif v < KICAD9_PIN_MAP[i][j]:
                out.append("pin_map %s-%s lowered to %s (KiCad default %s)" % (PIN_TYPES[i], PIN_TYPES[j], PIN_LEVEL[v],
                                                                              PIN_LEVEL[KICAD9_PIN_MAP[i][j]]))
    return out


def evaluate(rule_severities, pin_map=ABSENT, erc_keys=()):
    """{"violations": [...], "allowlisted": {rule: reason}, "default_ignored": [...]} for a project's `erc` section.
    A violation = a rule lowered below KiCad's default (an unknown rule counts as default `error`) or an unknown
    severity string, unless the ALLOWLIST names exactly that rule and severity; any pin_map entry below KiCad's
    default matrix or a malformed pin_map (evaluate_pin_map); any `erc` key outside KNOWN_ERC_KEYS."""
    viol, allowed = [], {}
    viol += ["project erc key %r is not one pcbsys knows (it could change what ERC reports)" % k
             for k in sorted(erc_keys) if k not in KNOWN_ERC_KEYS]
    viol += evaluate_pin_map(pin_map)
    for rule, sev in sorted((rule_severities or {}).items()):
        if sev not in RANK:
            viol.append("%s: unknown severity %r" % (rule, sev))
            continue
        default = KICAD9_DEFAULTS.get(rule, "error")
        if RANK[sev] >= RANK[default]:
            continue
        allow = ALLOWLIST.get(rule)
        if allow and allow[0] == sev:
            allowed[rule] = allow[1]
            continue
        viol.append("%s set to %r (KiCad default %r)%s" % (rule, sev, default,
                                                            "" if rule in KICAD9_DEFAULTS else " [not a KiCad 9 rule]"))
    return {"violations": viol, "allowlisted": allowed,
            "default_ignored": sorted(r for r, s in KICAD9_DEFAULTS.items() if s == "ignore"
                                      and (rule_severities or {}).get(r, s) == "ignore")}
