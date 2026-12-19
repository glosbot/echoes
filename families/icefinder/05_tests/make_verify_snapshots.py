"""Host-side helper for verify_icefinder.py: writes the offline inputs of the default build into 00_contract/snapshots/.

Fusion's Python has no numpy, and the family plan (icefinder_v0_layout.plan) needs numpy for its packing / verdict gates, so the
plan is computed HERE and stored as a hash-named file; the verify payload (which runs inside Fusion) only reads these files and
refuses a plan whose layout source changed since (stale snapshot).  Snapshots written:

    plan_<sha12>.json         plan() for the schema defaults (+ layout / contract identity)
    plan03_<sha12>.json       the contract-0.3 CAD plan checked against the contract on disk
    pcbplaced_<sha12>.json    the simulated-PCB mock specs
    index.json                {plan, plan03, pcb: {path (relative to 00_contract), sha256}, params}

Old snapshots are removed only when their name matches the generated pattern (SNAPSHOT_NAME); other files stay.

Run:  python -B -X utf8 make_verify_snapshots.py        (needs numpy; run again after any change to layout / contract / PCB inputs)
"""
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FAM = os.path.dirname(HERE)
SNAP = os.path.join(FAM, "00_contract", "snapshots")
SNAPSHOT_NAME = re.compile(r"^(plan|plan03|pcbplaced)_[0-9a-f]{12}\.json$")


def generated_snapshots(names):
    """The names this script generated (plan_/plan03_/pcbplaced_ + 12 hex + .json): the only files it may delete."""
    return sorted(n for n in names if SNAPSHOT_NAME.match(n))


def main():
    tmp = tempfile.mkdtemp(prefix="icefinder_v0_snap_")
    os.environ["ICEFINDER_V0_SESSION_DIR"] = tmp
    sys.path.insert(0, HERE)
    import icefinder_v0_operator as OP
    params = {}
    plan_path, plan_sha, full = OP.offline_plan(params)
    if not full.get("contract03"):
        raise SystemExit("the default build must be the contract03 two-board delta set")
    p3_path, p3_sha, P3 = OP.offline_plan03()
    if not (os.path.isfile(OP.PLACED_BRAIN) and os.path.isfile(OP.PLACED_LIGHT)):
        raise SystemExit("placed boards missing: %s / %s (the build reads only the placed read-backs)"
                         % (OP.PLACED_BRAIN, OP.PLACED_LIGHT))
    pcb_path, pcb_sha = OP.offline_pcb_doc_placed(P3)
    os.makedirs(SNAP, exist_ok=True)
    for old in generated_snapshots(os.listdir(SNAP)):     # only the files this script writes; index.json is overwritten
        os.remove(os.path.join(SNAP, old))
    index = {"params": params}
    for key, (src, sha) in (("plan", (plan_path, plan_sha)), ("plan03", (p3_path, p3_sha)), ("pcb", (pcb_path, pcb_sha))):
        dst = os.path.join(SNAP, os.path.basename(src))
        shutil.copyfile(src, dst)
        index[key] = {"path": "snapshots/" + os.path.basename(src), "sha256": sha}
    with open(os.path.join(SNAP, "index.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(index, indent=1, sort_keys=True) + "\n")
    shutil.rmtree(tmp, ignore_errors=True)
    print("snapshots written to", SNAP)
    print(json.dumps(index, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
