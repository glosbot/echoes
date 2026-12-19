"""Offline tests for the CLI: doctor shape, install/uninstall into temp dirs, verify."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import harness  # noqa: F401  (puts driver/* on sys.path)
from harness import ServerCase, REPO

sys.path.insert(0, os.path.join(REPO, "cli"))
import echoes                                                   # noqa: E402
import echoes_client as ec                                      # noqa: E402


def run(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = echoes.main(argv)
    return code, out.getvalue()


class TempEnv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # Fusion's layout is <root>/API/AddIns with the per-user folders next to API. The
        # extra level keeps everything the CLI derives from the add-ins path (two levels
        # up) INSIDE this test's own temp dir, never in the shared OS temp directory.
        self.addins = os.path.join(self.tmp, "API", "AddIns")
        self.cfg = os.path.join(self.tmp, "cfg")
        patcher = mock.patch.dict(os.environ, {ec.ENV_ADDINS_DIR: self.addins, ec.ENV_CONFIG_DIR: self.cfg})
        patcher.start()
        self.addCleanup(patcher.stop)
        for k in (ec.ENV_URL, ec.ENV_TOKEN, ec.ENV_PORT):
            os.environ.pop(k, None)


class DoctorTests(TempEnv):
    def test_json_shape(self):
        code, out = run(["doctor", "--json"])
        doc = json.loads(out)                                   # exactly one JSON object
        self.assertEqual(code, 1)                               # no add-in, no server
        self.assertIs(doc["ok"], False)
        names = [c["name"] for c in doc["checks"]]
        self.assertEqual(names, ["os", "python", "addins_dir", "addin_install", "addin_single", "config", "exec",
                                 "server", "token", "families", "model_ids"])
        self.assertEqual(set(doc), {"ok", "checks", "setup_pending", "blocking"})
        for c in doc["checks"]:
            self.assertEqual(set(c), {"name", "ok", "detail", "fix"})
            self.assertEqual(bool(c["fix"]), not c["ok"], c)
        failed = {c["name"]: c for c in doc["checks"] if not c["ok"]}
        self.assertIn("addin_install", failed)
        self.assertTrue(failed["addin_install"]["fix"])
        self.assertTrue(next(c for c in doc["checks"] if c["name"] == "families")["ok"])

    def test_human_output(self):
        code, out = run(["doctor"])
        self.assertIn("addin_install", out)
        self.assertIn("fix:", out)

    def write_config(self, text):
        os.makedirs(self.cfg, exist_ok=True)
        with open(os.path.join(self.cfg, "config.json"), "w") as fh:
            fh.write(text)

    def doctor(self, *extra, platform="win32"):
        # doctor's "os" check blocks on anything but Windows and macOS (Fusion does not run there).
        # These scenarios are about the other checks, so they run as a supported platform wherever
        # the tests themselves run (CI is Linux); the unsupported case has its own test below.
        with mock.patch.object(sys, "platform", platform):
            code, out = run(["doctor", "--json"] + list(extra))
        doc = json.loads(out)
        return code, doc, {c["name"]: c for c in doc["checks"]}

    def test_unsupported_platform_is_a_blocking_finding(self):
        os.makedirs(self.addins)
        code, doc, checks = self.doctor("--pre-install", platform="linux")
        self.assertEqual(code, 1)
        self.assertFalse(checks["os"]["ok"])
        self.assertIn("os", doc["blocking"])

    def test_fresh_machine_findings_are_pending_not_blocking(self):
        os.makedirs(self.addins)
        code, doc, checks = self.doctor()
        self.assertEqual(code, 1)                               # plain doctor: anything failed is nonzero
        self.assertEqual(doc["blocking"], [])
        self.assertEqual(doc["setup_pending"], ["addin_install", "config", "exec", "server", "token"])
        code, doc, _checks = self.doctor("--pre-install")
        self.assertEqual((code, doc["ok"]), (0, True))          # what bootstrap accepts

    def test_pre_install_still_fails_on_a_real_problem(self):
        self.write_config('{"allow_exec": "false"}')
        code, doc, checks = self.doctor("--pre-install")
        self.assertEqual(code, 1)
        self.assertEqual(doc["blocking"], ["config", "exec"])
        self.assertIn("allow_exec", checks["config"]["detail"])
        self.assertIn("true or false", checks["config"]["detail"])
        self.assertFalse(checks["exec"]["ok"])

    def test_exec_state_is_its_own_check(self):
        run(["install", "--no-link"])
        _code, _doc, checks = self.doctor()
        self.assertTrue(checks["exec"]["ok"])
        self.assertIn("ENABLED", checks["exec"]["detail"])
        self.assertIn("--no-exec", checks["exec"]["detail"])
        run(["install", "--no-link", "--no-exec"])
        _code, _doc, checks = self.doctor()
        self.assertTrue(checks["exec"]["ok"])                   # an explicit choice, reported as such
        self.assertIn("DISABLED", checks["exec"]["detail"])
        self.write_config('{"port": 18195}')
        _code, doc, checks = self.doctor("--pre-install")
        self.assertFalse(checks["exec"]["ok"])
        self.assertIn("exec", doc["blocking"])


class InstallTests(TempEnv):
    def test_install_copies_and_is_idempotent_then_doctor_sees_it(self):
        code, out = run(["install", "--json"])
        res = json.loads(out)
        self.assertEqual(code, 0, res)
        link = os.path.join(self.addins, "EchoesDriver")
        self.assertFalse(echoes.is_link(link))                  # a copy: a link makes Fusion list it twice
        self.assertTrue(os.path.isfile(os.path.join(link, echoes.INSTALL_MARKER)))
        self.assertTrue(os.path.isfile(os.path.join(link, "EchoesDriver.py")))
        with open(os.path.join(self.cfg, "config.json")) as fh:
            cfg = json.load(fh)
        self.assertEqual(os.path.normcase(cfg["repo_root"]), os.path.normcase(echoes.REPO_ROOT))
        self.assertEqual(cfg["port"], 18195)
        self.assertTrue(cfg["allow_exec"])
        self.assertEqual(cfg["render_dir"], os.path.join(self.cfg, "renders"))
        self.assertIn(os.path.join(echoes.REPO_ROOT, "families"), cfg["families_roots"])
        code, out = run(["install", "--json"])                  # second run: no change, no error
        self.assertEqual(code, 0)
        _c, out = run(["doctor", "--json"])
        link_check = next(c for c in json.loads(out)["checks"] if c["name"] == "addin_install")
        self.assertTrue(link_check["ok"], link_check)

    def test_install_removes_duplicate_fusion_registrations(self):
        user_dir = os.path.join(os.path.dirname(os.path.dirname(self.addins)), "USERID")
        # Containment before anything is written: the folder must be new and inside this
        # test's own temp dir. The fixture's cleanup removes it with the temp dir.
        tmp_real = os.path.realpath(self.tmp)
        self.assertEqual(os.path.commonpath([tmp_real, os.path.realpath(user_dir)]), tmp_real)
        self.assertNotEqual(os.path.realpath(user_dir), tmp_real)
        os.makedirs(user_dir)                                   # exist_ok is off: never reuse a folder
        reg = os.path.join(user_dir, "JSLoadedScriptsinfo")
        mine = os.path.join(self.addins, "EchoesDriver", "EchoesDriver.py").replace(os.sep, "/")
        other = {"name": "Other", "path": "C:/x/Other/Other.py"}
        with open(reg, "w") as fh:
            json.dump({"loadedScripts": [
                other, {"name": "EchoesDriver", "path": mine},
                {"name": "EchoesDriver", "path": "C:/repo/driver/addin/EchoesDriver/EchoesDriver.py"}]}, fh)
        self.assertEqual(len(echoes.stale_registrations()), 1)
        real = echoes._fusion_running
        echoes._fusion_running = lambda: True
        try:
            code, _out = run(["install", "--json"])
            self.assertEqual(code, 1)                           # Fusion open: reported, not edited
            self.assertEqual(len(echoes.stale_registrations()), 1)
            echoes._fusion_running = lambda: False
            code, out = run(["install", "--json"])
        finally:
            echoes._fusion_running = real
        self.assertEqual(code, 0, out)
        with open(reg) as fh:
            left = json.load(fh)["loadedScripts"]
        self.assertEqual(left, [other, {"name": "EchoesDriver", "path": mine}])
        self.assertTrue(os.path.isfile(reg + ".echoes-backup"))

    def test_nothing_the_tests_derive_from_the_addins_path_leaves_the_temp_dir(self):
        tmp_real = os.path.realpath(self.tmp)
        derived = os.path.realpath(os.path.dirname(os.path.dirname(self.addins)))
        self.assertEqual(os.path.commonpath([tmp_real, derived]), tmp_real)

    def test_refuses_to_overwrite_a_real_folder(self):
        real = os.path.join(self.addins, "EchoesDriver")
        os.makedirs(real)
        with open(os.path.join(real, "keep.txt"), "w") as fh:
            fh.write("mine")
        code, out = run(["install", "--json"])
        self.assertEqual(code, 1)
        self.assertIn("refusing", json.loads(out).get("error", "") + out)
        self.assertTrue(os.path.isfile(os.path.join(real, "keep.txt")))

    def read_config(self):
        with open(os.path.join(self.cfg, "config.json")) as fh:
            return json.load(fh)

    def test_install_states_the_exec_choice(self):
        code, out = run(["install", "--no-link"])
        self.assertEqual(code, 0)
        self.assertIn("exec is ENABLED", out)
        self.assertIn("echoes install --no-exec", out)
        self.assertIs(self.read_config()["allow_exec"], True)
        code, out = run(["install", "--no-link", "--no-exec", "--json"])
        self.assertIs(json.loads(out)["allow_exec"], False)
        self.assertIs(self.read_config()["allow_exec"], False)
        code, out = run(["install", "--no-link"])               # a plain re-run keeps the choice
        self.assertIn("exec is DISABLED", out)
        self.assertIs(self.read_config()["allow_exec"], False)
        code, out = run(["install", "--no-link", "--exec"])
        self.assertIn("exec is ENABLED", out)
        self.assertIs(self.read_config()["allow_exec"], True)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            run(["install", "--no-link", "--exec", "--no-exec"])

    def test_install_refuses_a_malformed_boolean_until_told_which(self):
        os.makedirs(self.cfg)
        path = os.path.join(self.cfg, "config.json")
        with open(path, "w") as fh:
            fh.write('{"allow_exec": "false"}')
        code, out = run(["install", "--no-link"])
        self.assertEqual(code, 1)
        self.assertIn("allow_exec", out)
        with open(path) as fh:
            self.assertEqual(fh.read(), '{"allow_exec": "false"}')        # nothing written
        self.assertEqual(run(["install", "--no-link", "--no-exec"])[0], 0)
        self.assertIs(self.read_config()["allow_exec"], False)

    def test_removed_force_options_are_rejected(self):
        for argv in (["install", "--force"], ["uninstall", "--force"], ["generate", "gizmo", "--force"]):
            with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stderr(io.StringIO()):
                run(argv)
            self.assertEqual(ctx.exception.code, 2, argv)

    def test_port_and_no_exec_options(self):
        run(["install", "--no-link", "--port", "19000", "--no-exec", "--families-root", self.tmp])
        with open(os.path.join(self.cfg, "config.json")) as fh:
            cfg = json.load(fh)
        self.assertEqual((cfg["port"], cfg["allow_exec"]), (19000, False))
        self.assertIn(os.path.abspath(self.tmp), cfg["families_roots"])
        self.assertFalse(os.path.exists(os.path.join(self.addins, "EchoesDriver")))

    def test_uninstall_removes_only_its_own_install(self):
        run(["install"])
        link = os.path.join(self.addins, "EchoesDriver")
        code, _out = run(["uninstall"])
        self.assertEqual(code, 0)
        self.assertFalse(os.path.lexists(link))
        self.assertTrue(os.path.isfile(os.path.join(echoes.ADDIN_SRC, "EchoesDriver.py")))   # target intact
        real = os.path.join(self.addins, "EchoesDriver")
        os.makedirs(real)
        self.assertEqual(run(["uninstall"])[0], 1)               # a real folder is never removed
        self.assertTrue(os.path.isdir(real))

    # --- removal only when the installed copy provably matches what was installed ---------
    def installed(self):
        self.assertEqual(run(["install"])[0], 0)
        return os.path.join(self.addins, "EchoesDriver")

    def backups(self):
        root = echoes.backups_dir()
        tmp_real = os.path.realpath(self.tmp)
        self.assertEqual(os.path.commonpath([tmp_real, os.path.realpath(root)]), tmp_real)
        return sorted(os.listdir(root)) if os.path.isdir(root) else []

    def test_marker_records_a_manifest_of_every_installed_file(self):
        link = self.installed()
        with open(os.path.join(link, echoes.INSTALL_MARKER)) as fh:
            manifest = json.load(fh)["manifest"]
        self.assertIn("EchoesDriver.py", manifest)
        self.assertEqual(manifest["EchoesDriver.py"], echoes._sha256_file(os.path.join(link, "EchoesDriver.py")))
        self.assertNotIn(echoes.INSTALL_MARKER, manifest)

    def test_unmodified_install_is_removed_cleanly(self):
        link = self.installed()
        os.makedirs(os.path.join(link, "__pycache__"))           # Fusion's own cache is not a user change
        with open(os.path.join(link, "__pycache__", "EchoesDriver.cpython-312.pyc"), "wb") as fh:
            fh.write(b"\0")
        code, out = run(["uninstall", "--json"])
        self.assertEqual(code, 0, out)
        self.assertNotIn("backup", json.loads(out))
        self.assertFalse(os.path.lexists(link))
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.leftovers(), [])

    def leftovers(self):
        parent = os.path.dirname(self.addins)
        return sorted(n for n in os.listdir(parent) if n.startswith("EchoesDriver-removing"))

    def add_file(self, link, rel, data=b"\0"):
        path = os.path.join(link, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)

    def test_recognised_cache_files_of_manifest_sources_are_removed_cleanly(self):
        link = self.installed()
        self.add_file(link, "__pycache__/EchoesDriver.cpython-313.pyc")
        self.add_file(link, "__pycache__/EchoesDriver.cpython-313.opt-1.pyc")
        self.assertEqual(echoes._install_unchanged(link), (True, ""))
        code, out = run(["uninstall", "--json"])
        self.assertEqual(code, 0, out)
        self.assertNotIn("backup", json.loads(out))
        self.assertFalse(os.path.lexists(link))
        self.assertEqual((self.backups(), self.leftovers()), ([], []))

    def assert_backed_up_with(self, rel):
        link = self.installed()
        self.add_file(link, rel, b"user bytes")
        code, out = run(["uninstall", "--json"])
        self.assertEqual(code, 0, out)
        backup = json.loads(out)["backup"]
        self.assertFalse(os.path.lexists(link))
        with open(os.path.join(backup, *rel.split("/")), "rb") as fh:
            self.assertEqual(fh.read(), b"user bytes")
        self.assertEqual(len(self.backups()), 1)

    def test_a_cache_folder_outside_the_manifest_dirs_is_backed_up(self):
        self.assert_backed_up_with("custom/__pycache__/mine.pyc")

    def test_a_cache_file_with_an_unknown_stem_is_backed_up(self):
        self.assert_backed_up_with("__pycache__/unknown.cpython-313.pyc")

    def test_non_pyc_content_in_a_cache_folder_is_backed_up(self):
        self.assert_backed_up_with("__pycache__/notes.txt")

    def test_a_cache_file_with_an_unrecognised_tag_is_backed_up(self):
        self.assert_backed_up_with("__pycache__/EchoesDriver.orig.pyc")

    def test_cache_byproduct_rule(self):
        manifest = {"EchoesDriver.py": "x", "pkg/mod.py": "y"}
        ok = ["__pycache__/EchoesDriver.cpython-313.pyc", "pkg/__pycache__/mod.cpython-312.opt-2.pyc",
              "__pycache__/EchoesDriver.cpython-313.opt-1.pyc", "pkg/__pycache__/mod.pypy310.pyc"]
        bad = ["__pycache__/mod.cpython-313.pyc", "pkg/__pycache__/EchoesDriver.cpython-313.pyc",
               "custom/__pycache__/mine.pyc", "__pycache__/EchoesDriver.pyc", "__pycache__/sub/EchoesDriver.cpython-313.pyc",
               "__pycache__/EchoesDriver.cpython-313.txt", "EchoesDriver.cpython-313.pyc",
               "__pycache__/EchoesDriver.orig.pyc", "__pycache__/EchoesDriver.backup.pyc",
               "__pycache__/EchoesDriver.cpython-313.opt-3.pyc", "__pycache__/EchoesDriver.cpython-3.pyc",
               "__pycache__/EchoesDriver.cpython313.pyc", "__pycache__/EchoesDriver.jython-27.pyc",
               "__pycache__/EchoesDriver.cpython-313.opt-1.opt-1.pyc"]
        for rel in ok:
            self.assertTrue(echoes._cache_byproduct(rel, manifest), rel)
        for rel in bad:
            self.assertFalse(echoes._cache_byproduct(rel, manifest), rel)

    def test_a_failed_delete_after_the_move_is_reported_truthfully(self):
        link = self.installed()
        with mock.patch("shutil.rmtree", side_effect=OSError("locked")):
            code, out = run(["uninstall", "--json"])
        self.assertEqual(code, 1, out)
        res = json.loads(out)
        self.assertFalse(os.path.lexists(link))                 # out of AddIns: Fusion no longer loads it
        (name,) = self.leftovers()
        trash = os.path.join(os.path.dirname(self.addins), name)
        self.assertEqual(os.path.normcase(res["leftover"]), os.path.normcase(trash))
        self.assertTrue(os.path.isfile(os.path.join(trash, "EchoesDriver.py")))
        self.assertEqual(self.backups(), [])
        _c, human = run(["install"])                            # a fresh install still works
        self.assertEqual(_c, 0, human)

    def test_a_failed_move_says_nothing_was_touched(self):
        link = self.installed()
        with mock.patch("os.rename", side_effect=OSError("in use")):
            code, out = run(["uninstall"])
        self.assertEqual(code, 1, out)
        self.assertIn("left in place untouched", out)
        self.assertEqual(echoes._install_unchanged(link), (True, ""))
        self.assertEqual(self.leftovers(), [])

    def test_uninstall_backs_up_a_modified_file(self):
        link = self.installed()
        with open(os.path.join(link, "EchoesDriver.py"), "a") as fh:
            fh.write("\n# my edit\n")
        code, out = run(["uninstall", "--json"])
        self.assertEqual(code, 0, out)
        backup = json.loads(out)["backup"]
        self.assertFalse(os.path.lexists(link))
        with open(os.path.join(backup, "EchoesDriver.py")) as fh:
            self.assertIn("# my edit", fh.read())
        self.assertEqual(len(self.backups()), 1)

    def test_uninstall_backs_up_an_extra_user_file(self):
        link = self.installed()
        with open(os.path.join(link, "notes.txt"), "w") as fh:
            fh.write("mine")
        code, out = run(["uninstall"])
        self.assertEqual(code, 0, out)
        self.assertIn("added: notes.txt", out)
        (name,) = self.backups()
        self.assertTrue(os.path.isfile(os.path.join(echoes.backups_dir(), name, "notes.txt")))

    def test_marker_without_manifest_is_backed_up(self):
        link = self.installed()
        with open(os.path.join(link, echoes.INSTALL_MARKER), "w") as fh:
            json.dump({"source": echoes.ADDIN_SRC, "digest": "old"}, fh)          # an older install
        code, out = run(["uninstall"])
        self.assertEqual(code, 0, out)
        self.assertIn("no file manifest", out)
        self.assertFalse(os.path.lexists(link))
        self.assertEqual(len(self.backups()), 1)

    def test_reinstall_over_a_modified_install_keeps_the_user_content(self):
        link = self.installed()
        with open(os.path.join(link, "EchoesDriver.py"), "w") as fh:
            fh.write("# replaced by the user\n")
        code, out = run(["install", "--json"])
        self.assertEqual(code, 0, out)
        backup = json.loads(out)["backup"]
        with open(os.path.join(backup, "EchoesDriver.py")) as fh:
            self.assertEqual(fh.read(), "# replaced by the user\n")
        self.assertEqual(echoes._install_unchanged(link), (True, ""))   # a fresh, verified copy
        self.assertEqual(run(["install"])[0], 0)                       # and it stays re-runnable
        self.assertEqual(len(self.backups()), 1)

    def test_a_link_inside_the_install_is_never_followed(self):
        link = self.installed()
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        with open(os.path.join(outside, "precious.txt"), "w") as fh:
            fh.write("keep")
        ext = os.path.join(link, "ext")
        try:
            os.symlink(outside, ext, target_is_directory=True)
        except (OSError, NotImplementedError):
            if not sys.platform.startswith("win"):
                self.skipTest("this machine cannot create symlinks")
            import subprocess                                     # a junction needs no privilege
            subprocess.run(["cmd", "/c", "mklink", "/J", ext, outside], capture_output=True)
            if not echoes.is_link(ext):
                self.skipTest("this machine cannot create links")
        unchanged, reason = echoes._install_unchanged(link)
        self.assertFalse(unchanged)
        self.assertIn("link", reason)
        self.assertEqual(run(["uninstall"])[0], 0)
        self.assertTrue(os.path.isfile(os.path.join(outside, "precious.txt")))
        self.assertEqual(len(self.backups()), 1)

    def test_missing_addins_dir_without_override_fails_with_hint(self):
        env = dict(os.environ)
        env.pop(ec.ENV_ADDINS_DIR)
        env["APPDATA"] = os.path.join(self.tmp, "nowhere")
        env["HOME"] = env["USERPROFILE"] = os.path.join(self.tmp, "nowhere")
        with mock.patch.dict(os.environ, env, clear=True):
            code, out = run(["install"])
        self.assertEqual(code, 1)
        self.assertIn("Start Fusion", out)


class PurgeTests(TempEnv):
    """`uninstall --purge` deletes only the driver's own files in its config directory."""
    DRIVER_FILES = ("server.json", "logs/addin.log", "logs/job_0a1b2c3d.txt", "renders/render_1700000000000.png")

    def write(self, rel, data=b"x"):
        path = os.path.join(self.cfg, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def setup_driver_files(self):
        self.assertEqual(run(["install"])[0], 0)                # writes config.json, copies the add-in
        for rel in self.DRIVER_FILES:
            self.write(rel)

    def test_unrelated_content_is_kept_and_reported(self):
        self.setup_driver_files()
        mine = [self.write("notes.txt", b"mine"), self.write("projects/a.txt", b"mine"),
                self.write("logs/other.txt", b"mine")]
        code, out = run(["uninstall", "--purge", "--json"])
        self.assertEqual(code, 0, out)
        res = json.loads(out)
        for rel in ("config.json",) + self.DRIVER_FILES:
            self.assertFalse(os.path.exists(os.path.join(self.cfg, *rel.split("/"))), rel)
        for path in mine:
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), b"mine")
        self.assertEqual(sorted(res["left"]), ["logs/other.txt", "notes.txt", "projects/"])
        self.assertIs(res["config_dir_removed"], False)
        self.assertFalse(os.path.exists(os.path.join(self.cfg, "renders")))   # emptied driver folder removed
        _c, human = run(["uninstall", "--purge"])
        self.assertIn("left in place", human)
        self.assertIn("notes.txt", human)

    def test_only_driver_files_removes_the_directory(self):
        self.setup_driver_files()
        code, out = run(["uninstall", "--purge", "--json"])
        self.assertEqual(code, 0, out)
        res = json.loads(out)
        self.assertEqual((res["left"], res["config_dir_removed"]), ([], True))
        self.assertFalse(os.path.lexists(self.cfg))
        self.assertFalse(os.path.lexists(os.path.join(self.addins, "EchoesDriver")))

    def test_purge_works_when_the_add_in_is_already_gone(self):
        self.write("server.json")
        code, out = run(["uninstall", "--purge", "--json"])
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.lexists(self.cfg))

    def assert_refused(self, expect_in):
        self.assertEqual(run(["install"])[0], 0)
        code, out = run(["uninstall", "--purge", "--json"])
        res = json.loads(out)
        self.assertEqual(code, 1, out)
        self.assertIn(expect_in, res["error"])
        self.assertIn("Nothing was removed", res["error"])
        self.assertTrue(os.path.isfile(os.path.join(self.addins, "EchoesDriver", "EchoesDriver.py")))
        return res

    def test_refuses_the_home_directory(self):
        os.makedirs(self.cfg)
        self.write("keep.txt")
        with mock.patch.object(echoes.os.path, "expanduser", return_value=self.cfg):
            self.assert_refused("home directory")
        self.assertTrue(os.path.isfile(os.path.join(self.cfg, "keep.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.cfg, "config.json")))

    def test_refuses_the_repository_root(self):
        os.makedirs(self.cfg)
        with mock.patch.object(echoes, "REPO_ROOT", os.path.join(self.cfg, "repo")):
            self.assert_refused("repository root")                 # a folder containing the repo
        with mock.patch.object(echoes, "REPO_ROOT", self.cfg):
            self.assertIn("repository root", echoes._purge_refusal(self.cfg))
        self.assertTrue(os.path.isfile(os.path.join(self.cfg, "config.json")))

    def test_refuses_a_filesystem_root(self):
        root = os.path.abspath(os.sep)
        self.assertIn("filesystem root", echoes._purge_refusal(root))   # checked, never purged

    def test_refuses_a_link(self):
        target = os.path.join(self.tmp, "elsewhere")
        os.makedirs(target)
        with open(os.path.join(target, "server.json"), "w") as fh:
            fh.write("{}")
        try:
            os.symlink(target, self.cfg, target_is_directory=True)
        except (OSError, NotImplementedError):
            if not sys.platform.startswith("win"):
                self.skipTest("this machine cannot create symlinks")
            import subprocess                                     # a junction needs no privilege
            subprocess.run(["cmd", "/c", "mklink", "/J", self.cfg, target], capture_output=True)
            if not echoes.is_link(self.cfg):
                self.skipTest("this machine cannot create links")
        self.assert_refused("link")
        self.assertTrue(os.path.isfile(os.path.join(target, "server.json")))
        self.assertTrue(os.path.isfile(os.path.join(target, "config.json")))


class ReloadCliTests(ServerCase):
    """`echoes reload` against real servers: the "add-in" here is a thread that stops the old
    server and starts a new one on the SAME port, which writes a new token to server.json."""

    def setUp(self):
        super().setUp()
        self.addins = os.path.join(self.tmp, "API", "AddIns")
        patcher = mock.patch.dict(os.environ, {ec.ENV_CONFIG_DIR: self.state, ec.ENV_ADDINS_DIR: self.addins})
        patcher.start()
        self.addCleanup(patcher.stop)
        for k in (ec.ENV_URL, ec.ENV_TOKEN, ec.ENV_PORT):
            os.environ.pop(k, None)
        self.assertEqual(run(["install", "--json"])[0], 0)       # an installed copy to refresh
        self.servers = []
        self.server.on_reload_request = self.swap

    def swap(self):
        import threading
        import time

        def later():
            time.sleep(0.3)                                       # the gap the CLI must ride out
            old_token = self.server.token
            self.server.stop()
            new = harness.srv.DriverServer(self.app, config={"families_roots": [self.families_root],
                                                             "allow_exec": True}, state_dir=self.state)
            new.reload_info = {"count": 1, "previous": {"start_id": self.server.start_id},
                               "purged": ["echoes_driver_server"], "palette_was_open": True,
                               "palette_reopened": False, "complete": False}
            new.start(port=self.port)
            self.servers.append(new)
            self.assertNotEqual(new.token, old_token)
            time.sleep(0.3)                                       # the add-in still reopening the panel
            new.reload_info.update(palette_reopened=True, complete=True)
        threading.Thread(target=later, daemon=True).start()

    def tearDown(self):
        for server in self.servers:
            server.stop()

    def test_reload_waits_for_the_new_instance_and_reads_its_token(self):
        old_id = self.server.start_id
        os.makedirs(os.path.join(self.state, "logs"), exist_ok=True)
        with open(os.path.join(self.state, "logs", "addin.log"), "w") as fh:
            fh.write("x EchoesDriver: ready\nx EchoesDriver: reload: begin\nx EchoesDriver: reload: done\n")
        code, out = run(["reload", "--json"])
        res = json.loads(out)
        self.assertEqual(code, 0, res)
        self.assertEqual(res["before"]["start_id"], old_id)
        self.assertEqual(res["after"]["start_id"], self.servers[0].start_id)
        self.assertNotEqual(res["after"]["start_id"], old_id)
        self.assertTrue(res["reload"]["palette_reopened"])
        self.assertEqual(res["log"], ["x EchoesDriver: reload: begin", "x EchoesDriver: reload: done"])
        self.assertIs(res["addin_refreshed"], False)               # the installed copy was current
        self.assertEqual(ec.call("GET", "/api/reload")["start_id"], self.servers[0].start_id)  # new token works

    def test_human_output_names_old_and_new_server_and_the_panel(self):
        code, out = run(["reload"])
        self.assertEqual(code, 0, out)
        self.assertIn("server %s -> %s" % (self.server.start_id, self.servers[0].start_id), out)
        self.assertIn("panel: open, reopened", out)

    def test_no_new_server_within_the_deadline_fails_loudly(self):
        self.server.on_reload_request = lambda: None             # the add-in never restarts
        code, out = run(["reload", "--deadline", "1.5", "--json"])
        res = json.loads(out)
        self.assertEqual(code, 1)
        self.assertIn("no new driver answered within 2 s", res["error"])
        self.assertIn("echoes doctor", res["error"])

    def test_a_refusal_by_the_add_in_is_reported(self):
        def refuse():
            self.server.reload_state = {"status": "refused", "error": "1 job(s) running or queued"}
        self.server.on_reload_request = refuse
        code, out = run(["reload", "--deadline", "10", "--json"])
        res = json.loads(out)
        self.assertEqual(code, 1)
        self.assertIn("reload refused by the add-in", res["error"])
        self.assertIn("1 job(s)", res["error"])

    def test_without_an_installed_add_in_it_says_install_first(self):
        shutil.rmtree(os.path.join(self.addins, "EchoesDriver"))
        code, out = run(["reload"])
        self.assertEqual(code, 1)
        self.assertIn("run `echoes install` and start Fusion first", out)

    def test_models_marks_what_generate_cannot_build(self):
        path = os.path.join(self.families_root, "gizmo_family", "02_models", "gizmo_model.py")
        with open(path, "a") as fh:
            fh.write("\nGENERATE_UNSUPPORTED = 'built by its payload. Run `echoes verify gizmo_family`.'\n")
        code, out = run(["models"])
        self.assertEqual(code, 0)
        self.assertIn("gizmo  (gizmo_family)  - built by `echoes verify gizmo_family`, not by generate", out)
        model = json.loads(run(["models", "--json"])[1])["models"][0]
        self.assertEqual((model["generate"], model["generate_command"]), (False, "echoes verify gizmo_family"))


    def test_models_marks_a_one_click_build(self):
        path = os.path.join(self.families_root, "gizmo_family", "02_models", "gizmo_model.py")
        with open(path, "a") as fh:
            fh.write("\nGENERATE_UNSUPPORTED = 'built by its payload. Run `echoes verify gizmo_family`.'\n")
        os.makedirs(os.path.join(self.families_root, "gizmo_family", "05_tests"))
        with open(os.path.join(self.families_root, "gizmo_family", "05_tests", "verify_gizmo_family.py"), "w") as fh:
            fh.write("print('VERIFY:{\"pass\": true, \"errors\": []}')\n")
        code, out = run(["models"])
        self.assertIn("gizmo  (gizmo_family)  - built by `echoes verify gizmo_family` (one-click Build in the panel), "
                      "not by generate", out)
        model = json.loads(run(["models", "--json"])[1])["models"][0]
        self.assertEqual((model["generate"], model["build"], model["build_command"]),
                         (False, "verify", "echoes verify gizmo_family"))
        code, out = run(["generate", "gizmo", "--json"])               # generate still refuses
        self.assertEqual(code, 1)
        self.assertIn("generate is not available for gizmo", out)

class ReloadExecOffCliTests(ServerCase):
    config_extra = {"allow_exec": False}

    def test_reload_is_refused_when_exec_is_off(self):
        addins = os.path.join(self.tmp, "API", "AddIns")
        patcher = mock.patch.dict(os.environ, {ec.ENV_CONFIG_DIR: self.state, ec.ENV_ADDINS_DIR: addins})
        patcher.start()
        self.addCleanup(patcher.stop)
        for k in (ec.ENV_URL, ec.ENV_TOKEN, ec.ENV_PORT):
            os.environ.pop(k, None)
        os.makedirs(addins)
        echoes._copy_addin(os.path.join(addins, "EchoesDriver"))
        self.server.on_reload_request = lambda: self.fail("must not fire")
        code, out = run(["reload", "--json"])
        res = json.loads(out)
        self.assertEqual((code, res["status"]), (1, 403))
        self.assertIn("reload is disabled", res["error"])


class LiveCliTests(ServerCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {ec.ENV_CONFIG_DIR: self.state})
        patcher.start()
        self.addCleanup(patcher.stop)
        for k in (ec.ENV_URL, ec.ENV_TOKEN):
            os.environ.pop(k, None)

    def test_health_models_schema_exec_result(self):
        code, out = run(["health", "--json"])
        self.assertEqual((code, json.loads(out)["ok"]), (0, True))
        self.assertEqual(json.loads(run(["models", "--json"])[1])["models"][0]["id"], "gizmo")
        self.assertEqual(json.loads(run(["schema", "gizmo", "--json"])[1])["schema"]["model_name"], "Gizmo")
        code, out = run(["exec", "--code", "print('hello')", "--json"])
        job = json.loads(out)["job"]
        self.assertEqual((code, job["status"]), (0, "done"))
        code, out = run(["result", job["id"]])
        self.assertIn("hello", out)

    def test_exec_failure_is_nonzero(self):
        code, out = run(["exec", "--code", "raise ValueError('x')", "--json"])
        self.assertEqual(code, 1)
        self.assertIs(json.loads(out)["ok"], False)

    def test_verify_pass_and_fail(self):
        for passed, expect in ((True, 0), (False, 1)):
            fam = os.path.join(self.families_root, "vfam", "05_tests")
            os.makedirs(fam, exist_ok=True)
            with open(os.path.join(fam, "verify_vfam.py"), "w") as fh:
                fh.write("import json\nprint('VERIFY:' + json.dumps({'pass': %r, 'errors': []}))\n" % passed)
            with mock.patch.object(echoes, "_safe_config", return_value=({"families_roots": [self.families_root]}, None)):
                code, out = run(["verify", "vfam", "--json"])
            self.assertEqual(code, expect, out)
            self.assertEqual(json.loads(out)["verify"]["pass"], passed)

    def test_verify_without_a_line_or_script_fails(self):
        with mock.patch.object(echoes, "_safe_config", return_value=({"families_roots": [self.families_root]}, None)):
            self.assertEqual(run(["verify", "nonexistent"])[0], 1)
            os.makedirs(os.path.join(self.families_root, "quiet", "05_tests"))
            with open(os.path.join(self.families_root, "quiet", "05_tests", "verify_quiet.py"), "w") as fh:
                fh.write("print('nothing')\n")
            code, out = run(["verify", "quiet"])
        self.assertEqual(code, 1)
        self.assertIn("no VERIFY line", out)

    def test_generate_with_set_builds_in_its_own_scratch_document(self):
        user = self.app.add_plain_document("UserDesign")
        user.activate()
        code, out = run(["generate", "gizmo", "--set", "size=9.5", "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(sys.modules["gizmo_model"].BUILT[-1]["size"], 9.5)
        self.assertEqual(self.app.documents.count, 2)           # the user's document plus the scratch one
        self.assertIsNot(self.app.activeDocument, user)
        self.assertEqual(user.design.rootComponent.attributes.count, 0)

    def test_generate_never_reuses_a_scratch_document_the_user_saved(self):
        # generate -> the user saves that document as their own design -> generate again with
        # the same (deterministic) token: a fresh scratch document, the saved one is never activated
        code, out = run(["generate", "gizmo", "--json"])
        self.assertEqual(code, 0, out)
        saved = self.app.activeDocument
        saved.save_as_user()
        user = self.app.add_plain_document("Other")
        user.activate()
        self.app.activated = []
        code, out = run(["generate", "gizmo", "--json"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.app.documents.count, 3)
        self.assertNotIn(saved.name, self.app.activated)
        self.assertIsNot(self.app.activeDocument, saved)
        self.assertIsNot(self.app.activeDocument, user)

    def test_cli_and_panel_generate_share_one_scratch_document(self):
        user = self.app.add_plain_document("UserDesign")
        user.activate()
        code, out = run(["generate", "gizmo", "--json"])
        self.assertEqual(code, 0, out)
        scratch = self.app.activeDocument
        user.activate()
        # what the panel's Generate button queues (driver/addin/EchoesDriver/EchoesDriver.py)
        job = self.server.wait(self.server.enqueue("scratch_generate", {"model_id": "gizmo"}), 20)
        self.assertEqual(job["status"], "done", job)
        self.assertFalse(job["result"]["document_created"])
        self.assertEqual(self.app.documents.count, 2)
        self.assertIs(self.app.activeDocument, scratch)

    def test_generate_here_never_builds_into_a_user_document(self):
        user = self.app.add_plain_document("UserDesign")
        user.activate()
        code, out = run(["generate", "gizmo", "--here", "--json"])
        self.assertEqual(code, 1, out)
        self.assertIn("refusing to generate", out)
        self.assertEqual(self.app.documents.count, 1)
        self.assertEqual(len(getattr(sys.modules.get("gizmo_model"), "BUILT", [])), 0)
        code, out = run(["generate", "gizmo", "--params-json", '{"force": true}', "--json"])
        self.assertEqual(code, 1, out)
        self.assertIn("'force' is not supported", out)
        self.assertEqual(len(getattr(sys.modules.get("gizmo_model"), "BUILT", [])), 0)

    def test_not_running_is_a_clean_nonzero(self):
        with mock.patch.dict(os.environ, {ec.ENV_CONFIG_DIR: os.path.join(self.tmp, "empty")}):
            code, out = run(["health", "--json"])
        self.assertEqual(code, 1)
        self.assertIs(json.loads(out)["ok"], False)


class ExecOffCliTests(ServerCase):
    config_extra = {"allow_exec": False}

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {ec.ENV_CONFIG_DIR: self.state})
        patcher.start()
        self.addCleanup(patcher.stop)
        for k in (ec.ENV_URL, ec.ENV_TOKEN):
            os.environ.pop(k, None)

    def test_verify_and_exec_name_the_config_key(self):
        fam = os.path.join(self.families_root, "vfam", "05_tests")
        os.makedirs(fam)
        with open(os.path.join(fam, "verify_vfam.py"), "w") as fh:
            fh.write("print('VERIFY:{\"pass\": true, \"errors\": []}')\n")
        with mock.patch.object(echoes, "_safe_config", return_value=({"families_roots": [self.families_root]}, None)):
            for argv in (["verify", "vfam"], ["exec", "--code", "pass"]):
                code, out = run(argv)
                self.assertEqual(code, 1, argv)
                self.assertIn('"allow_exec"', out)
                self.assertIn("echoes install --exec", out)
                code, out = run(argv + ["--json"])
                doc = json.loads(out)
                self.assertEqual((code, doc["ok"], doc["config_key"], doc["status"]), (1, False, "allow_exec", 403))
        self.assertEqual(self.server.pending(), 0)


if __name__ == "__main__":
    unittest.main()
