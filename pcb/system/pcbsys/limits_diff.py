"""Semantic diff of two limits files (SYSTEM_DESIGN 4.7): identity changes + per-section deltas."""

import json

IDENTITY_KEYS = ("limits_id", "cad_run_id", "family_git_commit", "family_tree_dirty",
                 "param_overrides_sha256", "modules_tree_sha256", "schema_sha256",
                 "pcb_side_inputs_sha256", "input_id", "describes_sha256", "transforms_sha256")
SECTIONS = ("describes", "frames", "transforms", "manufacturer_facts", "pcb_choices",
            "proposed_cad_changes")


def _flatten(obj, prefix=""):
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(_flatten(v, "%s.%s" % (prefix, k) if prefix else k))
    elif isinstance(obj, list) and obj and all(isinstance(i, dict) and ("id" in i or "role" in i or "name" in i)
                                                for i in obj):
        for i in obj:
            key = i.get("id") or i.get("role") or i.get("name")
            out.update(_flatten(i, "%s[%s]" % (prefix, key)))
    else:
        out[prefix] = obj
    return out


def _cmp(a, b):
    fa, fb = _flatten(a), _flatten(b)
    added = sorted(set(fb) - set(fa))
    removed = sorted(set(fa) - set(fb))
    changed = []
    for k in sorted(set(fa) & set(fb)):
        if fa[k] != fb[k]:
            row = {"key": k, "old": fa[k], "new": fb[k]}
            if isinstance(fa[k], (int, float)) and isinstance(fb[k], (int, float)) \
                    and not isinstance(fa[k], bool):
                row["delta"] = round(fb[k] - fa[k], 6)
            if isinstance(fa[k], list) and len(json.dumps(fa[k])) > 200:
                row = {"key": k, "old": "<%d items>" % len(fa[k]), "new": "<%d items>" % len(fb[k])}
            changed.append(row)
    return {"added": added, "removed": removed, "changed": changed}


def diff(old, new):
    oi, ni = old["identity"], new["identity"]
    ident = {k: {"old": oi.get(k), "new": ni.get(k)} for k in IDENTITY_KEYS if oi.get(k) != ni.get(k)}
    om = {m["path"]: m["sha256"] for m in oi["modules"]}
    nm = {m["path"]: m["sha256"] for m in ni["modules"]}
    modules = {"added": sorted(set(nm) - set(om)), "removed": sorted(set(om) - set(nm)),
               "changed": sorted(p for p in set(om) & set(nm) if om[p] != nm[p])}
    sections = {"cad_constraints": _cmp(old["cad_constraints"], new["cad_constraints"])}
    for s in SECTIONS:
        sections[s] = _cmp(old.get(s), new.get(s))
    changed = bool(ident) or any(v["added"] or v["removed"] or v["changed"] for v in sections.values())
    return {"kind": "limits_diff", "old_limits_id": oi["limits_id"], "new_limits_id": ni["limits_id"],
            "old_cad_run_id": oi["cad_run_id"], "new_cad_run_id": ni["cad_run_id"],
            "changed": changed, "identity": ident, "modules": modules, "sections": sections}


def summary(d):
    parts = []
    if d["old_cad_run_id"] != d["new_cad_run_id"]:
        parts.append("RUN_ID %s -> %s" % (d["old_cad_run_id"], d["new_cad_run_id"]))
    if d["modules"]["changed"] or d["modules"]["added"] or d["modules"]["removed"]:
        parts.append("modules %s" % {k: len(v) for k, v in d["modules"].items()})
    for s, v in d["sections"].items():
        n = len(v["added"]) + len(v["removed"]) + len(v["changed"])
        if n:
            parts.append("%s: %d changes" % (s, n))
    return "; ".join(parts) or "no semantic change"
