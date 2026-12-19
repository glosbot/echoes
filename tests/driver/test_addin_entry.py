"""Offline checks for the add-in entry module (driver/addin/EchoesDriver/EchoesDriver.py).

A small fake `adsk` (handler base classes, an Application with a UserInterface holding
palettes, command definitions, workspaces and a workspaceActivated event) stands in for
Fusion. The fakes answer only what the entry module asks; anything only Fusion can answer
(where a docked palette ends up, how the page renders) is confirmed live.

Pinned here: at Fusion startup, setting dockingState on a hidden palette raises
(InternalValidationError: pArea); that must never keep the menu entry out of Solid > Create,
the palette must open (floating if docking fails), and a broken palette bridge must not
write one log entry per job.
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
ADDIN = os.path.join(REPO, "driver", "addin", "EchoesDriver", "EchoesDriver.py")
HELLO_MODEL = os.path.join(REPO, "families", "hello_box", "02_models", "hello_box_model.py")
for _sub in ("client", "server"):
    sys.path.insert(0, os.path.join(REPO, "driver", _sub))
import echoes_families                                          # noqa: E402
import echoes_driver_server as real_srv                         # noqa: E402


# ---------------------------------------------------------------- fake adsk
class FakeEvent(object):
    def __init__(self):
        self.handlers = []

    def add(self, handler):
        self.handlers.append(handler)
        return True

    def remove(self, handler):
        self.handlers.remove(handler)
        return True

    def fire(self, args=None):
        for h in list(self.handlers):
            h.notify(args)


class FakePalette(object):
    def __init__(self, ui, pid, name, html, visible, dock_raises):
        self.ui, self.id, self.name, self.htmlFileURL = ui, pid, name, html
        self.isVisible = visible
        self.dock_raises = dock_raises
        self._docking = None
        self.incomingFromHTML = FakeEvent()
        self.sent = []
        self.send_raises = False
        self.deleted = False

    @property
    def dockingState(self):
        return self._docking

    @dockingState.setter
    def dockingState(self, value):
        if self.dock_raises:
            raise RuntimeError("2 : InternalValidationError : pArea")
        self._docking = value

    def sendInfoToHTML(self, action, data):
        if self.send_raises:
            raise RuntimeError("3 : Cannot send information to native palette.")
        self.sent.append((action, data))
        return "ok"

    def deleteMe(self):
        self.deleted = True
        self.ui.palettes.items.pop(self.id, None)
        return True


class FakePalettes(object):
    def __init__(self, ui):
        self.ui = ui
        self.items = {}
        self.dock_raises = False
        self.added = []

    def itemById(self, pid):
        return self.items.get(pid)

    def add(self, pid, name, html, visible, show_close, resizable, width, height):
        palette = FakePalette(self.ui, pid, name, html, visible, self.dock_raises)
        self.items[pid] = palette
        self.added.append(palette)
        return palette


class FakeCommandDefinition(object):
    def __init__(self, defs, cid, name):
        self.defs, self.id, self.name = defs, cid, name
        self.commandCreated = FakeEvent()

    def deleteMe(self):
        self.defs.items.pop(self.id, None)
        return True


class FakeCommandDefinitions(object):
    def __init__(self):
        self.items = {}

    def itemById(self, cid):
        return self.items.get(cid)

    def addButtonDefinition(self, cid, name, tooltip, resources):
        d = FakeCommandDefinition(self, cid, name)
        self.items[cid] = d
        return d


class FakeControl(object):
    def __init__(self, controls, cmd_def):
        self.controls, self.id, self.commandDefinition = controls, cmd_def.id, cmd_def

    def deleteMe(self):
        self.controls.items.pop(self.id, None)
        return True


class FakeControls(object):
    def __init__(self):
        self.items = {}

    def itemById(self, cid):
        return self.items.get(cid)

    def addCommand(self, cmd_def):
        c = FakeControl(self, cmd_def)
        self.items[cmd_def.id] = c
        return c


class FakeItems(object):
    def __init__(self, items=None):
        self.items = dict(items or {})

    def itemById(self, key):
        return self.items.get(key)


class FakePanel(object):
    def __init__(self):
        self.controls = FakeControls()


class FakeWorkspace(object):
    def __init__(self, panels):
        self.toolbarPanels = FakeItems(panels)


class FakeUI(object):
    def __init__(self, with_workspace=True):
        self.palettes = FakePalettes(self)
        self.commandDefinitions = FakeCommandDefinitions()
        self.panel = FakePanel()
        self.workspaces = FakeItems()
        if with_workspace:
            self.make_workspace()
        self.workspaceActivated = FakeEvent()

    def make_workspace(self):
        self.workspaces.items["FusionSolidEnvironment"] = FakeWorkspace({"SolidCreatePanel": self.panel})

    def click(self):
        """What Fusion does when a person clicks the menu entry: create, then execute."""
        cmd_def = self.commandDefinitions.itemById("EchoesDriverShowPaletteCmd")
        command = types.SimpleNamespace(execute=FakeEvent())
        cmd_def.commandCreated.fire(types.SimpleNamespace(command=command))
        command.execute.fire(types.SimpleNamespace(command=command))


class FakeApp(object):
    def __init__(self, ui):
        self.userInterface = ui
        self.lines = []
        self.events = {}

    def log(self, line):
        self.lines.append(line)

    def registerCustomEvent(self, event_id):
        self.events[event_id] = FakeEvent()
        return self.events[event_id]

    def unregisterCustomEvent(self, event_id):
        self.events.pop(event_id, None)
        return True


def make_fake_adsk(app):
    core = types.ModuleType("adsk.core")
    for name in ("CustomEventHandler", "HTMLEventHandler", "CommandEventHandler",
                 "CommandCreatedEventHandler", "WorkspaceEventHandler"):
        setattr(core, name, type(name, (object,), {}))
    core.PaletteDockingStates = types.SimpleNamespace(PaletteDockStateRight=1)
    core.DialogResults = types.SimpleNamespace(DialogOK=0)
    core.Application = types.SimpleNamespace(get=lambda: app)
    fusion = types.ModuleType("adsk.fusion")
    pkg = types.ModuleType("adsk")
    pkg.core, pkg.fusion = core, fusion
    return {"adsk": pkg, "adsk.core": core, "adsk.fusion": fusion}


# ---------------------------------------------------------------- fake server module
class FakeFamilies(object):
    libraries = []
    families_roots = []

    def models(self):
        return [{"id": "gizmo", "family": "gizmo_family", "source": "builtin", "root": "x",
                 "path": HELLO_MODEL}]

    def shadowed(self):
        return []


class FakeServer(object):
    def __init__(self, app, config=None, ops_dir=None, state_dir=None):
        self.app, self.config = app, config
        self.families = FakeFamilies()
        self.port = 18195
        self.stats = {"events": 0}
        self.stopped = False

    def start(self, port=None):
        return self.port            # never binds a socket

    def stop(self):
        self.stopped = True


def make_fake_server_module():
    srv = types.ModuleType("echoes_driver_server")
    srv.DriverServer = FakeServer
    srv.NAME = "Echoes Driver"
    srv.__version__ = "0.0.test"
    for name in ("generate_unsupported", "panel_kind", "model_constants", "PANEL_BUILD_NOTE", "BUILD_NOTE"):
        setattr(srv, name, getattr(real_srv, name))
    return srv


# ---------------------------------------------------------------- cases
class AddinCase(unittest.TestCase):
    with_workspace = True
    dock_raises = True

    def setUp(self):
        self.ui = FakeUI(with_workspace=self.with_workspace)
        self.ui.palettes.dock_raises = self.dock_raises
        self.app = FakeApp(self.ui)
        modules = make_fake_adsk(self.app)
        modules["echoes_driver_server"] = make_fake_server_module()
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        saved_path = list(sys.path)
        self.addCleanup(setattr, sys, "path", saved_path)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        with open(os.path.join(self.tmp, "config.json"), "w", encoding="utf-8") as fh:
            json.dump({"repo_root": REPO}, fh)              # what `echoes install` writes
        env =mock.patch.dict(os.environ, {"ECHOES_DRIVER_CONFIG_DIR": self.tmp})
        env.start()
        self.addCleanup(env.stop)
        spec = importlib.util.spec_from_file_location("echoes_addin_under_test", ADDIN)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        # the fake server module has no import spec, so reload must hand it back unchanged
        self.mod.importlib = types.SimpleNamespace(reload=lambda m: m)

    def run_addin(self):
        self.mod.run(None)
        self.addCleanup(self.mod.stop, None)

    def logged(self, text):
        return [l for l in self.app.lines if text in l]

    def control(self):
        return self.ui.panel.controls.itemById(self.mod.CMD_ID)


class StartupTests(AddinCase):
    def test_docking_failure_at_startup_does_not_block_the_menu_entry(self):
        self.run_addin()
        self.assertIsNotNone(self.ui.commandDefinitions.itemById(self.mod.CMD_ID))
        self.assertIsNotNone(self.control())
        self.assertTrue(self.logged("ready"))
        self.assertFalse(self.logged("start failed"))
        self.assertFalse(self.logged("setup failed"))
        self.assertEqual(self.ui.palettes.added, [])        # created on first click, not at startup

    def test_clicking_opens_the_palette_even_when_docking_raises(self):
        self.run_addin()
        self.ui.click()
        palette = self.ui.palettes.itemById(self.mod.PALETTE_ID)
        self.assertIsNotNone(palette)
        self.assertTrue(palette.isVisible)
        self.assertEqual(len(palette.incomingFromHTML.handlers), 1)
        self.assertEqual(len(self.logged("could not dock")), 1)
        self.assertTrue(self.logged("InternalValidationError"))   # first occurrence has its traceback
        self.assertFalse(self.logged("show palette failed"))
        palette.isVisible = False                           # the person closes it, then clicks again
        self.ui.click()
        self.assertTrue(palette.isVisible)
        self.assertEqual(len(self.ui.palettes.added), 1)
        self.assertEqual(len(self.logged("could not dock")), 1)

    def test_new_palette_page_gets_its_state_through_the_handshake(self):
        self.run_addin()
        self.ui.click()
        palette = self.ui.palettes.itemById(self.mod.PALETTE_ID)
        handler = palette.incomingFromHTML.handlers[0]
        handler.notify(types.SimpleNamespace(action="get_models", data="{}"))    # the page's load event
        self.assertEqual([a for a, _ in palette.sent], ["models_list"])
        self.assertIn('"gizmo"', palette.sent[0][1])

    def test_showing_a_hidden_palette_again_sends_the_current_state(self):
        self.run_addin()
        self.ui.click()
        palette = self.ui.palettes.itemById(self.mod.PALETTE_ID)
        palette.isVisible = False
        self.ui.click()
        self.assertEqual([a for a, _ in palette.sent], ["models_list"])


class DockingWorksTests(AddinCase):
    dock_raises = False

    def test_palette_is_docked_right_when_docking_works(self):
        self.run_addin()
        self.ui.click()
        palette = self.ui.palettes.itemById(self.mod.PALETTE_ID)
        self.assertEqual(palette.dockingState, 1)
        self.assertTrue(palette.isVisible)
        self.assertFalse(self.logged("could not dock"))


class PaletteBridgeTests(AddinCase):
    def test_hidden_or_missing_palette_is_not_messaged(self):
        self.run_addin()
        self.mod._send_to_palette("job_progress", {"pct": 1})      # no palette yet: no-op
        self.ui.click()
        palette = self.ui.palettes.itemById(self.mod.PALETTE_ID)
        palette.isVisible = False
        self.mod._send_to_palette("job_progress", {"pct": 2})
        self.assertEqual(palette.sent, [])
        self.assertFalse(self.logged("could not message"))

    def test_a_failing_bridge_is_logged_once_per_run(self):
        self.run_addin()
        self.ui.click()
        palette = self.ui.palettes.itemById(self.mod.PALETTE_ID)
        palette.send_raises = True
        for i in range(5):
            self.mod._job_progress({"pct": i})
        self.mod._job_finished({"type": "generate", "status": "done", "result": None, "error": None})
        hits = self.logged("could not message the palette")
        self.assertEqual(len(hits), 1)
        self.assertIn("Cannot send information", hits[0])
        self.mod.stop(None)
        self.assertTrue(self.logged("6 palette messages could not be delivered"))


class LateWorkspaceTests(AddinCase):
    with_workspace = False

    def test_menu_entry_is_added_when_the_workspace_appears(self):
        self.run_addin()
        self.assertTrue(self.logged("menu entry not added yet"))
        self.assertTrue(self.logged("ready"))
        self.assertIsNotNone(self.ui.commandDefinitions.itemById(self.mod.CMD_ID))
        self.assertEqual(len(self.ui.workspaceActivated.handlers), 1)
        self.ui.workspaceActivated.fire(None)               # still missing: logged, keeps waiting
        self.assertTrue(self.logged("still not added"))
        self.assertEqual(len(self.ui.workspaceActivated.handlers), 1)
        self.ui.make_workspace()
        self.ui.workspaceActivated.fire(None)
        self.assertIsNotNone(self.control())
        self.assertEqual(self.ui.workspaceActivated.handlers, [])

    def test_stop_removes_the_waiting_workspace_handler(self):
        self.run_addin()
        self.mod.stop(None)
        self.assertEqual(self.ui.workspaceActivated.handlers, [])
        self.assertIsNone(self.ui.commandDefinitions.itemById(self.mod.CMD_ID))


class StopTests(AddinCase):
    def test_stop_removes_control_command_and_palette(self):
        self.run_addin()
        self.ui.click()
        palette = self.ui.palettes.itemById(self.mod.PALETTE_ID)
        self.mod.stop(None)
        self.assertIsNone(self.control())
        self.assertIsNone(self.ui.commandDefinitions.itemById(self.mod.CMD_ID))
        self.assertTrue(palette.deleted)
        self.assertFalse(self.logged("stop:"))

    def test_stop_tolerates_missing_pieces(self):
        self.run_addin()                                    # palette never created
        self.ui.panel.controls.items.clear()                # control already gone
        self.ui.workspaces.items.clear()
        self.mod.stop(None)
        self.assertIsNone(self.ui.commandDefinitions.itemById(self.mod.CMD_ID))
        self.assertFalse(self.logged("stop:"))
        self.mod.stop(None)                                 # twice is harmless
        self.assertFalse(self.logged("stop:"))

    def test_rerun_replaces_a_palette_left_by_an_earlier_run(self):
        self.run_addin()
        self.ui.click()
        old = self.ui.palettes.itemById(self.mod.PALETTE_ID)
        self.mod.run(None)                                  # e.g. stop() never ran
        self.assertTrue(old.deleted)
        self.assertIsNotNone(self.control())
        self.assertEqual(len(self.ui.panel.controls.items), 1)


# ---------------------------------------------------------------- in-place reload
# The add-in restarts itself on its reload CustomEvent: _teardown -> drop cached driver modules ->
# execute the add-in file again into the SAME module -> run. Driven here against a fake repo
# whose "server" is a small module on disk (so purging and re-importing it is real) and a fake
# Fusion that refuses a second registration of a custom event id or palette id.
FAKE_SERVER_SRC = """
import time, uuid
from echoes_families import generate_unsupported, model_constants, PANEL_BUILD_NOTE
NAME = "Echoes Driver"
BUILD_NOTE = "generic note"


def panel_kind(entry):
    return "generate"

__version__ = "0.0.test"
LOADED = uuid.uuid4().hex
INSTANCES = []
START_FAILS = False


class _Families(object):
    families_roots = []
    libraries = []

    def models(self):
        return [{"id": "gizmo", "family": "gizmo_family", "source": "builtin", "root": "x",
                 "path": %r}]

    def shadowed(self):
        return []


class DriverServer(object):
    def __init__(self, app, config=None, ops_dir=None, state_dir=None):
        self.app, self.config = app, config
        self.families = _Families()
        self.port = 18195
        self.stats = {"events": 0}
        self.stopped = False
        self.busy = 0
        self.start_id = None
        self._start_time = None
        self.reload_state = self.reload_info = self.on_reload_request = None
        INSTANCES.append(self)

    def pending(self):
        return self.busy

    def start(self, port=None):
        if START_FAILS:
            raise OSError("address already in use")
        self.start_id, self._start_time = uuid.uuid4().hex[:12], time.time()
        return self.port

    def stop(self):
        self.stopped = True
""" % HELLO_MODEL


class StrictApp(FakeApp):
    def registerCustomEvent(self, event_id):
        if event_id in self.events:
            raise RuntimeError("custom event %s is already registered" % event_id)
        return FakeApp.registerCustomEvent(self, event_id)

    def fireCustomEvent(self, event_id, data=""):
        self.events[event_id].fire(types.SimpleNamespace(additionalInfo=data))
        return True


class StrictPalettes(FakePalettes):
    def add(self, pid, *rest):
        if pid in self.items:
            raise RuntimeError("palette %s already exists" % pid)
        return FakePalettes.add(self, pid, *rest)


class ReloadTests(unittest.TestCase):
    def setUp(self):
        self.ui = FakeUI()
        self.ui.palettes = StrictPalettes(self.ui)
        self.app = StrictApp(self.ui)
        modules = make_fake_adsk(self.app)
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("echoes_driver_server", "fake_op"):
            sys.modules.pop(name, None)                 # inside the patched dict: restored afterwards
        saved_path = list(sys.path)
        self.addCleanup(setattr, sys, "path", saved_path)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        for sub in ("client", "server", "ops"):
            os.makedirs(os.path.join(self.repo, "driver", sub))
        self.write("driver/server/echoes_driver_server.py", FAKE_SERVER_SRC)
        self.write("driver/ops/fake_op.py", "VALUE = 1\n")
        self.addin_dir = os.path.join(self.tmp, "AddIns", "EchoesDriver")
        shutil.copytree(os.path.dirname(ADDIN), self.addin_dir,
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.addin = os.path.join(self.addin_dir, "EchoesDriver.py")
        self.cfg = os.path.join(self.tmp, "cfg")
        os.makedirs(self.cfg)
        with open(os.path.join(self.cfg, "config.json"), "w", encoding="utf-8") as fh:
            json.dump({"repo_root": self.repo}, fh)
        env = mock.patch.dict(os.environ, {"ECHOES_DRIVER_CONFIG_DIR": self.cfg})
        env.start()
        self.addCleanup(env.stop)
        # the same way Fusion holds it: one module object, found again by its own key
        spec = importlib.util.spec_from_file_location("echoes_addin_reload_under_test", self.addin)
        self.mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.mod
        spec.loader.exec_module(self.mod)
        self.mod.run(None)
        self.addCleanup(self.mod.stop, None)

    def write(self, rel, text):
        with open(os.path.join(self.repo, *rel.split("/")), "w", encoding="utf-8") as fh:
            fh.write(text)

    def edit_addin(self, old, new):
        with open(self.addin, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn(old, src)
        with open(self.addin, "w", encoding="utf-8") as fh:
            fh.write(src.replace(old, new, 1))

    def reload(self):
        """What POST /api/reload ends in: the server's hook wakes the reload event."""
        self.mod._server.on_reload_request()

    def logged(self, text):
        return [l for l in self.app.lines if text in l]

    def assert_single_ui(self):
        self.assertEqual(list(self.ui.panel.controls.items), [self.mod.CMD_ID])
        self.assertEqual(list(self.ui.commandDefinitions.items), [self.mod.CMD_ID])
        self.assertEqual(sorted(self.app.events), ["EchoesDriverJob", "EchoesDriverReload"])
        self.assertEqual(len(self.app.events["EchoesDriverJob"].handlers), 1)
        self.assertEqual(len(self.app.events["EchoesDriverReload"].handlers), 1)

    def test_reload_restarts_everything_once_and_new_code_is_live(self):
        import fake_op                                      # a cached ops module
        old_server, old_srv_module = self.mod._server, sys.modules["echoes_driver_server"]
        self.ui.click()                                     # the panel is open
        old_palette = self.ui.palettes.itemById(self.mod.PALETTE_ID)
        self.edit_addin('ADDIN_NAME = "EchoesDriver"', 'ADDIN_NAME = "EchoesDriver"\nRELOAD_PROBE = 2')
        self.reload()
        new = self.mod._server
        self.assertTrue(old_server.stopped)
        self.assertIsNot(new, old_server)
        self.assertFalse(new.stopped)
        self.assertNotEqual(new.start_id, old_server.start_id)
        self.assertEqual(self.mod.RELOAD_PROBE, 2)          # new add-in code, same module object
        self.edit_addin('ADDIN_NAME = "EchoesDriver"\nRELOAD_PROBE = 2', 'ADDIN_NAME = "EchoesDriver"')
        self.reload()
        self.assertFalse(hasattr(self.mod, "RELOAD_PROBE"))  # a name removed from the source is gone
        self.reload_info_count = self.mod._server.reload_info["count"]
        self.assertEqual(self.reload_info_count, 2)
        new = self.mod._server
        self.assertIs(sys.modules["echoes_addin_reload_under_test"], self.mod)
        self.assertIsNot(sys.modules["echoes_driver_server"], old_srv_module)   # server re-imported
        self.assertNotIn("fake_op", sys.modules)            # ops purged, imported fresh on next use
        self.assertIs(fake_op.VALUE, 1)
        self.assertTrue(old_palette.deleted)
        palette = self.ui.palettes.itemById(self.mod.PALETTE_ID)
        self.assertIsNot(palette, old_palette)
        self.assertTrue(palette.isVisible)                  # reopened
        self.assert_single_ui()
        info = new.reload_info
        self.assertEqual((info["count"], info["complete"], info["palette_was_open"], info["palette_reopened"]),
                         (2, True, True, True))
        self.assertIn("echoes_driver_server", info["purged"])
        self.assertIs(new.on_reload_request.__globals__, vars(self.mod))
        self.assertTrue(self.logged("reload: done (reload 1"))
        self.assertTrue(self.logged("reload: done (reload 2"))
        self.assertFalse(self.logged("FAILED"))

    def test_twice_in_a_row_with_the_panel_closed(self):
        first = self.mod._server
        self.reload()
        second = self.mod._server
        self.reload()
        third = self.mod._server
        self.assertTrue(first.stopped and second.stopped and not third.stopped)
        self.assertEqual(third.reload_info["count"], 2)
        self.assertEqual(third.reload_info["palette_was_open"], False)
        self.assertIsNone(self.ui.palettes.itemById(self.mod.PALETTE_ID))
        self.assert_single_ui()
        srv_mod = sys.modules["echoes_driver_server"]
        self.assertEqual([s.stopped for s in srv_mod.INSTANCES], [False])   # one live server in the fresh module

    def test_a_busy_queue_refuses_and_changes_nothing(self):
        server = self.mod._server
        server.busy = 1
        self.reload()
        self.assertIs(self.mod._server, server)
        self.assertFalse(server.stopped)
        self.assertEqual(server.reload_state["status"], "refused")
        self.assertIn("1 job(s)", server.reload_state["error"])
        self.assert_single_ui()

    def test_code_that_does_not_compile_is_refused_before_teardown(self):
        server = self.mod._server
        self.write("driver/ops/broken.py", "def (:\n")
        self.reload()
        self.assertIs(self.mod._server, server)
        self.assertFalse(server.stopped)
        self.assertEqual(server.reload_state["status"], "refused")
        self.assertIn("broken.py", server.reload_state["error"])
        self.assert_single_ui()

    def test_failure_after_teardown_leaves_it_stopped_and_says_what_to_do(self):
        server = self.mod._server
        self.edit_addin('ADDIN_NAME = "EchoesDriver"', 'ADDIN_NAME = "EchoesDriver"\nraise RuntimeError("boom")')
        self.reload()
        self.assertTrue(server.stopped)
        hits = self.logged("FAILED while loading the new add-in code")
        self.assertEqual(len(hits), 1)
        self.assertIn("boom", hits[0])
        self.assertIn("Utilities > Add-Ins", hits[0])
        live = [s for s in sys.modules["echoes_driver_server"].INSTANCES if not s.stopped] \
            if "echoes_driver_server" in sys.modules else []
        self.assertEqual(live, [])                          # never two servers, never a half start
        self.assertNotIn("EchoesDriverJob", self.app.events)
        # the stopped generation is back in place: Stop / Run in Utilities > Add-Ins recovers
        self.mod.stop(None)
        self.mod.run(None)
        self.assertIsNotNone(self.mod._server)
        self.assert_single_ui()

    def test_a_server_that_does_not_start_is_reported(self):
        self.write("driver/server/echoes_driver_server.py", FAKE_SERVER_SRC.replace(
            "START_FAILS = False", "START_FAILS = True"))
        self.reload()
        self.assertIsNone(self.mod._server)
        self.assertTrue(self.logged("the new server did not start"))
        self.assertTrue(self.logged("address already in use"))

    def test_stop_after_reload_unregisters_everything(self):
        self.reload()
        self.mod.stop(None)
        self.assertEqual(self.app.events, {})
        self.assertIsNone(self.mod._reload_hook)
        self.assertEqual(self.ui.panel.controls.items, {})


# ---------------------------------------------------------------- panel buttons, real server
# The palette handler of the add-in, driven like the page drives it, against the real server
# queue and the fake Fusion documents of the server tests. Pinned here: the panel's Generate
# builds only in the model's driver-owned scratch document (the one `echoes generate` uses),
# never in the user's document, and Clear clears only that scratch document.
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import uuid                                                    # noqa: E402

import harness                                                 # noqa: E402


class PanelPalette(object):
    isVisible = True

    def __init__(self):
        self.sent = []

    def sendInfoToHTML(self, action, data):
        self.sent.append((action, json.loads(data)))
        return "ok"


def cli_token(model_id):
    """What cli/echoes.py cmd_generate sends as the scratch document token (copied on purpose)."""
    return uuid.uuid5(uuid.NAMESPACE_URL, "echoes-cli/" + model_id).hex


class PanelButtonTests(harness.ServerCase):
    def setUp(self):
        super().setUp()
        core = sys.modules["adsk.core"]
        for name in ("CustomEventHandler", "HTMLEventHandler", "CommandEventHandler",
                     "CommandCreatedEventHandler", "WorkspaceEventHandler"):
            setattr(core, name, type(name, (object,), {}))
        spec = importlib.util.spec_from_file_location("echoes_addin_panel_under_test", ADDIN)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.palette = PanelPalette()
        self.mod._server, self.mod._palette = self.server, self.palette
        self.server.on_job_finished = self.mod._job_finished
        # loading a model reloads its modules, so the recorder goes on each freshly loaded class
        self.cleared = []
        load = self.server.families.load_model

        def load_recording(model_id):
            entry, mod, cls = load(model_id)
            if cls is not None:
                cls.clear_all = lambda model: self.cleared.append(model.root) or True
            return entry, mod, cls
        self.server.families.load_model = load_recording

    def press(self, action, data):
        """Send one message as the page does and return the job_result it gets back."""
        before = len(self.palette.sent)
        self.mod._PaletteHandler().notify(types.SimpleNamespace(action=action, data=json.dumps(data)))
        deadline = time.time() + 20
        while time.time() < deadline:
            for name, body in self.palette.sent[before:]:
                if name in ("job_result", "notice"):
                    return body
            time.sleep(0.02)
        self.fail("no answer to %r" % action)

    def built(self):
        return getattr(sys.modules.get("gizmo_model"), "BUILT", [])

    def owner_token(self, doc):
        import document_ops
        return document_ops._owner_of(doc.design)[1]

    def test_generate_with_the_users_document_active_builds_in_an_owned_scratch_document(self):
        user = self.app.add_plain_document("Untitled")
        user.activate()
        res = self.press("generate", {"model_id": "gizmo", "size": 4})
        self.assertEqual(res["status"], "done", res)
        self.assertEqual(self.built()[-1]["size"], 4)
        self.assertEqual(self.app.documents.count, 2)
        scratch = self.app.activeDocument
        self.assertIsNot(scratch, user)
        self.assertEqual(self.owner_token(scratch), cli_token("gizmo"))
        self.assertEqual(res["result"]["document"], scratch.name)
        self.assertEqual(user.design.rootComponent.attributes.count, 0)   # the user's document is untouched

    def test_generate_again_reuses_the_same_scratch_document(self):
        self.app.add_plain_document("Untitled").activate()
        self.assertEqual(self.press("generate", {"model_id": "gizmo"})["status"], "done")
        scratch = self.app.activeDocument
        self.app.documents.item(0).activate()                     # the person looks at their own work
        res = self.press("generate", {"model_id": "gizmo", "size": 2})
        self.assertEqual(res["status"], "done", res)
        self.assertFalse(res["result"]["document_created"])
        self.assertEqual(self.app.documents.count, 2)
        self.assertIs(self.app.activeDocument, scratch)
        self.assertEqual(len(self.built()), 2)

    def test_failed_ensure_means_no_build(self):
        user = self.app.add_plain_document("Untitled")
        owned = self.app.add_owned_document("echoes_gizmo", "echoes", cli_token("gizmo"))
        owned.activate_ok = False                                 # Fusion refuses to activate it
        user.activate()
        res = self.press("generate", {"model_id": "gizmo"})
        self.assertEqual(res["status"], "error", res)
        self.assertIn("Could not open the Echoes scratch document for gizmo", res["error"])
        self.assertIn("nothing was built", res["error"])
        self.assertEqual(self.built(), [])
        self.assertIs(self.app.activeDocument, user)
        self.assertEqual(self.app.documents.count, 2)

    def test_a_scratch_document_the_user_saved_is_not_reused(self):
        self.app.add_plain_document("Untitled").activate()
        self.assertEqual(self.press("generate", {"model_id": "gizmo"})["status"], "done")
        saved = self.app.activeDocument
        saved.save_as_user()
        self.app.activated = []
        res = self.press("generate", {"model_id": "gizmo"})
        self.assertEqual(res["status"], "done", res)
        self.assertTrue(res["result"]["document_created"])
        self.assertEqual(self.app.documents.count, 3)
        self.assertNotIn(saved.name, self.app.activated)
        self.assertIsNot(self.app.activeDocument, saved)

    def test_a_model_that_refuses_generate_says_why_and_opens_no_window(self):
        path = os.path.join(self.families_root, "gizmo_family", "02_models", "gizmo_model.py")
        with open(path, "w") as fh:
            fh.write("GENERATE_UNSUPPORTED = 'run `echoes verify gizmo` instead.'\nBUILT = []\n\n\n"
                     "def get_model_schema():\n    return {'model_name': 'Gizmo', 'components': []}\n")
        self.app.add_plain_document("Untitled").activate()
        res = self.press("generate", {"model_id": "gizmo"})
        self.assertEqual(res["status"], "error", res)
        self.assertIn("echoes verify gizmo", res["error"])
        self.assertEqual(self.app.documents.count, 1)

    def test_clear_without_a_scratch_document_is_a_friendly_notice(self):
        user = self.app.add_plain_document("Untitled")
        user.activate()
        res = self.press("clear", {"model_id": "gizmo"})
        self.assertEqual(res["status"], "done", res)
        self.assertEqual(res["result"], {"cleared": False, "message":
                                         "Nothing to clear: no Echoes scratch document for this design is open."})
        self.assertEqual(self.app.documents.count, 1)             # nothing created to clear it
        self.assertEqual(self.cleared, [])
        self.assertIs(self.app.activeDocument, user)

    def test_clear_clears_only_the_scratch_document(self):
        user = self.app.add_plain_document("Untitled")
        user.activate()
        self.assertEqual(self.press("generate", {"model_id": "gizmo"})["status"], "done")
        scratch = self.app.activeDocument
        user.activate()
        self.cleared[:] = []
        res = self.press("clear", {"model_id": "gizmo"})
        self.assertEqual(res["status"], "done", res)
        self.assertTrue(res["result"]["cleared"])
        self.assertEqual(self.cleared, [scratch.design.rootComponent])
        self.assertIs(self.app.activeDocument, scratch)
        self.assertEqual(self.app.documents.count, 2)

    def test_clear_never_touches_a_saved_scratch_document(self):
        self.app.add_plain_document("Untitled").activate()
        self.assertEqual(self.press("generate", {"model_id": "gizmo"})["status"], "done")
        self.app.activeDocument.save_as_user()
        self.cleared[:] = []
        res = self.press("clear", {"model_id": "gizmo"})
        self.assertEqual((res["status"], res["result"]["cleared"]), ("done", False), res)
        self.assertEqual(self.cleared, [])

    def test_picture_saves_whatever_is_in_view(self):
        class Viewport(object):
            def saveAsImageFile(self, path, w, h):
                open(path, "wb").close()
                return True
        self.app.activeViewport = Viewport()
        self.app.add_plain_document("Untitled").activate()        # not driver-owned: still fine
        res = self.press("render", {})
        self.assertEqual((res["type"], res["status"]), ("export_render", "done"), res)
        self.assertTrue(os.path.isfile(res["result"]["path"]))

    # -- the design list holds only what the panel can build
    def mark_unsupported(self, root, family, model):
        path = os.path.join(root, family, "02_models", model + "_model.py")
        with open(path, "a") as fh:
            fh.write("\nGENERATE_UNSUPPORTED = 'run `echoes verify %s` instead.'\n" % family)
        st = os.stat(path)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))

    def listed(self):
        before = len(self.palette.sent)
        self.mod._PaletteHandler().notify(types.SimpleNamespace(action="get_models", data="{}"))
        sent = self.palette.sent[before:]
        self.assertEqual([name for name, _ in sent], ["models_list"])     # no notice, no error
        return [m["id"] for m in sent[0][1]["models"]]

    def test_the_panel_lists_only_models_it_can_generate(self):
        harness.write_family(self.families_root, "widget_family", "widget")
        lib = os.path.join(self.tmp, "mine")
        harness.write_family(lib, "own_family", "own")
        harness.write_family(lib, "own_cli_family", "own_cli")
        self.server.families.set_libraries([{"root": lib, "families": ["own_family", "own_cli_family"]}])
        self.assertEqual(sorted(self.listed()), ["gizmo", "own", "own_cli", "widget"])
        self.mark_unsupported(self.families_root, "gizmo_family", "gizmo")       # built-in
        self.mark_unsupported(lib, "own_cli_family", "own_cli")                  # from My designs
        self.assertEqual(sorted(self.listed()), ["own", "widget"])
        # the API and the CLI still list them, marked
        ids = {m["id"]: m for m in self.server.families.models()}
        import echoes_driver_server
        self.assertEqual(echoes_driver_server.model_listing(ids["gizmo"])["generate"], False)
        self.assertEqual(echoes_driver_server.model_listing(ids["own_cli"])["generate_command"],
                         "echoes verify own_cli_family")
        # a direct generate of a hidden model still refuses
        res = self.press("generate", {"model_id": "gizmo"})
        self.assertEqual(res["status"], "error", res)
        self.assertIn("generate is not available for gizmo", res["error"])

    def test_an_empty_list_is_a_plain_models_list(self):
        self.mark_unsupported(self.families_root, "gizmo_family", "gizmo")
        self.assertEqual(self.listed(), [])
        with open(os.path.join(REPO, "driver", "addin", "EchoesDriver", "palette", "palette.html"),
                  encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn("No designs to build here", page)                  # the page's empty state

    def test_a_folder_scan_names_command_line_only_models(self):
        lib = os.path.join(self.tmp, "mine")
        harness.write_family(lib, "own_cli_family", "own_cli")
        self.mark_unsupported(lib, "own_cli_family", "own_cli")

        class Dialog(object):
            title = ""
            folder = lib

            def showDialog(self):
                return 0
        self.mod._ui = types.SimpleNamespace(createFolderDialog=Dialog)
        self.mod.adsk.core.DialogResults = types.SimpleNamespace(DialogOK=0)
        self.mod._library_browse()
        scan = [body for name, body in self.palette.sent if name == "library_scan"][-1]
        family = scan["families"][0]
        self.assertEqual((family["models"], family["command_line_only"]), ([], ["own_cli"]))

    # -- one-click Build: a fixed design whose family ships its own build-and-check payload
    def build_family(self, payload, note=None, root=None):
        root = root or self.families_root
        harness.write_family(root, "bfam", "bmodel")
        self.mark_unsupported(root, "bfam", "bmodel")
        if note:
            with open(os.path.join(root, "bfam", "02_models", "bmodel_model.py"), "a") as fh:
                fh.write("PANEL_BUILD_NOTE = %r\n" % note)
        os.makedirs(os.path.join(root, "bfam", "05_tests"))
        with open(os.path.join(root, "bfam", "05_tests", "verify_bfam.py"), "w") as fh:
            fh.write(payload)
        return root

    def payload_models(self):
        before = len(self.palette.sent)
        self.mod._PaletteHandler().notify(types.SimpleNamespace(action="get_models", data="{}"))
        return self.palette.sent[before:][0][1]

    PASS_PAYLOAD = (
        "import json\n"
        "seen = sorted(k for k in ('app', 'adsk', 'progress', 'driver', 'log', 'ops_dir', 'families_roots',\n"
        "                          'ECHOES_FAMILY_DIR') if k in globals())\n"
        "progress('building the shell', 40)\n"
        "info = driver.ensure_scratch('bfam_build')\n"
        "print('VERIFY:' + json.dumps({'pass': True, 'errors': [], 'metrics': {'gates': {'a': True, 'b': True}},\n"
        "                              'seen': seen, 'family_dir': ECHOES_FAMILY_DIR}))\n")

    def test_listing_generate_build_and_hidden(self):
        self.build_family(self.PASS_PAYLOAD)
        harness.write_family(self.families_root, "hfam", "hmodel")
        self.mark_unsupported(self.families_root, "hfam", "hmodel")         # no payload: hidden
        payload = self.payload_models()
        kinds = {m["id"]: m["kind"] for m in payload["models"]}
        self.assertEqual(kinds, {"gizmo": "generate", "bmodel": "build"})
        build = [m for m in payload["models"] if m["id"] == "bmodel"][0]
        self.assertIn("several minutes", build["note"])                     # the generic text
        self.assertIs(payload["info"]["allow_exec"], True)
        import echoes_driver_server
        listed = {m["id"]: echoes_driver_server.model_listing(m) for m in self.server.families.models()}
        self.assertEqual((listed["bmodel"]["generate"], listed["bmodel"]["build"], listed["bmodel"]["build_command"]),
                         (False, "verify", "echoes verify bfam"))
        self.assertNotIn("build", listed["hmodel"])
        self.assertNotIn("build", listed["gizmo"])

    def test_a_family_can_word_its_own_build_note(self):
        self.build_family(self.PASS_PAYLOAD, note="Pendant, fixed layout. About eight minutes.")
        build = [m for m in self.payload_models()["models"] if m["id"] == "bmodel"][0]
        self.assertEqual(build["note"], "Pendant, fixed layout. About eight minutes.")

    def test_build_is_one_job_running_the_payload_like_verify(self):
        self.build_family(self.PASS_PAYLOAD)
        progress = []
        self.server.on_progress = progress.append
        pump = mock.patch.object(sys.modules["adsk"], "doEvents", lambda: None, create=True)
        pump.start()
        self.addCleanup(pump.stop)
        user = self.app.add_plain_document("Untitled")
        user.activate()
        jobs_before = len(self.server._jobs)
        res = self.press("build", {"model_id": "bmodel"})
        self.assertEqual(len(self.server._jobs), jobs_before + 1)
        self.assertEqual((res["type"], res["status"]), ("scratch_build", "done"), res)
        verdict = res["result"]["verify"]
        self.assertEqual(verdict["seen"], ["ECHOES_FAMILY_DIR", "adsk", "app", "driver", "families_roots",
                                           "log", "ops_dir", "progress"])
        self.assertEqual(os.path.normcase(verdict["family_dir"]),
                         os.path.normcase(os.path.join(self.families_root, "bfam")))
        self.assertEqual(res["result"]["summary"]["message"], "Built and checked: all checks passed (2 of 2).")
        self.assertEqual([(p["msg"], p["pct"]) for p in progress], [("building the shell", 40.0)])
        self.assertEqual(user.design.rootComponent.attributes.count, 0)    # the user's document is untouched
        self.assertIsNot(self.app.activeDocument, user)                     # the payload made its own document
        # `echoes verify bfam` would send exactly this code
        sys.path.insert(0, os.path.join(REPO, "cli"))
        import echoes
        with mock.patch.object(echoes, "_safe_config", return_value=({"families_roots": [self.families_root]}, None)):
            self.assertEqual(echoes.find_verify_script("bfam"), res["result"]["payload"])

    def test_a_failed_check_and_a_missing_line_read_plainly(self):
        self.build_family("import json\nprint('VERIFY:' + json.dumps({'pass': False, 'errors': ['GATE drawer "
                          "failed: 0.2 mm short'], 'metrics': {'gates': {'drawer': False, 'usb': True}}}))\n")
        res = self.press("build", {"model_id": "bmodel"})
        self.assertEqual(res["result"]["summary"], {"state": "failed", "message": "Built, but 1 check failed.",
                                                    "errors": ["GATE drawer failed: 0.2 mm short"]})
        with open(os.path.join(self.families_root, "bfam", "05_tests", "verify_bfam.py"), "w") as fh:
            fh.write("print('built, but said nothing')\n")
        res = self.press("build", {"model_id": "bmodel"})
        self.assertEqual(res["result"]["summary"]["state"], "no_verify")

    def test_a_stale_snapshot_refusal_shows_the_familys_message(self):
        self.build_family("import json\nprint('VERIFY:' + json.dumps({'pass': False, 'errors': ['verify setup raised: "
                          "snapshot plan.json does not match its index sha: re-run 05_tests/make_verify_snapshots.py']}))\n")
        summary = self.press("build", {"model_id": "bmodel"})["result"]["summary"]
        self.assertEqual(summary["state"], "refused")
        self.assertTrue(summary["message"].startswith("Not built: "))
        self.assertIn("make_verify_snapshots.py", summary["message"])

    def test_build_obeys_the_exec_gate(self):
        self.build_family(self.PASS_PAYLOAD)
        self.server.allow_exec = False
        self.assertIs(self.payload_models()["info"]["allow_exec"], False)
        res = self.press("build", {"model_id": "bmodel"})
        self.assertEqual(res["status"], "error")
        self.assertIn("install --exec", res["error"])
        self.assertLess(len(res["error"]), 200)                              # a short note, not a wall of text
        self.assertEqual(self.app.documents.count, 0)

    def test_no_second_build_of_the_same_design_while_one_waits(self):
        self.build_family(self.PASS_PAYLOAD)
        self.app.server = None                                              # the first build stays queued
        handler = self.mod._PaletteHandler()
        handler.notify(types.SimpleNamespace(action="build", data=json.dumps({"model_id": "bmodel"})))
        handler.notify(types.SimpleNamespace(action="build", data=json.dumps({"model_id": "bmodel"})))
        builds = [j for j in self.server._jobs.values() if j["type"] == "scratch_build"]
        self.assertEqual(len(builds), 1)
        notices = [b for name, b in self.palette.sent if name == "notice"]
        self.assertIn("already being built", notices[-1]["message"])

    def test_build_refuses_a_design_generate_can_build(self):
        res = self.press("build", {"model_id": "gizmo"})
        self.assertEqual(res["status"], "error")
        self.assertIn("not a one-click build", res["error"])

    def test_panel_and_cli_derive_the_same_scratch_document(self):
        import echoes_driver_server
        for model_id in ("gizmo", "hello_box", "icefinder_v0"):
            self.assertEqual(echoes_driver_server.scratch_document(model_id),
                             ("echoes_%s" % model_id, cli_token(model_id)))
        with open(os.path.join(REPO, "cli", "echoes.py"), encoding="utf-8") as fh:
            cli = fh.read()
        # the CLI's own derivation, as written in cmd_generate
        self.assertIn('"name": "echoes_%s" % args.model_id', cli)
        self.assertIn('uuid.uuid5(uuid.NAMESPACE_URL, "echoes-cli/" + args.model_id).hex', cli)


if __name__ == "__main__":
    unittest.main()
