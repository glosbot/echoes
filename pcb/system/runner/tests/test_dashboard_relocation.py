"""Product-hub navigation must preserve the PCB viewer, artifact links and old bookmarks."""
import html
import json
import pathlib
import re
import sys

import pytest

RUNNER = pathlib.Path(__file__).resolve().parents[1]
for folder in (RUNNER, RUNNER.parent, RUNNER / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import review_report as rr
from test_review_report import simple_board


def registry(design):
    root = design.parent.parent
    folder = root / "designs"
    folder.mkdir(exist_ok=True)
    record = {"products": [{"id": "example", "dashboard": "designs/example/index.html",
                            "pcb": {"design_id": design.name, "dashboard": "designs/example/pcb.html"}},
                           {"id": "research-board", "pcb": None}]}
    path = folder / "registry.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path, record


def test_relocation_preserves_prompt_script_hash_external_and_embedded_bytes(tmp_path):
    old = tmp_path / "pcb" / "Board" / "08_review_gate"
    new = tmp_path / "designs" / "example"
    exact = ('<script>const markup=\'<a href="../must-stay.txt">script</a>\';</script>'
             '<textarea><a href="../copy-this.txt">literal prompt</a> &amp; &#123;</textarea>'
             '<style>.x{background:url(../unchanged.png)}</style>'
             '<a href="#schematics/controller">Controller</a>'
             '<a href="https://example.com/a?x=1&amp;y=2">supplier</a>'
             '<a href="file:///C:/existing/file.pdf">absolute</a>'
             '<img src="data:image/png;base64,abcd">')
    source = ('<!doctype html><html><body>' + exact +
              '<a title=\'words href="../wrong.txt"\' href="../reports/a%20b.pdf?q=1&amp;x=2#page=3">PDF</a>'
              '<img src=../reports/img.png /><a href=../reports/notes.md>notes</a></body></html>')
    result = rr.rebase_local_links(source, old, new)
    assert exact in result
    assert 'title=\'words href="../wrong.txt"\'' in result
    assert 'href="../../pcb/Board/reports/a%20b.pdf?q=1&amp;x=2#page=3"' in result
    assert 'src="../../pcb/Board/reports/img.png"' in result
    assert 'href="../../pcb/Board/reports/notes.md"' in result
    assert "<base" not in result
    assert rr.rebase_local_links(source, old, old) == source


def test_registry_output_and_old_bookmarks_have_one_canonical_report(tmp_path, monkeypatch, capsys):
    design = simple_board(tmp_path, monkeypatch)
    registry(design)
    root = design.parent.parent
    assert rr.main(["--design", design.name]) == 0
    output = root / "designs/example/pcb.html"
    rendered = output.read_text(encoding="utf-8")
    assert "REVIEW_OK %s" % output.resolve() in capsys.readouterr().out
    assert 'href="index.html#pcb">Design overview</a>' in rendered
    assert 'href="../../dashboard.html">← Main dashboard</a>' in rendered
    assert "echoes.dashboard.tab.v1." in rendered
    for name in ("dashboard.html", "REVIEW.html"):
        legacy = design / "08_review_gate" / name
        redirect = legacy.read_text(encoding="utf-8")
        assert "location.search+location.hash" in redirect
        assert '../../../designs/example/pcb.html' in redirect
        assert "echoes.dashboard.tab.v1." not in redirect
    assert not list((root / "designs/example").glob("*.tmp"))


def test_explicit_out_rebases_asset_and_markdown_links_without_changing_legacy(tmp_path, monkeypatch):
    design = simple_board(tmp_path, monkeypatch)
    # Both generated assets and hand-written markdown historically resolve from 08_review_gate.
    artifact = design / "reports" / "a b.md"
    artifact.write_text("artifact", encoding="utf-8")
    config_path = design / "08_review_gate/dashboard.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["step_assets"] = {"pcb": [{"label": "Source notes", "path": "reports/a b.md"}]}
    config_path.write_text(json.dumps(config), encoding="utf-8")
    (design / "00_intent/r8/steps/pcb.md").write_text("Pending\n\nReview placement.", encoding="utf-8")
    (design / "00_intent/r8/architecture.md").write_text(
        "# Board\n\n[Markdown notes](../reports/a%20b.md)\n", encoding="utf-8")
    output = tmp_path / "different folder" / "detail.html"
    assert rr.main(["--design", design.name, "--out", str(output)]) == 0
    rendered = output.read_text(encoding="utf-8")
    expected = rr.local_href(artifact, output.parent)
    assert rendered.count('href="%s"' % html.escape(expected, quote=True)) == 2
    assert "data-copy-src=review-prompt-src" in rendered
    assert not (design / "08_review_gate/dashboard.html").exists()
    assert not (design / "08_review_gate/REVIEW.html").exists()


def test_registry_explicit_hub_location(tmp_path, monkeypatch):
    design = simple_board(tmp_path, monkeypatch)
    path, record = registry(design)
    record['dashboard'] = 'dashboard/index.html'
    record['products'][0]['dashboard'] = 'dashboard/example/index.html'
    record['products'][0]['pcb']['dashboard'] = 'dashboard/example/pcb.html'
    path.write_text(json.dumps(record), encoding='utf-8')
    binding = rr.product_dashboard(design.name)
    assert binding['hub'] == design.parent.parent / 'dashboard/index.html'
    assert binding['output'] == design.parent.parent / 'dashboard/example/pcb.html'


def test_product_can_hide_agent_prompt_without_removing_review(tmp_path, monkeypatch, capsys):
    design = simple_board(tmp_path, monkeypatch)
    path, record = registry(design)
    record['products'][0]['show_implementation_prompt'] = False
    path.write_text(json.dumps(record), encoding='utf-8')
    assert rr.main(['--design', design.name]) == 0
    rendered=(design.parent.parent/'designs/example/pcb.html').read_text(encoding='utf-8')
    assert 'id=review-answer' in rendered
    assert 'id=review-prompt' not in rendered
    assert 'Copy developer prompt' not in rendered


@pytest.mark.parametrize("bad", ["../outside.html", "/absolute.html", "C:/outside.html",
                                 "designs/../../outside.html", "designs/not-html.json", ""])
def test_registry_refuses_unsafe_or_non_html_paths(tmp_path, monkeypatch, bad):
    design = simple_board(tmp_path, monkeypatch)
    path, record = registry(design)
    record["products"][0]["pcb"]["dashboard"] = bad
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError):
        rr.main(["--design", design.name])
    assert not (design / "08_review_gate/dashboard.html").exists()


def test_registry_refuses_duplicate_claims(tmp_path, monkeypatch):
    design = simple_board(tmp_path, monkeypatch)
    path, record = registry(design)
    record["products"].append(record["products"][0])
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="multiple products"):
        rr.product_dashboard(design.name)


def test_product_prompt_is_copied_exactly_including_internal_separators(tmp_path, monkeypatch):
    design = simple_board(tmp_path, monkeypatch)
    path, record = registry(design)
    record["products"][0]["implementation_prompt"] = "designs/example/implementation_prompt.txt"
    path.write_text(json.dumps(record), encoding="utf-8")
    prompt = design.parent.parent / "designs/example/implementation_prompt.txt"
    prompt.parent.mkdir()
    content = '\nLead the whole design.\n\n---\nKeep this part too.\n<literal & text>\n\n'
    prompt.write_text(content, encoding="utf-8")
    assert rr.main(["--design", design.name]) == 0
    rendered = prompt.with_name("pcb.html").read_text(encoding="utf-8")
    copied = re.search(r'<textarea id=review-prompt-src[^>]*>(.*?)</textarea>', rendered, re.S).group(1)
    # The HTML parser consumes one LF immediately following a textarea start tag.
    assert html.unescape(copied.removeprefix("\n")) == content
    assert "You are planning a" not in copied       # legacy PCB prompt is not a second active source
    assert "coordinated PCB and CAD implementation prompt" in rendered


@pytest.mark.parametrize("bad", ["../outside.txt", "C:/outside.txt", "designs/prompt.html"])
def test_registry_refuses_unsafe_prompt_paths(tmp_path, monkeypatch, bad):
    design = simple_board(tmp_path, monkeypatch)
    path, record = registry(design)
    record["products"][0]["implementation_prompt"] = bad
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError):
        rr.product_dashboard(design.name)


def test_registry_refuses_symlink_escape(tmp_path, monkeypatch):
    design = simple_board(tmp_path, monkeypatch)
    path, record = registry(design)
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (path.parent / "escape").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("This host does not grant symlink creation")
    record["products"][0]["pcb"]["dashboard"] = "designs/escape/pcb.html"
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="outside"):
        rr.product_dashboard(design.name)
