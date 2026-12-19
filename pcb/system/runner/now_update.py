"""Manager helper for <D>/reports/current_tasks.json (the review page's "Now working on" panel).

Each task carries its progress updates as nested sub-bullets. One command per milestone, then the page is
regenerated:

    now_update.py --design ExampleMainPCB add "<task title prefix>" "<update text>" [--status running|next|waiting|blocked|done] [--eta "~20:50"]
    now_update.py --design ExampleMainPCB headline "<text>"
    now_update.py --design ExampleMainPCB task "<title>" "<detail>" [--status...] [--eta...]   (new task, or retitle)

The timestamp is the local clock; nothing here is a design or approval record (CONVENTIONS 4a.9).
"""
import argparse
import datetime
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
PCB = HERE.parent.parent

ORDER = {"running": 0, "next": 1, "waiting": 2, "blocked": 3, "done": 4}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--design", required=True)
    ap.add_argument("cmd", choices=("add", "headline", "task"))
    ap.add_argument("a")
    ap.add_argument("b", nargs="?")
    ap.add_argument("--status")
    ap.add_argument("--eta")
    ns = ap.parse_args(argv)
    p = PCB / ns.design / "reports" / "current_tasks.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    now = datetime.datetime.now().astimezone()
    d["updated"] = now.strftime("%Y-%m-%dT%H:%M:00%z")[:-2] + ":" + now.strftime("%z")[-2:]
    hhmm = now.strftime("%H:%M")
    if ns.cmd == "headline":
        d["headline"] = ns.a
    else:
        hits = [t for t in d["tasks"] if t["title"].lower().startswith(ns.a.lower())]
        if ns.cmd == "task":
            if hits:
                hits[0]["title"], hits[0]["detail"] = ns.a, ns.b or hits[0].get("detail", "")
                t = hits[0]
            else:
                t = {"title": ns.a, "status": ns.status or "running", "started": hhmm, "detail": ns.b or ""}
                d["tasks"].append(t)
        else:
            if len(hits) != 1:
                sys.exit("task prefix %r matches %d tasks" % (ns.a, len(hits)))
            t = hits[0]
            t.setdefault("updates", []).append({"t": hhmm, "text": ns.b})
        if ns.status:
            t["status"] = ns.status
            if ns.status == "done":
                t.pop("eta", None)
        if ns.eta:
            t["eta"] = ns.eta
    d["tasks"].sort(key=lambda t: ORDER.get(t.get("status"), 5))
    p.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    print("NOW_OK", d["updated"])


if __name__ == "__main__":
    main()
