"""approvals - owner records of the prototype approval process (CONVENTIONS 4a revision 2; implementation contract
CONVENTIONS 4a; usage, record kinds and what is implemented: APPROVALS.md beside this file).

    & $pcbsys_py -I -B -X utf8 "$PCB\\system\\runner\\approvals.py" decide <kind> --design D... [--dry-run]
    & $pcbsys_py -I -B -X utf8 "$PCB\\system\\runner\\approvals.py" status --design D [--preview P] [--json]
    & $pcbsys_py -I -B -X utf8 "$PCB\\system\\runner\\approvals.py" verify --design D

Writes ONLY <D>/reports/decisions/<YYYYMMDD_HHMMSS>_<kind>_<slug>.json (`decide`: write-once, temp + no-overwrite
rename, under the pcbrun runner lock) and flow_runs/pcbrun/<D>/<stamp>_approvals/derived/{status.json, sheets.md,
exceptions.md, readiness.md} (`status`). Never a byte in the design tree, 07_approval/, a preview or a seal. One
validator (`validate`) runs on write and on read, so a hand-edited or misplaced record is `invalid:...` and counts for
nothing. `stage_approval` also runs `pcbsys review record` (dry run first; nothing is written when pcbsys refuses).

Exit codes: 0 written / derived / every record valid; 1 refused (`PCBRUN ERROR:` on stderr) or, for `verify`, an invalid
record exists; 2 usage (argparse); 3 runner lock held; 4 `stage_approval`: `pcbsys review record` reports STALE at
birth (mirrored; no owner record written). Last stdout line: `PCBRUN:{"status", "exit_code", "run_dir", "record",
"records"}`.

Pure functions for the render / verify wiring : `sheet_identity` (the dependency
fingerprint of CONVENTIONS 4a.3 -> evidence/sheet_identity.json), `derive_status`, `render_sheet_status`,
`review_index_sections`, `safety_problems` / `safety_md`.

Configuration: APPROVALS_TRANSCRIPT_ROOT (REQUIRED for `decide`: the folder that holds the agent host's session
transcripts `.jsonl`; a response_ref outside it is refused). Test hooks (never needed for real runs): pcbrun's (ECHOES_REPO_ROOT, PCBRUN_PCBSYS_PY,
PCBRUN_PCBSYS_BOOT, pcbrun.EXEC).
"""

import argparse
import contextlib
import datetime
import json
import os
import pathlib
import re
import sys
import tempfile
import time

RUNNER_DIR = pathlib.Path(__file__).resolve().parent
SYSTEM_DIR = RUNNER_DIR.parent                       # pcb/system (the engine)
for _p in (str(SYSTEM_DIR), str(RUNNER_DIR)):         # -I drops the script dir
    if _p not in sys.path:
        sys.path.insert(0, _p)

from pcbsys import hooks, util  # noqa: E402
import pcbrun  # noqa: E402  (read-only helpers: pcbsys argv / EXEC, runner lock, verify-run lookup, G8 join)

SCHEMA_ID = "echoes.pcb.owner_record"
SCHEMA_VERSION = "1.0.0"
IDENTITY_SCHEMA_ID = "echoes.pcb.sheet_identity"
SAFETY_SCHEMA_ID = "echoes.pcb.safety"
KINDS = ("sheet_ack", "exception_accept", "stage_approval", "fab_authorization", "withdrawal")
# CONVENTIONS 4a.1 table: the sealed preview purposes each kind may bind (`diagnostic` allows nothing)
ALLOWED_PURPOSES = {"sheet_ack": ("owner_decision", "stage_approval"),
                    "exception_accept": ("owner_decision", "stage_approval"),
                    "stage_approval": ("stage_approval",),
                    "fab_authorization": ("stage_approval",),
                    "withdrawal": ("owner_decision", "stage_approval")}
DECISIONS_REL = "reports/decisions"
RECORD_NAME = re.compile(r"^(\d{8}_\d{6})_(%s)_(.+)\.json$" % "|".join(KINDS))
RECORD_MARKER = b"echoes.pcb.owner_record"
ENVELOPE = {"schema_id": str, "schema_version": str, "design_id": str, "kind": str, "record_id": str,
            "response_ref": dict, "response_evidence": dict, "quote": str, "decided_at": str, "recorded_at": str, "recorded_by": str,
            "artifact": (dict, type(None)), "supersedes": (str, type(None)), "scope": dict}
RESPONSE_KEYS = ("transcript", "message_uuid", "message_sha256", "message_time")
# the write-time snapshot of the owner's message: re-verified while
# the transcript line exists (a mismatch is a hard failure); when it is gone the record stands on the snapshot, noted
EVIDENCE_KEYS = ("transcript", "message_uuid", "timestamp", "text", "line_sha256")
ARTIFACT_KEYS = ("preview", "seal_record", "seal_id", "bundle_id", "purpose")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
MIN_QUOTE = 8
# a quote made only of these words (and punctuation) is a generic answer and records nothing (extensible)
GENERIC_WORDS = frozenset((
    "ok", "okay", "k", "kk", "fine", "looks", "look", "good", "great", "yes", "yep", "yeah", "y", "approved",
    "approve", "lgtm", "sure", "agreed", "agree", "all", "it", "is", "that", "s", "this", "thanks", "thank", "you",
    "go", "ahead", "so", "far", "seems", "very", "perfect", "correct", "right", "done", "please", "nice", "cool"))
# blocks inside a user message that the user did not type (pasted content, reminders, IDE / command context)
INJECTED_TAGS = ("pasted_content", "system-reminder", "ide_selection", "ide_opened_file", "ide_diagnostics",
                 "command-message", "command-name", "command-args", "local-command-stdout", "local-command-stderr",
                 "local-command-caveat", "task-notification", "bash-stdout", "bash-stderr", "user-prompt-submit-hook")
# the closing tag may repeat the attributes: the agent host writes `</pasted_content id="0402">` (four
# pasted blocks with one id and the owner's typed answers between them were all cut out until this allowed it)
_INJECTED = re.compile(r"<(%s)\b[^>]*>.*?</\1\b[^>]*>" % "|".join(re.escape(t) for t in INJECTED_TAGS), re.S)
_INJECTED_OPEN = re.compile(r"<(%s)\b[^>]*>" % "|".join(re.escape(t) for t in INJECTED_TAGS))
RG_IDS = ("RG-schematic", "RG-placement", "RG-layout", "RG-prefab")
RG_PREREQ = {"RG-schematic": ["G2", "G3", "G8"], "RG-placement": ["G4"], "RG-layout": ["G5", "G9", "G10"],
             "RG-prefab": ["G11"]}                   # CONVENTIONS 4 review table
SHEET_RGS = ("RG-schematic", "RG-prefab")           # every sheet acknowledged at its current identity
PACK_REQUIRED_PREFAB = ("limits.json", "limits.md", "safety.json", "safety.md", "rationale.md")
BLOCKS = ("fabrication", "first_power", "intended_use", "none")
TEST_OWNERS = ("designer", "bench", "vendor", "firmware")
SAFETY_STATUSES = ("mitigated", "pending_physical", "open")
EVIDENCE_KINDS = ("gate_row", "datasheet", "review", "bench_test", "vendor", "cad")
SAFETY_ITEM_KEYS = ("id", "concern", "hazard", "mitigation", "evidence", "blocks", "test_owner",
                    "acceptance_criteria", "status")
SAFETY_FORBIDDEN = frozenset(("by", "quote", "owner_quote", "accepted", "accepted_by", "approved", "approved_by",
                              "waived", "waiver", "decision", "decided_by"))
DERIVED_LABEL = "derived at run time from the owner records, not approvable content"
RENDER_LABEL = "derived at render time, not approvable content"
GENERATED_BANNER = "generated by pcbrun - do not hand-edit"
FINDINGS_GLOB = "*_agent_review_%s.json"            # reports/<stamp>_agent_review_<RG>.json (findings[] report)
EXIT_OK, EXIT_REFUSED, EXIT_USAGE, EXIT_LOCK, EXIT_STALE = 0, 1, 2, 3, 4


class Refusal(RuntimeError):
    """A refusal: nothing written (exit 1)."""


class TranscriptUnavailable(Refusal):
    """The transcript file or the referenced line is gone (a refusal at write; on read the snapshot stands, noted)."""


class StaleAtBirth(RuntimeError):
    """`pcbsys review record` reports STALE at birth (exit 4, mirrored); no owner record written."""


class IdentityError(RuntimeError):
    """A sheet identity cannot be computed from its inputs (missing / unreadable): never guessed."""


# --------------------------------------------------------------------------------------------- small helpers

def natkey(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(s))]


def try_json(p):
    try:
        return util.load_json(p)
    except (OSError, ValueError):
        return None


def repo_rel(p):
    try:
        return util.to_rel(p)
    except ValueError:
        return None


def from_repo(rel):
    return util.repo_root() / rel


def parse_iso(s):
    if not isinstance(s, str) or not s.strip():
        return None
    t = s.strip()
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    try:
        d = datetime.datetime.fromisoformat(t)
    except ValueError:
        return None
    return d if d.tzinfo is not None else None


def local_iso(s):
    d = parse_iso(s)
    return d.astimezone().replace(microsecond=0).isoformat() if d else None


def short(h, n=12):
    return h[:n] if isinstance(h, str) and h else "-"


def md_cell(x):
    return str(x if x is not None else "-").replace("|", "\\|").replace("\n", " ")


def record_id_of(rec):
    return util.sha256_canonical({k: v for k, v in rec.items() if k != "record_id"})


def design_path(design):
    try:
        d = util.design_dir(design)
    except ValueError as exc:
        raise Refusal(str(exc))
    if not d.is_dir():
        raise Refusal("design folder %s does not exist" % d)
    return d


def pcbsys_call(*args, timeout=600):
    """(exit code, stdout, stderr) of an isolated pcbsys command (pcbrun's argv + env; cwd a neutral temp dir)."""
    argv = pcbrun.pcbsys_argv(*args)
    rc, out, err, timed_out = pcbrun.EXEC(argv, hooks.launch_cwd(tempfile.gettempdir()), timeout,
                                          pcbrun.sub_env("pcbsys"))
    if timed_out:
        return None, out, (err or "") + "\n(timed out after %s s)" % timeout
    return rc, out, err


# --------------------------------------------------------------------------------------------- transcript

def projects_root():
    """The transcript root (APPROVALS_TRANSCRIPT_ROOT). No default: where an agent host keeps its transcripts is
    machine configuration, and guessing it would let a record bind to the wrong files."""
    env = os.environ.get("APPROVALS_TRANSCRIPT_ROOT")
    if not env:
        raise Refusal("APPROVALS_TRANSCRIPT_ROOT is not set: set it to the folder holding the agent host's "
                      "session transcripts (.jsonl) so a response_ref can be verified")
    return pathlib.Path(env).resolve()


def fold(s):
    return s.replace("\r\n", "\n")


def queued_command(line):
    """The `attachment` of a queued-command line (a message the user typed while a task ran:
    {"type": "attachment", "attachment": {"type": "queued_command", "prompt":...}}), else None."""
    a = line.get("attachment") if line.get("type") == "attachment" else None
    return a if isinstance(a, dict) and a.get("type") == "queued_command" else None


def message_text(line):
    """The text of a user line: string content, or the `text` parts of the content list joined with LF (a queued
    command: its prompt, the same way)."""
    q = queued_command(line)
    c = q.get("prompt") if q is not None else (line.get("message") or {}).get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(p["text"] for p in c if isinstance(p, dict) and p.get("type") == "text"
                         and isinstance(p.get("text"), str))
    return ""


def counted_text(text):
    """The user's own words: injected blocks cut out, each cut replaced by NUL so no quote can span it."""
    t = _INJECTED.sub("\x00", text)
    m = _INJECTED_OPEN.search(t)                     # an unterminated injected block runs to the end
    return t[:m.start()] + "\x00" if m else t


def not_typed_by_user(line):
    """None when the transcript line is a message the user typed; else why not (tool results, assistant text,
    task notifications, peer / system lines, injected meta lines, compact summaries, subagent sidechains). A queued
    command counts exactly like a user message when it is a prompt (`commandMode: prompt`) of `origin.kind: human`
    and not meta: the same line type also carries task notifications, peer messages and injected meta prompts."""
    q = queued_command(line)
    if q is not None:
        if line.get("isSidechain") or line.get("isMeta") or q.get("isMeta"):
            return "a queued command marked isMeta / isSidechain (injected or subagent content)"
        if q.get("commandMode") != "prompt":
            return "a queued %r, not a prompt the user typed" % q.get("commandMode")
        o = q.get("origin")
        kind = o.get("kind") if isinstance(o, dict) else None
        if kind != "human":
            return ("queued command origin.kind %r: only 'human' is a message the user typed (peer messages and "
                    "system lines never count)" % kind)
        if not isinstance(q.get("prompt"), (str, list)) or not message_text(line).strip():
            return "a queued command without prompt text"
        return None
    if line.get("type") != "user":
        return "type %r, not a user message" % line.get("type")
    m = line.get("message")
    if not isinstance(m, dict) or m.get("role") != "user":
        return "message.role is not 'user'"
    for flag in ("isMeta", "isCompactSummary", "isVisibleInTranscriptOnly", "isSidechain"):
        if line.get(flag):
            return "%s is set (injected, summary or subagent content, not typed by the user)" % flag
    c = m.get("content")
    if "toolUseResult" in line or line.get("sourceToolAssistantUUID") or (
            isinstance(c, list) and any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c)):
        return "a tool result"
    if not isinstance(c, (str, list)):
        return "content is neither text nor a list of parts"
    o = line.get("origin")
    kind = o.get("kind") if isinstance(o, dict) else None
    if kind != "human":
        return ("origin.kind %r: only 'human' is a message the user typed (task notifications, peer messages and "
                "system lines never count)" % kind)
    if not message_text(line).strip():
        return "no text"
    return None


def _message_identity(line):
    """What makes a transcript line one message: its type, timestamp, the message / attachment body, origin and the
    flags that decide whether the user typed it. The envelope (cwd, gitBranch, version, parentUuid, slug,...) is
    rewritten when the agent host re-logs a line after a compaction and is left out."""
    keys = ("type", "timestamp", "message", "attachment", "origin", "isMeta", "isCompactSummary",
            "isVisibleInTranscriptOnly", "isSidechain", "toolUseResult", "promptSource", "turnOrigin")
    return json.dumps({k: line.get(k) for k in keys}, sort_keys=True, ensure_ascii=False, default=str)


def _transcript_index(path, cache):
    """{uuid: [(line dict (user lines only; others reduced to their type), sha256 of the raw line bytes)]}. A line
    that does not parse but names a uuid is kept as `damaged line`: a damaged referenced line never vanishes."""
    key = os.path.normcase(str(path))
    if key not in cache:
        idx = {}
        with open(path, "rb") as fh:
            for raw in fh:
                line = raw.rstrip(b"\r\n")
                if not line.strip():
                    continue
                try:
                    d = json.loads(line.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    for u in re.findall(rb'"uuid"\s*:\s*"([^"]+)"', line):
                        idx.setdefault(u.decode("utf-8", "replace"), []).append(({"type": "damaged line"}, None))
                    continue
                u = d.get("uuid") if isinstance(d, dict) else None
                if isinstance(u, str):
                    keep = d.get("type") == "user" or queued_command(d) is not None
                    idx.setdefault(u, []).append((d if keep else {"type": d.get("type")}, util.sha256_bytes(line)))
        cache[key] = idx
    return cache[key]


def resolve_message(transcript, uuid, cache):
    """The user message `uuid` of `transcript`: {transcript, uuid, raw_text, text (LF-folded), counted, sha256,
    line_sha256, time, session}. TranscriptUnavailable: the file or the line is gone. Refusal: a path outside the
    operator'stranscript tree, unreadable, the uuid ambiguous or damaged, or not a message the user typed."""
    if not transcript or not uuid:
        raise Refusal("response_ref needs <transcript.jsonl>#<message uuid>")
    p = pathlib.Path(transcript)
    if not p.is_absolute():
        raise Refusal("response_ref transcript %s is not an absolute path" % transcript)
    root = projects_root()
    rp = p.resolve()
    try:
        rp.relative_to(root)
    except ValueError:
        raise Refusal("response_ref transcript %s is not under the operator's transcript tree (%s)"
                      % (rp, root))
    if rp.suffix != ".jsonl":
        raise Refusal("response_ref transcript %s is not a .jsonl file" % rp)
    if not rp.exists():
        raise TranscriptUnavailable("transcript %s no longer exists" % rp)
    try:
        idx = _transcript_index(rp, cache)
    except OSError as exc:
        raise Refusal("response_ref transcript %s is not readable: %s" % (rp, exc))
    hits = idx.get(uuid) or []
    if not hits:
        raise TranscriptUnavailable("uuid %s is not in %s" % (uuid, rp.name))
    if len(hits) > 1:
        # the agent host re-logs a message line after a context compaction (same uuid, same message and timestamp;
        # only the envelope such as `cwd` differs). Copies of ONE message count once; two different messages under
        # one uuid stay ambiguous.
        if len({_message_identity(h[0]) for h in hits}) > 1:
            raise Refusal("response_ref: uuid %s occurs %d times in %s with different content" % (uuid, len(hits), rp.name))
    line, line_sha = hits[0]
    why = not_typed_by_user(line)
    if why:
        raise Refusal("response_ref: line %s is not a message the user typed: %s" % (uuid, why))
    raw_text = message_text(line)
    text = fold(raw_text)
    return {"transcript": rp.as_posix(), "uuid": uuid, "raw_text": raw_text, "text": text,
            "counted": counted_text(text), "sha256": util.sha256_bytes(text.encode("utf-8")),
            "line_sha256": line_sha, "time": line.get("timestamp"), "session": line.get("sessionId")}


def snapshot_message(rec):
    """The message as the record's write-time snapshot holds it (the same shape as resolve_message)."""
    ev = rec["response_evidence"]
    text = fold(ev["text"])
    return {"transcript": ev["transcript"], "uuid": ev["message_uuid"], "raw_text": ev["text"], "text": text,
            "counted": counted_text(text), "sha256": util.sha256_bytes(text.encode("utf-8")),
            "line_sha256": ev["line_sha256"], "time": ev["timestamp"], "session": None}


def evidence_problems(ctx, rec, write, notes):
    """(snapshot message, problems). The snapshot must agree with response_ref; while the transcript line exists it
    is re-verified (raw line sha256 and text: a mismatch is a hard failure); when the transcript or the line is gone,
    a write is refused and a read stands on the snapshot with a note (never silently)."""
    ev, rr = rec["response_evidence"], rec["response_ref"]
    if sorted(ev) != sorted(EVIDENCE_KEYS) or not all(isinstance(ev[k], str) and ev[k] for k in EVIDENCE_KEYS) \
            or not HEX64.match(ev["line_sha256"]):
        return None, ["response_evidence must hold exactly %s (non-empty text; line_sha256 a sha256)"
                      % list(EVIDENCE_KEYS)]
    snap = snapshot_message(rec)
    probs = ["response_evidence.%s %r != response_ref.%s %r" % (a, ev[a], b, rr[b])
             for a, b in (("transcript", "transcript"), ("message_uuid", "message_uuid"), ("timestamp", "message_time"))
             if ev[a] != rr[b]]
    if snap["sha256"] != rr["message_sha256"]:
        probs.append("response_evidence.text does not hash to response_ref.message_sha256")
    try:
        live = resolve_message(rr["transcript"], rr["message_uuid"], ctx.transcripts)
    except TranscriptUnavailable as exc:
        if write:
            return snap, probs + ["response_ref: %s" % exc]
        if notes is not None:
            notes.append("transcript unavailable - verified at write %s (%s)" % (str(rec.get("recorded_at"))[:10], exc))
        return snap, probs
    except Refusal as exc:
        return snap, probs + ["response_ref: %s" % exc]
    if live["line_sha256"] != ev["line_sha256"]:
        probs.append("the transcript line differs from the write-time snapshot (line sha256 %s != %s)"
                     % (short(live["line_sha256"]), short(ev["line_sha256"])))
    if live["raw_text"] != ev["text"]:
        probs.append("the transcript message text differs from the write-time snapshot")
    return snap, probs


def is_generic(quote):
    words = re.findall(r"[a-z0-9]+", str(quote).lower())
    return not words or all(w in GENERIC_WORDS for w in words)


def quote_problem(quote):
    if quote is None or not str(quote).strip():
        return "no quote: the owner's exact words are required (--quote)"
    if len(str(quote).strip()) < MIN_QUOTE:
        return "quote %r is shorter than %d characters" % (quote, MIN_QUOTE)
    if is_generic(quote):
        return "quote %r is a generic answer (only words like ok / fine / looks good / yes / approved): it records " \
               "no decision" % quote
    return None


def literal_problem(msg, quote):
    q = fold(str(quote))
    if q in msg["counted"]:
        return None
    if q in msg["text"]:
        return "the quote occurs only inside content the user did not type (pasted content, a system reminder, IDE " \
               "or command context) of message %s" % msg["uuid"]
    return "the quote is not a literal substring of message %s (exact: no whitespace collapsing, no case folding)" \
           % msg["uuid"]


def _word_re(form):
    parts = [re.escape(x) for x in re.split(r"[\s_\-]+", str(form).strip()) if x]
    if not parts:
        return None
    return re.compile(r"(?<![A-Za-z0-9])" + r"[\s_\-]+".join(parts) + r"(?![A-Za-z0-9])", re.I)


def _names_any(text, forms):
    for f in forms:
        r = _word_re(f)
        if r is not None and r.search(text):
            return True
    return False


def sheet_forms(path, display=None):
    """The text forms by which a message may name a sheet: its file stem, the stem without its number, its title
    (sch_report name); `root` for the root sheet. Never a bare number (the preview counts
    pages, the files are numbered differently)."""
    stem = pathlib.PurePosixPath(path).stem
    m = re.match(r"^(\d+)_(.+)$", stem)
    forms = {stem, m.group(2) if m else "root"}
    if isinstance(display, str) and len(display.strip()) >= 3:
        forms.add(display.strip())
    return sorted(forms)


def names_sheet(text, path, display=None):
    return _names_any(text, sheet_forms(path, display))


def item_forms(kind, sid, rationale=""):
    """Forms by which a message may name an exception subject: its id, the short id (R14, J2), S-13 / S13, the
    finding group; plus plain-language names from rationale.md headings that name the id (`### <id> - <name>`)."""
    forms = {sid}
    if kind == "g8_row":
        m = re.match(r"^([A-Z]+\d+[a-z]?)_", sid)
        if m:
            forms.add(m.group(1))
    elif kind == "safety_item":
        m = re.match(r"^S-?(\d+)$", sid)
        if m:
            forms |= {"S-%s" % m.group(1), "S%s" % m.group(1)}
    elif kind == "finding_group":
        forms.add(sid.split(":", 1)[-1])
    ids = set(forms)
    for line in (rationale or "").splitlines():
        s = line.strip()
        if not s.startswith("#"):
            continue
        h = s.lstrip("#").strip()
        if " - " in h and _names_any(h.split(" - ", 1)[0], ids):
            name = h.split(" - ", 1)[1].split(":", 1)[0].strip()
            if len(name) >= 6:
                forms.add(name)
    return sorted(forms)


# --------------------------------------------------------------------------------------------- sheet identity
_HIER = re.compile(r'\((?:hierarchical_label|global_label)\s+"((?:[^"\\]|\\.)*)"')
_LOCAL = re.compile(r'\(label\s+"((?:[^"\\]|\\.)*)"')
_SHEET_PIN = re.compile(r'\(pin\s+"((?:[^"\\]|\\.)*)"\s+(?:input|output|bidirectional|tri_state|passive)\b')


def _unq(s):
    return s.replace('\\"', '"').replace("\\\\", "\\")


def root_rel(design):
    return "02_circuit/%s.kicad_sch" % design


def sheet_paths(ddir):
    """Design-relative paths of the current sheets: the root 02_circuit/<D>.kicad_sch + 02_circuit/sheets/*."""
    c = ddir / "02_circuit"
    out = [root_rel(ddir.name)] if (c / (ddir.name + ".kicad_sch")).is_file() else []
    return out + ["02_circuit/sheets/" + p.name for p in sorted((c / "sheets").glob("*.kicad_sch"), key=lambda q: q.name)]


def parse_sheet(path, is_root):
    """(refs, labels) of one.kicad_sch: refs of its symbol instances (render_bundle.symbols, lib cache skipped),
    labels = hierarchical + global labels (root: also local labels and sheet pins)."""
    import render_bundle as rb                        # lazy: render_bundle may be the caller
    refs = sorted({s["ref"] for s in rb.symbols(path) if s["ref"] and not s["ref"].startswith("#")}, key=natkey)
    text = rb._strip_lib_symbols(pathlib.Path(path).read_text(encoding="utf-8"))
    labels = {_unq(m.group(1)) for m in _HIER.finditer(text)}
    if is_root:
        labels |= {_unq(m.group(1)) for m in _LOCAL.finditer(text)}
        labels |= {_unq(m.group(1)) for m in _SHEET_PIN.finditer(text)}
    return refs, sorted(labels, key=natkey)


def verify_run_variants(verify_run_dir, pcb_dir):
    """[(variant name, source_manifest dict)]: `default` (the design build) is added by the caller; these are the
    stage-20 variants of the verify run (names as stage 20 recorded them)."""
    rec = try_json(pathlib.Path(verify_run_dir) / "stages" / "20_variants.json")
    if rec is None:
        raise IdentityError("verify run %s has no readable stages/20_variants.json (variants unknown)" % verify_run_dir)
    out = []
    for v in (rec.get("facts") or {}).get("variants") or []:
        name = v.get("name") or v.get("override")
        if not v.get("build"):
            raise IdentityError("variant %s has no build in the verify run" % name)
        p = pathlib.Path(v["build"])
        p = p if p.is_absolute() else pathlib.Path(pcb_dir) / p
        sm = try_json(p / "source_manifest.json")
        if not isinstance(sm, dict):
            raise IdentityError("variant %s: %s unreadable" % (name, p / "source_manifest.json"))
        out.append((str(name), sm))
    return out


def verify_run_g8_check(verify_run_dir):
    """The verify run's G8 evidence (render_bundle.find_raw rule: shallowest raw/**/*g8_budget_check*.json)."""
    raw = pathlib.Path(verify_run_dir) / "raw"
    if not raw.is_dir():
        return None
    c = sorted(raw.rglob("*g8_budget_check*.json"),
               key=lambda p: (len(p.relative_to(raw).parts), p.relative_to(raw).as_posix()))
    return c[0] if c else None


def row_refs(row, known):
    """The refs a G8 row names: its `refs` list when it has one; else every design ref named in its id and values
    (a leading requirement id such as R14_ / R09_ is a requirement, not a resistor). budget.py has no ref binding."""
    if isinstance(row.get("refs"), list):
        return sorted({r for r in row["refs"] if isinstance(r, str)}, key=natkey)
    texts = [re.sub(r"^R\d+(?:-\d+)?_", "", str(row.get("id") or ""))]        # R14_ / R1-01_ = requirement ids
    texts += pcbrun.flatten_strings({k: v for k, v in row.items() if k != "id"})
    toks = set()
    for s in texts:
        for t in re.findall(r"(?<![A-Za-z0-9])[A-Za-z]+\d+|(?<=\d)[A-Za-z]+\d+", s):   # U2, TH1; q4q5 -> q4, q5
            toks |= {t, t.upper()}
    return sorted((t for t in toks if t in known), key=natkey)


def _limit_entry(row):
    op, val, _, _ = pcbrun.limit_margin(row)
    return {"op": row.get("op") or op, "value": val, "unit": row.get("unit")}


def sheet_identity(design_dir, verify_run_dir, pngs=None):
    """The per-sheet carry-forward identity of CONVENTIONS 4a.3 / contract section 6 (evidence/sheet_identity.json).
    pngs: {design-relative sheet path: (preview png path, sha256)} (render time; evidence only, never a key).
    Deterministic: the same design + verify run give the same bytes. IdentityError when an input is missing."""
    ddir = pathlib.Path(design_dir)
    design = ddir.name
    vr = pathlib.Path(verify_run_dir)
    paths = sheet_paths(ddir)
    if root_rel(design) not in paths:
        raise IdentityError("no root schematic %s" % root_rel(design))
    rep = try_json(vr / "raw" / "sch_report.json") or try_json(ddir / "02_circuit" / "build" / "sch" / "sch_report.json")
    names = {root_rel(design): ("Root", 1)}
    for s in (rep or {}).get("sheets") or []:
        if isinstance(s, dict) and s.get("file"):
            names["02_circuit/" + s["file"]] = (s.get("name"), s.get("page"))
    default = try_json(ddir / "02_circuit" / "build" / "source_manifest.json")
    if not isinstance(default, dict):
        raise IdentityError("02_circuit/build/source_manifest.json unreadable")
    variants = [("default", default)] + verify_run_variants(vr, ddir.parent)
    parsed = {p: parse_sheet(ddir / p, p == root_rel(design)) for p in paths}
    ref_sheet = {}
    for p in paths:
        for r in parsed[p][0]:
            ref_sheet.setdefault(r, p)
    net_pins = {}
    for ref, ent in default.items():
        for pin, net in ((ent or {}).get("pins") or {}).items():
            if net:
                net_pins.setdefault(net, []).append((ref, str(pin)))
    known = set(default) | set(ref_sheet)
    g8p = verify_run_g8_check(vr)
    g8 = try_json(g8p) if g8p else None
    if g8p and not isinstance(g8, dict):
        raise IdentityError("%s unreadable" % g8p)
    lim_doc = try_json(ddir / "04_checks" / "g8_limits.json") or {}
    by_key = {e["key"]: e for e in lim_doc.get("limits") or [] if isinstance(e, dict) and e.get("key")}
    keymap, _ = pcbrun.g8_row_limit_keys(SYSTEM_DIR / "pcbsys" / "budget.py")
    rows = []
    for r in (g8 or {}).get("rows") or []:
        if not isinstance(r, dict) or not r.get("id"):
            continue
        named = {s for s in pcbrun.flatten_strings({k: v for k, v in r.items() if k != "detail"}) if s in by_key}
        keys = sorted(named | set(keymap.get(r["id"], [])))
        rows.append((row_refs(r, known), {
            "row": r["id"], "limit": _limit_entry(r), "stated": r.get("stated"),
            "limits": [{"key": k, "value": (by_key.get(k) or {}).get("value"), "unit": (by_key.get(k) or {}).get("unit")}
                       for k in keys]}))
    sheets = []
    for p in paths:
        refs, labels = parsed[p]
        nets = {}
        for lab in labels:
            net = lab if lab in net_pins else (lab.lstrip("/") if lab.lstrip("/") in net_pins else lab)
            far = [[ref_sheet.get(ref, "(no sheet)"), ref, pin] for ref, pin in net_pins.get(net, [])
                   if ref_sheet.get(ref) != p]
            nets[lab] = sorted(far, key=lambda x: (x[0], natkey(x[1]), natkey(x[2])))
        refmap = {}
        for ref in refs:
            per = {}
            for vname, sm in variants:
                e = sm.get(ref)
                per[vname] = ({"value": e.get("value"), "footprint": e.get("footprint"), "supplier_pn": e.get("supplier_pn"),
                               "dnp": bool(e.get("dnp"))} if isinstance(e, dict) else {"absent": True})
            refmap[ref] = per
        mine = set(refs)
        lrows = sorted((x for rr, x in rows if mine.intersection(rr)), key=lambda x: natkey(x["row"]))
        dep = {"inter_sheet_nets": nets, "refs": refmap, "limits_rows": lrows}
        name, page = names.get(p, (None, None))
        png = (pngs or {}).get(p) or (None, None)
        sheets.append({"path": p, "name": name, "page": page, "sch_sha256": util.sha256_file(ddir / p),
                       "png": png[0], "png_sha256": png[1], "dep_fingerprint": util.sha256_canonical(dep), "dep": dep})
    return {"schema_id": IDENTITY_SCHEMA_ID, "schema_version": "1.0.0", "design": design,
            "rule": "dep_fingerprint = sha256 of canonical JSON of `dep` (CONVENTIONS 4a.3): inter_sheet_nets = far "
                    "ends [sheet, ref, pin] of every hierarchical / global label net NOT on the sheet (root: local "
                    "labels and sheet pins); refs = value / footprint / supplier_pn / dnp per variant; limits_rows = G8 rows "
                    "naming a ref of the sheet (limit, stated, joined g8_limits.json keys; never a status). The PNG "
                    "sha256 is evidence of what was shown, never a key.",
            "verify_run": repo_rel(vr) or vr.as_posix(),
            "variants": [v for v, _ in variants],
            "g8_check": {"path": repo_rel(g8p) or g8p.as_posix(), "sha256": util.sha256_file(g8p)} if g8p else None,
            "sheets": sheets}


def sheet_identity_bytes(design_dir, verify_run_dir, pages, outputs):
    """render_bundle hook: evidence/sheet_identity.json bytes from its page list and content-output hashes."""
    pngs = {p["file"]: (p["png"], outputs.get(p["png"])) for p in pages}
    return util.dumps_json(sheet_identity(design_dir, verify_run_dir, pngs))


def record_path(key, ddir):
    """A stage-record path key -> absolute path (render_bundle.resolve_record_path rule: repo-relative
    `pcb/...`, design-relative, pcb-relative, or absolute; forward or back slashes)."""
    k = str(key).replace("\\", "/")
    if re.match(r"^[A-Za-z]:/", k) or k.startswith("/"):
        return pathlib.Path(k)
    ddir = pathlib.Path(ddir)
    cands = ([ddir.parent.parent / k] if k.startswith("pcb/") else []) + [ddir / k, ddir.parent / k,
                                                                                  ddir.parent.parent / k]
    return next((c for c in cands if c.is_file()), cands[0])


def verify_run_problems(design, vr):
    """[] when the verify run is current for sheet identity: stages 10, 20, 40 PASS, every file they recorded still
    has the LATEST hash the run recorded for it (stage order, outputs after inputs: a file a later stage regenerates,
    e.g. lib/<D>_local.kicad_sym, is not an edit; pcbrun preview_preconditions rule), and every current sheet file
    among stage 40's outputs."""
    if vr is None:
        return ["no verify run under flow_runs/pcbrun/%s/" % design]
    ddir = util.design_dir(design)
    latest, recs = {}, {}
    for sp in sorted((pathlib.Path(vr) / "stages").glob("*.json"), key=lambda q: q.name):
        rec = try_json(sp)
        if not isinstance(rec, dict):
            continue
        recs[sp.stem] = rec
        for part in ("inputs", "outputs"):
            for k, h in (rec.get(part) or {}).items():
                latest[os.path.normcase(str(record_path(k, ddir)))] = h
    out = []
    for s in ("10_circuit_default", "20_variants", "40_schematic"):
        rec = recs.get(s)
        if rec is None:
            out.append("stage %s missing" % s)
            continue
        if pcbrun.eff(rec) != "PASS":
            out.append("stage %s is %s" % (s, pcbrun.eff(rec)))
        bad = []
        for k in list(rec.get("inputs") or {}) + list(rec.get("outputs") or {}):
            p = record_path(k, ddir)
            if not p.is_file():
                bad.append("%s missing" % k)
            elif util.sha256_file(p) != latest[os.path.normcase(str(p))]:
                bad.append("%s changed" % k)
        if bad:
            out.append("stage %s: %s" % (s, sorted(set(bad))[:5]))
        if s == "40_schematic":
            known = {os.path.normcase(str(record_path(k, ddir))) for k in (rec.get("outputs") or {})}
            late = [p for p in sheet_paths(ddir) if os.path.normcase(str(ddir / p)) not in known]
            if late:
                out.append("sheet file(s) not hashed by the verify run: %s" % late)
    return out


# --------------------------------------------------------------------------------------------- safety register

def safety_problems(doc, design=None):
    """Problems of a `safety.json` (schema echoes.pcb.safety/1, CONVENTIONS 4a.4); [] = valid. Closed world: no
    decision, owner quote or `by` anywhere; an item without evidence is `open`, never mitigated."""
    if not isinstance(doc, dict):
        return ["safety.json is not a JSON object"]
    probs = []
    extra = sorted(set(doc) - {"schema_id", "schema_version", "design_id", "items", "note"})
    if extra:
        probs.append("unknown top-level field(s) %s" % extra)
    if doc.get("schema_id") != SAFETY_SCHEMA_ID:
        probs.append("schema_id %r != %r" % (doc.get("schema_id"), SAFETY_SCHEMA_ID))
    if not re.match(r"^1\.\d+\.\d+$", str(doc.get("schema_version") or "")):
        probs.append("schema_version %r is not 1.x.y" % doc.get("schema_version"))
    if design is not None and doc.get("design_id") != design:
        probs.append("design_id %r != %r" % (doc.get("design_id"), design))
    items = doc.get("items")
    if not isinstance(items, list):
        return probs + ["`items` must be a list"]

    def forbidden(x, where):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in SAFETY_FORBIDDEN:
                    probs.append("%s: field %r (a decision / owner quote never sits in the register)" % (where, k))
                forbidden(v, where)
        elif isinstance(x, list):
            for v in x:
                forbidden(v, where)

    seen = set()
    for i, it in enumerate(items):
        where = "item %d" % i
        if not isinstance(it, dict):
            probs.append("%s is not an object" % where)
            continue
        iid = it.get("id")
        where = "item %s" % iid if isinstance(iid, str) else where
        if not isinstance(iid, str) or not re.match(r"^S-\d+$", iid):
            probs.append("%s: id %r is not S-<n>" % (where, iid))
        elif iid in seen:
            probs.append("%s: duplicate id" % where)
        seen.add(iid)
        extra = sorted(set(it) - set(SAFETY_ITEM_KEYS) - {"note"})
        if extra:
            probs.append("%s: unknown field(s) %s" % (where, extra))
        for k in ("concern", "hazard", "mitigation", "acceptance_criteria"):
            if not isinstance(it.get(k), str) or not it.get(k).strip():
                probs.append("%s: `%s` must be a non-empty string" % (where, k))
        for k, allowed in (("blocks", BLOCKS), ("test_owner", TEST_OWNERS), ("status", SAFETY_STATUSES)):
            if it.get(k) not in allowed:
                probs.append("%s: %s %r not in %s" % (where, k, it.get(k), list(allowed)))
        ev = it.get("evidence")
        if not isinstance(ev, list):
            probs.append("%s: `evidence` must be a list" % where)
            ev = []
        for e in ev:
            if not (isinstance(e, dict) and e.get("kind") in EVIDENCE_KINDS and isinstance(e.get("ref"), str)
                    and e["ref"].strip() and set(e) <= {"kind", "ref"}):
                probs.append("%s: evidence entry %r must be {kind: %s, ref: <text>}" % (where, e, "|".join(EVIDENCE_KINDS)))
        if not ev and it.get("status") in ("mitigated", "pending_physical"):
            probs.append("%s: status %s without evidence (no evidence = open, never mitigated)" % (where, it.get("status")))
        forbidden(it, where)
    return probs


def safety_md(doc):
    """07_approval/safety.md generated from safety.json (stage 90 hook): summary per `blocks` class + the register."""
    items = [i for i in doc.get("items") or [] if isinstance(i, dict)]
    L = [GENERATED_BANNER, "", "# %s - safety register (generated from safety.json)" % doc.get("design_id"), "",
         "Generated from `07_approval/safety.json` (schema %s %s). Data, not a decision: no owner quote, no approval; "
         "what the owner decided lives only in the owner records." % (doc.get("schema_id"), doc.get("schema_version")), "",
         "## Summary per blocks class", "", "| blocks | open | pending_physical | mitigated |", "| --- | --- | --- | --- |"]
    for b in BLOCKS:
        ids = {s: [i["id"] for i in items if i.get("blocks") == b and i.get("status") == s] for s in SAFETY_STATUSES}
        L.append("| %s | %s | %s | %s |" % (b, ", ".join(ids["open"]) or "-", ", ".join(ids["pending_physical"]) or "-",
                                           ", ".join(ids["mitigated"]) or "-"))
    L += ["", "## Register", "",
          "| id | concern | hazard | mitigation | evidence | blocks | test owner | acceptance criteria | status |",
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for i in sorted(items, key=lambda x: natkey(x.get("id"))):
        ev = "; ".join("%s: %s" % (e.get("kind"), e.get("ref")) for e in i.get("evidence") or [] if isinstance(e, dict))
        L.append("| %s |" % " | ".join(md_cell(x) for x in (i.get("id"), i.get("concern"), i.get("hazard"),
                                                             i.get("mitigation"), ev or "none", i.get("blocks"),
                                                             i.get("test_owner"), i.get("acceptance_criteria"),
                                                             i.get("status"))))
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------------------------- context + artifacts

class Ctx(object):
    """Caches for one invocation (transcripts, verified previews, loaded docs)."""

    def __init__(self, design):
        self.design = design
        self.ddir = design_path(design)
        self.transcripts = {}
        self.artifacts = {}
        self.docs = {}


def preview_docs(ctx, folder):
    """{hashes: {rel: {sha256, bytes}}, bundle, identity, approval: {name: sha256}} of a preview folder (read)."""
    key = os.path.normcase(str(folder))
    if key not in ctx.docs:
        folder = pathlib.Path(folder)
        h = try_json(folder / "hashes.json")
        files = h.get("files") if isinstance(h, dict) and isinstance(h.get("files"), dict) else {}
        ctx.docs[key] = {"folder": folder, "hashes": files, "bundle": try_json(folder / "evidence" / "bundle.json"),
                         "identity": try_json(folder / "evidence" / "sheet_identity.json"),
                         "approval": {k[len("approval/"):]: (v or {}).get("sha256") for k, v in files.items()
                                      if k.startswith("approval/")}}
    return ctx.docs[key]


def check_artifact(ctx, artifact):
    """(artifact identity {preview, seal_record, seal_id, bundle_id, purpose}, docs) of a sealed preview; Refusal
    when it is not a folder directly under <D>/reports/previews/, has no seal record, differs from its seal
    (`pcbsys preview verify` exit != 0) or has no evidence/bundle.json purpose + bundle_id. Cached per folder."""
    p = pathlib.Path(artifact)
    folder = (p if p.is_absolute() else util.repo_root() / p).resolve()
    key = os.path.normcase(str(folder))
    if key in ctx.artifacts:
        res = ctx.artifacts[key]
        if isinstance(res, str):
            raise Refusal(res)
        return res
    try:
        res = _check_artifact(ctx, folder)
    except Refusal as exc:
        ctx.artifacts[key] = str(exc)
        raise
    ctx.artifacts[key] = res
    return res


def _check_artifact(ctx, folder):
    previews = (ctx.ddir / "reports" / "previews").resolve()
    if folder.parent != previews:
        raise Refusal("artifact %s is not a preview folder of %s (must lie directly under %s)"
                      % (folder, ctx.design, previews))
    if not folder.is_dir():
        raise Refusal("artifact %s is not a folder" % folder)
    rc, out, err = pcbsys_call("preview", "verify", str(folder), "--design", ctx.design)
    if rc != 0:
        raise Refusal("artifact %s: `pcbsys preview verify` exit %s: %s" % (folder.name, rc,
                                                                          (err or out or "").strip()[-600:]))
    from pcbsys import preview as pv
    try:
        seal_rel, seal = pv.find(ctx.design, folder)
    except (pv.SealError, ValueError, OSError) as exc:
        raise Refusal("artifact %s: seal: %s" % (folder.name, exc))
    if seal is None:
        raise Refusal("artifact %s has no seal record" % folder.name)
    docs = preview_docs(ctx, folder)
    b = docs["bundle"]
    if not isinstance(b, dict) or not b.get("bundle_id") or not b.get("purpose"):
        raise Refusal("artifact %s: evidence/bundle.json has no bundle_id / purpose" % folder.name)
    return ({"preview": util.to_rel(folder), "seal_record": seal_rel, "seal_id": seal.get("seal_id"),
             "bundle_id": b["bundle_id"], "purpose": b["purpose"]}, docs)


# --------------------------------------------------------------------------------------------- validator

def subject_key(rec):
    s = rec.get("scope") or {}
    k = rec.get("kind")
    if k == "sheet_ack":
        return ("sheet", s.get("sheet"))
    if k == "exception_accept":
        sub = s.get("subject") or {}
        return ("exception", sub.get("kind"), sub.get("id"))
    if k == "stage_approval":
        return ("stage", s.get("review"))
    if k == "fab_authorization":
        return ("fab", (s.get("package") or {}).get("path"))
    return ("withdrawal", s.get("withdraws"))


def expected_slug(rec):
    s, k = rec.get("scope") or {}, rec.get("kind")
    if k == "sheet_ack":
        slug = pathlib.PurePosixPath(str(s.get("sheet"))).stem
    elif k == "exception_accept":
        slug = str((s.get("subject") or {}).get("id"))
    elif k == "stage_approval":
        slug = str(s.get("review"))
    elif k == "fab_authorization":
        slug = pathlib.PurePosixPath(str((s.get("package") or {}).get("path"))).name
    else:
        slug = str(s.get("withdraws"))[:12]
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", slug)


class Prior(object):
    """The valid records that come before the one being validated (file order), for supersedes / withdraws."""

    def __init__(self, recs=()):
        self.by_id, self.withdrawn, self.superseded = {}, set(), set()
        for r in recs:
            self.add(r)

    def add(self, rec):
        self.by_id[rec["record_id"]] = rec
        if rec["kind"] == "withdrawal":
            self.withdrawn.add(rec["scope"]["withdraws"])
        if rec.get("supersedes"):
            self.superseded.add(rec["supersedes"])


def envelope_problems(design, rec):
    if not isinstance(rec, dict):
        return ["not a JSON object"]
    probs = []
    missing = [k for k in ENVELOPE if k not in rec]
    if missing:
        return ["missing field(s) %s" % missing]
    extra = sorted(set(rec) - set(ENVELOPE))
    if extra:
        probs.append("unknown field(s) %s" % extra)
    for k, t in ENVELOPE.items():
        if not isinstance(rec[k], t):
            probs.append("field %s has the wrong type" % k)
    if probs:
        return probs
    if rec["schema_id"] != SCHEMA_ID or rec["schema_version"] != SCHEMA_VERSION:
        probs.append("schema %s %s != %s %s" % (rec["schema_id"], rec["schema_version"], SCHEMA_ID, SCHEMA_VERSION))
    if rec["kind"] not in KINDS:
        probs.append("unknown kind %r" % rec["kind"])
    if rec["design_id"] != design:
        probs.append("design_id %r != %r" % (rec["design_id"], design))
    if rec["record_id"] != record_id_of(rec):
        probs.append("record_id mismatch (the record was changed after it was written)")
    rr = rec["response_ref"]
    if sorted(rr) != sorted(RESPONSE_KEYS) or not all(isinstance(rr[k], str) and rr[k] for k in RESPONSE_KEYS):
        probs.append("response_ref must hold exactly %s (non-empty strings)" % list(RESPONSE_KEYS))
    elif not HEX64.match(rr["message_sha256"]):
        probs.append("response_ref.message_sha256 is not a sha256")
    for k in ("decided_at", "recorded_at"):
        if parse_iso(rec[k]) is None:
            probs.append("%s %r is not an ISO time with offset" % (k, rec[k]))
    mt = parse_iso(rr.get("message_time"))
    if not probs and (mt is None or parse_iso(rec["decided_at"]) != mt.replace(microsecond=0)):
        probs.append("decided_at %s is not the message time %s (seconds)" % (rec["decided_at"], rr["message_time"]))
    if not rec["recorded_by"].strip():
        probs.append("recorded_by is empty")
    art = rec["artifact"]
    if art is None:
        if rec["kind"] != "withdrawal":
            probs.append("artifact is required for %s" % rec["kind"])
    elif sorted(art) != sorted(ARTIFACT_KEYS) or not all(isinstance(art[k], str) and art[k] for k in ARTIFACT_KEYS):
        probs.append("artifact must hold exactly %s" % list(ARTIFACT_KEYS))
    if rec["supersedes"] is not None and rec["kind"] == "withdrawal":
        probs.append("a withdrawal cannot supersede")
    return probs


def validate(ctx, rec, prior, skip_pcbsys_record=False, write=False, notes=None):
    """[] when `rec` is a valid owner record, else the problems. The same rules on write and on read: envelope,
    response_evidence (the write-time snapshot; re-verified against the transcript line while it exists), the quote
    unchanged in the user's own words of that message, artifact (sealed, equal to its seal, seal_id / bundle_id /
    purpose), scope against the evidence, supersedes / withdraws against `prior`. `write`: the transcript line must
    exist. `notes` (a list) receives `transcript unavailable - verified at write <date>` on read."""
    probs = envelope_problems(ctx.design, rec)
    if probs:
        return probs
    kind = rec["kind"]
    p = quote_problem(rec["quote"])
    if p:
        return ["quote: %s" % p]
    msg, probs = evidence_problems(ctx, rec, write, notes)
    if msg is None or probs:
        return probs
    p = literal_problem(msg, rec["quote"])
    if p:
        probs.append("quote: %s" % p)
    docs = None
    if rec["artifact"] is not None:
        try:
            cur, docs = check_artifact(ctx, rec["artifact"]["preview"])
        except Refusal as exc:
            return probs + ["artifact: %s" % exc]
        for k in ARTIFACT_KEYS:
            if rec["artifact"][k] != cur[k]:
                probs.append("artifact.%s %r != %r (sealed preview)" % (k, rec["artifact"][k], cur[k]))
        if cur["purpose"] not in ALLOWED_PURPOSES[kind]:
            probs.append("artifact purpose %r cannot answer a %s (allowed: %s; diagnostic answers nothing)"
                         % (cur["purpose"], kind, list(ALLOWED_PURPOSES[kind])))
    if probs:
        return probs
    try:
        probs += SCOPE_CHECKS[kind](ctx, rec, msg, docs, prior, skip_pcbsys_record)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:     # a hand-made scope: invalid, never a crash
        probs.append("scope malformed: %s: %s" % (type(exc).__name__, exc))
    sup = rec["supersedes"]
    if sup is not None:
        old = prior.by_id.get(sup)
        if old is None:
            probs.append("supersedes %s: no earlier valid record with that id" % short(sup))
        elif sup in prior.withdrawn:
            probs.append("supersedes %s: that record is withdrawn" % short(sup))
        elif sup in prior.superseded:
            probs.append("supersedes %s: that record is already superseded (supersede the newest)" % short(sup))
        elif old["kind"] != kind or subject_key(old) != subject_key(rec):
            probs.append("supersedes %s: a record of another kind / subject (%s %s)" % (short(sup), old["kind"],
                                                                                     subject_key(old)[1:]))
    return probs


def _keys_exact(scope, want, optional=()):
    got = set(scope)
    miss = sorted(set(want) - got)
    extra = sorted(got - set(want) - set(optional))
    out = []
    if miss:
        out.append("scope missing %s" % miss)
    if extra:
        out.append("scope has unknown field(s) %s" % extra)
    return out


def _scope_sheet_ack(ctx, rec, msg, docs, prior, _skip):
    s = rec["scope"]
    subj = s.get("subject")
    if subj == "sheet":
        probs = _keys_exact(s, ("subject", "sheet", "sch_sha256", "dep_fingerprint", "shown_png", "batch"))
    elif subj == "removed_sheet":
        probs = _keys_exact(s, ("subject", "sheet", "last_acknowledged", "absent_in", "batch"))
    else:
        return ["scope.subject %r is not sheet / removed_sheet" % subj]
    if probs:
        return probs
    path = s["sheet"]
    ident = (docs or {}).get("identity")
    if not isinstance(ident, dict) or not isinstance(ident.get("sheets"), list):
        return ["the preview has no evidence/sheet_identity.json: it cannot bind a sheet_ack"]
    entries = {e.get("path"): e for e in ident["sheets"] if isinstance(e, dict)}
    display = None
    if subj == "sheet":
        e = entries.get(path)
        if e is None:
            return ["sheet %s is not listed in the preview's evidence/sheet_identity.json" % path]
        display = e.get("name")
        if s["sch_sha256"] != e.get("sch_sha256") or s["dep_fingerprint"] != e.get("dep_fingerprint"):
            probs.append("sch_sha256 / dep_fingerprint differ from the preview's evidence/sheet_identity.json")
        png = s["shown_png"]
        want = (docs["hashes"].get(e.get("png") or "") or {}).get("sha256")
        if not isinstance(png, dict) or png.get("path") != e.get("png") or png.get("sha256") != want \
                or want != e.get("png_sha256"):
            probs.append("shown_png %r != the preview's rendered page %s (%s)" % (png, e.get("png"), short(want)))
    else:
        if path in entries:
            probs.append("sheet %s is present in the preview: not removed there" % path)
        if s["absent_in"] != rec["artifact"]["preview"]:
            probs.append("absent_in %r is not the artifact preview" % s["absent_in"])
        la = s["last_acknowledged"]
        old = prior.by_id.get((la or {}).get("record_id")) if isinstance(la, dict) else None
        if old is None or old["kind"] != "sheet_ack" or old["scope"].get("subject") != "sheet" \
                or old["scope"].get("sheet") != path:
            probs.append("last_acknowledged must name an earlier valid sheet_ack of %s" % path)
        elif la.get("sch_sha256") != old["scope"]["sch_sha256"] or la.get("dep_fingerprint") != old["scope"][
                "dep_fingerprint"] or sorted(la) != ["dep_fingerprint", "record_id", "sch_sha256"]:
            probs.append("last_acknowledged identity differs from record %s" % short(old["record_id"]))
    b = s["batch"]
    stem = pathlib.PurePosixPath(path).stem
    if not (isinstance(b, dict) and sorted(b) == ["names", "total_records"] and isinstance(b["names"], list)
            and b.get("total_records") == len(b["names"]) and stem in b["names"]):
        probs.append("batch must be {names: [...], total_records: len(names)} and name %s" % stem)
    if not names_sheet(msg["counted"], path, display):
        probs.append("the message does not name sheet %s (stem, name or file number): a batch answer acknowledges only "
                     "the sheets it names" % stem)
    return probs


def newest_g8_record(ddir):
    """(repo-relative g8_budget_check.json path, sha256, doc) of the newest reports/gates/*_G8 record, or None."""
    gd = ddir / "reports" / "gates"
    cands = sorted((p for p in gd.glob("*_G8") if (p / "g8_budget_check.json").is_file()), key=lambda p: p.name) \
        if gd.is_dir() else []
    if not cands:
        return None
    f = cands[-1] / "g8_budget_check.json"
    return util.to_rel(f), util.sha256_file(f), try_json(f)


def g8_row_values(doc, rid):
    row = next((r for r in (doc or {}).get("rows") or [] if isinstance(r, dict) and r.get("id") == rid), None)
    if row is None:
        return None
    return {"limit": _limit_entry(row), "stated": row.get("stated"), "recomputed": row.get("recomputed")}


def findings_report(ddir, stamp=None, rg=None):
    """(path, doc) of an agent review report reports/<stamp>_agent_review_<RG>.json: by stamp, or the newest for rg."""
    rd = ddir / "reports"
    if stamp:
        hits = sorted(rd.glob("%s_agent_review_*.json" % stamp)) if rd.is_dir() else []
        return (hits[0], try_json(hits[0])) if len(hits) == 1 else (None, None)
    hits = sorted(rd.glob(FINDINGS_GLOB % rg), key=lambda p: p.name) if rd.is_dir() else []
    return (hits[-1], try_json(hits[-1])) if hits else (None, None)


def _scope_exception(ctx, rec, msg, docs, prior, _skip):
    s = rec["scope"]
    probs = _keys_exact(s, ("subject", "bound", "until", "does_not_change"))
    if probs:
        return probs
    if not isinstance(s["bound"], str) or not s["bound"].strip():
        probs.append("bound must be a non-empty text")
    if s["until"] is not None and not isinstance(s["until"], str):
        probs.append("until must be text or null")
    if not (isinstance(s["does_not_change"], list) and s["does_not_change"]
            and all(isinstance(x, str) for x in s["does_not_change"])):
        probs.append("does_not_change must list what the exception leaves unchanged")
    sub = s["subject"]
    if not isinstance(sub, dict) or not isinstance(sub.get("id"), str) or not sub.get("id"):
        return probs + ["subject must be one object with an id"]
    k, sid = sub.get("kind"), sub["id"]
    if k == "g8_row":
        probs += _keys_exact(sub, ("kind", "id", "limit", "stated", "recomputed", "evidence"))
        ev = sub.get("evidence") or {}
        path = ev.get("path") if isinstance(ev, dict) else None
        pre = "pcb/%s/reports/gates/" % ctx.design
        if not (isinstance(path, str) and path.startswith(pre) and path.endswith("_G8/g8_budget_check.json")
                and not util.check_relpath(path)):
            return probs + ["evidence.path %r is not a G8 record's g8_budget_check.json of %s" % (path, ctx.design)]
        f = from_repo(path)
        if not f.is_file() or util.sha256_file(f) != ev.get("sha256"):
            return probs + ["evidence %s missing or its sha256 differs" % path]
        vals = g8_row_values(try_json(f), sid)
        if vals is None:
            probs.append("row %s is not in %s" % (sid, path))
        elif {x: sub.get(x) for x in ("limit", "stated", "recomputed")} != vals:
            probs.append("subject values %s != the evidence %s" % ({x: sub.get(x) for x in vals}, vals))
        seen = (docs["hashes"].get("evidence/g8_budget_check.json") or {}).get("sha256")
        if seen != ev.get("sha256"):
            probs.append("the preview's evidence/g8_budget_check.json (%s) is not the evidence named (%s): he did "
                         "not see these values" % (short(seen), short(ev.get("sha256"))))
    elif k == "safety_item":
        probs += _keys_exact(sub, ("kind", "id", "blocks", "safety_json_sha256"))
        seen = docs["approval"].get("safety.json")
        if seen is None or seen != sub.get("safety_json_sha256"):
            return probs + ["the preview's approval/safety.json (%s) != safety_json_sha256 %s"
                            % (short(seen), short(sub.get("safety_json_sha256")))]
        sdoc = try_json(docs["folder"] / "approval" / "safety.json")
        it = next((i for i in (sdoc or {}).get("items") or [] if isinstance(i, dict) and i.get("id") == sid), None)
        if it is None:
            probs.append("safety item %s is not in the preview's approval/safety.json" % sid)
        elif it.get("blocks") != sub.get("blocks"):
            probs.append("blocks %r != the register's %r" % (sub.get("blocks"), it.get("blocks")))
    elif k == "finding_group":
        probs += _keys_exact(sub, ("kind", "id", "report_sha256"))
        stamp, _, group = sid.partition(":")
        rp, rdoc = findings_report(ctx.ddir, stamp=stamp)
        if rp is None:
            return probs + ["no single agent review report reports/%s_agent_review_*.json" % stamp]
        if util.sha256_file(rp) != sub.get("report_sha256"):
            probs.append("report_sha256 != %s" % rp.name)
        if not any(isinstance(f, dict) and f.get("group") == group for f in (rdoc or {}).get("findings") or []):
            probs.append("finding group %r is not in %s" % (group, rp.name))
    else:
        return probs + ["subject kind %r is not g8_row / safety_item / finding_group" % k]
    rat = ""
    rp_ = docs["folder"] / "approval" / "rationale.md"
    if rp_.is_file():
        rat = rp_.read_text(encoding="utf-8", errors="replace")
    if not _names_any(msg["counted"], item_forms(k, sid, rat)):
        probs.append("the message does not name %s %s (its id or its plain-language name in rationale.md)" % (k, sid))
    return probs


def _scope_stage(ctx, rec, msg, docs, prior, skip_pcbsys_record):
    s = rec["scope"]
    probs = _keys_exact(s, ("review", "pcbsys_review_record", "readiness_at_decision"), optional=("pack_items",))
    if probs:
        return probs
    rg = s["review"]
    if rg not in RG_IDS:
        return ["review %r not in %s" % (rg, list(RG_IDS))]
    rd = s["readiness_at_decision"]
    if not (isinstance(rd, dict) and sorted(rd) == ["exceptions_in_force", "must_findings_open", "sheets"]):
        probs.append("readiness_at_decision must hold sheets, must_findings_open, exceptions_in_force")
    want = sorted(({"path": "approval/" + k, "sha256": v} for k, v in docs["approval"].items()),
                  key=lambda x: x["path"])
    if rg == "RG-prefab" or "pack_items" in s:
        got = s.get("pack_items")
        if not isinstance(got, list) or sorted(got, key=lambda x: str((x or {}).get("path"))) != want:
            probs.append("pack_items != the sealed preview's approval/ files (hashes.json)")
        if rg == "RG-prefab":
            miss = [n for n in PACK_REQUIRED_PREFAB if n not in docs["approval"]]
            if miss:
                probs.append("RG-prefab: the preview's approval/ lacks %s" % miss)
    if skip_pcbsys_record:
        return probs
    pr = s["pcbsys_review_record"]
    pre = "pcb/%s/reports/" % ctx.design
    path = pr.get("path") if isinstance(pr, dict) else None
    if not (isinstance(path, str) and path.startswith(pre) and re.match(r"^\d{8}_\d{6}_review_%s\.json$" % re.escape(rg),
                                                                        path[len(pre):])):
        return probs + ["pcbsys_review_record.path %r is not a pcbsys %s review record of %s" % (path, rg, ctx.design)]
    f = from_repo(path)
    if not f.is_file() or util.sha256_file(f) != pr.get("sha256"):
        return probs + ["pcbsys review record %s missing or its sha256 differs" % path]
    d = try_json(f) or {}
    art = ((d.get("review_manifest") or {}).get("artifact") or {}).get("path")
    if d.get("kind") != "review_record" or d.get("review") != rg or d.get("design") != ctx.design \
            or d.get("decision") != "approved" or (d.get("reviewer") or {}).get("name") != "owner" \
            or d.get("quote") != rec["quote"] or art != rec["artifact"]["preview"]:
        probs.append("pcbsys review record %s does not record this decision (review, approved by the owner, same quote, "
                     "same preview)" % path)
    return probs


def _scope_fab(ctx, rec, msg, docs, prior, _skip):
    s = rec["scope"]
    probs = _keys_exact(s, ("package", "prefab_stage_approval", "qty", "vendor", "variant", "open_first_power_items",
                            "open_intended_use_items"))
    if probs:
        return probs
    pk = s["package"]
    pre = "pcb/%s/06_exports/" % ctx.design
    path = pk.get("path") if isinstance(pk, dict) else None
    if not (isinstance(path, str) and path.startswith(pre) and "/" not in path[len(pre):] and path[len(pre):]
            and not util.check_relpath(path)):
        return ["package.path %r is not pcb/%s/06_exports/<RUN_ID>" % (path, ctx.design)]
    man = from_repo(path) / "manifest.json"
    if not man.is_file() or util.sha256_file(man) != pk.get("manifest_sha256"):
        probs.append("package manifest %s/manifest.json missing or its sha256 differs" % path)
    old = prior.by_id.get(s["prefab_stage_approval"]) if isinstance(s["prefab_stage_approval"], str) else None
    if old is None or old["kind"] != "stage_approval" or old["scope"].get("review") != "RG-prefab":
        probs.append("prefab_stage_approval must name an earlier valid RG-prefab stage_approval")
    elif s["prefab_stage_approval"] in prior.withdrawn or s["prefab_stage_approval"] in prior.superseded:
        probs.append("prefab_stage_approval %s is withdrawn or superseded" % short(s["prefab_stage_approval"]))
    elif old["artifact"]["preview"] != rec["artifact"]["preview"]:
        probs.append("the artifact is not the RG-prefab preview %s" % old["artifact"]["preview"])
    if not (isinstance(s["qty"], int) and not isinstance(s["qty"], bool) and s["qty"] > 0):
        probs.append("qty must be a positive integer")
    if not (isinstance(s["vendor"], str) and s["vendor"].strip()):
        probs.append("vendor is empty")
    if not (isinstance(s["variant"], str) and re.match(r"^[A-Za-z0-9_.-]+=[^=\s]+$", s["variant"])):
        probs.append("variant must be <key>=<value>")
    for k in ("open_first_power_items", "open_intended_use_items"):
        if not (isinstance(s[k], list) and all(isinstance(x, str) for x in s[k])):
            probs.append("%s must be a list of ids" % k)
    return probs


def _scope_withdrawal(ctx, rec, msg, docs, prior, _skip):
    s = rec["scope"]
    probs = _keys_exact(s, ("withdraws", "reason_quote_is_the_quote"))
    if probs:
        return probs
    if s["reason_quote_is_the_quote"] is not True:
        probs.append("reason_quote_is_the_quote must be true")
    t = s["withdraws"]
    old = prior.by_id.get(t) if isinstance(t, str) else None
    if old is None:
        probs.append("withdraws %s: no earlier valid record with that id" % short(t))
    elif old["kind"] == "withdrawal":
        probs.append("withdraws %s: a withdrawal cannot be withdrawn (write a new decision instead)" % short(t))
    elif t in prior.withdrawn:
        probs.append("withdraws %s: already withdrawn" % short(t))
    return probs


SCOPE_CHECKS = {"sheet_ack": _scope_sheet_ack, "exception_accept": _scope_exception, "stage_approval": _scope_stage,
                "fab_authorization": _scope_fab, "withdrawal": _scope_withdrawal}


# --------------------------------------------------------------------------------------------- record store

def file_order(p):
    """Records are read in write order: stamp, then (ties only inside one decide call) the kinds in reference order."""
    m = RECORD_NAME.match(p.name)
    return (m.group(1), KINDS.index(m.group(2)), p.name) if m else (p.name, len(KINDS), p.name)


def last_stamp(design):
    dd = design_path(design) / "reports" / "decisions"
    stamps = [m.group(1) for m in (RECORD_NAME.match(p.name) for p in dd.iterdir()) if m] if dd.is_dir() else []
    return max(stamps) if stamps else ""


def read_records(ctx):
    """Every record of the design, validated in file order: [{file, name, record_id, kind, valid, reason, rec}].
    Only direct *.json children of reports/decisions/ can be valid; an owner record anywhere else in the design
    folder is `invalid: misplaced` (ignored)."""
    ddir = ctx.ddir
    dd = ddir / "reports" / "decisions"
    out, prior, seen_ids = [], Prior(), set()
    files = sorted((p for p in dd.iterdir() if not p.name.startswith(".tmp_")), key=file_order) if dd.is_dir() else []
    for p in files:
        e = {"file": repo_rel(p), "name": p.name, "record_id": None, "kind": None, "valid": False, "reason": None,
             "rec": None, "notes": []}
        out.append(e)
        if not p.is_file():
            e["reason"] = "misplaced: a folder inside reports/decisions/"
            continue
        m = RECORD_NAME.match(p.name)
        rec = try_json(p)
        if not isinstance(rec, dict):
            e["reason"] = "not a JSON object"
            continue
        e.update(record_id=rec.get("record_id"), kind=rec.get("kind"), rec=rec)
        if not m:
            e["reason"] = "file name is not <YYYYMMDD_HHMMSS>_<kind>_<slug>.json"
            continue
        if m.group(2) != rec.get("kind") or m.group(3) != expected_slug(rec):
            e["reason"] = "file name kind / slug %s_%s != the record's %s_%s" % (m.group(2), m.group(3),
                                                                                rec.get("kind"), expected_slug(rec))
            continue
        if rec.get("record_id") in seen_ids:
            e["reason"] = "duplicate record_id (a copy of an earlier record)"
            continue
        notes = []
        probs = validate(ctx, rec, prior, notes=notes)
        e["notes"] = notes
        if probs:
            e["reason"] = "; ".join(probs[:4])
            continue
        e["valid"] = True
        seen_ids.add(rec["record_id"])
        prior.add(rec)
    for p in sorted(ddir.rglob("*.json")):
        if p.parent == dd or not p.is_file():
            continue
        try:
            data = p.read_bytes()
        except OSError:
            continue
        if RECORD_MARKER in data:
            rec = try_json(p)
            if isinstance(rec, dict) and rec.get("schema_id") == SCHEMA_ID:
                out.append({"file": repo_rel(p), "name": p.name, "record_id": rec.get("record_id"),
                            "kind": rec.get("kind"), "valid": False, "rec": rec, "notes": [],
                            "reason": "misplaced: owner records live only in %s/ (ignored)" % DECISIONS_REL})
    return out


def effective(entries):
    """(effective entries, withdrawn ids, superseded ids): valid, not withdrawal records, not withdrawn, not
    superseded (of a supersedes chain the newest counts)."""
    valid = [e for e in entries if e["valid"]]
    withdrawn = {e["rec"]["scope"]["withdraws"] for e in valid if e["kind"] == "withdrawal"}
    superseded = {e["rec"]["supersedes"] for e in valid if e["rec"].get("supersedes")}
    eff = [e for e in valid if e["kind"] != "withdrawal" and e["record_id"] not in withdrawn
           and e["record_id"] not in superseded]
    return eff, withdrawn, superseded


def write_record(design, rec, floor=""):
    """Write-once: temp file in reports/decisions/ + a rename that never replaces an existing name. The file stamp is
    later than `floor` (the newest stamp before this decide call), so the file order is the write order."""
    dd = design_path(design) / "reports" / "decisions"
    dd.mkdir(parents=True, exist_ok=True)
    data = util.dumps_json(rec)
    for _ in range(40):
        stamp = util.stamp()
        path = dd / ("%s_%s_%s.json" % (stamp, rec["kind"], expected_slug(rec)))
        if stamp <= floor or path.exists():
            time.sleep(0.25)
            continue
        fd, tmp = tempfile.mkstemp(prefix=".tmp_" + path.name + ".", dir=str(dd))
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            if os.name == "nt":
                os.rename(tmp, str(path))              # refuses an existing target
            else:
                os.link(tmp, str(path))
                os.unlink(tmp)
            return path
        except FileExistsError:
            time.sleep(1.0)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    raise Refusal("could not find a free record name in %s" % dd)


# --------------------------------------------------------------------------------------------- derivation

def current_state(ctx, verify_run=None, identity=None):
    """The design NOW: sheet files + sch sha256, and the identity from the newest current verify run (or the one
    given, e.g. the run being rendered; `identity` = the identity render_bundle just computed from it), or why not."""
    ddir = ctx.ddir
    paths = sheet_paths(ddir)
    vr = pathlib.Path(verify_run) if verify_run else pcbrun.latest_verify_run(ctx.design)
    probs = [] if identity is not None else verify_run_problems(ctx.design, vr)
    ident = identity
    if not probs and ident is None:
        try:
            ident = sheet_identity(ddir, vr)
        except IdentityError as exc:
            probs = [str(exc)]
    parsed = {}
    for p in paths:
        try:
            parsed[p] = parse_sheet(ddir / p, p == root_rel(ctx.design))
        except (OSError, ValueError) as exc:
            parsed[p] = ([], [])
            probs.append("%s unreadable: %s" % (p, exc))
    return {"verify_run": ((repo_rel(vr) or pathlib.Path(vr).as_posix()) if vr else None), "problems": probs,
            "identity": ident, "paths": paths,
            "sch": {p: util.sha256_file(ddir / p) for p in paths},
            "refs": set().union(*[set(v[0]) for v in parsed.values()]) if parsed else set(),
            "nets": set().union(*[set(v[1]) for v in parsed.values()]) if parsed else set()}


def ack_identity(ctx, rec):
    """The acknowledged sheet's identity entry from the ack's sealed preview (for component names)."""
    d = preview_docs(ctx, from_repo(rec["artifact"]["preview"]))
    ident = d.get("identity") or {}
    return next((e for e in ident.get("sheets") or [] if isinstance(e, dict) and e.get("path") == rec["scope"]["sheet"]),
                None)


def dep_diff(old, new):
    """Names of the fingerprint components that differ: net / ref (variant: fields) / limit row."""
    out = []
    on, nn = old.get("inter_sheet_nets") or {}, new.get("inter_sheet_nets") or {}
    for n in sorted(set(on) | set(nn), key=natkey):
        if on.get(n) != nn.get(n):
            out.append("net %s%s" % (n, " removed" if n not in nn else " added" if n not in on else ""))
    orf, nrf = old.get("refs") or {}, new.get("refs") or {}
    for r in sorted(set(orf) | set(nrf), key=natkey):
        if r not in nrf:
            out.append("ref %s removed" % r)
        elif r not in orf:
            out.append("ref %s added" % r)
        elif orf[r] != nrf[r]:
            parts = []
            for v in sorted(set(orf[r]) | set(nrf[r])):
                a, b = orf[r].get(v) or {}, nrf[r].get(v) or {}
                if a != b:
                    parts.append("variant %s: %s" % (v, ", ".join(sorted(k for k in set(a) | set(b)
                                                                        if a.get(k) != b.get(k)))))
            out.append("ref %s (%s)" % (r, "; ".join(parts)))
    ol = {x.get("row"): x for x in old.get("limits_rows") or []}
    nl = {x.get("row"): x for x in new.get("limits_rows") or []}
    for r in sorted(set(ol) | set(nl), key=natkey):
        if ol.get(r) != nl.get(r):
            out.append("limit row %s%s" % (r, " removed" if r not in nl else " added" if r not in ol else ""))
    return out


def sheet_label(title, path):
    """How questions and the index name a sheet: its title + file stem, e.g. `Charger (02_charger)`."""
    stem = pathlib.PurePosixPath(path).stem
    return "%s (%s)" % (title, stem) if title and title != stem else stem


def sheet_titles(ctx, recs=()):
    """{sheet path: title}: the sch_report names of the design now (root = Root), then those the acknowledged
    previews showed (for sheets that are gone)."""
    out = {}
    for r in recs:
        if r["kind"] == "sheet_ack" and r["scope"].get("subject") == "sheet":
            e = ack_identity(ctx, r)
            if e and e.get("name"):
                out[r["scope"]["sheet"]] = e["name"]
    rep = try_json(ctx.ddir / "02_circuit" / "build" / "sch" / "sch_report.json") or {}
    for s in rep.get("sheets") or []:
        if isinstance(s, dict) and s.get("file") and s.get("name"):
            out["02_circuit/" + s["file"]] = s["name"]
    out[root_rel(ctx.design)] = "Root"
    return out


def derive_sheets(ctx, eff, cur, notes=None, titles=None):
    """Per-sheet status rows (contract section 5) + the removed functionality. `notes`: {record_id: [note]} of records
    that stand on their write-time snapshot (appended to the row detail, never dropped)."""
    notes, titles = notes or {}, titles or {}
    acks = {}
    for e in eff:
        if e["kind"] == "sheet_ack":
            acks[e["rec"]["scope"]["sheet"]] = e["rec"]
    ident = {s["path"]: s for s in (cur["identity"] or {}).get("sheets") or []}
    rows = []
    for p in cur["paths"]:
        stem = pathlib.PurePosixPath(p).stem
        now = ident.get(p) or {}
        name = now.get("name") or titles.get(p)
        row = {"path": p, "stem": stem, "name": name, "label": sheet_label(name, p), "sch_sha256": cur["sch"][p],
               "dep_fingerprint": now.get("dep_fingerprint"), "status": None, "detail": None, "record_id": None,
               "preview": None, "seal_id": None, "png_shown": None, "removed_refs": [], "removed_nets": []}
        ack = acks.get(p)
        if ack is not None:
            row.update(record_id=ack["record_id"], preview=ack["artifact"]["preview"], seal_id=ack["artifact"]["seal_id"],
                       png_shown=(ack["scope"].get("shown_png") or {}).get("sha256"))
        if cur["identity"] is None:
            row["status"] = "unknown: no current verify run"
            row["detail"] = "; ".join(cur["problems"])[:600]
        elif ack is None:
            row["status"] = "new"
        elif ack["scope"]["subject"] == "removed_sheet":
            row["status"] = "new"
            row["detail"] = "acknowledged as removed by %s; present again" % short(ack["record_id"])
        elif ack["scope"]["sch_sha256"] != cur["sch"][p]:
            row["status"] = "changed (direct)"
        elif ack["scope"]["dep_fingerprint"] != now.get("dep_fingerprint"):
            old = ack_identity(ctx, ack)
            comps = dep_diff(old.get("dep") or {}, now.get("dep") or {}) if old else ["acknowledged identity unreadable"]
            row["status"] = "changed (dependency: %s)" % "; ".join(comps)
        else:
            row["status"] = "acknowledged"
            row["detail"] = "record %s, preview %s, seal %s" % (short(ack["record_id"]), ack["artifact"]["preview"],
                                                               short(ack["artifact"]["seal_id"]))
        rows.append(row)
    for p in sorted(set(acks) - set(cur["paths"])):
        ack = acks[p]
        row = {"path": p, "stem": pathlib.PurePosixPath(p).stem, "name": titles.get(p),
               "label": sheet_label(titles.get(p), p), "sch_sha256": None,
               "dep_fingerprint": None, "record_id": ack["record_id"], "preview": ack["artifact"]["preview"],
               "seal_id": ack["artifact"]["seal_id"], "png_shown": (ack["scope"].get("shown_png") or {}).get("sha256"),
               "removed_refs": [], "removed_nets": [], "detail": None}
        if ack["scope"]["subject"] == "removed_sheet":
            row["status"] = "removed (acknowledged)"
            row["detail"] = "removal acknowledged by %s" % short(ack["record_id"])
        else:
            row["status"] = "removed"
            row["detail"] = "acknowledged by %s; absent now: acknowledge the removal (sheet_ack --removed)" % short(
                ack["record_id"])
        rows.append(row)
    for row in rows:                                   # removed functionality: last acknowledged -> absent now
        ack = acks.get(row["path"])
        if ack is None or ack["scope"]["subject"] != "sheet":
            continue
        old = ack_identity(ctx, ack)
        if not old:
            continue
        dep = old.get("dep") or {}
        row["removed_refs"] = sorted((r for r in dep.get("refs") or {} if r not in cur["refs"]), key=natkey)
        row["removed_nets"] = sorted((n for n in dep.get("inter_sheet_nets") or {} if n not in cur["nets"]), key=natkey)
    for row in rows:
        extra = notes.get(row["record_id"]) or []
        if extra:
            row["detail"] = "; ".join(([row["detail"]] if row["detail"] else []) + extra)
    return rows


def exception_states(ctx, eff, notes=None):
    """[{record_id, subject, bound, until, state (in force | stale), why, response_ref, evidence}] per effective
    exception_accept, compared with the current evidence (newest G8 record, safety.json, newest review report)."""
    out = []
    g8 = newest_g8_record(ctx.ddir)
    sj = ctx.ddir / "07_approval" / "safety.json"
    sj_sha = util.sha256_file(sj) if sj.is_file() else None
    for e in eff:
        if e["kind"] != "exception_accept":
            continue
        rec = e["rec"]
        sub = rec["scope"]["subject"]
        why = None
        if sub["kind"] == "g8_row":
            if g8 is None:
                why = "no G8 record now"
            elif g8[1] != sub["evidence"]["sha256"]:
                why = "newest G8 evidence %s (%s) is not the accepted one (%s)" % (g8[0], short(g8[1]),
                                                                                  short(sub["evidence"]["sha256"]))
            elif g8_row_values(g8[2], sub["id"]) != {k: sub[k] for k in ("limit", "stated", "recomputed")}:
                why = "row values moved"
            ev = sub["evidence"]
        elif sub["kind"] == "safety_item":
            if sj_sha != sub["safety_json_sha256"]:
                why = "07_approval/safety.json is now %s, accepted %s" % (short(sj_sha), short(sub["safety_json_sha256"]))
            ev = {"path": "07_approval/safety.json", "sha256": sub["safety_json_sha256"]}
        else:
            rp, _ = findings_report(ctx.ddir, stamp=sub["id"].partition(":")[0])
            rg = re.sub(r"^\d{8}_\d{6}_agent_review_|\.json$", "", rp.name) if rp else None
            newest, _ = findings_report(ctx.ddir, rg=rg) if rg else (None, None)
            if newest is None or util.sha256_file(newest) != sub["report_sha256"]:
                why = "the newest %s agent review report is not the accepted one" % rg
            ev = {"path": repo_rel(rp) if rp else None, "sha256": sub["report_sha256"]}
        out.append({"record_id": rec["record_id"], "subject": sub, "bound": rec["scope"]["bound"],
                    "until": rec["scope"]["until"], "does_not_change": rec["scope"]["does_not_change"],
                    "state": "stale" if why else "in force", "why": why, "evidence": ev,
                    "response_ref": rec["response_ref"], "quote": rec["quote"], "artifact": rec["artifact"],
                    "notes": (notes or {}).get(rec["record_id"]) or []})
    return out


def safety_state(ctx, exc):
    p = ctx.ddir / "07_approval" / "safety.json"
    covered = {x["subject"]["id"] for x in exc if x["state"] == "in force" and x["subject"]["kind"] == "safety_item"}
    if not p.is_file():
        return {"present": False, "valid": False, "problems": ["07_approval/safety.json missing"], "items": [],
                "classes": {}}
    doc = try_json(p)
    probs = safety_problems(doc, ctx.design) if doc is not None else ["07_approval/safety.json is not JSON"]
    items = [i for i in (doc or {}).get("items") or [] if isinstance(i, dict)]
    classes = {}
    for b in ("fabrication", "first_power", "intended_use"):
        mine = [i for i in items if i.get("blocks") == b]
        classes[b] = {"open": [i.get("id") for i in mine if i.get("status") == "open" and i.get("id") not in covered],
                      "accepted_exception": [i.get("id") for i in mine if i.get("status") == "open"
                                             and i.get("id") in covered],
                      "pending_physical": [i.get("id") for i in mine if i.get("status") == "pending_physical"]}
    return {"present": True, "valid": not probs, "problems": probs, "items": items, "classes": classes,
            "sha256": util.sha256_file(p)}


def findings_state(ctx, exc):
    covered = {x["subject"]["id"].partition(":")[2] for x in exc
               if x["state"] == "in force" and x["subject"]["kind"] == "finding_group"}
    out = {}
    for rg in RG_IDS:
        rp, doc = findings_report(ctx.ddir, rg=rg)
        if rp is None:
            out[rg] = {"report": None, "open_must": [], "note": "no agent review report reports/%s" % (FINDINGS_GLOB % rg)}
            continue
        fs = [f for f in (doc or {}).get("findings") or [] if isinstance(f, dict)]
        open_must = [f for f in fs if f.get("severity") == "must" and not f.get("resolved")]
        out[rg] = {"report": repo_rel(rp), "open_must": [{"id": f.get("id"), "group": f.get("group"),
                                                          "covered": f.get("group") in covered} for f in open_must],
                   "note": None if isinstance(doc, dict) else "report is not JSON"}
    return out


def pack_defects(ctx, exc):
    out = []
    p = ctx.ddir / "04_checks" / "g8_waivers.json"
    if p.is_file():
        doc = try_json(p)
        rows = {x["subject"]["id"] for x in exc if x["state"] == "in force" and x["subject"]["kind"] == "g8_row"}
        for w in (doc or {}).get("waivers") or []:
            row = (w or {}).get("row") if isinstance(w, dict) else None
            if row not in rows:
                out.append("04_checks/g8_waivers.json waives %s without a current exception_accept record (pack defect; "
                           "the approval process no longer feeds g8_waivers.json)" % row)
    return out


def parse_pcbsys_status(text):
    rows, on = {}, False
    for line in (text or "").splitlines():
        if line.strip() == "gates / reviews:":
            on = True
            continue
        m = re.match(r"^\s{2}(G\d+|RG-[A-Za-z]+)\s+(\S+)(.*)$", line) if on else None
        if m:
            rows[m.group(1)] = {"status": m.group(2), "line": line.strip()}
    return rows


def technical_state(ctx, exc):
    rc, out, err = pcbsys_call("status", ctx.design, timeout=300)
    rows = parse_pcbsys_status(out)
    res = {"exit_code": rc, "error": None if rows else ((err or out or "").strip()[-400:] or "no gate lines"), "rgs": {}}
    g8_exc = [x for x in exc if x["state"] == "in force" and x["subject"]["kind"] == "g8_row"]
    for rg in RG_IDS:
        pre = {}
        for g in RG_PREREQ[rg]:
            r = rows.get(g) or {"status": "UNKNOWN", "line": "not in the pcbsys status output"}
            ann = []
            if g == "G8" and r["status"] != "PASS":
                ann = ["%s %s, accepted exception %s (%s; bound %s)" % (g, r["status"], short(x["record_id"]),
                                                                        x["subject"]["id"], x["bound"]) for x in g8_exc]
            pre[g] = dict(r, annotations=ann)
        res["rgs"][rg] = {"prerequisites": pre, "review": rows.get(rg)}
    return res


def owner_reasons(rg, st):
    """Why the owner side of `rg` is not ready (contract section 4 readiness); [] = ready."""
    out = []
    if rg in SHEET_RGS:
        for s in st["sheets"]:
            if s["status"] not in ("acknowledged", "removed (acknowledged)"):
                out.append("sheet %s: %s" % (s["stem"], s["status"]))
    for f in st["findings"][rg]["open_must"]:
        if not f["covered"]:
            out.append("open must finding %s (group %s) without an exception" % (f["id"], f["group"]))
    if rg == "RG-prefab":
        sf = st["safety"]
        if not sf["valid"]:
            out.append("safety register not valid: %s" % "; ".join(sf["problems"][:3]))
        for i in (sf["classes"].get("fabrication") or {}).get("open", []):
            out.append("safety item %s blocks fabrication and is open without a current exception" % i)
        out += ["pack defect: %s" % d for d in st["pack_defects"]]
    return out


def readiness(st):
    sf = st["safety"]
    res = {"rgs": {}}
    for rg in RG_IDS:
        rs_ = owner_reasons(rg, st)
        res["rgs"][rg] = {"owner": "READY" if not rs_ else "NOT READY", "owner_reasons": rs_,
                          "technical": (st.get("technical") or {}).get("rgs", {}).get(rg)}
    pre = res["rgs"]["RG-prefab"]["owner_reasons"]
    res["fabrication"] = {"state": "READY (owner side)" if not pre else "BLOCKED", "reasons": pre}
    for cls in ("first_power", "intended_use"):
        c = sf["classes"].get(cls) or {"open": [], "pending_physical": [], "accepted_exception": []}
        state = "UNKNOWN: no valid safety register" if not sf["valid"] else ("BLOCKED" if c["open"] else "not blocked")
        res[cls] = {"state": state, "open": c["open"], "pending_physical": c["pending_physical"],
                    "accepted_exception": c["accepted_exception"]}
    return res


def pack_changes(ctx, eff):
    """07_approval files changed since the newest effective stage_approval's sealed pack copy."""
    sa = [e["rec"] for e in eff if e["kind"] == "stage_approval"]
    if not sa:
        return None
    last = sa[-1]
    seen = preview_docs(ctx, from_repo(last["artifact"]["preview"]))["approval"]
    a = ctx.ddir / "07_approval"
    now = {p.relative_to(a).as_posix(): util.sha256_file(p) for p in sorted(a.rglob("*")) if p.is_file()} \
        if a.is_dir() else {}
    return {"since": last["record_id"], "review": last["scope"]["review"], "preview": last["artifact"]["preview"],
            "changed": sorted(k for k in now if k in seen and seen[k] != now[k]),
            "new": sorted(k for k in now if k not in seen), "removed": sorted(k for k in seen if k not in now)}


def derive_status(design, ctx=None, technical=True, verify_run=None, identity=None):
    """Live status of the design from its owner records (contract section 5): records (valid / invalid /
    effective), per-sheet status, removed functionality, exceptions in force / stale, safety register, findings,
    pack defects, technical (unchanged pcbsys status) and owner readiness. Read-only."""
    ctx = ctx or Ctx(design)
    entries = read_records(ctx)
    eff, withdrawn, superseded = effective(entries)
    cur = current_state(ctx, verify_run, identity)
    st = {"label": DERIVED_LABEL, "design": design, "verify_run": cur["verify_run"],
          "verify_run_problems": cur["problems"],
          "records": {"valid": [e["file"] for e in entries if e["valid"]],
                      "invalid": [{"file": e["file"], "reason": e["reason"]} for e in entries if not e["valid"]],
                      "effective": [{"record_id": e["record_id"], "kind": e["kind"], "file": e["file"]} for e in eff],
                      "withdrawn": sorted(withdrawn), "superseded": sorted(superseded)}}
    notes = {e["record_id"]: e["notes"] for e in entries if e["valid"] and e["notes"]}
    st["records"]["notes"] = [{"file": e["file"], "record_id": e["record_id"], "notes": e["notes"]}
                              for e in entries if e["valid"] and e["notes"]]
    st["sheets"] = derive_sheets(ctx, eff, cur, notes, sheet_titles(ctx, [e["rec"] for e in entries if e["valid"]]))
    exc = exception_states(ctx, eff, notes)
    st["exceptions"] = exc
    st["safety"] = safety_state(ctx, exc)
    st["findings"] = findings_state(ctx, exc)
    st["pack_defects"] = pack_defects(ctx, exc)
    st["technical"] = technical_state(ctx, exc) if technical else None
    st["readiness"] = readiness(st)
    st["pack_changes"] = pack_changes(ctx, eff)
    st["stage_approvals"] = [{"record_id": e["record_id"], "review": e["rec"]["scope"]["review"],
                              "preview": e["rec"]["artifact"]["preview"]} for e in eff if e["kind"] == "stage_approval"]
    st["fab_authorizations"] = [{"record_id": e["record_id"], "package": e["rec"]["scope"]["package"]["path"],
                                 "qty": e["rec"]["scope"]["qty"]} for e in eff if e["kind"] == "fab_authorization"]
    return st


def sheets_md(st):
    L = ["# %s - sheet status (%s)" % (st["design"], st["label"]), "",
         "Verify run: `%s`%s." % (st["verify_run"], "" if not st["verify_run_problems"] else
                                  " - NOT CURRENT: %s" % "; ".join(st["verify_run_problems"])[:400]), "",
         "| Sheet | File | Status | .kicad_sch | dep fingerprint | Acknowledged by | PNG shown (evidence, not a key) "
         "| Detail |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for s in st["sheets"]:
        L.append("| %s | `%s` | %s | %s | %s | %s | %s | %s |" % (
            md_cell(s["label"]), s["path"], md_cell(s["status"]), short(s["sch_sha256"]), short(s["dep_fingerprint"]),
            short(s["record_id"]), short(s.get("png_shown")), md_cell(s["detail"])))
    rem = [s for s in st["sheets"] if s["removed_refs"] or s["removed_nets"]]
    L += ["", "## Removed functionality (last acknowledged -> absent now)", ""]
    L += ["- %s: refs %s; nets %s - acknowledge the removal of these" % (s["label"], ", ".join(s["removed_refs"]) or "-",
                                                                        ", ".join(s["removed_nets"]) or "-")
          for s in rem] or ["None."]
    L += ["", "## Records standing on their write-time snapshot", ""]
    L += ["- `%s`: %s" % (x["file"], "; ".join(x["notes"])) for x in st["records"].get("notes") or []] or ["None."]
    pc = st["pack_changes"]
    L += ["", "## Approval pack changes since the last stage_approval", ""]
    L += (["Since %s (%s, preview `%s`): changed %s; new %s; removed %s." % (
        short(pc["since"]), pc["review"], pc["preview"], pc["changed"] or "-", pc["new"] or "-", pc["removed"] or "-")]
          if pc else ["No stage_approval yet."])
    inv = st["records"]["invalid"]
    L += ["", "## Invalid records (count for nothing)", ""] + (["- `%s`: %s" % (x["file"], x["reason"]) for x in inv]
                                                              or ["None."])
    return "\n".join(L) + "\n"


def exceptions_md(st):
    L = ["# %s - exceptions (%s)" % (st["design"], st["label"]), "",
         "The only waiver summary: produced from the exception_accept records, never written by hand. An exception "
         "changes no gate or row status (CONVENTIONS 4a.5).", ""]
    if not st["exceptions"]:
        return "\n".join(L + ["No exception_accept records."]) + "\n"
    L += ["| Record | Subject | Bound | Until | State | Evidence | response_ref | Does not change |",
          "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for x in st["exceptions"]:
        L.append("| %s | %s %s | %s | %s | %s | `%s` %s | %s#%s | %s |" % (
            short(x["record_id"]), x["subject"]["kind"], x["subject"]["id"], md_cell(x["bound"]), md_cell(x["until"]),
            x["state"] + (" (%s)" % x["why"] if x["why"] else ""), (x["evidence"] or {}).get("path"),
            short((x["evidence"] or {}).get("sha256")), pathlib.PurePosixPath(x["response_ref"]["transcript"]).name,
            x["response_ref"]["message_uuid"] + ("" if not x.get("notes") else " (%s)" % "; ".join(x["notes"])),
            ", ".join(x["does_not_change"])))
    return "\n".join(L) + "\n"


def readiness_md(st):
    r = st["readiness"]
    L = ["# %s - readiness (%s)" % (st["design"], st["label"]), "",
         "All columns are reported; none is converted into another. Technical = pcbsys prerequisite gates, unchanged "
         "from `pcbsys status`; an accepted exception annotates it and never changes it.", "",
         "| RG | technical (pcbsys) | owner | owner reasons |", "| --- | --- | --- | --- |"]
    for rg in RG_IDS:
        x = r["rgs"][rg]
        tech = "-"
        if x["technical"]:
            tech = "; ".join("%s %s%s" % (g, v["status"], "".join(" [%s]" % a for a in v["annotations"]))
                             for g, v in x["technical"]["prerequisites"].items())
            if x["technical"]["review"]:
                tech += "; review %s" % x["technical"]["review"]["status"]
        L.append("| %s | %s | %s | %s |" % (rg, md_cell(tech), x["owner"], md_cell("; ".join(x["owner_reasons"]) or "-")))
    L += ["", "## Fabrication / first power / intended use", "",
          "- fabrication: **%s**%s" % (r["fabrication"]["state"], (": " + "; ".join(r["fabrication"]["reasons"]))
                                       if r["fabrication"]["reasons"] else "")]
    for cls in ("first_power", "intended_use"):
        c = r[cls]
        L.append("- %s: **%s**; open %s; pending physical %s; accepted exception %s" % (
            cls, c["state"], c["open"] or "-", c["pending_physical"] or "-", c["accepted_exception"] or "-"))
    L += ["", "## Pack defects", ""] + (["- %s" % d for d in st["pack_defects"]] or ["None."])
    sf = st["safety"]
    L += ["", "## Safety register", "", "- 07_approval/safety.json: %s" % (
        "missing" if not sf["present"] else ("valid" if sf["valid"] else "INVALID: " + "; ".join(sf["problems"][:5])))]
    L += ["", "## Findings (agent review reports)", ""]
    for rg in RG_IDS:
        f = st["findings"][rg]
        L.append("- %s: %s; open must %s" % (rg, f["report"] or f["note"],
                                             ", ".join("%s%s" % (x["id"], " (accepted exception)" if x["covered"] else "")
                                                       for x in f["open_must"]) or "none"))
    L += ["", "## Owner records", "", "- stage approvals: %s" % (
        ", ".join("%s %s" % (x["review"], short(x["record_id"])) for x in st["stage_approvals"]) or "none"),
          "- fabrication authorizations: %s" % (", ".join("%s qty %s" % (x["package"], x["qty"])
                                                          for x in st["fab_authorizations"]) or "none")]
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------------------------- render hooks

def render_sheet_status(design, identity_doc, ctx=None):
    """{sheet path: (status, detail)} for the identity being rendered: the same derivation as `status`, against that
    identity instead of the newest verify run (acknowledged sheets absent from it are included as removed)."""
    st = derive_status(design, ctx, technical=False, identity=identity_doc)
    return {r["path"]: (r["status"], r["detail"]) for r in st["sheets"]}


def render_derived(design, verify_run_dir, identity_doc, folder, purpose, rg="RG-schematic"):
    """render_bundle hook: ONE derivation for the preview being rendered. {"rows": {path: derived row (status,
    detail, label,...)}, "sections": index sections (1) (2) (4) (5) for an answerable purpose, else "",
    "invalid": invalid records}. Read-only; never written anywhere but the preview's index and --derived-dir."""
    st = derive_status(design, technical=False, verify_run=verify_run_dir, identity=identity_doc)
    sections = "" if purpose == "diagnostic" else review_index_sections(
        st, {"identity": identity_doc, "folder": pathlib.Path(folder)}, purpose, rg)
    return {"rows": {r["path"]: r for r in st["sheets"]}, "sections": sections, "invalid": st["records"]["invalid"]}


def questions(st, preview_docs_=None, purpose=None, rg="RG-schematic"):
    """The precisely scoped questions of an answerable preview (4a.7 (5)). Sheets are named by title + file stem
    (`Charger (02_charger)`), never by a number (page numbers and file numbers differ)."""
    if purpose not in ("owner_decision", "stage_approval"):
        return []
    ident = {s["path"]: s for s in ((preview_docs_ or {}).get("identity") or {}).get("sheets") or []}
    qs = []
    for s in st["sheets"]:
        if s["status"] == "new" or s["status"].startswith("changed"):
            here = ident.get(s["path"])
            same = here and here["sch_sha256"] == s["sch_sha256"] and here["dep_fingerprint"] == s["dep_fingerprint"]
            extra = ("; acknowledge the removal of refs %s / nets %s" % (s["removed_refs"], s["removed_nets"])
                     if s["removed_refs"] or s["removed_nets"] else "")
            qs.append("Have you understood sheet %s (%s%s)? -> sheet_ack --sheet %s, scope sheet %s (sch %s, dep %s)%s"
                      % (s["label"], s["status"], extra, s["stem"], s["path"], short(s["sch_sha256"]),
                         short(s["dep_fingerprint"]),
                         ", against this preview" if same else " - NOT shown at this identity by this preview"))
        elif s["status"] == "removed":
            qs.append("Do you acknowledge that sheet %s is gone? -> sheet_ack --removed --sheet %s, scope removed_sheet "
                      "%s, against this preview" % (s["label"], s["stem"], s["path"]))
    g8 = None
    if preview_docs_:
        g8 = try_json(pathlib.Path(preview_docs_["folder"]) / "evidence" / "g8_budget_check.json")
    covered = {x["subject"]["id"] for x in st["exceptions"] if x["state"] == "in force"}
    for r in (g8 or {}).get("rows") or []:
        if isinstance(r, dict) and r.get("status") not in (None, "PASS") and r.get("id") not in covered:
            qs.append("Do you accept G8 row %s (%s, stated %s vs limit %s) with an explicit bound? -> exception_accept, "
                      "scope g8_row:%s, against this preview (G8 stays %s)" % (r["id"], r.get("status"), r.get("stated"),
                                                                              r.get("limit"), r["id"], r.get("status")))
    for i in st["safety"]["classes"].get("fabrication", {}).get("open", []):
        qs.append("Safety item %s blocks fabrication and is open: accept it with a bound? -> exception_accept, scope "
                  "safety_item:%s, against this preview" % (i, i))
    if purpose == "stage_approval":
        why = st["readiness"]["rgs"][rg]["owner_reasons"]
        qs.append("%s decision -> stage_approval, scope %s, against this preview%s" % (
            rg, rg, "" if not why else " (owner side NOT READY: %s)" % "; ".join(why[:4])))
    return ["Q%d: %s" % (n, q) for n, q in enumerate(qs, 1)]


def review_index_sections(st, preview_docs_=None, purpose=None, rg="RG-schematic"):
    """Markdown sections (1) changes since the last acknowledged state, (2) affected sheets, (4) open owner issues,
    (5) questions - all labelled derived (4a.7). `st` = derive_status(...). Sheets are named by title + file stem."""
    L = ["## Changes since the last acknowledged state (%s)" % RENDER_LABEL, ""]
    for s in st["sheets"]:
        L.append("- %s: %s%s" % (s["label"], "unchanged" if s["status"] == "acknowledged" else s["status"],
                                 (" - removed refs %s, nets %s" % (s["removed_refs"], s["removed_nets"]))
                                 if s["removed_refs"] or s["removed_nets"] else ""))
    pc = st.get("pack_changes")
    L.append("- approval pack since the last stage_approval: %s" % (
        "changed %s, new %s, removed %s" % (pc["changed"] or "-", pc["new"] or "-", pc["removed"] or "-") if pc
        else "no stage_approval yet"))
    L += ["", "## Affected sheets and why (%s)" % RENDER_LABEL, ""]
    aff = [s for s in st["sheets"] if s["status"] not in ("acknowledged", "removed (acknowledged)")]
    L += ["- %s: %s" % (s["label"], s["status"]) for s in aff] or ["None."]
    L += ["", "## Open owner issues (%s)" % RENDER_LABEL, ""]
    iss = []
    for cls, c in st["safety"]["classes"].items():
        for i in c["open"]:
            iss.append("safety item %s open (blocks %s)" % (i, cls))
    for rg_, f in st["findings"].items():
        iss += ["finding %s open must (%s, group %s)" % (x["id"], rg_, x["group"]) for x in f["open_must"] if not x["covered"]]
    iss += ["exception %s stale: %s" % (short(x["record_id"]), x["why"]) for x in st["exceptions"] if x["state"] == "stale"]
    iss += ["pack defect: %s" % d for d in st["pack_defects"]]
    iss += ["record `%s` invalid (counts for nothing): %s" % (x["file"], x["reason"]) for x in st["records"]["invalid"]]
    iss += ["record `%s`: %s" % (x["file"], "; ".join(x["notes"])) for x in st["records"].get("notes") or []]
    L += ["- %s" % i for i in iss] or ["None."]
    L += ["", "## Questions (%s)" % RENDER_LABEL, ""]
    qs = questions(st, preview_docs_, purpose, rg)
    L += qs or ["None (%s)." % ("a diagnostic preview answers nothing" if purpose == "diagnostic" else "nothing to ask")]
    return "\n".join(L) + "\n"


# --------------------------------------------------------------------------------------------- decide

@contextlib.contextmanager
def runner_lock(design, argv, dry_run):
    if dry_run:                                       # read-only: the lock is not taken
        yield
        return
    lock, _ = pcbrun.acquire_lock(design, ["approvals.py"] + list(argv))
    try:
        yield
    finally:
        pcbrun.release_lock(lock)


def owner_message(ctx, a):
    p = quote_problem(a.quote)
    if p:
        raise Refusal(p)
    ref = a.response_ref or ""
    transcript, _, uuid = ref.rpartition("#")
    if not ref or not transcript or not uuid:
        raise Refusal("--response-ref \"<transcript.jsonl>#<message uuid>\" is required")
    msg = resolve_message(transcript, uuid, ctx.transcripts)
    p = literal_problem(msg, a.quote)
    if p:
        raise Refusal(p)
    return msg


def new_record(ctx, kind, msg, a, art, scope, supersedes=None):
    rec = {"schema_id": SCHEMA_ID, "schema_version": SCHEMA_VERSION, "design_id": ctx.design, "kind": kind,
           "record_id": None,
           "response_ref": {"transcript": msg["transcript"], "message_uuid": msg["uuid"],
                            "message_sha256": msg["sha256"], "message_time": msg["time"]},
           "response_evidence": {"transcript": msg["transcript"], "message_uuid": msg["uuid"], "timestamp": msg["time"],
                                 "text": msg["raw_text"], "line_sha256": msg["line_sha256"]},
           "quote": a.quote, "decided_at": local_iso(msg["time"]), "recorded_at": util.now_iso(),
           "recorded_by": a.recorded_by or "manager (agent session %s)" % msg["session"],
           "artifact": art, "supersedes": supersedes, "scope": scope}
    rec["record_id"] = record_id_of(rec)
    return rec


def existing(ctx):
    entries = read_records(ctx)
    prior = Prior(e["rec"] for e in entries if e["valid"])
    return entries, prior


def artifact_for(ctx, a, kind):
    if not a.artifact:
        raise Refusal("--artifact <absolute path of the sealed preview> is required for %s" % kind)
    art, docs = check_artifact(ctx, pathlib.Path(a.artifact).resolve())
    if art["purpose"] not in ALLOWED_PURPOSES[kind]:
        raise Refusal("the preview's sealed purpose %r cannot answer a %s (allowed: %s; diagnostic answers nothing)"
                      % (art["purpose"], kind, list(ALLOWED_PURPOSES[kind])))
    return dict(art), docs


def finish(ctx, a, recs, prior, skip=False):
    for r in recs:
        probs = validate(ctx, r, prior, skip_pcbsys_record=skip, write=True)
        if probs:
            raise Refusal("%s %s refused: %s" % (r["kind"], expected_slug(r), "; ".join(probs[:4])))
    if a.dry_run:
        for r in recs:
            print(json.dumps(r, indent=1, ensure_ascii=False))
        print("DRY RUN: %d record(s) would be written; nothing written" % len(recs))
        return emit("DRY_RUN", EXIT_OK)
    floor = last_stamp(ctx.design)                    # one decide call (a batch) may share a stamp; later calls may not
    if floor > util.stamp():
        raise Refusal("reports/decisions/ holds a record stamped %s, later than now (%s): fix the clock or that file "
                      "first" % (floor, util.stamp()))
    paths = [write_record(ctx.design, r, floor) for r in recs]
    for p, r in zip(paths, recs):
        print("WRITTEN %s %s record_id %s" % (r["kind"], repo_rel(p), r["record_id"]))
    return emit("WRITTEN", EXIT_OK, records=[repo_rel(p) for p in paths])


def resolve_sheet(arg, candidates, design):
    """The one candidate path an --sheet argument names: its file stem, its title (case-insensitive), `root`, or its
    path. `candidates`: {path: title}. A bare number is refused: the preview counts pages (root = 1) while the files
    are numbered separately."""
    a = str(arg).strip().replace("\\", "/")
    names = ", ".join(sheet_label(t, p) for p, t in sorted(candidates.items()))
    if re.fullmatch(r"\d+", a):
        raise Refusal("--sheet %s: a bare number is refused (the preview numbers pages, the files are numbered "
                      "differently); name the sheet by its file stem or its title: %s" % (a, names))
    hits = []
    for p, title in candidates.items():
        if a in (p, p[len("02_circuit/"):], pathlib.PurePosixPath(p).stem) \
                or (a.lower() == "root" and p == root_rel(design)) \
                or (title and a.casefold() == str(title).casefold()):
            hits.append(p)
    if len(hits) != 1:
        raise Refusal("--sheet %s names %s; the sheets: %s" % (
            arg, "no sheet" if not hits else "several sheets %s" % hits, names))
    return hits[0]


def decide_sheet_ack(ctx, a):
    msg = owner_message(ctx, a)
    art, docs = artifact_for(ctx, a, "sheet_ack")
    ident = docs["identity"]
    if not isinstance(ident, dict) or not isinstance(ident.get("sheets"), list):
        raise Refusal("the preview has no evidence/sheet_identity.json: it cannot bind a sheet_ack (re-render)")
    if not a.sheet:
        raise Refusal("--sheet is required")
    entries, prior = existing(ctx)
    eff, _, _ = effective(entries)
    here = {e["path"]: e for e in ident["sheets"]}
    if a.removed:
        last = {}
        for e in eff:
            if e["kind"] == "sheet_ack":
                last[e["rec"]["scope"]["sheet"]] = e["rec"]
        cands = {p: r for p, r in last.items() if p not in here and r["scope"]["subject"] == "sheet"}
        titles = {p: (ack_identity(ctx, r) or {}).get("name") for p, r in cands.items()}
    else:
        cands = here
        titles = {p: e.get("name") for p, e in here.items()}
    paths = [resolve_sheet(s, titles, ctx.design) for s in a.sheet]
    if len(set(paths)) != len(paths):
        raise Refusal("--sheet names a sheet twice: %s" % paths)
    if a.supersedes and len(paths) > 1:
        raise Refusal("--supersedes applies to one record; this batch has %d" % len(paths))
    batch = {"names": [pathlib.PurePosixPath(p).stem for p in paths], "total_records": len(paths)}
    recs = []
    for p in paths:
        if a.removed:
            old = cands[p]
            scope = {"subject": "removed_sheet", "sheet": p,
                     "last_acknowledged": {"record_id": old["record_id"], "sch_sha256": old["scope"]["sch_sha256"],
                                           "dep_fingerprint": old["scope"]["dep_fingerprint"]},
                     "absent_in": art["preview"], "batch": batch}
        else:
            e = here[p]
            scope = {"subject": "sheet", "sheet": p, "sch_sha256": e["sch_sha256"], "dep_fingerprint": e["dep_fingerprint"],
                     "shown_png": {"path": e.get("png"), "sha256": (docs["hashes"].get(e.get("png") or "") or {}).get("sha256")},
                     "batch": batch}
        recs.append(new_record(ctx, "sheet_ack", msg, a, art, scope, a.supersedes))
    return finish(ctx, a, recs, prior)


def decide_exception(ctx, a):
    msg = owner_message(ctx, a)
    art, docs = artifact_for(ctx, a, "exception_accept")
    kind, _, sid = (a.subject or "").partition(":")
    if not sid:
        raise Refusal("--subject g8_row:<row> | safety_item:<S-n> | finding_group:<report stamp>:<group> is required")
    if not (a.bound or "").strip():
        raise Refusal("--bound (the accepted value or condition) is required")
    _, prior = existing(ctx)
    if kind == "g8_row":
        seen = docs["folder"] / "evidence" / "g8_budget_check.json"
        if not seen.is_file():
            raise Refusal("the preview shows no evidence/g8_budget_check.json")
        vals = g8_row_values(try_json(seen), sid)
        if vals is None:
            raise Refusal("row %s is not in the preview's evidence/g8_budget_check.json" % sid)
        sha = util.sha256_file(seen)
        gd = ctx.ddir / "reports" / "gates"
        rec_f = [f for f in sorted(gd.glob("*_G8/g8_budget_check.json")) if util.sha256_file(f) == sha] \
            if gd.is_dir() else []
        if not rec_f:
            raise Refusal("the preview's G8 evidence (%s) matches no reports/gates/*_G8 record" % short(sha))
        subject = dict({"kind": "g8_row", "id": sid}, **vals)
        subject["evidence"] = {"path": util.to_rel(rec_f[-1]), "sha256": sha}
        dnc = ["G8 status", "row status", "pcbsys status"]
    elif kind == "safety_item":
        sj = docs["folder"] / "approval" / "safety.json"
        doc = try_json(sj)
        it = next((i for i in (doc or {}).get("items") or [] if isinstance(i, dict) and i.get("id") == sid), None)
        if it is None:
            raise Refusal("safety item %s is not in the preview's approval/safety.json" % sid)
        subject = {"kind": "safety_item", "id": sid, "blocks": it.get("blocks"), "safety_json_sha256": util.sha256_file(sj)}
        dnc = ["safety item status", "pcbsys status"]
    elif kind == "finding_group":
        rp, _ = findings_report(ctx.ddir, stamp=sid.partition(":")[0])
        if rp is None:
            raise Refusal("no single agent review report reports/%s_agent_review_*.json" % sid.partition(":")[0])
        subject = {"kind": "finding_group", "id": sid, "report_sha256": util.sha256_file(rp)}
        dnc = ["finding status", "review status", "pcbsys status"]
    else:
        raise Refusal("--subject kind %r is not g8_row / safety_item / finding_group" % kind)
    scope = {"subject": subject, "bound": a.bound, "until": a.until, "does_not_change": dnc}
    return finish(ctx, a, [new_record(ctx, "exception_accept", msg, a, art, scope, a.supersedes)], prior)


def decide_stage(ctx, a):
    msg = owner_message(ctx, a)
    art, docs = artifact_for(ctx, a, "stage_approval")
    rg = a.rg
    if rg not in RG_IDS:
        raise Refusal("--rg must be one of %s" % list(RG_IDS))
    _, prior = existing(ctx)
    st = derive_status(ctx.design, ctx, technical=False)
    why = owner_reasons(rg, st)
    if why:
        raise Refusal("%s owner side not ready: %s" % (rg, "; ".join(why[:8])))
    rd = {"sheets": "all acknowledged" if rg in SHEET_RGS else "not required for %s" % rg,
          "must_findings_open": len([f for f in st["findings"][rg]["open_must"] if not f["covered"]]),
          "exceptions_in_force": [x["record_id"] for x in st["exceptions"] if x["state"] == "in force"]}
    scope = {"review": rg, "pcbsys_review_record": None, "readiness_at_decision": rd}
    if rg == "RG-prefab":
        scope["pack_items"] = sorted(({"path": "approval/" + k, "sha256": v} for k, v in docs["approval"].items()),
                                     key=lambda x: x["path"])
    pre = new_record(ctx, "stage_approval", msg, a, art, scope, a.supersedes)
    probs = validate(ctx, pre, prior, skip_pcbsys_record=True, write=True)
    if probs:
        raise Refusal("stage_approval refused: %s" % "; ".join(probs[:4]))
    folder = str(docs["folder"])
    argv = ("review", "record", rg, "--design", ctx.design, "--decision", "approved", "--by", "owner",
            "--artifact", folder, "--quote", a.quote)
    rc, out, err = pcbsys_call(*(argv + ("--dry-run",)))
    print((out or "").rstrip())
    if rc == 4:
        raise StaleAtBirth("`pcbsys review record --dry-run` exit 4: the review would be STALE at birth; nothing "
                           "written: %s" % (err or out or "").strip()[-400:])
    if rc != 0:
        raise Refusal("`pcbsys review record --dry-run` exit %s (refused); nothing written: %s"
                      % (rc, (err or out or "").strip()[-400:]))
    if a.dry_run:
        print(json.dumps(pre, indent=1, ensure_ascii=False))
        print("DRY RUN: pcbsys review record would write (exit 0); nothing written")
        return emit("DRY_RUN", EXIT_OK)
    rdir = ctx.ddir / "reports"
    before = set(rdir.glob("*_review_%s.json" % rg))
    rc, out, err = pcbsys_call(*argv)
    print((out or "").rstrip())
    new = sorted(set(rdir.glob("*_review_%s.json" % rg)) - before)
    if rc == 4:
        raise StaleAtBirth("`pcbsys review record` exit 4: pcbsys wrote %s STALE at birth; no owner record written"
                           % [repo_rel(p) for p in new])
    if rc != 0 or len(new) != 1:
        raise Refusal("`pcbsys review record` exit %s, new records %s; no owner record written: %s"
                      % (rc, [repo_rel(p) for p in new], (err or "").strip()[-400:]))
    scope["pcbsys_review_record"] = {"path": util.to_rel(new[0]), "sha256": util.sha256_file(new[0])}
    return finish(ctx, a, [new_record(ctx, "stage_approval", msg, a, art, scope, a.supersedes)], prior)


def decide_fab(ctx, a):
    msg = owner_message(ctx, a)
    art, docs = artifact_for(ctx, a, "fab_authorization")
    entries, prior = existing(ctx)
    eff, _, _ = effective(entries)
    pre = [e["rec"] for e in eff if e["kind"] == "stage_approval" and e["rec"]["scope"]["review"] == "RG-prefab"]
    if not pre:
        raise Refusal("no effective RG-prefab stage_approval record")
    prefab = pre[-1]
    if prefab["artifact"]["preview"] != art["preview"]:
        raise Refusal("the artifact is not the RG-prefab preview %s" % prefab["artifact"]["preview"])
    st = derive_status(ctx.design, ctx, technical=False)
    sf = st["safety"]
    why = [] if sf["valid"] else ["safety register not valid: %s" % "; ".join(sf["problems"][:3])]
    why += ["safety item %s blocks fabrication and is open without a current exception" % i
            for i in sf["classes"].get("fabrication", {}).get("open", [])]
    if why:
        raise Refusal("fab_authorization refused: %s" % "; ".join(why[:8]))
    rc, out, err = pcbsys_call("review", "show", "RG-prefab", "--design", ctx.design, timeout=300)
    try:
        shown = json.loads(out)
    except ValueError:
        shown = {}
    if rc != 0 or shown.get("status") != "PASS":
        raise Refusal("the RG-prefab review is not current (`pcbsys review show RG-prefab` exit %s, status %s): %s"
                      % (rc, shown.get("status"), str(shown.get("reason") or err)[:300]))
    pkg = (a.package or "").replace("\\", "/").strip("/")
    path = "pcb/%s/%s" % (ctx.design, pkg)
    man = from_repo(path) / "manifest.json"
    if not re.match(r"^06_exports/[^/]+$", pkg) or not man.is_file():
        raise Refusal("--package must be 06_exports/<RUN_ID> with a manifest.json (%s)" % path)
    scope = {"package": {"path": path, "manifest_sha256": util.sha256_file(man)},
             "prefab_stage_approval": prefab["record_id"], "qty": a.qty, "vendor": a.vendor, "variant": a.variant,
             "open_first_power_items": sf["classes"]["first_power"]["open"],
             "open_intended_use_items": sf["classes"]["intended_use"]["open"]}
    return finish(ctx, a, [new_record(ctx, "fab_authorization", msg, a, art, scope, a.supersedes)], prior)


def decide_withdrawal(ctx, a):
    msg = owner_message(ctx, a)
    art = None
    if a.artifact:
        art, _ = artifact_for(ctx, a, "withdrawal")
    _, prior = existing(ctx)
    scope = {"withdraws": a.withdraws, "reason_quote_is_the_quote": True}
    return finish(ctx, a, [new_record(ctx, "withdrawal", msg, a, art, scope)], prior)


DECIDE = {"sheet_ack": decide_sheet_ack, "exception_accept": decide_exception, "stage_approval": decide_stage,
          "fab_authorization": decide_fab, "withdrawal": decide_withdrawal}


# --------------------------------------------------------------------------------------------- CLI

_LINE = {}                                            # this invocation's PCBRUN line; main prints it last


def emit(status, code, run_dir=None, records=()):
    records = list(records)
    _LINE.clear()
    _LINE.update({"status": status, "exit_code": code, "run_dir": run_dir,
                  "record": records[0] if records else None, "records": records})
    return code


def action_decide(a, argv):
    ctx = Ctx(a.design)
    with runner_lock(a.design, argv, a.dry_run):
        return DECIDE[a.kind](ctx, a)


def action_status(a, argv):
    ctx = Ctx(a.design)
    st = derive_status(a.design, ctx)
    if a.preview:
        art, docs = check_artifact(ctx, pathlib.Path(a.preview).resolve())
        st["preview"] = dict(art, questions=questions(st, docs, art["purpose"]))
        st["index_sections"] = review_index_sections(st, docs, art["purpose"])
    base = pcbrun.runs_root(a.design)
    base.mkdir(parents=True, exist_ok=True)
    stem, n = "%s_approvals" % util.stamp(), 0
    while True:
        run = base / (stem if n == 0 else "%s_%d" % (stem, n))
        try:
            run.mkdir()
            break
        except FileExistsError:
            n += 1
    der = run / "derived"
    der.mkdir()
    st["derived_at"] = util.now_iso()
    util.atomic_write_json(der / "status.json", st)
    for name, fn in (("sheets.md", sheets_md), ("exceptions.md", exceptions_md), ("readiness.md", readiness_md)):
        util.atomic_write_bytes(der / name, fn(st).encode("utf-8"))
    if a.json:
        print(json.dumps(st, indent=1, ensure_ascii=False))
    for s in st["sheets"]:
        print("  sheet %-40s %s" % (s["stem"], s["status"]))
    for rg in RG_IDS:
        print("  %-13s owner %s" % (rg, st["readiness"]["rgs"][rg]["owner"]))
    print("  invalid records: %d" % len(st["records"]["invalid"]))
    return emit("DERIVED", EXIT_OK, run_dir=str(run))


def action_verify(a, argv):
    ctx = Ctx(a.design)
    entries = read_records(ctx)
    for e in entries:
        print("  %-7s %s%s" % ("valid" if e["valid"] else "INVALID", e["file"],
                               (" (%s)" % "; ".join(e["notes"]) if e["notes"] else "") if e["valid"]
                               else ": " + e["reason"]))
    bad = [e for e in entries if not e["valid"]]
    print("records: %d valid, %d invalid" % (len(entries) - len(bad), len(bad)))
    return emit("VERIFIED" if not bad else "INVALID", EXIT_OK if not bad else EXIT_REFUSED)


def build_parser():
    p = argparse.ArgumentParser(prog="approvals", description="owner records (CONVENTIONS 4a): decide, status, verify")
    sub = p.add_subparsers(dest="action", required=True)
    d = sub.add_parser("decide", help="write one owner record (or a sheet batch) from the owner's own message")
    ks = d.add_subparsers(dest="kind", required=True)

    def common(s, artifact=True):
        s.add_argument("--design", required=True)
        s.add_argument("--response-ref", help='"<transcript.jsonl>#<user message uuid>"')
        s.add_argument("--quote", help="the owner's exact words (a literal substring of that message)")
        s.add_argument("--recorded-by", help="the operator (default: manager (agent session <id>))")
        s.add_argument("--dry-run", action="store_true")
        if artifact:
            s.add_argument("--artifact", help="absolute path of the sealed preview folder")

    s = ks.add_parser("sheet_ack")
    common(s)
    s.add_argument("--sheet", action="append", help="stem | file number | path | root (repeat = one batch)")
    s.add_argument("--removed", action="store_true", help="acknowledge that the named sheet(s) are gone")
    s.add_argument("--supersedes")
    s = ks.add_parser("exception_accept")
    common(s)
    s.add_argument("--subject", help="g8_row:<row> | safety_item:<S-n> | finding_group:<stamp>:<group>")
    s.add_argument("--bound")
    s.add_argument("--until")
    s.add_argument("--supersedes")
    s = ks.add_parser("stage_approval")
    common(s)
    s.add_argument("--rg", required=True, choices=RG_IDS)
    s.add_argument("--supersedes")
    s = ks.add_parser("fab_authorization")
    common(s)
    s.add_argument("--package", required=True, help="06_exports/<RUN_ID>")
    s.add_argument("--qty", type=int, required=True)
    s.add_argument("--vendor", required=True)
    s.add_argument("--variant", required=True, help="<key>=<value>")
    s.add_argument("--supersedes")
    s = ks.add_parser("withdrawal")
    common(s)
    s.add_argument("--withdraws", required=True)
    s = sub.add_parser("status", help="derive the live status (writes only its run dir)")
    s.add_argument("--design", required=True)
    s.add_argument("--preview", help="absolute path of a sealed preview: add its questions / index sections")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("verify", help="validate every record; list the invalid ones")
    s.add_argument("--design", required=True)
    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    a = build_parser().parse_args(argv)
    _LINE.clear()
    try:
        code = {"decide": action_decide, "status": action_status, "verify": action_verify}[a.action](a, argv)
    except Refusal as exc:
        print("PCBRUN ERROR: %s" % exc, file=sys.stderr)
        code = emit("REFUSED", EXIT_REFUSED)
    except StaleAtBirth as exc:
        print("PCBRUN ERROR: %s" % exc, file=sys.stderr)
        code = emit("STALE", EXIT_STALE)
    except pcbrun.Refused as exc:
        print("PCBRUN ERROR: %s" % exc, file=sys.stderr)
        code = emit("LOCKED", EXIT_LOCK)
    except (pcbrun.RunnerError, IdentityError, hooks.ToolMissing, hooks.UnsafePath, OSError, ValueError) as exc:
        print("PCBRUN ERROR: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        code = emit("ERROR", EXIT_REFUSED)
    if a.action == "decide" and not a.dry_run and code != EXIT_LOCK:
        rec = pcbrun.review_page(a.design)                 # after the decision and its lock; never changes the code
        _LINE["review_page"] = rec["status"]
        print(pcbrun.review_page_line(rec))
        if rec["status"] == "WARNING":
            print("PCBRUN WARNING: %s: %s" % (pcbrun.REVIEW_PAGE, "; ".join(rec["errors"])[:500]), file=sys.stderr)
    print("PCBRUN:" + json.dumps(_LINE))
    return code


if __name__ == "__main__":
    sys.exit(main())
