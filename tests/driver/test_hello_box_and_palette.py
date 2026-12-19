"""Offline checks for the hello_box family (schema == defaults == intent table) and the palette."""
import importlib
import os
import re
import sys
import unittest
from unittest import mock

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import harness
from harness import REPO, OPS

FAMILY = os.path.join(REPO, "families", "hello_box")


class HelloBoxContractTests(unittest.TestCase):
    def setUp(self):
        mocks = {n: mock.MagicMock() for n in ("adsk", "adsk.core", "adsk.fusion")}
        patcher = mock.patch.dict(sys.modules, mocks)
        patcher.start()
        self.addCleanup(patcher.stop)
        saved_path = list(sys.path)
        self.addCleanup(setattr, sys, "path", saved_path)
        for p in (os.path.join(FAMILY, "02_models"), os.path.join(FAMILY, "01_components"), OPS):
            sys.path.insert(0, p)
        for name in ("hello_box", "hello_box_model", "base_model", "design_ops", "sketch_ops"):
            sys.modules.pop(name, None)
            self.addCleanup(sys.modules.pop, name, None)
        self.model = importlib.import_module("hello_box_model")
        self.component = importlib.import_module("hello_box")

    def schema_params(self):
        comps = self.model.get_model_schema()["components"]
        return {p["key"]: p for c in comps for p in c["params"]}

    def test_schema_defaults_equal_component_defaults(self):
        params = self.schema_params()
        self.assertEqual(set(params), set(self.component.DEFAULTS))
        for key, default in self.component.DEFAULTS.items():
            self.assertEqual(params[key]["default"], default, key)

    def test_intent_table_matches_schema(self):
        with open(os.path.join(FAMILY, "intent.md"), encoding="utf-8") as fh:
            rows = [l for l in fh if l.startswith("| `")]
        table = {}
        for line in rows:
            cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
            table[cells[0]] = cells[1:5]
        params = self.schema_params()
        self.assertEqual(set(table), set(params))
        for key, (default, lo, hi, step) in table.items():
            p = params[key]
            if p["type"] == "bool":
                self.assertEqual(default, "true" if p["default"] else "false", key)
                continue
            self.assertEqual(float(default), p["default"], key)
            self.assertEqual(float(lo), p["min"], key)
            self.assertEqual(float(hi), p["max"], key)
            self.assertEqual(float(step), p["step"], key)

    def test_defaults_are_inside_their_ranges(self):
        for key, p in self.schema_params().items():
            if p["type"] == "float":
                self.assertTrue(p["min"] <= p["default"] <= p["max"], key)

    def test_validation_rejects_impossible_geometry(self):
        H = self.component.HelloBox
        with self.assertRaises(ValueError):
            H(None, width=20, depth=20, wall=10)
        with self.assertRaises(ValueError):
            H(None, height=2, wall=3)
        with self.assertRaises(ValueError):
            H(None, lid_clearance=30)
        self.assertEqual(H(None).width, 60.0)

    def test_model_class_is_discoverable(self):
        import base_model
        self.assertTrue(issubclass(self.model.HelloBoxModel, base_model.BaseModel))

    def test_verify_payload_prints_one_verify_line_and_compiles(self):
        path = os.path.join(FAMILY, "05_tests", "verify_hello_box.py")
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        compile(src, path, "exec")
        self.assertEqual(len(re.findall(r'print\("VERIFY:"', src)), 1)

    def test_verify_payloads_build_only_into_the_proven_scratch_design(self):
        # A payload must take its design from driver.scratch_design(...) / require_owned_active(...),
        # never from app.activeProduct: after a failed activation that is the user's document.
        for rel in (("hello_box", "05_tests", "verify_hello_box.py"),
                    ("te_sign", "05_tests", "verify_te_sign_v3.py")):
            path = os.path.join(REPO, "families", *rel)
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            compile(src, path, "exec")
            self.assertIn("driver.scratch_design(", src, rel)
            self.assertNotRegex(src, r"Design\.cast\(\s*app\.activeProduct", rel)
        with open(os.path.join(REPO, "families", "te_sign", "05_tests", "verify_te_sign_v3.py"), encoding="utf-8") as fh:
            self.assertIn("document_ops.require_owned_active(", fh.read())


# ---- copyable examples: every one that ensures a scratch document must take the proven design
_PY_BLOCK = re.compile(r"```python\n(.*?)```", re.S)
_ACTIVE = re.compile(r"\bapp\.active(Product|Document)\b")


def unsafe_example(code):
    """None when `code` is safe, else the reason. An example that calls ensure_scratch must take its design from
    driver.scratch_design(...) and must not read app.activeProduct / app.activeDocument at all: after a refused
    or lost activation those are the person's own document."""
    if "ensure_scratch(" not in code:
        return None
    if "scratch_design(" not in code:
        return "calls ensure_scratch but never driver.scratch_design(...)"
    hit = _ACTIVE.search(code)
    if hit:
        return "reads %s after ensure_scratch" % hit.group(0)
    return None


def doc_files():
    skip = {".git", "out", "node_modules", "__pycache__", "pcb"}
    for top, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in skip]
        for f in files:
            if f.endswith((".md", ".html")):
                yield os.path.join(top, f)


class CopyableExampleTests(unittest.TestCase):
    def test_the_checker_rejects_an_example_that_builds_into_the_active_product(self):
        bad = ('info = driver.ensure_scratch("x")\n'
               'design = adsk.fusion.Design.cast(app.activeProduct)\n'
               'model_cls(design.rootComponent).build_artifact(p)\n')
        self.assertIn("never driver.scratch_design", unsafe_example(bad))
        both = 'info = driver.ensure_scratch("x")\ndriver.scratch_design(info)\nd = app.activeProduct\n'
        self.assertIn("app.activeProduct", unsafe_example(both))
        good = 'info = driver.ensure_scratch("x")\ndesign = driver.scratch_design(info)\n'
        self.assertIsNone(unsafe_example(good))

    def test_every_doc_example_that_ensures_a_scratch_document_uses_the_proven_design(self):
        checked, bad = 0, []
        for path in doc_files():
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for block in _PY_BLOCK.findall(text):
                if "ensure_scratch(" in block:
                    checked += 1
                why = unsafe_example(block)
                if why:
                    bad.append("%s: %s" % (os.path.relpath(path, REPO), why))
        self.assertEqual(bad, [])
        self.assertGreaterEqual(checked, 4)     # exec skeleton, isolated build, export, render at least

    def test_every_family_payload_that_ensures_a_scratch_document_uses_the_proven_design(self):
        checked, bad = 0, []
        for top, dirs, files in os.walk(os.path.join(REPO, "families")):
            dirs[:] = [d for d in dirs if d not in ("out", "__pycache__")]
            for f in files:
                if not f.endswith(".py") or f.startswith("test_"):
                    continue
                with open(os.path.join(top, f), encoding="utf-8") as fh:
                    src = fh.read()
                if ".ensure_scratch(" not in src:
                    continue
                checked += 1
                # the payload either takes driver.scratch_design(...) or hands the token to a family guard that
                # proves the document itself (icefinder: icefinder_v0_session.wrap(..., doc_token=token))
                if "scratch_design(" not in src and "doc_token=token" not in src:
                    bad.append("%s: ensure_scratch without a proven design" % f)
                if re.search(r"Design\.cast\(\s*app\.activeProduct", src):
                    bad.append("%s: casts app.activeProduct" % f)
        self.assertEqual(bad, [])
        self.assertGreaterEqual(checked, 3)


class PaletteTests(unittest.TestCase):
    def test_palette_never_talks_to_the_http_server(self):
        folder = os.path.join(REPO, "driver", "addin", "EchoesDriver", "palette")
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                text = fh.read().lower()
            for banned in ("fetch(", "xmlhttprequest", "localhost", "127.0.0.1", "websocket", "http://", "https://"):
                self.assertNotIn(banned, text, "%s contains %s" % (name, banned))
        with open(os.path.join(folder, "palette.html"), encoding="utf-8") as fh:
            self.assertIn("fusionSendData", fh.read())

    def test_manifest_and_names_do_not_collide(self):
        import json
        folder = os.path.join(REPO, "driver", "addin", "EchoesDriver")
        with open(os.path.join(folder, "EchoesDriver.manifest"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        self.assertEqual(manifest["type"], "addin")
        self.assertEqual(manifest["supportedOS"], "windows|mac")
        self.assertIs(manifest["runOnStartup"], True)
        self.assertEqual(manifest["author"], "Echoes authors")
        self.assertTrue(os.path.isfile(os.path.join(folder, manifest["iconFilename"])))
        with open(os.path.join(folder, "EchoesDriver.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotRegex(src, r"\.messageBox\(")
        for const in ("PALETTE_ID", "CMD_ID"):
            self.assertRegex(src, r'%s = "EchoesDriver' % const)
        self.assertIn('EVENT_ID = "EchoesDriverJob"', src)


class EngineIsGenericTests(unittest.TestCase):
    def test_no_messagebox_calls_in_engine(self):
        for sub in ("server", "ops", "client"):
            folder = os.path.join(REPO, "driver", sub)
            for name in os.listdir(folder):
                if name.endswith(".py"):
                    with open(os.path.join(folder, name), encoding="utf-8") as fh:
                        text = fh.read()
                    self.assertNotRegex(text, r"\.messageBox\(", name)


if __name__ == "__main__":
    unittest.main()
