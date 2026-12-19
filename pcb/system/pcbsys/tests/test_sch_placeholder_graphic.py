"""pcbsys.sch_hier placeholder graphic hook (engine item E3, review round-4 G4): a placeholder spec with
`graphic_from: "<lib>:<symbol>"` draws the stock symbol's graphics inside the placeholder rectangle while the
rectangle and every pin (connection point, side, length, number, name, electrical type) stay exactly those of the
plain placeholder, so a sheet laid out around the plain placeholder routes identically. A missing stock library /
symbol, a malformed or unknown spec key, a stock pin the placeholder lacks or a drawing that cannot fit is a SchError
(never a silent plain rectangle). Plain placeholders are byte-identical to the pre-E3 writer (golden text below).
Runs in the pcbsys venv (no kicad-sch-api); the stock-library cases use the pinned KiCad install."""

import re

import pytest

from pcbsys import hooks, sch_hier
from pcbsys.sch_hier import SchError

from conftest import REPO


@pytest.fixture(autouse=True)
def real_repo(monkeypatch):
    monkeypatch.setenv("ECHOES_REPO_ROOT", str(REPO))

# pre-E3 placeholder_raw output for the r6.9 SW2 template (pins 1 / 2 / MP 'mount', sides L / R / B)
GOLDEN_SW2 = (
    '(symbol "L:SW_Push_SKRTLAE010"\n(pin_names (offset 1.016))\n(exclude_from_sim no)\n(in_bom yes)\n(on_board yes)\n'
    '(property "Reference" "SW" (at 0 8.89 0) (effects (font (size 1.27 1.27))))\n'
    '(property "Value" "SW_Push_SKRTLAE010" (at 0 -11.43 0) (effects (font (size 1.27 1.27))))\n'
    '(property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
    '(property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
    '(property "Description" "desc" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
    '(symbol "SW_Push_SKRTLAE010_0_1" (rectangle (start -7.62 7.62) (end 7.62 -7.62) (stroke (width 0.254) '
    '(type default)) (fill (type background))))\n(symbol "SW_Push_SKRTLAE010_1_1"\n'
    '(pin passive line (at -10.16 5.08 0) (length 2.54) (name "~" (effects (font (size 1.27 1.27)))) '
    '(number "1" (effects (font (size 1.27 1.27)))))\n'
    '(pin passive line (at 10.16 5.08 180) (length 2.54) (name "~" (effects (font (size 1.27 1.27)))) '
    '(number "2" (effects (font (size 1.27 1.27)))))\n'
    '(pin passive line (at 0 -10.16 90) (length 2.54) (name "mount" (effects (font (size 1.27 1.27)))) '
    '(number "MP" (effects (font (size 1.27 1.27)))))\n)\n(embedded_fonts no)\n)')

SW2_PINS = [("1", "1", "passive"), ("2", "2", "passive"), ("MP", "mount", "passive")]
SW2_SIDES = {"1": "L", "2": "R", "MP": "B"}
SW1_PINS = [("1", "ON", "passive"), ("2", "COM", "passive"), ("3", "OFF", "passive"), ("SH", "SH", "passive")]
SW1_SIDES = {"2": "L", "1": "R", "3": "R", "SH": "B"}

# a stock-style library: one 2-pin contact symbol with every copied primitive kind + a body rectangle and a text
FX_LIB = """(kicad_symbol_lib
	(version 20241209)
	(generator "test")
	(symbol "SW_Fx"
		(pin_names (offset 1.016) (hide yes))
		(exclude_from_sim no) (in_bom yes) (on_board yes)
		(property "Reference" "SW" (at 0 3.81 0) (effects (font (size 1.27 1.27))))
		(property "Value" "SW_Fx" (at 0 -2.54 0) (effects (font (size 1.27 1.27))))
		(symbol "SW_Fx_0_1"
			(circle (center -2.032 0) (radius 0.508) (stroke (width 0) (type default)) (fill (type none)))
			(circle (center 2.032 0) (radius 0.508) (stroke (width 0) (type default)) (fill (type none)))
			(polyline (pts (xy -2.54 1.27) (xy 2.54 1.27)) (stroke (width 0) (type default)) (fill (type none)))
			(arc (start -1.27 1.905) (mid 0 2.54) (end 1.27 1.905) (stroke (width 0) (type default)) (fill (type none)))
			(bezier (pts (xy -1 0.5) (xy -0.5 1) (xy 0.5 1) (xy 1 0.5)) (stroke (width 0) (type default)) (fill (type none)))
			(rectangle (start -3 2.8) (end 3 -1) (stroke (width 0) (type default)) (fill (type none)))
			(text "X" (at 0 -1.5 0) (effects (font (size 1 1))))
		)
		(symbol "SW_Fx_1_1"
			(pin passive line (at -5.08 0 0) (length 2.54) (name "1" (effects (font (size 1.27 1.27))))
				(number "1" (effects (font (size 1.27 1.27)))))
			(pin passive line (at 5.08 0 180) (length 2.54) (name "2" (effects (font (size 1.27 1.27))))
				(number "2" (effects (font (size 1.27 1.27)))))
		)
		(embedded_fonts no)
	)
	(symbol "SW_Fx3"
		(symbol "SW_Fx3_0_1"
			(circle (center 0 0) (radius 0.5) (stroke (width 0) (type default)) (fill (type none)))
		)
		(symbol "SW_Fx3_1_1"
			(pin passive line (at -5.08 0 0) (length 2.54) (name "1" (effects (font (size 1.27 1.27))))
				(number "1" (effects (font (size 1.27 1.27)))))
			(pin passive line (at 5.08 0 180) (length 2.54) (name "9" (effects (font (size 1.27 1.27))))
				(number "9" (effects (font (size 1.27 1.27)))))
		)
	)
	(symbol "SW_Big"
		(symbol "SW_Big_0_1"
			(circle (center 0 0) (radius 9) (stroke (width 0) (type default)) (fill (type none)))
		)
		(symbol "SW_Big_1_1"
			(pin passive line (at -5.08 0 0) (length 2.54) (name "1" (effects (font (size 1.27 1.27))))
				(number "1" (effects (font (size 1.27 1.27)))))
		)
	)
)
"""
FX_PINS = [("1", "A", "passive"), ("2", "B", "input"), ("MP", "MP", "passive")]


@pytest.fixture
def fxlib(tmp_path, monkeypatch):
    monkeypatch.delenv("KICAD9_SYMBOL_DIR", raising=False)          # only the configured test library resolves
    p = tmp_path / "Fx.kicad_sym"
    p.write_text(FX_LIB, encoding="utf-8")
    return sch_hier.SymbolLib({"Fx": p}, "T_local")


def pin_lines(raw):
    return re.findall(r"^\(pin \w+ line .*$", raw, flags=re.M)


def unit0(raw, name):
    a = raw.index('(symbol "%s_0_1"' % name)
    return raw[a:sch_hier._scan_close(raw, a)]


def coords(txt):
    return [(float(m.group(2)), float(m.group(3))) for m in sch_hier._PT_RE.finditer(txt)]


def test_plain_placeholder_is_unchanged():
    assert sch_hier.placeholder_raw("L:SW_Push_SKRTLAE010", SW2_PINS, "SW", SW2_SIDES, "desc") == GOLDEN_SW2
    raw, changes = sch_hier.placeholder_raw("L:SW_Push_SKRTLAE010", SW2_PINS, "SW", SW2_SIDES, "desc",
                                            with_changes=True)
    assert raw == GOLDEN_SW2 and changes == []


def test_graphic_from_copies_the_drawing_and_keeps_every_pin(fxlib):
    plain = sch_hier.placeholder_raw("T_local:SW_X", FX_PINS, "SW", {"1": "L", "2": "R", "MP": "B"}, "tmpl")
    lid = fxlib.add_placeholder("SW_X", FX_PINS, "SW", {"1": "L", "2": "R", "MP": "B"}, "tmpl", "why",
                                graphic_from="Fx:SW_Fx")
    raw = fxlib.local[lid]["raw"]
    # pins: byte-identical lines (connection point, side, length 2.54, number, name, electrical type)
    assert pin_lines(raw) == pin_lines(plain) and len(pin_lines(raw)) == 3
    assert '(pin input line (at 10.16 5.08 180) (length 2.54) (name "B"' in raw          # pin 2 keeps its type
    assert '(number "MP"' in raw
    # names hidden, numbers shown; the plain rectangle and the fields are kept
    assert "(pin_names (offset 1.016) (hide yes))" in raw and "(pin_numbers" not in raw
    body = unit0(raw, "SW_X")
    assert body.count("(rectangle") == 1 and "(start -7.62 7.62) (end 7.62 -7.62)" in body
    assert body.count("(circle") == 2 and body.count("(arc") == 1 and body.count("(bezier") == 1
    assert "(text" not in body
    # every copied primitive + the two leads; the whole drawing stays inside the outline inset
    assert body.count("(polyline") == 1 + 2
    inset = 7.62 - sch_hier.GRAPHIC_MARGIN
    art = re.sub(r"\(rectangle .*?\(fill \(type background\)\)\)", "", body)
    assert all(abs(x) <= inset + 1e-6 and abs(y) <= inset + 1e-6 for x, y in coords(art)
               if (x, y) not in ((-7.62, 5.08), (7.62, 5.08)))                 # lead starts sit on the outline
    # the leads run from the pin ends on the outline straight to the stock contacts (rows line up)
    assert "(polyline (pts (xy -7.62 5.08) (xy -2.54 5.08))" in body
    assert "(polyline (pts (xy 7.62 5.08) (xy 2.54 5.08))" in body
    # the plunger side (y > 0 in the stock) would leave the outline at row 5.08: drawn flipped top-bottom
    assert "(center -2.032 5.08)" in body and "(xy -2.54 3.81) (xy 2.54 3.81)" in body
    rec = fxlib.local[lid]
    assert rec["graphic_from"] == "Fx:SW_Fx"
    g = [c for c in rec["changes"] if c.startswith("graphic from Fx:SW_Fx")]
    assert len(g) == 1 and "flipped top-bottom" in g[0] and "rectangle x1" in g[0] and "text x1" in g[0]
    assert re.search(r'\(property "Description" "tmpl; graphic from Fx:SW_Fx \(', raw)


def test_graphic_follows_the_placeholder_sides_by_flipping(fxlib):
    lid = fxlib.add_placeholder("SW_Y", FX_PINS, "SW", {"1": "R", "2": "L", "MP": "B"}, graphic_from="Fx:SW_Fx")
    rec = fxlib.local[lid]
    # left-right to match the sides, top-bottom so the plunger stays inside the outline
    assert "turned 180 deg" in rec["changes"][1] and "straight leads to the contacts of pins 1, 2" in rec["changes"][1]
    assert "(pin passive line (at 10.16 5.08 180)" in rec["raw"]                # pin 1 stays on the right


def test_graphic_errors_are_loud(fxlib):
    with pytest.raises(SchError, match=r"graphic_from Fx:SW_Nope cannot be resolved.*SW_Nope not found"):
        fxlib.add_placeholder("SW_X", FX_PINS, "SW", graphic_from="Fx:SW_Nope")
    with pytest.raises(SchError, match=r"graphic_from Nolib:SW_Push cannot be resolved.*not configured"):
        fxlib.add_placeholder("SW_X", FX_PINS, "SW", graphic_from="Nolib:SW_Push")
    with pytest.raises(SchError, match=r"is not '<library>:<symbol>'"):
        fxlib.add_placeholder("SW_X", FX_PINS, "SW", graphic_from="SW_Push")
    with pytest.raises(SchError, match=r"has pins \['9'\] the placeholder does not have"):
        fxlib.add_placeholder("SW_X", FX_PINS, "SW", graphic_from="Fx:SW_Fx3")
    with pytest.raises(SchError, match=r"does not fit the placeholder outline"):
        fxlib.add_placeholder("SW_X", FX_PINS, "SW", graphic_from="Fx:SW_Big")
    with pytest.raises(SchError, match=r"pin sides differ"):                  # a stock L / R pin on the top
        fxlib.add_placeholder("SW_X", FX_PINS, "SW", {"1": "T", "2": "R", "MP": "B"}, graphic_from="Fx:SW_Fx")
    assert not fxlib.local                                                       # nothing half-written


def test_build_rejects_unknown_placeholder_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(sch_hier, "_sw", lambda: None)
    spec = {"pins": SW2_PINS, "graphics_from": "Switch:SW_Push"}                 # typo: must not be ignored
    with pytest.raises(SchError, match=r"unknown spec keys \['graphics_from'\]"):
        sch_hier.build(tmp_path / "out", "t", {}, [], {}, placeholders={"Echoes_FAB:SW_X": spec})


@pytest.fixture
def stock(monkeypatch):
    try:
        d = hooks.stock_dirs()["KICAD9_SYMBOL_DIR"]
    except hooks.ToolMissing as exc:
        if hooks.load_lock() is not None:
            pytest.fail("pinned KiCad install missing: %s" % exc)
        pytest.skip(str(exc))
    monkeypatch.setenv("KICAD9_SYMBOL_DIR", d)
    return sch_hier.SymbolLib({}, "T_local")


@pytest.mark.parametrize("name,pins,sides,src,circles,leads", [
    ("SW_Push_SKRTLAE010", SW2_PINS, SW2_SIDES, "Switch:SW_Push", 2, ["(xy -7.62 5.08) (xy -2.54 5.08)",
                                                                       "(xy 7.62 5.08) (xy 2.54 5.08)"]),
    ("SW_SPDT_MSK12C02", SW1_PINS, SW1_SIDES, "Switch:SW_SPDT", 3, [
        "(xy 7.62 5.08) (xy 2.54 5.08)",                                         # ON (1): straight to the thrown contact
        "(xy -7.62 5.08) (xy -5.08 5.08) (xy -5.08 2.54) (xy -2.54 2.54)",        # COM (2): jog to the pivot
        "(xy 7.62 2.54) (xy 5.08 2.54) (xy 5.08 0) (xy 2.54 0)"]),                # OFF (3): jog to the open contact
])
def test_board_switches_from_the_pinned_stock_library(stock, tmp_path, name, pins, sides, src, circles, leads):
    """The r6.9 SW1 / SW2 templates drawn from the KiCad 9 Switch library: same pins as the plain placeholder
    (the sheet layout cannot move), the stock contacts drawn, and KiCad itself loads the written library."""
    plain = sch_hier.placeholder_raw("T_local:" + name, pins, "SW", sides, "d")
    lid = stock.add_placeholder(name, pins, "SW", sides, "d", "r", graphic_from=src)
    raw = stock.local[lid]["raw"]
    assert pin_lines(raw) == pin_lines(plain)
    body = unit0(raw, name)
    assert body.count("(circle") == circles and body.count("(rectangle") == 1
    for lead in leads:
        assert "(polyline (pts %s)" % lead in body
    lib = tmp_path / "T_local.kicad_sym"
    lib.write_text(sch_hier._lib_file(stock), encoding="utf-8")
    try:
        cli = hooks.tool("kicad_cli")
    except hooks.ToolMissing as exc:
        if hooks.load_lock() is not None:
            pytest.fail("pinned kicad-cli missing: %s" % exc)
        pytest.skip(str(exc))
    out = tmp_path / "svg"
    r = hooks.run_kicad([cli, "sym", "export", "svg", "--output", str(out), str(lib)], timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (out / ("%s_unit1.svg" % name)).is_file()
