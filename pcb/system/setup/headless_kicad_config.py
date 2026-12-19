"""Prepare the HEADLESS KiCad config home (never the user's GUI config). Idempotent.

usage: python headless_kicad_config.py <pcb dir> <KiCad install dir>
Config home: <pcb>\\.tools\\kicad_config  (run kicad-cli / pcbnew python with
KICAD_CONFIG_HOME set to it). Ensures in <home>\\9.0:
  sym-lib-table, fp-lib-table   seeded from KiCad's templates, plus a global `echoes_fab` entry
                                for <engine>\\libs\\fab (the pcbsys lib-import library); <engine> is the folder
                                this script lives in (pcb\\system), derived, never typed
  kicad_common.json             environment.vars.ECHOES_FAB_3D = <...>\\libs\\fab\\echoes_fab.3dshapes
                                (the ${ECHOES_FAB_3D} used by that library's 3D model references)
Paths are absolute Windows paths; refuses anything outside the repo. Prints HEADLESS_CFG_OK.
"""
import json
import os
import re
import shutil
import sys

pcb, kicad = (os.path.abspath(a) for a in sys.argv[1:3])
home = os.path.join(pcb, ".tools", "kicad_config", "9.0")
engine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))          # <pcb>\system
if os.path.normcase(os.path.dirname(engine)) != os.path.normcase(pcb):
    raise SystemExit(f"refusing: engine {engine} is not inside {pcb}")
fab = os.path.join(engine, "libs", "fab")
if not home.startswith(os.path.join(pcb, ".tools")) or home.lower().startswith("c:\\c\\"):
    raise SystemExit(f"refusing config home {home}")
os.makedirs(home, exist_ok=True)
changed = []

for table, kind, target in (("sym-lib-table", "sym_lib_table", os.path.join(fab, "echoes_fab.kicad_sym")),
                            ("fp-lib-table", "fp_lib_table", os.path.join(fab, "echoes_fab.pretty"))):
    p = os.path.join(home, table)
    if not os.path.exists(p):
        shutil.copy(os.path.join(kicad, "share", "kicad", "template", table), p)
        changed.append(f"seeded {table}")
    txt = open(p, encoding="utf-8").read()
    uri = target.replace("\\", "/")
    entry = f'  (lib (name "echoes_fab")(type "KiCad")(uri "{uri}")(options "")(descr "Echoes fab parts (pcbsys lib-import)"))\n'
    if '(name "echoes_fab")' in txt:
        new = re.sub(r'  \(lib \(name "echoes_fab"\)[^\n]*\n', entry, txt)
    else:
        new = txt.rstrip().rstrip(")").rstrip() + "\n" + entry + ")\n"
    if new != txt:
        open(p, "w", encoding="utf-8").write(new)
        changed.append(f"{table}: echoes_fab -> {uri}")

cp = os.path.join(home, "kicad_common.json")
d = json.load(open(cp, encoding="utf-8")) if os.path.exists(cp) else {}
env = d.setdefault("environment", {})
vars_ = env.get("vars") or {}
want = os.path.join(fab, "echoes_fab.3dshapes")
if vars_.get("ECHOES_FAB_3D") != want:
    vars_["ECHOES_FAB_3D"] = want
    env["vars"] = vars_
    tmp = cp + ".tmp"
    json.dump(d, open(tmp, "w", encoding="utf-8"), indent=2)
    os.replace(tmp, cp)
    changed.append(f"kicad_common.json: ECHOES_FAB_3D={want}")
print("HEADLESS_CFG_OK", changed or "no change")
