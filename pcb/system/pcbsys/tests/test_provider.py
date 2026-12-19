"""Fab / parts-supplier neutrality (provider.py, fab_rules/parts_source.json): no built-in endpoint, an actionable
error when none is configured, the supplier's JSON shape and part-number format read from configuration. Offline."""

import json
import re

import pytest

from pcbsys import cli, parts, provider
from pcbsys.util import SYS_REL, atomic_write_json, load_json

from conftest import SYSTEM

D = "TestBoard"
MANIFEST = {"R1": {"value": "10k", "footprint": "Resistor_SMD:R_0603_1608Metric", "supplier_pn": "ACME-10K-0603",
                   "mpn": "RC0603-10K", "manufacturer": "Example Resistors", "pins": {"1": "A", "2": "B"}}}


def cfg_path(sandbox):
    return sandbox / SYS_REL / "fab_rules/parts_source.json"


def edit(sandbox, fn):
    cfg = load_json(cfg_path(sandbox))
    fn(cfg)
    atomic_write_json(cfg_path(sandbox), cfg)


def test_shipped_config_names_no_endpoint_and_no_importer():
    cfg = json.loads((SYSTEM / "fab_rules/parts_source.json").read_text(encoding="utf-8"))
    assert cfg["part_data"]["endpoint"] is None and cfg["library_importer"]["id_argument"] is None
    assert re.compile(cfg["supplier_pn_pattern"]).match("ANY-TOKEN_1")


def test_missing_endpoint_is_actionable(sandbox, monkeypatch):
    monkeypatch.delenv(provider.ENDPOINT_ENV, raising=False)
    with pytest.raises(provider.ProviderError) as e:
        provider.parts_endpoint()
    msg = str(e.value)
    for needle in ("parts_source.json", "part_data.endpoint", provider.ENDPOINT_ENV, provider.DOC, "G2 stays BLOCKED"):
        assert needle in msg


def test_snapshot_without_endpoint_writes_nothing(sandbox, monkeypatch):
    monkeypatch.delenv(provider.ENDPOINT_ENV, raising=False)
    d = sandbox / "pcb" / D
    atomic_write_json(d / "02_circuit/build/source_manifest.json", MANIFEST)
    with pytest.raises(provider.ProviderError):
        parts.snapshot(D)
    assert not list((d / "reports").glob("parts_evidence_*.json")) if (d / "reports").is_dir() else True


def test_cli_parts_snapshot_exit_2_with_explanation(sandbox, monkeypatch, capsys):
    monkeypatch.delenv(provider.ENDPOINT_ENV, raising=False)
    atomic_write_json(sandbox / "pcb" / D / "02_circuit/build/source_manifest.json", MANIFEST)
    assert cli.main(["parts-snapshot", "--design", D]) == 2
    assert "PARTS SNAPSHOT NOT TAKEN" in capsys.readouterr().err


def test_env_overrides_config_and_needs_one_placeholder(sandbox, monkeypatch):
    edit(sandbox, lambda c: c["part_data"].update(endpoint="https://a.example.invalid/p?c=%s"))
    assert provider.parts_endpoint() == "https://a.example.invalid/p?c=%s"
    monkeypatch.setenv(provider.ENDPOINT_ENV, "https://b.example.invalid/q/%s")
    assert provider.parts_endpoint() == "https://b.example.invalid/q/%s"
    monkeypatch.setenv(provider.ENDPOINT_ENV, "https://b.example.invalid/q")
    with pytest.raises(provider.ProviderError):
        provider.parts_endpoint()


def test_other_supplier_json_shape_and_number_format(sandbox, monkeypatch):
    """A supplier with different field names, vocabulary and part-number format works by configuration alone."""
    monkeypatch.delenv(provider.ENDPOINT_ENV, raising=False)

    def other(c):
        c["supplier_pn_pattern"] = "^ACME-[A-Z0-9-]+$"
        c["part_data"]["response"] = {"success": {"field": "ok", "equals": True}, "record": "part", "fields": {
            "supplier_pn": "sku", "mpn": "mpn", "manufacturer": "maker", "package": "pkg", "library_type": "tier",
            "stock": "qty", "status": "placeable", "assembly_process": "process", "datasheet": "pdf"}}
        c["part_data"]["assemblable"] = {"status": [True], "assembly_process": ["reflow"]}
        c["part_data"]["basic_library_types"] = ["standard"]
    edit(sandbox, other)
    d = sandbox / "pcb" / D
    atomic_write_json(d / "02_circuit/build/source_manifest.json", MANIFEST)
    atomic_write_json(d / "04_checks/parts_policy.json", {"build_qty": 5, "pcba_service": "any",
                                                         "max_extended_lines": 0})
    seen = []

    def fetch(url):
        seen.append(url)
        return 200, json.dumps({"ok": True, "part": {
            "sku": "ACME-10K-0603", "mpn": "RC0603-10K", "maker": "Example Resistors", "pkg": "0603",
            "tier": "standard", "qty": 100000, "placeable": True, "process": "reflow", "pdf": None}}).encode()
    ev = load_json(parts.snapshot(D, fetch=fetch))
    assert seen and seen[0].endswith("ACME-10K-0603")
    assert ev["parts"]["ACME-10K-0603"]["fields"]["mpn"] == "RC0603-10K"
    res = parts.check(D)
    assert not res["fail"] and not res["blocked"], res
    assert res["extended_lines"] == 0 and res["lines"][0]["required"] == 10
    edit(sandbox, lambda c: c.update(supplier_pn_pattern="^C[0-9]+$"))       # a format the BOM does not match
    assert any("SUPPLIER_PN" in f for f in parts.check(D)["fail"])


def test_importer_unconfigured_is_actionable(sandbox):
    with pytest.raises(provider.ProviderError) as e:
        provider.importer_id_argument()
    assert "library_importer.id_argument" in str(e.value) and provider.DOC in str(e.value)


def test_incomplete_config_refused(sandbox):
    edit(sandbox, lambda c: c["part_data"]["response"]["fields"].pop("mpn"))
    with pytest.raises(provider.ProviderError):
        provider.load()
    cfg_path(sandbox).unlink()
    with pytest.raises(provider.ProviderError):
        provider.load()


def test_no_vendor_catalogue_numbers_in_shipped_examples():
    """The demo boards and the rotations table carry EXAMPLE supplier numbers only."""
    pcb = SYSTEM.parent
    for rel in ("TestBoard1LedPCB/src/circuit.py", "TestBoard1LedPCB/src/review.py", "TestBoard1LedPCB/lib/fetch_lib.py",
                "CapabilityDemoPCB/src/circuit.py", "system/fab_rules/rotations.json"):
        text = (pcb / rel).read_text(encoding="utf-8")
        assert not re.findall(r'"C[0-9]{4,9}"', text), rel
    for e in json.loads((pcb / "system/fab_rules/rotations.json").read_text(encoding="utf-8"))["entries"]:
        assert e["supplier_pn"].startswith("EXAMPLE-") and e["status"] == "NOT_VERIFIED"
