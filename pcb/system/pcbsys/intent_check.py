"""G1 intent completeness from resolved/open markers in `<design>/00_intent/*.md` (read-only).

Marker contract (CONVENTIONS 3a), strongest first:
  1. Explicit:  <!-- pcbsys:item id=D16 status=open|resolved|deferred|physical [blocks=G2,G4] [waives=<G8 row>,...] -->
     Overrides any table row with the same id. `physical` = PENDING_PHYSICAL (listed, not a G1 blocker).
     `waives` names the G8 rows a RESOLVED decision accepts (pcbsys.budget waivers need exactly that binding).
  2. Decision tables: a markdown table whose header has a `Status` column (any cell containing
     "status"); rows whose first cell is a decision id (D1, D12b,...). The status cell decides:
     contains "resolved" -> resolved; "rejected" / "withdrawn" / "deferred" / "superseded" ->
     deferred; anything else (empty, "open", "pending", "owner") -> open.
  3. Inline tags: [MISSING] [OPEN] [TBD] -> open (id = file:line); [PHYS] -> physical. A legend
     line that defines two or more tags in bold (**[FACT]**... **[MISSING]**...) is skipped.
  Decision ids may be combined in one cell (D1/D1b/D1c). Code blocks are ignored.
G1 intent completeness passes only with zero open items. Nothing is inferred from prose.
"""

import pathlib
import re

EXPLICIT = re.compile(r"<!--\s*pcbsys:item\s+(.*?)-->")
KV = re.compile(r"(\w+)=([^\s]+)")
DEC_ID = re.compile(r"^\*{0,2}(D\d+[a-z]?(?:\s*/\s*D\d+[a-z]?)*)\*{0,2}$")
TAGS = ("[FACT]", "[CALC]", "[PROPOSAL]", "[MISSING]", "[PHYS]", "[OPEN]", "[TBD]")
LEGEND = re.compile(r"\*\*\[(FACT|CALC|PROPOSAL|MISSING|PHYS|OPEN|TBD)\]\*\*")
OPEN_TAGS = ("[MISSING]", "[OPEN]", "[TBD]")
STATUSES = ("open", "resolved", "deferred", "physical")


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _table_status(text):
    t = text.lower()
    if "resolved" in t:
        return "resolved"
    if any(w in t for w in ("rejected", "withdrawn", "deferred", "superseded")):
        return "deferred"
    return "open"


def scan_file(path):
    items, errors = [], []
    lines = pathlib.Path(path).read_text(encoding="utf-8").splitlines()
    status_col = None
    in_code = False
    for n, line in enumerate(lines, 1):
        where = "%s:%d" % (pathlib.Path(path).name, n)
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        for m in EXPLICIT.finditer(line):
            kv = dict(KV.findall(m.group(1)))
            if "id" not in kv or kv.get("status") not in STATUSES:
                errors.append("%s: malformed pcbsys:item marker %r" % (where, m.group(0)))
                continue
            items.append({"id": kv["id"], "status": kv["status"], "source": "marker", "where": where,
                          "file": pathlib.Path(path).name,
                          "blocks": [b for b in kv.get("blocks", "").split(",") if b],
                          "waives": [w for w in kv.get("waives", "").split(",") if w]})
        if line.lstrip().startswith("|"):
            cells = _cells(line)
            if status_col is None and any("status" in c.lower() for c in cells):
                status_col = next(i for i, c in enumerate(cells) if "status" in c.lower())
                continue
            if status_col is not None and cells and DEC_ID.match(cells[0]):
                st = _table_status(cells[status_col]) if status_col < len(cells) else "open"
                for did in re.split(r"\s*/\s*", DEC_ID.match(cells[0]).group(1)):
                    items.append({"id": did, "status": st, "source": "table", "where": where,
                                  "text": cells[status_col][:120] if status_col < len(cells) else ""})
        else:
            status_col = None
        if LEGEND.search(line) and sum(t in line for t in TAGS) >= 2:
            continue                      # the tag legend defines the tags; it is not an item
        for tag in OPEN_TAGS:
            if tag in line:
                items.append({"id": where, "status": "open", "source": "tag " + tag, "where": where,
                              "text": line.strip()[:160]})
        if "[PHYS]" in line:
            items.append({"id": where, "status": "physical", "source": "tag [PHYS]", "where": where,
                          "text": line.strip()[:160]})
    return items, errors


def check(intent_dir):
    intent_dir = pathlib.Path(intent_dir)
    files = sorted(intent_dir.glob("*.md"))
    all_items, errors = [], []
    for f in files:
        it, er = scan_file(f)
        all_items += it
        errors += er
    # explicit markers override table rows with the same id
    explicit = {i["id"] for i in all_items if i["source"] == "marker"}
    final = [i for i in all_items if not (i["source"] == "table" and i["id"] in explicit)]
    by = {s: [i for i in final if i["status"] == s] for s in STATUSES}
    return {"files": [f.name for f in files], "errors": errors,
            "counts": {s: len(v) for s, v in by.items()},
            "open": by["open"], "physical": by["physical"],
            "resolved_ids": sorted({i["id"] for i in by["resolved"]}),
            "resolved_markers": [i for i in by["resolved"] if i["source"] == "marker"],
            "complete": bool(files) and not errors and not by["open"]}
