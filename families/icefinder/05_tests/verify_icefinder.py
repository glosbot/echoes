# Verify payload for icefinder_v0. Runs INSIDE Fusion through `echoes verify icefinder` (or POST /api/exec).
# It builds the default IceFinder_v0 model (contract 0.3: base-part imports + deltas + simulated boards + mocks + printed optics)
# in a driver-owned scratch document, then runs the family's own checks on the standing build (drawer travel, MODE button press,
# USB plug, screwdriver reach, chassis +Z insertion, minimum clearances, pairwise interference) and prints exactly one line
#     VERIFY:{"pass": bool, "errors": [...], ...}
#
# It reuses the generators of 05_tests/icefinder_v0_operator.py (job bodies) and icefinder_v0_session.py (document guard +
# VERIFY wrapper); nothing is re-implemented here.
#
# Reads 00_contract/snapshots/ (the plan, the contract-0.3 CAD plan and the simulated-board specs of the default build),
# which ship with the repository. Only after changing the layout, contract or board inputs: re-run (host side, needs
# numpy) python 05_tests/make_verify_snapshots.py; the pre-flight below refuses stale snapshots and names it.
#
# Injected globals (any may exist):
#   app, adsk, progress   the Fusion application and API modules (always)
#   driver                the Echoes server object (ensure_scratch)
#   ECHOES_FAMILY_DIR     absolute path of families/icefinder (else found in `families_roots`)
#
# The scratch document is created and tagged by the driver (group ICEFINDER_V0); only that document is ever cleared.
# Live Fusion runtime: several minutes (submit with wait=false and poll; a full build is feature-heavy).
import json
import os
import sys
import traceback

SCRATCH_NAME = "IceFinder_v0_scratch"
GROUP = "ICEFINDER_V0"


def _fail(errors, **extra):
    out = {"pass": False, "errors": list(errors)}
    out.update(extra)
    print("VERIFY:" + json.dumps(out, default=repr))


def _family_dir():
    if "ECHOES_FAMILY_DIR" in globals() and globals()["ECHOES_FAMILY_DIR"]:
        return os.path.abspath(globals()["ECHOES_FAMILY_DIR"])
    for root in globals().get("families_roots", []):
        cand = os.path.join(root, "icefinder")
        if os.path.isdir(os.path.join(cand, "01_components")):
            return os.path.abspath(cand)
    raise RuntimeError("family directory not found: define ECHOES_FAMILY_DIR or put families/ in the driver's families roots")


def _run():
    fam = _family_dir()
    idx_path = os.path.join(fam, "00_contract", "snapshots", "index.json")
    if not os.path.isfile(idx_path):
        raise RuntimeError("no 00_contract/snapshots/index.json: run 05_tests/make_verify_snapshots.py on the host first")
    with open(idx_path, "r", encoding="utf-8") as fh:
        idx = json.load(fh)
    for sub in ("05_tests", "01_components", "02_models"):
        p = os.path.join(fam, sub)
        if p not in sys.path:
            sys.path.insert(0, p)
    for m in [m for m in list(sys.modules) if m.startswith("icefinder_v0_")]:
        sys.modules.pop(m, None)           # Fusion caches modules: always run the edited sources
    import icefinder_v0_operator as OP
    import icefinder_v0_session as S
    if "driver" not in globals():
        raise RuntimeError("no `driver` global: this payload must run through the Echoes driver (echoes verify icefinder)")
    # PRE-FLIGHT before any document is touched: snapshot hashes + both plan identities against the current contract
    snaps = OP.check_snapshots(idx, fam)
    plan_path, plan_sha = snaps["plan"]
    p3_path, p3_sha = snaps["plan03"]
    pcb_path, pcb_sha = snaps["pcb"]
    info = globals()["driver"].ensure_scratch(SCRATCH_NAME, group=GROUP)
    token = info["token"]
    out_dir = os.path.join(fam, "out", "verify")
    os.makedirs(out_dir, exist_ok=True)
    params = idx.get("params") or {}
    body = OP.body_build_v03(plan_path, plan_sha, p3_path, p3_sha, params, os.path.join(out_dir, "build.json"), pcb_path, pcb_sha)
    body += "\n" + OP.body_checks_v03(plan_path, plan_sha, p3_path, p3_sha, params, os.path.join(out_dir, "checks.json"))
    code = S.wrap(body, "verify_icefinder", doc_token=token, reload_modules=True)   # reload + document guard + ONE VERIFY line
    S.check_payload_text(code)
    exec(compile(code, "<verify_icefinder>", "exec"), globals())


try:
    _run()
except Exception as _exc:                       # before the wrapper printed anything: report loudly, never silently
    _fail(["verify_icefinder setup raised: %r" % (_exc,)], traceback=traceback.format_exc()[-3000:])
