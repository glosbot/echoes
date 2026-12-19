"""Self-contained preview native copies (pcbsys.native; `preview create --native`,).

A synthetic working project in the sandbox design uses a design-local symbol library (${KIPRJMOD}/lib) and an
engine-style footprint library reached through `${KIPRJMOD}/../../...` with a `${ECHOES_FAB_3D}` 3D model - the r6_3
shape whose plain copy broke. The bundle must be self-contained (static check = authority) and every negative of
the static check must be caught. No KiCad process runs here (the headless-ERC half is exercised by preview create).
"""

import json
import pathlib

import pytest

from pcbsys import hooks, native, preview

D = "TestBoard"

SCH = """(kicad_sch (version 20250114) (generator "test")
  (lib_symbols (symbol "local:RSYM" (property "Reference" "R")))
  (symbol (lib_id "local:RSYM") (at 10 10 0) (unit 1)
    (property "Reference" "R1" (at 0 0 0))
    (property "Footprint" "ext:FP1" (at 0 0 0)))
)
"""
SYM = '(kicad_symbol_lib (version 20241209) (generator "test")\n  (symbol "RSYM" (property "Reference" "R"))\n)\n'
FP = ('(footprint "FP1" (version 20241229) (generator "test")\n'
      '  (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu"))\n'
      '  (model "${ECHOES_FAB_3D}/FP1.step" (offset (xyz 0 0 0)))\n)\n')


def _table(head, rows):
    return "(%s\n  (version 7)\n%s)\n" % (head, "".join(
        '  (lib (name "%s")(type "KiCad")(uri "%s")(options "")(descr ""))\n' % r for r in rows))


@pytest.fixture
def project(sandbox, monkeypatch):
    pcb = sandbox / "pcb"
    prj = pcb / D / "02_circuit"
    (prj / "lib").mkdir(parents=True)
    (prj / (D + ".kicad_pro")).write_text('{"meta": {"filename": "%s.kicad_pro"}}\n' % D, encoding="utf-8")
    (prj / (D + ".kicad_sch")).write_text(SCH, encoding="utf-8")
    (prj / "lib/local.kicad_sym").write_text(SYM, encoding="utf-8")
    (prj / "sym-lib-table").write_text(_table("sym_lib_table", [("local", "${KIPRJMOD}/lib/local.kicad_sym")]),
                                       encoding="utf-8")
    (prj / "fp-lib-table").write_text(_table("fp_lib_table", [("ext", "${KIPRJMOD}/../../.eng/libs/ext.pretty")]),
                                      encoding="utf-8")
    (prj / (D + ".kicad_prl")).write_text("{}\n", encoding="utf-8")                  # GUI per-user state
    (prj / (D + "-backups")).mkdir()
    (prj / (D + "-backups") / "old.zip").write_bytes(b"zip")
    lib = pcb / ".eng/libs"
    (lib / "ext.pretty").mkdir(parents=True)
    (lib / "ext.pretty/FP1.kicad_mod").write_text(FP, encoding="utf-8")
    (lib / "ext.pretty/UNUSED.kicad_mod").write_text(FP.replace("FP1", "UNUSED"), encoding="utf-8")
    (lib / "ext.3dshapes").mkdir()
    (lib / "ext.3dshapes/FP1.step").write_bytes(b"ISO-10303-21; fake step\n")
    home = pcb / ".tools/kicad_config"
    (home / "9.0").mkdir(parents=True)
    (home / "9.0/sym-lib-table").write_text(_table("sym_lib_table", []), encoding="utf-8")
    (home / "9.0/fp-lib-table").write_text(_table("fp_lib_table", []), encoding="utf-8")
    monkeypatch.setattr(hooks, "tool_config", lambda: {"kicad_config_home": str(home),
                                                       "echoes_fab_3d": str(lib / "ext.3dshapes")})
    return prj


def test_bundle_is_self_contained(project, tmp_path):
    out = tmp_path / "native"
    b = native.bundle(D, "02_circuit", out)
    assert native.problems(out, b["stock"]) == []
    names = {f["path"]: f for f in b["files"]}
    assert set(names) == {D + ".kicad_pro", D + ".kicad_sch", "lib/local.kicad_sym", "lib/ext.pretty/FP1.kicad_mod",
                          "lib/ext.3dshapes/FP1.step", "sym-lib-table", "fp-lib-table"}
    assert names[D + ".kicad_sch"]["transform"] == "identical"
    assert names["lib/ext.pretty/FP1.kicad_mod"]["transform"] == "model-path-rewritten"
    assert '(model "${KIPRJMOD}/lib/ext.3dshapes/FP1.step"' in (out / "lib/ext.pretty/FP1.kicad_mod").read_text()
    from pcbsys import sch_tree
    uris = [e["uri"] for t in ("fp-lib-table", "sym-lib-table") for e in sch_tree.lib_table(out / t).values()]
    assert sorted(uris) == ["${KIPRJMOD}/lib/ext.pretty", "${KIPRJMOD}/lib/local.kicad_sym"]
    assert not list(out.rglob("*.kicad_prl")) and not list(out.rglob("*-backups"))     # per-user files never copied
    assert names["lib/ext.pretty/FP1.kicad_mod"]["source"] == "pcb/.eng/libs/ext.pretty/FP1.kicad_mod"


def _edit(p, old, new):
    t = p.read_text(encoding="utf-8")
    assert old in t
    p.write_text(t.replace(old, new), encoding="utf-8")


@pytest.mark.parametrize("attack,needle", [
    ("absolute_uri", "is not ${KIPRJMOD}/<plain relative path>"),
    ("parent_uri", "is not ${KIPRJMOD}/<plain relative path>"),
    ("missing_footprint", "footprint ext:FP1 not bundled"),
    ("model_outside", "is not ${KIPRJMOD}/<plain relative path>"),
    ("model_missing", "missing inside native/"),
    ("per_user_file", "per-user KiCad file"),
    ("unbundled_library", "neither bundled nor a stock KiCad library"),
])
def test_static_check_catches_every_escape(project, tmp_path, attack, needle):
    out = tmp_path / "native"
    b = native.bundle(D, "02_circuit", out)
    if attack == "absolute_uri":
        _edit(out / "fp-lib-table", "${KIPRJMOD}/lib/ext.pretty", str(project.parent.parent / ".eng/libs/ext.pretty"))
    elif attack == "parent_uri":
        _edit(out / "fp-lib-table", "${KIPRJMOD}/lib/ext.pretty", "${KIPRJMOD}/../lib/ext.pretty")
    elif attack == "missing_footprint":
        (out / "lib/ext.pretty/FP1.kicad_mod").unlink()
    elif attack == "model_outside":
        _edit(out / "lib/ext.pretty/FP1.kicad_mod", "${KIPRJMOD}/lib/ext.3dshapes/FP1.step", "${ECHOES_FAB_3D}/FP1.step")
    elif attack == "model_missing":
        (out / "lib/ext.3dshapes/FP1.step").unlink()
    elif attack == "per_user_file":
        (out / (D + ".kicad_prl")).write_text("{}", encoding="utf-8")
    else:
        (out / "fp-lib-table").write_text(_table("fp_lib_table", []), encoding="utf-8")
    probs = native.problems(out, b["stock"])
    assert any(needle in p for p in probs), probs


def test_bundle_refuses_a_missing_model_and_a_render_written_native(project, tmp_path):
    (project.parent.parent / ".eng/libs/ext.3dshapes/FP1.step").unlink()
    with pytest.raises(native.NativeError, match="3D model"):
        native.bundle(D, "02_circuit", tmp_path / "a")
    (tmp_path / "b").mkdir()
    with pytest.raises(native.NativeError, match="already exists"):
        native.bundle(D, "02_circuit", tmp_path / "b")
    with pytest.raises(native.NativeError, match="working KiCad project folder"):
        native.bundle(D, "reports", tmp_path / "c")


def test_design_files_skip_kicad_per_user_state_and_review_copies(project, sandbox):
    (sandbox / "pcb" / D / "review_copies/x").mkdir(parents=True)
    (sandbox / "pcb" / D / "review_copies/x/a.kicad_pro").write_text("{}", encoding="utf-8")
    (project / "fp-info-cache").write_text("cache", encoding="utf-8")
    (project / ("~%s.kicad_sch.lck" % D)).write_text("lock", encoding="utf-8")
    files = preview.design_files(D)
    assert "pcb/%s/02_circuit/%s.kicad_sch" % (D, D) in files
    assert not [p for p in files if p.endswith((".kicad_prl", ".lck", "fp-info-cache", ".zip")) or "review_copies" in p]
    assert json.loads((project / (D + ".kicad_pro")).read_text())["meta"]["filename"] == D + ".kicad_pro"


def test_per_user_names():
    for parts in (("a.kicad_prl",), ("x-backups", "a.zip"), ("fp-info-cache",), ("~a.kicad_sch.lck",),
                  ("_autosave-a.kicad_sch",), ("a.kicad_pcb-bak",)):
        assert native.per_user(parts), parts
    for parts in (("a.kicad_pro",), ("lib", "a.kicad_sym"), ("sheets", "01.kicad_sch")):
        assert not native.per_user(parts), parts
    assert pathlib.PurePosixPath("x").name == "x"
