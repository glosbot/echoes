"""G2 parts eligibility (SYSTEM_DESIGN 8.1) from a captured, dated snapshot of your parts supplier's data.

The supplier is configuration (`fab_rules/parts_source.json`, provider.py): no supplier is built in.

snapshot(design): read-only HTTP GET of the configured public part-detail endpoint for every SUPPLIER_PN
number in the union of the default build (`02_circuit/build/source_manifest.json`) and every
variant build present (`02_circuit/build/variants/<name>/source_manifest.json`), so variant-only
parts are never unknown; raw responses are stored byte-exact under
`reports/parts_raw/<stamp>/<C>.json` and indexed in `reports/parts_evidence_<stamp>.json`
(url, fetched_at, sha256, extracted fields, `builds` = the builds using that SUPPLIER_PN, "default"
first; top level `builds_covered`). No cart, login, order or write request is ever made.

check(design): offline, default build only (variant-only lines never affect the G2 verdict).
Every BOM line (grouped by SUPPLIER_PN) must have
  - an SUPPLIER_PN number, and the declared `mpn` + `manufacturer` matching the vendor record;
  - a footprint whose package token matches the vendor package, or an explicit, cited
    equivalence in `04_checks/package_equivalence.json`;
  - vendor status assemblable (componentStatus yes, SMT/THT process) and stock >= required
    (qty_per_board x build_qty + attrition max(ceil(0.1 x base), 5));
  - Extended-line count <= policy max (Preferred Extended is not exposed by this endpoint, so
    every non-basic line counts as Extended: conservative).
Policy `04_checks/parts_policy.json` {build_qty, pcba_service, max_extended_lines} is required.
Snapshot age: <= 30 days PASS (research_fresh); > 30 days -> STALE; release freshness (3 days) is G11's.
"""

import datetime
import json
import math
import os
import pathlib
import re
import urllib.request

from . import provider
from .util import dumps_json, load_json, now_iso, pcb_root, sha256_bytes, stamp, to_rel, write_once

# The supplier is configuration (provider.py, fab_rules/parts_source.json): endpoint, JSON shape, part-number format,
# vocabulary. There is no built-in endpoint. A failed fetch is recorded as UNKNOWN for that part, never PASS.
INJECTED_URL = "injected-fetch://part?code=%s"      # label used when the caller supplies its own `fetch` (tests, replays)
RESEARCH_DAYS = 30


def _get(url, timeout=30):
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "pcbsys/0.1 (read-only)",
                                                              "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def extract(raw, cfg=None):
    """The nine fields pcbsys uses from one supplier response, read through part_data.response of the configuration."""
    resp = (cfg or provider.load())["part_data"]["response"]
    d = json.loads(raw.decode("utf-8"))
    ok_field = resp["success"]["field"]
    if not isinstance(d, dict) or d.get(ok_field) != resp["success"]["equals"] or \
            not isinstance(d.get(resp["record"]), dict):
        return {"ok": False, "error": "vendor %s %s" % (ok_field, d.get(ok_field) if isinstance(d, dict) else None)}
    x = d[resp["record"]]
    out = {"ok": True}
    out.update({name: x.get(key) for name, key in resp["fields"].items()})
    return out


def manifest_path(design):
    return pcb_root() / design / "02_circuit" / "build" / "source_manifest.json"


DEFAULT_BUILD = "default"


def build_manifests(design):
    """{build name: source_manifest path}: the default build first, then every
    `02_circuit/build/variants/<name>/source_manifest.json` present (sorted by name)."""
    out = {DEFAULT_BUILD: manifest_path(design)}
    vdir = manifest_path(design).parent / "variants"
    for p in sorted(vdir.glob("*/source_manifest.json")) if vdir.is_dir() else []:
        name = p.parent.name
        if name == DEFAULT_BUILD:
            raise ValueError("variant directory named %r collides with the default build" % name)
        out[name] = p
    return out


def bom_lines(design, manifest=None):
    """Group source-manifest parts by SUPPLIER_PN (None kept per ref). Default build unless `manifest` is given."""
    src = load_json(manifest or manifest_path(design))
    lines = {}
    for ref, p in sorted(src.items()):
        key = p.get("supplier_pn") or "NO_SUPPLIER_PN:%s" % ref
        ln = lines.setdefault(key, {"supplier_pn": p.get("supplier_pn"), "refs": [], "footprints": set(),
                                    "mpn": set(), "manufacturer": set(), "dnp": bool(p.get("dnp"))})
        ln["refs"].append(ref)
        ln["footprints"].add(p.get("footprint"))
        ln["mpn"].add(p.get("mpn"))
        ln["manufacturer"].add(p.get("manufacturer"))
    return lines


def snapshot(design, fetch=None):
    """`fetch` None = HTTP GET of the configured endpoint (ProviderError when none is configured). A caller that
    passes its own `fetch(url) -> (status, bytes)` owns the transport; the URL is then only a label."""
    cfg = provider.load()
    pn_re = re.compile(cfg["supplier_pn_pattern"])
    if fetch is None:
        endpoint, fetch = provider.parts_endpoint(), _get
    else:
        endpoint = os.environ.get(provider.ENDPOINT_ENV) or cfg["part_data"]["endpoint"] or INJECTED_URL
    manifests = build_manifests(design)
    used_by = {}                                   # SUPPLIER_PN -> [build names], default first
    for build, mp in manifests.items():
        for l in bom_lines(design, mp).values():
            c = l["supplier_pn"]
            if c and pn_re.match(c) and build not in used_by.setdefault(c, []):
                used_by[c].append(build)
    codes = sorted(used_by)
    st = stamp()
    rep = pcb_root() / design / "reports"
    raw_dir = rep / "parts_raw" / st
    entries = {}
    for c in codes:
        url = endpoint % c
        at = now_iso()
        try:
            status, raw = fetch(url)
        except Exception as exc:                  # outage/parse => UNKNOWN, never PASS
            entries[c] = {"url": url, "fetched_at": at, "http_status": None, "error": str(exc)[:300],
                          "builds": used_by[c]}
            continue
        p = raw_dir / ("%s.json" % c)
        write_once(p, raw)
        try:
            fields = extract(raw, cfg)
        except ValueError as exc:
            fields = {"ok": False, "error": "unparseable: %s" % exc}
        entries[c] = {"url": url, "fetched_at": at, "http_status": status, "raw": to_rel(p),
                      "raw_sha256": sha256_bytes(raw), "fields": fields, "builds": used_by[c]}
    ev = {"kind": "parts_evidence", "design": design, "stamp": st, "captured_at": now_iso(),
          "source": "parts supplier public part detail (GET only)", "endpoint": endpoint,
          "source_manifest": to_rel(manifest_path(design)), "builds_covered": list(manifests),
          "source_manifests": {b: to_rel(mp) for b, mp in manifests.items()}, "parts": entries}
    out = rep / ("parts_evidence_%s.json" % st)
    write_once(out, dumps_json(ev))
    return out


def latest_evidence(design):
    ev = sorted((pcb_root() / design / "reports").glob("parts_evidence_*.json"))
    return ev[-1] if ev else None


_IMPERIAL = re.compile(r"(?<![0-9])(0201|0402|0603|0805|1206|1210|1812|2010|2512)(?![0-9])")


def package_tokens(s):
    s = (s or "").upper().replace("_", "-")
    toks = set(_IMPERIAL.findall(s))
    for m in re.findall(r"(SOT-?\d+(?:-\d+)?|SOD-?\d+\w*|SOIC-?\d+|TSSOP-?\d+|MSOP-?\d+|QFN-?\d+|DFN-?\d+|"
                        r"WSON-?\d+|SON-?\d+|VSON-?\d+|LGA-?\d+|TO-?\d+\w*|SC-?\d+(?:-\d+)?)", s):
        toks.add(m.replace("-", ""))
    return toks


def package_matches(footprint, vendor_pkg):
    a, b = package_tokens(footprint.split(":")[-1]), package_tokens(vendor_pkg)
    return bool(a and b and (a & b))


def required_qty(qty_per_board, build_qty):
    base = qty_per_board * build_qty
    return base, max(int(math.ceil(0.1 * base)), 5)


def check(design, today=None, evidence=None):
    d = pcb_root() / design
    res = {"lines": [], "fail": [], "blocked": [], "stale": False, "evidence": None}
    if not manifest_path(design).is_file():
        res["blocked"].append("no 02_circuit/build/source_manifest.json")
        return res
    pol_p = d / "04_checks" / "parts_policy.json"
    if not pol_p.is_file():
        res["blocked"].append("no 04_checks/parts_policy.json (build_qty, pcba_service, max_extended_lines)")
        return res
    pol = load_json(pol_p)
    eqv_p = d / "04_checks" / "package_equivalence.json"
    eqv = load_json(eqv_p).get("equivalences", {}) if eqv_p.is_file() else {}
    evp = pathlib.Path(evidence) if evidence else latest_evidence(design)
    if evp is None:
        res["blocked"].append("no parts_evidence snapshot; run `pcbsys parts-snapshot`")
        return res
    ev = load_json(evp)
    cfg = provider.load()
    pn_re = re.compile(cfg["supplier_pn_pattern"])
    vocab = cfg["part_data"]
    res["evidence"] = to_rel(evp)
    cap = datetime.datetime.fromisoformat(ev["captured_at"])
    now = today or datetime.datetime.now().astimezone()
    age = (now - cap).days
    res["evidence_age_days"] = age
    if age > RESEARCH_DAYS:
        res["stale"] = True
    extended = 0
    for key, ln in sorted(bom_lines(design).items()):
        if ln["dnp"]:
            continue
        row = {"line": key, "refs": ln["refs"], "problems": [], "unknown": []}
        res["lines"].append(row)
        c = ln["supplier_pn"]
        if not c or not pn_re.match(c):
            row["problems"].append("missing/invalid SUPPLIER_PN number %r" % c)
            continue
        if len(ln["footprints"]) != 1:
            row["problems"].append("one SUPPLIER_PN line uses several footprints %s" % sorted(map(str, ln["footprints"])))
        e = ev["parts"].get(c)
        if e is None:
            row["unknown"].append("SUPPLIER_PN %s not in snapshot %s" % (c, evp.name))
            continue
        f = e.get("fields") or {}
        if not f.get("ok"):
            row["unknown"].append("vendor record unavailable: %s" % (e.get("error") or f.get("error")))
            continue
        p = d.parent.parent / e["raw"]
        if not p.is_file() or sha256_bytes(p.read_bytes()) != e["raw_sha256"]:
            row["unknown"].append("raw snapshot missing or altered: %s" % e["raw"])
            continue
        for k in ("mpn", "manufacturer"):
            declared = {v for v in ln[k] if v}
            if not declared:
                row["problems"].append("%s not declared in the circuit source" % k)
            elif declared != {f[k]}:
                row["problems"].append("%s %s != vendor %r" % (k, sorted(declared), f[k]))
        fp = next(iter(ln["footprints"])) or ""
        eq = eqv.get(c)
        if package_matches(fp, f["package"]):
            row["package"] = "match %s ~ %s" % (fp.split(":")[-1], f["package"])
        elif eq and eq.get("footprint") == fp.split(":")[-1] and eq.get("source") and eq.get("reason"):
            row["package"] = "declared equivalence (%s)" % eq["source"]
        else:
            row["problems"].append("footprint %s does not match vendor package %r and no cited equivalence"
                                   % (fp, f["package"]))
        if f["status"] not in vocab["assemblable"]["status"] or \
                f["assembly_process"] not in vocab["assemblable"]["assembly_process"]:
            row["problems"].append("not assemblable: status %s process %s" % (f["status"], f["assembly_process"]))
        base, attr = required_qty(len(ln["refs"]), int(pol["build_qty"]))
        row["required"] = base + attr
        row["stock"] = f["stock"]
        if not isinstance(f["stock"], int) or f["stock"] < base + attr:
            row["problems"].append("stock %s < required %d (%d + attrition %d)" % (f["stock"], base + attr, base, attr))
        row["library_type"] = f["library_type"]
        if f["library_type"] not in vocab["basic_library_types"]:
            extended += 1
    res["extended_lines"] = extended
    if extended > int(pol["max_extended_lines"]):
        res["fail"].append("extended lines %d > max_extended_lines %d" % (extended, pol["max_extended_lines"]))
    for r in res["lines"]:
        res["fail"] += ["%s: %s" % (r["line"], p) for p in r["problems"]]
        res["blocked"] += ["%s: %s" % (r["line"], u) for u in r["unknown"]]
    if not res["lines"]:
        res["blocked"].append("BOM is empty")
    return res
