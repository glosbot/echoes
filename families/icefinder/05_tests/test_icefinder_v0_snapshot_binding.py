"""IceFinder_v0 snapshot binding offline tests (no Fusion, no HTTP).

  1 the shipped snapshots are bound: both plan identities and all three PCB input hashes equal the contract's
  2 verify pre-flight: each PCB input hash (brain placement, light placement, brain outline) tampered on its own is refused,
    and the verify payload prints VERIFY pass false without calling the driver
  3 operator build: each PCB input hash the contract names differing from the file on disk is refused (exit 1, one
    VERIFY pass false line) before any job is written or submitted
  4 a plan that is not a JSON object (null, list, string) is refused: pre-flight, verify payload, job helpers, --params
  5 the build job loads and checks the PCB specs before its clear
  6 make_verify_snapshots deletes only the generated snapshot names

Run:  python -B -X utf8 test_icefinder_v0_snapshot_binding.py
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
FAM = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(FAM, "01_components"))
sys.path.insert(0, os.path.join(FAM, "02_models"))

import icefinder_v0_model as M  # noqa: E402
import icefinder_v0_operator as OP  # noqa: E402
import make_verify_snapshots as MVS  # noqa: E402

BAD = "f" * 64


def _index(fam=FAM):
    with open(os.path.join(fam, "00_contract", "snapshots", "index.json"), encoding="utf-8") as f:
        return json.load(f)


def _family_copy(td, tamper):
    """Family code + contract copied into td; tamper(key, doc) -> doc rewrites the plan / plan03 / pcb snapshots
    (the index is updated, so the copy is CONSISTENT but wrong)."""
    fam = os.path.join(td, "icefinder")
    for sub in ("00_contract", "01_components", "02_models", "05_tests"):
        shutil.copytree(os.path.join(FAM, sub), os.path.join(fam, sub), ignore=shutil.ignore_patterns("__pycache__", "fixtures"))
    con = os.path.join(fam, "00_contract")
    idx = _index(fam)
    for key in ("plan", "plan03", "pcb"):
        path = os.path.join(con, idx[key]["path"])
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        txt = json.dumps(tamper(key, doc), sort_keys=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(txt)
        idx[key]["sha256"] = hashlib.sha256(txt.encode("utf-8")).hexdigest()
    with open(os.path.join(con, "snapshots", "index.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(idx, indent=1, sort_keys=True))
    return fam, idx


def _pcb_tamper(which):
    def tamper(key, doc):
        if key == "pcb":
            doc["inputs"]["sha256"][which] = BAD
        return doc
    return tamper


def _plan_tamper(value):
    def tamper(key, doc):
        return value if key == "plan" else doc
    return tamper


def _run_verify_payload(fam):
    """Exec verify_icefinder.py as Fusion would, with a driver whose ensure_scratch records the call. -> (VERIFY dict, calls)."""
    calls = []

    class Driver(object):
        def ensure_scratch(self, *a, **k):
            calls.append((a, k))
            raise AssertionError("ensure_scratch reached")

    saved_mods = dict((k, v) for k, v in sys.modules.items() if k.startswith("icefinder_v0_"))
    saved_path = list(sys.path)
    g = {"__name__": "__echoes_payload__", "ECHOES_FAMILY_DIR": fam, "driver": Driver(), "app": None, "adsk": None,
         "progress": lambda m: None}
    out = io.StringIO()
    try:
        with open(os.path.join(HERE, "verify_icefinder.py"), encoding="utf-8") as f:
            code = f.read()
        with contextlib.redirect_stdout(out):
            exec(compile(code, "verify_icefinder.py", "exec"), g)
    finally:
        for k in [k for k in sys.modules if k.startswith("icefinder_v0_")]:
            sys.modules.pop(k, None)
        sys.modules.update(saved_mods)
        sys.path[:] = saved_path
    lines = [ln for ln in out.getvalue().splitlines() if ln.startswith("VERIFY:")]
    assert len(lines) == 1, out.getvalue()
    return json.loads(lines[0][len("VERIFY:"):]), calls


def test_shipped_snapshots_are_bound():
    idx = _index()
    got = OP.check_snapshots(idx)
    assert sorted(got) == ["pcb", "plan", "plan03"], got
    want = OP.contract_pcb_inputs()
    assert sorted(want) == ["brain", "light", "outline"], want
    with open(os.path.join(FAM, "00_contract", idx["pcb"]["path"]), encoding="utf-8") as f:
        rec = json.load(f)["inputs"]["sha256"]
    assert rec == {k: v[1] for k, v in want.items()}, (rec, want)


def test_each_pcb_hash_tampered_refused_by_preflight():
    for which in ("brain", "light", "outline"):
        with tempfile.TemporaryDirectory() as td:
            fam, idx = _family_copy(td, _pcb_tamper(which))
            try:
                OP.check_snapshots(idx, fam=fam)
                raise AssertionError("tampered %s hash accepted" % which)
            except OP.SnapshotRefused as e:
                rel = OP.contract_pcb_inputs()[which][0]
                assert rel in str(e) and BAD[:12] in str(e) and "nothing was cleared or built" in str(e), e
                # only the tampered input is named
                others = [OP.contract_pcb_inputs()[k][0] for k in ("brain", "light", "outline") if k != which]
                assert not any(o in str(e) for o in others), e


def test_each_pcb_hash_tampered_refused_by_verify_payload():
    for which in ("brain", "light", "outline"):
        with tempfile.TemporaryDirectory() as td:
            fam, _ = _family_copy(td, _pcb_tamper(which))
            v, calls = _run_verify_payload(fam)
        assert v["pass"] is False and "SnapshotRefused" in v["errors"][0] and BAD[:12] in v["errors"][0], (which, v)
        assert calls == [], (which, calls)


def _run_operator_build(fake_contract):
    """OP.cli(['build']) with contract_pcb_inputs replaced and every driver entry point trapped. -> (rc, stdout, calls)."""
    calls = []

    def trap(name):
        def f(*a, **k):
            calls.append(name)
            raise AssertionError("driver reached: %s" % name)
        return f
    saved = {"contract_pcb_inputs": OP.contract_pcb_inputs, "run_job": OP.run_job}
    saved_s = {n: getattr(OP.S, n) for n in ("health", "acquire_lock", "submit")}
    saved_env = os.environ.get("ICEFINDER_V0_SESSION_DIR")
    out = io.StringIO()
    with tempfile.TemporaryDirectory() as td:
        os.environ["ICEFINDER_V0_SESSION_DIR"] = td
        OP.contract_pcb_inputs = fake_contract
        OP.run_job = trap("run_job")
        for n in saved_s:
            setattr(OP.S, n, trap(n))
        try:
            with contextlib.redirect_stdout(out):
                rc = OP.cli(["build"])
            jobs = os.listdir(os.path.join(td, "jobs")) if os.path.isdir(os.path.join(td, "jobs")) else []
            pcbs = [n for n in os.listdir(os.path.join(td, "plans")) if n.startswith("pcbplaced_")] \
                if os.path.isdir(os.path.join(td, "plans")) else []
        finally:
            OP.contract_pcb_inputs = saved["contract_pcb_inputs"]
            OP.run_job = saved["run_job"]
            for n, f in saved_s.items():
                setattr(OP.S, n, f)
            if saved_env is None:
                os.environ.pop("ICEFINDER_V0_SESSION_DIR", None)
            else:
                os.environ["ICEFINDER_V0_SESSION_DIR"] = saved_env
    return rc, out.getvalue(), calls, jobs, pcbs


def test_operator_build_refuses_each_unbound_pcb_input():
    real = OP.contract_pcb_inputs()
    for which in ("brain", "light", "outline"):
        def fake(fam=OP.FAM, contract_sha=None, which=which):
            d = dict(real)
            d[which] = (real[which][0], BAD)
            return d
        rc, out, calls, jobs, pcbs = _run_operator_build(fake)
        lines = [ln for ln in out.splitlines() if ln.startswith("VERIFY:")]
        assert rc == 1 and len(lines) == 1, (which, rc, out[-2000:])
        v = json.loads(lines[0][len("VERIFY:"):])
        assert v["pass"] is False and "SnapshotRefused" in v["errors"][0] and real[which][0] in v["errors"][0], (which, v)
        assert calls == [] and jobs == [] and pcbs == [], (which, calls, jobs, pcbs)


def test_non_object_plan_refused():
    for value in (None, [1, 2], "plan"):
        with tempfile.TemporaryDirectory() as td:
            fam, idx = _family_copy(td, _plan_tamper(value))
            try:
                OP.check_snapshots(idx, fam=fam)
                raise AssertionError("plan %r accepted" % (value,))
            except OP.SnapshotRefused as e:
                assert "not a JSON object" in str(e) and type(value).__name__ in str(e), e
            if value is None:
                v, calls = _run_verify_payload(fam)
                assert v["pass"] is False and "not a JSON object" in v["errors"][0], v
                assert calls == [], calls
    # the job-side loaders refuse it too (before the clear)
    ns = {"_h": hashlib, "_j": json, "_o": os, "M": types.SimpleNamespace(check_plan_contract=lambda *a: None)}
    lp = OP.COMMON[OP.COMMON.index("def load_plan("):OP.COMMON.index("def find_artifact(")]
    exec(lp + OP.COMMON03, ns)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "null.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write("null")
        sha = hashlib.sha256(b"null").hexdigest()
        for fn in ("load_plan", "load_plan03", "load_pcb03"):
            try:
                ns[fn](p, sha)
                raise AssertionError("%s accepted null" % fn)
            except RuntimeError as e:
                assert "not a JSON object" in str(e), (fn, e)
    # --params that is not an object: refused with exit 1 and one VERIFY pass false line
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = OP.cli(["build", "--dry-run", "--params", "null"])
    assert rc == 1 and 'VERIFY:{"pass": false' in out.getvalue(), (rc, out.getvalue())


def test_job_pcb_loader_checks_all_three_hashes_before_clear():
    idx = _index()
    pcb_path = os.path.join(FAM, "00_contract", idx["pcb"]["path"])
    ns = {"_h": hashlib, "_j": json, "_o": os,
          "M": types.SimpleNamespace(check_plan_contract=lambda *a: None, L=types.SimpleNamespace(CONTRACT_PATH=M.L.CONTRACT_PATH))}
    exec(OP.COMMON03, ns)
    assert isinstance(ns["load_pcb03"](pcb_path, idx["pcb"]["sha256"]), dict)
    with open(pcb_path, encoding="utf-8") as f:
        doc = json.load(f)
    for which in ("brain", "light", "outline"):
        d = json.loads(json.dumps(doc))
        d["inputs"]["sha256"][which] = BAD
        txt = json.dumps(d, sort_keys=True)
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "pcb.json")
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(txt)
            try:
                ns["load_pcb03"](p, hashlib.sha256(txt.encode("utf-8")).hexdigest())
                raise AssertionError("job accepted tampered %s" % which)
            except RuntimeError as e:
                assert "not bound to the current contract" in str(e) and BAD[:12] in str(e), e
    body = OP.body_build_v03("p.json", "a" * 64, "p3.json", "b" * 64, {}, "r.json", "pcb.json", "c" * 64)
    assert body.index("pdoc = load_pcb03('pcb.json', 'ccc") < body.index("_tl.deleteAllAfterMarker()"), "PCB specs not checked before the clear"
    assert "load_json_sha('pcb.json'" not in body


def test_snapshot_cleanup_only_generated_names():
    names = ["index.json", "plan_b52f52615ef9.json", "plan03_8f4c83b213d4.json", "pcbplaced_ae96433d9950.json",
             "notes.json", "plan_custom.json", "PLAN_b52f52615ef9.json", "plan_b52f52615ef9.json.bak", "pcb_ae96433d9950.json",
             "readme.md", "plan03_8f4c83b213d4x.json"]
    assert MVS.generated_snapshots(names) == ["pcbplaced_ae96433d9950.json", "plan03_8f4c83b213d4.json",
                                              "plan_b52f52615ef9.json"], MVS.generated_snapshots(names)
    # every shipped snapshot named by the index matches the pattern (so a rerun replaces them)
    idx = _index()
    for key in ("plan", "plan03", "pcb"):
        assert MVS.generated_snapshots([os.path.basename(idx[key]["path"])]), idx[key]["path"]


TESTS = [test_shipped_snapshots_are_bound, test_each_pcb_hash_tampered_refused_by_preflight,
         test_each_pcb_hash_tampered_refused_by_verify_payload, test_operator_build_refuses_each_unbound_pcb_input,
         test_non_object_plan_refused, test_job_pcb_loader_checks_all_three_hashes_before_clear,
         test_snapshot_cleanup_only_generated_names]

if __name__ == "__main__":
    import time
    fails = 0
    for t in TESTS:
        t0 = time.time()
        try:
            t()
            print("PASS %-55s %.1fs" % (t.__name__, time.time() - t0))
        except Exception as e:
            fails += 1
            import traceback
            print("FAIL %-55s %r" % (t.__name__, e))
            traceback.print_exc()
    print("%d/%d PASSED" % (len(TESTS) - fails, len(TESTS)))
    sys.exit(1 if fails else 0)
