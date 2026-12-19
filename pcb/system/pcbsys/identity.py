"""limits.identity arithmetic (schema 2.1 `input_id` payload, V7)."""

from .util import sha256_canonical, tree_sha256

INPUT_ID_KEYS = ("artifact_kind", "cad_run_id", "family_git_commit", "family_tree_dirty",
                 "source_snapshot", "param_overrides_sha256", "modules_tree_sha256",
                 "exporter_sha256", "schema_sha256", "pcb_side_inputs_sha256",
                 "describes_sha256", "transforms_sha256")


def input_id_payload(doc):
    ident = doc["identity"]
    exporter = ident.get("exporter")
    return {
        "artifact_kind": doc["artifact_kind"],
        "cad_run_id": ident["cad_run_id"],
        "family_git_commit": ident["family_git_commit"],
        "family_tree_dirty": ident["family_tree_dirty"],
        "source_snapshot": ident.get("source_snapshot"),
        "param_overrides_sha256": ident["param_overrides_sha256"],
        "modules_tree_sha256": ident["modules_tree_sha256"],
        "exporter_sha256": exporter["sha256"] if isinstance(exporter, dict) else None,
        "schema_sha256": ident["schema_sha256"],
        "pcb_side_inputs_sha256": ident["pcb_side_inputs_sha256"],
        "describes_sha256": ident["describes_sha256"],
        "transforms_sha256": ident["transforms_sha256"],
    }


def expected_identity(doc):
    """Recompute every derived identity field from the document itself."""
    ident = doc["identity"]
    exp = {
        "param_overrides_sha256": sha256_canonical(ident["param_overrides"]),
        "modules_tree_sha256": tree_sha256((m["path"], m["sha256"]) for m in ident["modules"]),
        "describes_sha256": sha256_canonical(doc["describes"]),
        "transforms_sha256": sha256_canonical(doc["transforms"]),
    }
    merged = dict(doc, identity=dict(ident, **exp))
    exp["input_id"] = sha256_canonical(input_id_payload(merged))
    exp["limits_id"] = "%s_%s" % (ident["cad_run_id"], exp["input_id"][:12])
    return exp


def reidentify(doc, schema_sha256):
    """Return a copy of `doc` with schema hash and all derived identity fields recomputed."""
    doc = dict(doc)
    doc["identity"] = dict(doc["identity"], schema_sha256=schema_sha256)
    doc["identity"].update(expected_identity(doc))
    return doc
