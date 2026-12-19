"""pcbrun fixture: a stand-in for kicad-cli (`version`, `sch export svg`, `sch erc`). Writes only where told."""
import json
import pathlib
import re
import sys


def main(a):
    if a[:1] == ["version"]:
        print("fixture-kicad-cli 9.0.0")
        return 0
    if a[:3] == ["sch", "export", "svg"]:
        out = pathlib.Path(a[a.index("--output") + 1])
        root = pathlib.Path(a[-1])
        out.mkdir(parents=True, exist_ok=True)
        (out / (root.stem + ".svg")).write_text("<svg/>\n", encoding="utf-8")
        for name in re.findall(r'\(property "Sheetname" "([^"]+)"\)', root.read_text(encoding="utf-8")):
            (out / ("%s-%s.svg" % (root.stem, name))).write_text("<svg/>\n", encoding="utf-8")
        return 0
    if a[:2] == ["sch", "erc"]:
        out = pathlib.Path(a[a.index("--output") + 1])
        out.write_text(json.dumps({"sheets": [{"path": "/", "violations": [
            {"severity": "error", "type": "pin_not_driven", "description": "fixture", "items": []}]}]}),
            encoding="utf-8")
        return 0
    print("fake kicad-cli: unsupported %s" % a, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
