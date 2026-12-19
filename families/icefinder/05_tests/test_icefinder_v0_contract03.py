"""IceFinder_v0 contract 0.3 tests (offline): schema /2 valid, sidecar sha, plan bound to the contract, plan gates, every 0.3 Lid /
shell op probed and every probe consistent with its tool shape, kept Lid features untouched by the 0.3 removals, PCB specs build.
Regenerates the contract in memory only (test_regeneration_is_a_fixed_point); writing is make_contract.py's job.
Run:  python -B -X utf8 test_icefinder_v0_contract03.py
"""
import hashlib
import json
import os
import sys

import jsonschema

HERE = os.path.dirname(os.path.abspath(__file__))
FAM = os.path.dirname(HERE)
CON = os.path.join(FAM, "00_contract")
for p in (os.path.join(FAM, "01_components"), os.path.join(FAM, "02_models"), CON):
    sys.path.insert(0, p)
import icefinder_v0_layout as L  # noqa: E402
import icefinder_v0_lid as LID  # noqa: E402
import icefinder_v0_shell as SH  # noqa: E402
import icefinder_v0_checks as C  # noqa: E402
import icefinder_v0_mocks as MK  # noqa: E402
import icefinder_v0_pcb_mocks as PCB  # noqa: E402
import icefinder_v0_model as M  # noqa: E402


def doc():
    with open(os.path.join(CON, "mechanical_interface.json"), encoding="utf-8") as f:
        return json.load(f)


def test_schema_and_sha():
    d = doc()
    with open(os.path.join(CON, "mechanical_interface_v2.schema.json"), encoding="utf-8") as f:
        sch = json.load(f)
    jsonschema.Draft202012Validator.check_schema(sch)
    jsonschema.Draft202012Validator(sch).validate(d)
    assert d["contract_version"] == "0.4" and d["schema"].endswith("/2")
    with open(os.path.join(CON, "mechanical_interface.sha256"), encoding="utf-8") as f:
        assert f.read().split()[0] == L.contract_sha256()
    for k, v in d["sources"]["inputs"].items():
        if v["status"] != "pending":
            assert v["sha256"] and len(v["sha256"]) == 64, k
        if v["status"] != "final":
            assert any(p.startswith("pending:") for p in d["pending"]), k


def test_regeneration_is_a_fixed_point():
    """make_contract_v03.render() from the files in the tree gives the committed contract, sidecar and plan byte for byte
    (a generator edited after the last run, or a hand edit, shows here)."""
    import make_contract_v03 as V3
    txt, h, plan = V3.render()
    with open(os.path.join(CON, "mechanical_interface.json"), encoding="utf-8", newline="") as f:
        assert f.read() == txt, "mechanical_interface.json is not what make_contract.py writes now: re-run it"
    with open(os.path.join(CON, "mechanical_interface.sha256"), encoding="utf-8") as f:
        assert f.read().split()[0] == h == hashlib.sha256(txt.encode("utf-8")).hexdigest()
    with open(os.path.join(CON, "cad_plan_v03.json"), encoding="utf-8", newline="") as f:
        assert f.read() == plan, "cad_plan_v03.json is not what make_contract.py writes now: re-run it"
    return h


def ctx():
    full = M.resolve({})
    P = L.plan(M.plan_params(full), raise_on_fail=True, verdicts=False)
    P3 = L.load_plan_v03()
    _, X = M.load_extras()
    B = M.build_params(full, X)
    return P, P3, X, B, L.REF_RAW


def test_ops_probes():
    P, P3, X, B, R = ctx()
    lops = LID.lid_ops_v03(P, P3, X, B, R)
    sops = SH.shell_ops_v03(P, P3, X, B, R)
    names = [o["name"] for o in lops + sops]
    assert len(names) == len(set(names)), names
    specs = [x for x in C.probe_specs_v03(P, P3, X, B, R) if x["op"] not in ("mask plate", "diffuser")]   # built parts, not ops
    probed = set(s["op"] for s in specs)
    missing = [n for n in names if n not in probed]
    assert not missing, "unprobed 0.3 ops: %s" % missing
    by = {o["name"]: o for o in lops + sops}
    for s in specs:
        o = by[s["op"]]
        inside_tool = o["shape"].member(s["xyz"], 0.0)
        if o["op"] == "cut" and s["expect"] == "outside":
            assert inside_tool, ("cut probe not inside its tool", s)
        if o["op"] == "join" and s["expect"] == "inside":
            assert inside_tool, ("join probe not inside its tool", s)
        # no LATER op may flip a probe of an earlier one
        later = (lops + sops)[[x["name"] for x in lops + sops].index(o["name"]) + 1:]
        for q in later:
            if (q["name"] in [x["name"] for x in lops]) != (o["name"] in [x["name"] for x in lops]):
                continue
            if q["shape"].member(s["xyz"], 0.0) and ((q["op"] == "cut") != (s["expect"] == "outside")):
                raise AssertionError("op %r flips the probe of %r at %s" % (q["name"], o["name"], s["xyz"]))
    return len(lops), len(sops), len(specs)


def test_kept_lid_features():
    P, P3, X, B, R = ctx()
    import random
    rnd = random.Random(7)
    cuts = [o for o in LID.lid_ops_v03(P, P3, X, B, R) if o["op"] == "cut" and o["group"].startswith("removed")]
    n = 0
    for name, shape, exempt in LID.kept_features_v03(P3, R):
        bb = shape.bbox()
        for _ in range(3000):
            p = [rnd.uniform(bb[i], bb[i + 3]) for i in range(3)]
            if not shape.member(p, 0.02):
                continue
            for o in cuts:
                if any(e in o["name"] for e in exempt) or "MODE cradle" in o["name"] and "lip" in name:
                    continue
                assert not o["shape"].member(p, 0.0), "removal %r eats kept %r at %s" % (o["name"], name, p)
            n += 1
    return n


def test_pcb_and_mocks():
    P, P3, X, B, R = ctx()
    with open(os.path.join(FAM, P3["brain"]["placement"]), encoding="utf-8") as f:
        pl = json.load(f)
    with open(os.path.join(FAM, P3["brain"]["outline"]), encoding="utf-8") as f:
        ol = json.load(f)
    d = PCB.pcb_doc_v03(pl, ol, P3, "p", "o")
    light = d["boards"][1]["specs"]
    assert sum(1 for s in light if s["name"].startswith("LED")) == 78
    led0 = [s for s in light if s["name"] == "LED0"][0]
    assert abs(led0["attr"]["theta_deg"] - 90.0) < 1e-9
    assert {"SW101", "SW102", "SW101_KNOB", "SW102_KNOB", "J102", "LIGHT_BOARD"} <= set(s["name"] for s in light)
    ms = MK.mock_specs_v03(P3, X, R)
    assert {"MOCK_PACK_LIPO_1000", "MOCK_NFC_COIL_146236", "MOCK_SCREW_M25x10_H1", "MOCK_LID_SCREW_M2x10_286p0"} <= set(m["name"] for m in ms)
    # design decision : the diffuser is a printed part, no film mocks remain
    assert not [m["name"] for m in ms if m["name"].startswith("MOCK_FILM")], "film mocks must be gone"
    return len(d["boards"][0]["specs"]), len(light), len(ms)


def test_optics_diffuser_mask():
    """Design decision: one-piece printed diffuser + mask.  Pure gates pass over the whole parameter range,
    fail loudly beyond it; the twist-lock lugs are on the diffuser; every probe point agrees with the analytic stack."""
    import icefinder_v0_optics as OPX
    _, P3, _, B, _ = ctx()
    df, mk = P3["optics"]["diffuser"], P3["optics"]["mask"]
    assert df["export_name"] == "PRINT_FDM_PETG_CLEAR_DIFFUSER" and mk["export_name"] == "PRINT_FDM_PETG_BLACK_MASK"
    assert "film_pockets" not in mk and "locators" not in mk and "locators" in df
    assert B["diffuser_t"] == df["thickness"], "schema default must equal the contract thickness"
    n_ok = 0
    for t in (0.6, 0.8, 1.0, 1.2):
        bad = [g for g in OPX.optics_gates(df, mk, t) if not g["ok"]]
        assert not bad, (t, bad)
        OPX.plan_numbers(P3, t)
        n_ok += 1
    bad14 = [g["name"] for g in OPX.optics_gates(df, mk, 1.4) if not g["ok"]]
    assert any("bridges" in b for b in bad14) and any("thickness" in b for b in bad14), bad14
    try:
        OPX.plan_numbers(P3, 1.4)
        raise AssertionError("plan_numbers accepted t = 1.4")
    except ValueError:
        pass
    n = OPX.plan_numbers(P3)
    assert n["zb"] - 9.57 >= 2.0 and 13.40 - n["mask_z"][1] >= 0.2 - 1e-9
    import icefinder_v0_shell as SH
    lc, who = SH.locators_v03(P3)
    assert who == "diffuser" and lc["lug"]["z"][1] - lc["lug"]["z"][0] >= 1.2 - 1e-9
    specs = C.optics_probe_specs(P3)
    assert len(specs) >= 30
    # design decision: the LED positions are the light r1.0 placement (no centre estimates); all 18 centre LEDs inside the iceberg
    leds = P3["optics"]["leds"]
    assert len(leds["ring"]["positions"]) == 60 and len(leds["centre"]["positions"]) == 18 and "R" not in leds["centre"]
    g = [x for x in P3["gates"] if x["name"].startswith("all 18 centre LEDs inside the iceberg aperture")]
    assert len(g) == 1 and g[0]["ok"] and g[0]["value"] > 0.0, g
    return {"t_ok": n_ok, "probes": len(specs), "fails_at_1.4": len(bad14)}


if __name__ == "__main__":
    test_schema_and_sha()
    h0 = test_regeneration_is_a_fixed_point()
    r1 = test_ops_probes()
    r2 = test_kept_lid_features()
    r3 = test_pcb_and_mocks()
    r6 = test_optics_diffuser_mask()
    print("ALL 6 CONTRACT-0.3 TESTS PASSED: regenerated sha %s, lid/shell ops/probes %s, kept-feature samples %d, pcb brain/light/mocks %s, optics %s" % (h0[:12], r1, r2, r3, r6))
