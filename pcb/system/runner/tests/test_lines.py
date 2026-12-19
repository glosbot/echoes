"""lines.py (the circuit line catalogue, pcbrun stage 75_lines) on the FixtureBoard fixture: its stand-in circuit.py
writes a real small KiCad netlist (R1 R2 U1 U2 TP1 on VIN V3 SIG GND) and 08_review_gate/lines.json is bound to it.
Every negative case mutates one thing of that valid catalogue. pcbsys venv pytest; no KiCad, no real design."""
import copy
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

RUNNER = pathlib.Path(__file__).resolve().parents[1]
if str(RUNNER) not in sys.path:
    sys.path.insert(0, str(RUNNER))

import lines as L  # noqa: E402

FIX = RUNNER / "tests" / "fixtures" / "pcbrun" / "FixtureBoard"


@pytest.fixture(scope="module")
def board(tmp_path_factory):
    """A sandbox repo holding FixtureBoard with its default build netlist generated (as pcbrun stage 10 does)."""
    repo = tmp_path_factory.mktemp("lines") / "repo"
    ddir = repo / "pcb" / "FixtureBoard"
    shutil.copytree(FIX, ddir)
    cp = subprocess.run([sys.executable, "-B", str(ddir / "02_circuit" / "src" / "circuit.py")], capture_output=True,
                        text=True, timeout=120)
    assert cp.returncode == 0 and "CIRCUIT_OK" in cp.stdout, cp.stderr
    net = ddir / "02_circuit" / "build" / "FixtureBoard.net"
    doc = json.loads((ddir / "08_review_gate" / "lines.json").read_text(encoding="utf-8"))
    return {"repo": repo, "ddir": ddir, "net": net, "doc": doc}


def run(board, tmp_path, mutate=None, doc=None):
    d = copy.deepcopy(board["doc"] if doc is None else doc)
    if mutate:
        mutate(d)
    p = tmp_path / "lines.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    return L.check(board["net"], p, design="FixtureBoard")


def line(d, lid):
    return next(ln for ln in d["lines"] if ln["id"] == lid)


def errs(res):
    return res["errors"] + [e for v in res["lines"].values() for e in v["errors"]]


def failed(res, needle):
    assert res["status"] == "FAIL"
    hit = [e for e in errs(res) if needle in e]
    assert hit, (needle, errs(res))
    return hit


# ------------------------------------------------------------------------------------------------ positive
def test_fixture_catalogue_passes_and_is_bound(board, tmp_path):
    res = run(board, tmp_path)
    assert res["status"] == "PASS", errs(res)
    assert board["doc"]["netlist"]["sha256"] == L.netlist_sha256(board["net"]) == L.sha256_file(board["net"])
    c = res["counts"]
    assert (c["lines"], c["parts_covered"], c["parts_total"], c["nets_covered"], c["nets_total"]) == (3, 5, 5, 4, 4)
    assert res["uncovered_parts"] == [] and res["uncovered_nets"] == [] and res["stale"] is False
    assert res["reason"] == "0 parts / 0 nets without an explained line"
    assert L.marker(res).startswith("LINES_PASS {")
    nl = L.parse_netlist(board["net"])
    assert nl["components"]["TP1"]["test_point"] and nl["components"]["U2"]["pins"] == {"1": "VIN", "2": "V3",
                                                                                          "3": "GND"}


def test_series_pass_through_and_taps(board, tmp_path):
    """VIN -> U2 (pin 1 in, pin 2 out) -> V3 is one line; TP1 / R1 hang on it as taps; a ground line is one net."""
    res = run(board, tmp_path)
    assert res["lines"]["P01"]["errors"] == [] and res["lines"]["G01"]["errors"] == []
    ch = L.chain(line(board["doc"], "P01"), L.parse_netlist(board["net"]))
    assert [(x["t"], x.get("ref") or x.get("name")) for x in ch] == [
        ("net", "VIN"), ("part", "U2"), ("net", "V3"), ("part", "U1")]
    assert [p["pin"] for p in ch[1]["pins"]] == ["1", "2"]
    assert [t["ref"] for t in ch[0]["taps"]] == ["TP1"] and [t["ref"] for t in ch[2]["taps"]] == ["R1"]


# ------------------------------------------------------------------------------------------------ negative
def test_hop_pin_not_on_the_net(board, tmp_path):
    res = run(board, tmp_path, lambda d: line(d, "P01")["path"].__setitem__(2, "U2.3"))    # U2.3 is GND, not V3
    failed(res, "hop U2.3 -> V3: that pin is on GND")
    assert res["bad_hops"] == [{"line": "P01", "pin": "U2.3", "net": "V3", "pin_is_on": "GND"}]


def test_same_ref_pass_through_across_nets_not_both_on_the_part(board, tmp_path):
    """R1 sits between V3 and SIG: V3 -> R1.1 -> R1.2 -> GND claims a pass-through onto a net R1 is not on."""
    def mut(d):
        d["lines"].append({"id": "S02", "group": "mcu", "title": "R1 bridge", "kind": "signal",
                           "path": ["V3", "R1.1", "R1.2", "GND"], "what": "x", "why": "y", "fitted": "always"})
    failed(run(board, tmp_path, mut), "hop R1.2 -> GND: that pin is on SIG")


def test_same_pin_twice_is_no_pass_through(board, tmp_path):
    failed(run(board, tmp_path, lambda d: line(d, "P01")["path"].__setitem__(2, "U2.1")),
           "U2.1 twice in a row")


def test_two_parts_adjacent_without_a_net(board, tmp_path):
    failed(run(board, tmp_path, lambda d: line(d, "S01")["path"].__setitem__(1, "R1.2")),
           "U1.2 then R1.2: two parts adjacent")


def test_path_starting_with_two_nets(board, tmp_path):
    failed(run(board, tmp_path, lambda d: line(d, "P01").__setitem__("path", ["VIN", "V3", "U1.1"])),
           "two nets adjacent (VIN, V3)")


def test_nonexistent_pin_number(board, tmp_path):
    res = run(board, tmp_path, lambda d: line(d, "P01")["path"].__setitem__(4, "U1.9"))
    failed(res, "U1.9: U1 has no connected pin 9 (pins: 1 2 3)")


def test_unknown_part_and_unknown_net(board, tmp_path):
    def mut(d):
        line(d, "S01")["path"] = ["U1.2", "SIG", "R9.1", "R9.2", "NOPE"]
    res = run(board, tmp_path, mut)
    failed(res, "part R9 is not in this netlist")
    failed(res, "'NOPE' is neither a net nor a REF.PIN")
    assert res["unknown_refs"] == ["R9"] and res["unknown_nets"] == ["NOPE"]


def test_single_net_path_only_for_ground(board, tmp_path):
    failed(run(board, tmp_path, lambda d: line(d, "G01").__setitem__("kind", "power")),
           "a single-net path is allowed only for kind ground")


def test_path_without_a_net(board, tmp_path):
    failed(run(board, tmp_path, lambda d: line(d, "S01").__setitem__("path", ["R2.1", "R2.2"])),
           "the path names no net")


def test_tap_net_not_in_path(board, tmp_path):
    res = run(board, tmp_path, lambda d: line(d, "S01")["taps"].__setitem__(0, {"ref": "R1", "net": "V3",
                                                                                 "role": "pull-up"}))
    failed(res, "tap R1 @ V3: tap net V3 is not on this line's path")
    assert res["bad_taps"][0]["line"] == "S01"


def test_tap_ref_without_a_pin_on_the_net(board, tmp_path):
    failed(run(board, tmp_path, lambda d: line(d, "S01")["taps"].append({"ref": "U2", "net": "SIG", "role": "x"})),
           "U2 has no pin on SIG")


def test_uncovered_part(board, tmp_path):
    res = run(board, tmp_path, lambda d: line(d, "P01").__setitem__("taps", line(d, "P01")["taps"][1:]))
    assert res["status"] == "FAIL" and res["uncovered_parts"] == ["TP1"] and res["uncovered_nets"] == []
    assert res["reason"] == "1 parts / 0 nets without an explained line"
    assert "1 parts / 0 nets without an explained line" in res["errors"]
    assert res["counts"]["parts_covered"] == 4


def test_uncovered_net(board, tmp_path):
    def mut(d):
        d["lines"] = [ln for ln in d["lines"] if ln["id"] != "G01"]
        line(d, "S01")["path"] = ["U1.2", "SIG", "R2.1"]
    res = run(board, tmp_path, mut)
    assert res["uncovered_nets"] == ["GND"] and res["uncovered_parts"] == []
    assert res["reason"].startswith("0 parts / 1 nets without an explained line")


def test_duplicate_id_and_bad_id(board, tmp_path):
    failed(run(board, tmp_path, lambda d: line(d, "G01").__setitem__("id", "P01")), "duplicate id 'P01'")
    failed(run(board, tmp_path, lambda d: line(d, "G01").__setitem__("id", "g1")), "does not match")


def test_unknown_group(board, tmp_path):
    failed(run(board, tmp_path, lambda d: line(d, "S01").__setitem__("group", "nav")), "unknown group 'nav'")
    failed(run(board, tmp_path, lambda d: d["groups"].append({"id": "power", "title": "Power"})),
           "unknown group id 'power'")


def test_word_limits(board, tmp_path):
    failed(run(board, tmp_path, lambda d: line(d, "S01").__setitem__("title", "one two three four five six seven "
                                                                              "eight nine")),
           "title has 9 words (limit 8)")
    failed(run(board, tmp_path, lambda d: line(d, "S01").__setitem__("what", " ".join(["w"] * 21))),
           "what has 21 words (limit 20)")
    failed(run(board, tmp_path, lambda d: line(d, "S01").__setitem__("why", " ".join(["w"] * 31))),
           "why has 31 words (limit 30)")
    failed(run(board, tmp_path, lambda d: line(d, "P01").__setitem__("numbers", " ".join(["1"] * 16))),
           "numbers has 16 words (limit 15)")
    failed(run(board, tmp_path, lambda d: line(d, "S01")["taps"][0].__setitem__("role", " ".join(["r"] * 11))),
           "role has 11 words (limit 10)")


def test_kind_and_fitted_values(board, tmp_path):
    failed(run(board, tmp_path, lambda d: line(d, "S01").__setitem__("kind", "digital")), "kind 'digital'")
    failed(run(board, tmp_path, lambda d: line(d, "S01").__setitem__("fitted", "sometimes")), "fitted 'sometimes'")
    assert run(board, tmp_path, lambda d: line(d, "S01").__setitem__("fitted", "variant:nav_dnp"))["status"] == "PASS"


def test_never_an_approval_status(board, tmp_path):
    failed(run(board, tmp_path, lambda d: line(d, "S01").__setitem__("status", "ok")), "no approval / status field")
    failed(run(board, tmp_path, lambda d: d.__setitem__("approval", "x")), "no approval / status field")
    failed(run(board, tmp_path, lambda d: line(d, "S01").__setitem__("why", "Approved by the owner.")),
           "the word approved / approval as a status")


def test_stale_sha_still_reports_coverage(board, tmp_path):
    def mut(d):
        d["netlist"]["sha256"] = "0" * 64
        line(d, "P01")["taps"] = line(d, "P01")["taps"][1:]
    res = run(board, tmp_path, mut)
    assert res["status"] == "FAIL" and res["stale"] is True and res["counts"]["stale"] is True
    assert any(e.startswith("STALE: lines.json was written for netlist") for e in res["errors"])
    assert res["uncovered_parts"] == ["TP1"]                           # coverage against the GIVEN netlist
    assert res["reason"] == "1 parts / 0 nets without an explained line; stale: written for another netlist"


def test_export_timestamp_line_does_not_break_the_binding(board, tmp_path):
    """SKiDL / kicad-cli rewrite `(date "...")` on every export: the binding hashes the content without that line."""
    raw = board["net"].read_bytes()                                     # bytes: no newline translation on Windows
    assert b'(date "' not in raw
    head, tail = raw.split(b"\n", 1)
    a = tmp_path / "a.net"
    b = tmp_path / "b.net"
    a.write_bytes(head + b'\n  (date "09/23/2026 09:25 PM")\n' + tail)
    b.write_bytes(head + b'\n  (date "2026-09-24T07:15:00")\r\n' + tail)
    assert L.sha256_file(a) != L.sha256_file(board["net"]) != L.sha256_file(b)
    assert L.netlist_sha256(a) == L.netlist_sha256(b) == L.sha256_file(board["net"])
    for p in (a, b):
        res = L.check(p, _write(board["doc"], tmp_path), design="FixtureBoard")
        assert res["status"] == "PASS" and res["stale"] is False, errs(res)
        assert res["netlist"]["sha256"] == board["doc"]["netlist"]["sha256"]
        assert res["netlist"]["file_sha256"] == L.sha256_file(p) != res["netlist"]["sha256"]
    c = tmp_path / "c.net"                                              # an electrical change still goes STALE
    c.write_bytes(a.read_bytes().replace(b"TP1", b"TP9", 1))
    res = L.check(c, _write(board["doc"], tmp_path), design="FixtureBoard")
    assert res["status"] == "FAIL" and res["stale"] is True
    empty = tmp_path / "d.net"                                          # an empty `(date)` is no timestamp
    empty.write_bytes(head + b"\n  (date)\n" + tail)
    assert L.netlist_sha256(empty) == L.sha256_file(empty) != L.sha256_file(board["net"])


def _write(doc, tmp_path):
    p = tmp_path / "lines.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def test_missing_file(board, tmp_path):
    res = L.check(board["net"], tmp_path / "nope.json", design="FixtureBoard")
    assert res["status"] == "FAIL" and res["missing"] is True
    assert res["uncovered_parts"] == ["R1", "R2", "TP1", "U1", "U2"] and len(res["uncovered_nets"]) == 4
    assert res["reason"].startswith("5 parts / 4 nets without an explained line; no lines.json")


def test_not_json_and_wrong_design(board, tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{nope", encoding="utf-8")
    assert failed(L.check(board["net"], p, design="FixtureBoard"), "not JSON")
    failed(run(board, tmp_path, lambda d: d.__setitem__("design", "OtherBoard")), "design 'OtherBoard'")


# ------------------------------------------------------------------------------------------------ CLI + page model
def test_cli_defaults_json_and_exit_codes(board, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(board["repo"]))
    assert L.main(["--design", "FixtureBoard"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and out[0].startswith("LINES_PASS {")
    assert json.loads(out[0][len("LINES_PASS "):])["parts_total"] == 5
    bad = tmp_path / "bad_lines.json"
    d = copy.deepcopy(board["doc"])
    line(d, "P01")["taps"] = []
    bad.write_text(json.dumps(d), encoding="utf-8")
    assert L.main(["--design", "FixtureBoard", "--lines", str(bad), "--json"]) == 1
    out = capsys.readouterr().out
    last = out.strip().splitlines()[-1]
    assert last.startswith("LINES_FAIL {")
    full = json.loads(out[:out.rindex("LINES_FAIL")])
    assert full["uncovered_parts"] == ["TP1"] and full["status"] == "FAIL"
    # standalone, isolated interpreter (as the manager runs it), relative --netlist against the design folder
    cp = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(RUNNER / "lines.py"), "--design", "FixtureBoard",
                         "--netlist", "02_circuit/build/FixtureBoard.net"], capture_output=True, text=True,
                        env=dict(__import__("os").environ, ECHOES_REPO_ROOT=str(board["repo"])), timeout=120)
    assert cp.returncode == 0 and cp.stdout.strip().startswith("LINES_PASS"), cp.stdout + cp.stderr
    assert L.main(["--design", "NoSuchBoard"]) == 1
    assert capsys.readouterr().out.startswith("LINES_FAIL")


def test_page_model_part_lines_and_review_section(board, monkeypatch):
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(board["repo"]))
    m = L.page_model("FixtureBoard")
    assert m["exists"] and m["result"]["status"] == "PASS"
    assert [g["id"] for g in m["groups"]] == ["rails", "mcu", "ground"]
    assert m["part_lines"] == {"R1": ["P01", "S01"], "R2": ["S01"], "TP1": ["P01"], "U1": ["G01", "P01", "S01"],
                               "U2": ["G01", "P01"]}
    import review_report as rr
    html = rr.lines_section(m, "FixtureBoard")
    for needle in ('id="line-P01"', 'id="line-S01"', 'id="line-G01"', "line check <b>PASS</b>", "5 / 5", "4 / 4"):
        assert needle in html, needle
    assert "approved" not in html.lower()
    marks = rr.part_marks([{"ref": "R1", "value": "10k", "anchors": []}, {"ref": "R9", "value": "", "anchors": []}],
                          {}, m["part_lines"])
    assert [mk["lines"] for mk in marks] == [["P01", "S01"], []]          # the viewer card lists the line ids
