"""pcbrun fixture: a stand-in for schematic.py (no KiCad). `[--no-check] [--out <dir>]`, SCHEMATIC_OK line,
build/sch/sch_report.json (or <out>/build_sch/). FAKE_SCH_MODE: ok | norewrite | fail."""
import json
import os
import pathlib
import sys

NAME = "FixtureBoard"
CIRC = pathlib.Path(__file__).resolve().parent.parent
SHEETS = [("Power", "sheets/01_power.kicad_sch", 2), ("MCU", "sheets/02_mcu.kicad_sch", 3)]


def main(check, out):
    mode = os.environ.get("FAKE_SCH_MODE", "ok")
    if mode == "norewrite":
        print("SCHEMATIC_OK {}")
        return 0
    proj = pathlib.Path(out).resolve() if out else CIRC
    build = proj / "build_sch" if out else CIRC / "build" / "sch"
    build.mkdir(parents=True, exist_ok=True)
    (proj / "sheets").mkdir(parents=True, exist_ok=True)
    root = ['(kicad_sch (version 20250114) (generator "fixture")',
            '  (title_block (title "FixtureBoard") (rev "r1.0"))']
    for name, file, _ in SHEETS:
        root.append('  (sheet (property "Sheetname" "%s") (property "Sheetfile" "%s"))' % (name, file))
        (proj / file).write_text('(kicad_sch (version 20250114) (generator "fixture") (sheet_name "%s"))\n' % name,
                                 encoding="utf-8")
    (proj / (NAME + ".kicad_sch")).write_text("\n".join(root) + "\n)\n", encoding="utf-8")
    (proj / (NAME + ".kicad_pro")).write_text(
        json.dumps({"erc": {"rule_severities": {"pin_not_driven": "ignore"}}}, indent=1) + "\n", encoding="utf-8")
    checks = None
    if check:
        ok = mode != "fail"
        (build / (NAME + ".pdf")).write_bytes(b"%PDF-1.4 fixture\n")
        (build / "svg").mkdir(exist_ok=True)
        for n in [NAME] + ["%s-%s" % (NAME, s[0]) for s in SHEETS]:
            (build / "svg" / (n + ".svg")).write_text("<svg/>\n", encoding="utf-8")
        (build / "sch.net").write_text("(export)\n", encoding="utf-8")
        (build / "erc.json").write_text('{"sheets": []}\n', encoding="utf-8")
        (build / "connectivity.json").write_text("{}\n", encoding="utf-8")
        checks = {"pass": ok, "erc": {"exit_code": 0, "violations": 0, "errors": 0, "warnings": 0},
                  "exports": {"pdf": 0, "svg": 0, "svg_files": 3, "netlist": 0},
                  "connectivity": {"pass": True, "pins": 10, "parts": 4},
                  "connectivity_default_build": {"pass": True, "pins": 10}}
    rep = {"sheets": [{"name": n, "file": f, "page": p} for n, f, p in SHEETS], "checks": checks}
    (build / "sch_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    ok = checks["pass"] if check else True
    print(("SCHEMATIC_OK " if ok else "SCHEMATIC_FAIL ") + json.dumps({"checks": checks}))
    return 0 if ok else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.exit(main("--no-check" not in a, a[a.index("--out") + 1] if "--out" in a else None))
