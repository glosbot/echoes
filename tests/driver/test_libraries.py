"""Design libraries: a person's own design folders, listed in the machine config only."""

import os
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for sub in ("client", "server"):
    path = os.path.join(REPO, "driver", sub)
    if path not in sys.path:
        sys.path.insert(0, path)

import echoes_families as fam  # noqa: E402


def _family(root, name, *model_ids):
    folder = os.path.join(root, name, "02_models")
    os.makedirs(folder)
    os.makedirs(os.path.join(root, name, "01_components"))
    for mid in model_ids:
        with open(os.path.join(folder, "%s_model.py" % mid), "w", encoding="utf-8") as fh:
            fh.write("# model\n")


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.builtin = os.path.join(self.tmp.name, "families")
        self.mine = os.path.join(self.tmp.name, "mine")
        _family(self.builtin, "hello_box", "hello_box")
        _family(self.mine, "Lamp", "lamp", "lamp_xl")
        _family(self.mine, "Pot", "pot")
        _family(self.mine, "Copy", "hello_box")
        os.makedirs(os.path.join(self.mine, "notes"))

    def ids(self, libraries):
        return [(m["id"], m["source"]) for m in fam.discover_models([self.builtin], libraries)]

    def test_only_builtin_models_without_libraries(self):
        self.assertEqual(self.ids(None), [("hello_box", "builtin")])

    def test_a_library_shows_only_the_selected_families(self):
        libs = [{"root": self.mine, "families": ["Lamp"]}]
        self.assertEqual(self.ids(libs), [("hello_box", "builtin"), ("lamp", "library"),
                                          ("lamp_xl", "library")])

    def test_a_duplicate_id_is_hidden_and_reported(self):
        shadowed = []
        libs = [{"root": self.mine, "families": ["Copy", "Pot"]}]
        models = fam.discover_models([self.builtin], libs, shadowed)
        self.assertEqual([m["id"] for m in models], ["hello_box", "pot"])
        self.assertEqual([(m["id"], m["family"]) for m in shadowed], [("hello_box", "Copy")])
        self.assertEqual(models[0]["source"], "builtin")

    def test_scan_lists_design_folders_only(self):
        scan = fam.scan_library(self.mine)
        self.assertEqual(scan["root"], os.path.abspath(self.mine))
        self.assertEqual([(f["name"], f["models"]) for f in scan["families"]],
                         [("Copy", ["hello_box"]), ("Lamp", ["lamp", "lamp_xl"]), ("Pot", ["pot"])])

    def test_scanning_one_design_folder_uses_its_parent_as_root(self):
        scan = fam.scan_library(os.path.join(self.mine, "Pot"))
        self.assertEqual(scan["root"], os.path.abspath(self.mine))
        self.assertEqual([f["name"] for f in scan["families"]], ["Pot"])

    def test_scan_of_a_missing_folder_fails_loudly(self):
        with self.assertRaises(fam.ApiError):
            fam.scan_library(os.path.join(self.tmp.name, "nope"))

    def test_normalize_drops_bad_entries_and_merges_nothing_silently(self):
        libs = fam.normalize_libraries([{"root": self.mine, "families": ["Pot", "Pot", 3]},
                                        {"root": self.mine, "families": ["Lamp"]},
                                        {"families": ["x"]}, "junk"])
        self.assertEqual(libs, [{"root": os.path.abspath(self.mine), "families": ["Pot"]}])

    def test_families_object_applies_and_replaces_libraries(self):
        families = fam.Families([self.builtin], None, libraries=[{"root": self.mine, "families": ["Pot"]}])
        self.assertEqual([m["id"] for m in families.models()], ["hello_box", "pot"])
        families.set_libraries([])
        self.assertEqual([m["id"] for m in families.models()], ["hello_box"])
        self.assertEqual(families.find("hello_box")["family"], "hello_box")

    def test_extra_paths_join_the_import_scope(self):
        shared = os.path.join(self.tmp.name, "shared")
        os.makedirs(shared)
        families = fam.Families([self.builtin], None, extra_paths=[shared, os.path.join(shared, "gone")])
        self.assertIn(shared, families._scope(families.find("hello_box")))
        self.assertNotIn(os.path.join(shared, "gone"), families._scope(families.find("hello_box")))

    def test_the_repository_names_no_private_design(self):
        # The public tree ships exactly these example families; a person's own designs
        # come only from libraries in the machine config.
        root = os.path.join(REPO, "families")
        self.assertEqual(sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))),
                         ["hello_box", "icefinder", "te_sign"])


if __name__ == "__main__":
    unittest.main()
