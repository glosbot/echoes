"""EchoesDriver - Fusion 360 add-in entry point.

Starts the Echoes Driver HTTP server (see ``driver/server/echoes_driver_server.py``) inside
Fusion, wires the CustomEvent that runs queued jobs on Fusion's main thread, and offers a
small schema-driven palette.

The add-in folder is copied into Fusion's AddIns folder by ``echoes install``; the engine
modules (client, server, ops) live next to it in the repository and are found through
``repo_root`` in config.json.

No API-driven code path here opens a modal dialog: ``ui.messageBox`` called from an
API-driven context freezes Fusion's main thread. Problems go to Fusion's text console and
to a log file in the config directory. The one dialog is the folder picker behind the
palette's "Add folder" button, which only a person at the screen can open.

Developer reload (`echoes reload`, POST /api/reload): the add-in can restart itself in place
inside a running Fusion, without a Fusion restart. See "in-place reload" below for how and why
it is built the way it is.

Design libraries: besides the repository's own families, a person can add folders of
their own designs from the palette. That list is stored in config.json in the machine's
config directory, never in the repository.
"""

import importlib
import json
import os
import sys
import time
import traceback

import adsk.core
import adsk.fusion

ADDIN_NAME = "EchoesDriver"
EVENT_ID = "EchoesDriverJob"
PALETTE_ID = "EchoesDriverPalette"
PALETTE_NAME = "Echoes Driver"
CMD_ID = "EchoesDriverShowPaletteCmd"
PANEL_ID = "SolidCreatePanel"
WORKSPACE_ID = "FusionSolidEnvironment"
RELOAD_EVENT_ID = "EchoesDriverReload"
RELOAD_FAILED_HINT = ("The driver is stopped. Stop and run EchoesDriver in Utilities > Add-Ins, "
                      "or restart Fusion.")

_app = None
_ui = None
_server = None
_palette = None
_event = None
_handlers = []
_log_file = None
_send_failures = 0                  # palette messages that could not be delivered this run
_dock_failed = False                # docking the palette failed once this run (already logged)
_retry_handler = None               # ui.workspaceActivated handler while the menu entry is missing

# Kept across an in-place reload. The reload re-executes this file into the SAME module
# namespace (see _reload_in_place), so `globals().get` hands each generation what the previous
# one left; a module that Fusion loads fresh starts with None / 0.
_reload_hook = globals().get("_reload_hook")        # {"event", "handler", "owner"}; see _ensure_reload_hook
_reload_count = globals().get("_reload_count", 0)   # in-place reloads in this Fusion session
_reload_info = None      # set by _reload_in_place before run(): attached to the new server before it binds


# ---------------------------------------------------------------- logging
def log(msg):
    """Log to the text console and the add-in log file; never raises, never a dialog."""
    line = "EchoesDriver: %s" % msg
    try:
        if _app:
            _app.log(line)
    except Exception:
        pass
    try:
        if _log_file:
            with open(_log_file, "a", encoding="utf-8") as fh:
                fh.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), line))
    except Exception:
        pass


def _config_dir():
    override = os.environ.get("ECHOES_DRIVER_CONFIG_DIR")
    if override:
        return override
    home = os.path.expanduser("~")
    if sys.platform.startswith("win"):
        return os.path.join(os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming"),
                            "EchoesDriver")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "EchoesDriver")
    return os.path.join(home, ".config", "EchoesDriver")


def _read_config():
    path = os.path.join(_config_dir(), "config.json")
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _write_config(config):
    path = os.path.join(_config_dir(), "config.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2)
    os.replace(tmp, path)


def _repo_root(config):
    root = config.get("repo_root")
    if root and os.path.isdir(os.path.join(root, "driver")):
        return root
    # Fallback: this file's real location is <repo>/driver/addin/EchoesDriver/.
    here = os.path.dirname(os.path.realpath(__file__))
    guess = os.path.abspath(os.path.join(here, "..", "..", ".."))
    if os.path.isdir(os.path.join(guess, "driver", "server")):
        return guess
    raise RuntimeError("cannot locate the Echoes Driver repository: run `echoes install` "
                       "(it writes repo_root into config.json)")


# ---------------------------------------------------------------- job events
class _JobEventHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        try:
            if _server is not None:
                _server.stats["events"] += 1
                _server.process_next_job()
        except Exception:
            log("job handler error:\n%s" % traceback.format_exc())


# ---------------------------------------------------------------- palette bridge
def _send_to_palette(action, data):
    """Message the palette page. Nothing is sent while there is no palette or it is hidden
    (it asks for the current state when it is shown again). A failing send is logged once
    per add-in run with its traceback; later failures are only counted, and the count is
    logged at stop, so a broken bridge cannot flood the log with one entry per job."""
    global _send_failures
    palette = _palette
    if palette is None:
        return
    try:
        if not palette.isVisible:
            return
        palette.sendInfoToHTML(action, json.dumps(data))
    except Exception:
        _send_failures += 1
        if _send_failures == 1:
            log("could not message the palette (logged once per run; later failures are "
                "counted and reported at stop):\n%s" % traceback.format_exc())


def _job_progress(info):
    """Server callback (main thread): show the running job's step in the palette."""
    _send_to_palette("job_progress", info)


def _job_finished(view):
    """Server callback (main thread): relay palette-originated job results."""
    reply = view.get("reply")
    if not reply:                           # API-originated job: still tell the palette it ended
        _send_to_palette("job_result", {"type": view["type"], "status": view["status"],
                                        "result": None, "error": view["error"]})
    if reply:
        _send_to_palette(reply, {"type": view["type"], "status": view["status"],
                                 "result": view["result"], "error": view["error"]})


def _models_payload():
    """Everything the palette needs to draw its design list and its library manager.

    The design list holds only what the panel can build (built-in or added under My designs):
    "generate" models get sliders and Generate; "build" models (GENERATE_UNSUPPORTED, but the
    family ships its own verify payload) get a one-click Build; any other model is left out.
    `echoes models` still lists every model, marked."""
    import echoes_driver_server as srv
    fam = _server.families
    models = []
    for m in fam.models():
        kind = srv.panel_kind(m)
        if kind is None:
            continue
        item = {"id": m["id"], "family": m["family"], "source": m["source"], "kind": kind}
        if kind == "build":
            item["note"] = srv.model_constants(m["path"]).get(srv.PANEL_BUILD_NOTE) or srv.BUILD_NOTE
        models.append(item)
    return {"models": models,
            "libraries": fam.libraries,
            "shadowed": [{"id": m["id"], "family": m["family"]} for m in fam.shadowed()],
            "info": {"name": srv.NAME, "version": srv.__version__, "port": _server.port,
                     "allow_exec": bool(getattr(_server, "allow_exec", False))}}


def _set_libraries(libraries):
    """Persist the design libraries to config.json and apply them to the running server."""
    import echoes_families
    config = _read_config()
    config["libraries"] = echoes_families.normalize_libraries(libraries)
    _write_config(config)
    _server.config["libraries"] = config["libraries"]
    _server.families.set_libraries(config["libraries"])
    _send_to_palette("models_list", _models_payload())


def _library_browse():
    """Folder picker (opened by a person from the palette) -> what that folder offers."""
    import echoes_families
    dialog = _ui.createFolderDialog()
    dialog.title = "Choose a folder of designs (or one design folder)"
    if dialog.showDialog() != adsk.core.DialogResults.DialogOK:
        return
    scan = echoes_families.scan_library(dialog.folder)
    fam = _server.families
    same = lambda a, b: os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    if any(same(scan["root"], r) for r in fam.families_roots):
        _send_to_palette("notice", {"ok": False, "message":
                                    "That folder is already shown: it is one of the built-in design folders."})
        return
    added = set()
    for lib in fam.libraries:
        if same(lib["root"], scan["root"]):
            added = set(lib["families"])
    taken = {m["id"]: m["family"] for m in fam.models() if not same(m["root"], scan["root"])}
    import echoes_driver_server as srv
    for family in scan["families"]:
        family["added"] = family["name"] in added
        family["conflicts"] = [mid for mid in family["models"] if mid in taken]
        # the panel shows only what it can build; the rest is named so the choice is informed
        family["command_line_only"] = [mid for mid in family["models"] if srv.panel_kind(
            {"root": scan["root"], "family": family["name"],
             "path": os.path.join(scan["root"], family["name"], "02_models", mid + "_model.py")}) is None]
        family["models"] = [mid for mid in family["models"] if mid not in family["command_line_only"]]
    _send_to_palette("library_scan", scan)


class _PaletteHandler(adsk.core.HTMLEventHandler):
    def notify(self, args):
        try:
            action = args.action
            if action == "response":
                return        # Fusion echoes the page's reply to each sendInfoToHTML; not a request
            data = json.loads(args.data) if args.data else {}
            if _server is None:
                _send_to_palette("notice", {"ok": False, "message":
                                            "The Echoes Driver server is not running; see the add-in log."})
                return
            if action == "get_models":
                _send_to_palette("models_list", _models_payload())
            elif action == "library_browse":
                _library_browse()
            elif action == "library_save":
                root = data.get("root")
                names = [n for n in (data.get("families") or []) if isinstance(n, str)]
                if not isinstance(root, str) or not root:
                    raise ValueError("library_save needs a root folder")
                same = os.path.normcase(os.path.abspath(root))
                libs = [l for l in _server.families.libraries
                        if os.path.normcase(os.path.abspath(l["root"])) != same]
                if names:
                    libs.append({"root": root, "families": names})
                _set_libraries(libs)
                _send_to_palette("notice", {"ok": True, "message":
                                            "Design list updated (%d from this folder)." % len(names)})
            elif action == "render":
                _server.enqueue("export_render", {}, reply="job_result")
            elif action == "get_schema":
                _server.enqueue("schema", {"model_id": data.get("model_id")}, reply="schema")
            elif action == "generate":
                # One job: make the model's driver-owned scratch document current (the same
                # one `echoes generate <model_id>` uses), then build there. If that document
                # cannot be made current nothing is built. The build keeps the HTTP route's
                # rule: it refuses any document the driver did not create, with no override.
                _server.enqueue("scratch_generate", data, reply="job_result")
            elif action == "build":
                # One-click Build of a fixed design: ONE job that runs the family's own build and
                # checks (what `echoes verify <family>` runs). One at a time per design.
                model_id = data.get("model_id")
                running = _server.active_job("scratch_build", model_id)
                if running:
                    _send_to_palette("notice", {"ok": False, "message":
                                                "%s is already being built (job %s). Fusion stays busy "
                                                "until it finishes." % (model_id, running)})
                else:
                    _server.enqueue("scratch_build", {"model_id": model_id}, reply="job_result")
            elif action == "clear":
                # Clears that scratch document only; when none is open it says so and
                # creates nothing.
                _server.enqueue("scratch_clear", {"model_id": data.get("model_id")}, reply="job_result")
            elif action == "focus":
                import echoes_driver_server as srv
                payload, err = srv.focus_request_payload(data, "POST" if data else "GET")
                if err:
                    _send_to_palette("notice", {"ok": False, "message": err})
                else:
                    _server.enqueue("focus", payload, reply="job_result")
            else:
                log("unknown palette action %r" % (action,))
        except Exception as exc:
            log("palette handler error:\n%s" % traceback.format_exc())
            # ApiError (for example "job queue is full") carries a message meant for people.
            message = getattr(exc, "message", None) or "palette error; see the log"
            _send_to_palette("notice", {"ok": False, "message": message})


def _palette_html():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "palette", "palette.html").replace("\\", "/")


def _dock_palette(palette):
    """Dock on the right. A docking failure is logged once per run and the palette stays
    floating: an open panel matters more than where it sits."""
    global _dock_failed
    try:
        palette.dockingState = adsk.core.PaletteDockingStates.PaletteDockStateRight
    except Exception:
        if not _dock_failed:
            _dock_failed = True
            log("could not dock the palette; it opens floating:\n%s" % traceback.format_exc())


def _show_palette():
    """Create the palette on first use (visible, then docked) or show the existing one.

    It is never created hidden and never docked while hidden: at Fusion startup that raises
    (InternalValidationError: pArea). A new page asks for its state itself (get_models on
    load, answered by _PaletteHandler, attached right after creation and before the page can
    load). A palette that was only hidden kept its page, so it is sent the current state."""
    global _palette
    palette = _ui.palettes.itemById(PALETTE_ID)
    if palette is None:
        html = _palette_html()
        if not os.path.isfile(html):
            log("palette html missing at %s; cannot open the palette" % html)
            return
        palette = _ui.palettes.add(PALETTE_ID, PALETTE_NAME, html, True, True, True, 420, 700)
        handler = _PaletteHandler()
        palette.incomingFromHTML.add(handler)
        _handlers.append(handler)
        _palette = palette
        _dock_palette(palette)
        palette.isVisible = True
        return
    _palette = palette
    palette.isVisible = True
    if _server is not None:
        _send_to_palette("models_list", _models_payload())


class _ShowPaletteExecute(adsk.core.CommandEventHandler):
    def notify(self, args):
        try:
            _show_palette()
        except Exception:
            log("show palette failed:\n%s" % traceback.format_exc())


class _ShowPaletteCreated(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        try:
            handler = _ShowPaletteExecute()
            args.command.execute.add(handler)
            _handlers.append(handler)
        except Exception:
            log("command creation failed: %s" % traceback.format_exc())


def _register_command():
    """The button command that opens the palette; needs no workspace, so it works at startup."""
    cmd_def = _ui.commandDefinitions.itemById(CMD_ID)
    if not cmd_def:
        cmd_def = _ui.commandDefinitions.addButtonDefinition(
            CMD_ID, PALETTE_NAME, "Open the Echoes Driver palette", "")
    created = _ShowPaletteCreated()
    cmd_def.commandCreated.add(created)
    _handlers.append(created)
    return cmd_def


def _add_toolbar_control():
    """Put the command into Solid > Create. -> None when done, else why it is not possible yet."""
    workspace = _ui.workspaces.itemById(WORKSPACE_ID)
    if not workspace:
        return "workspace %s is not available yet" % WORKSPACE_ID
    panel = workspace.toolbarPanels.itemById(PANEL_ID)
    if not panel:
        return "panel %s is not available yet" % PANEL_ID
    cmd_def = _ui.commandDefinitions.itemById(CMD_ID)
    if not cmd_def:
        return "command %s is not registered" % CMD_ID
    old = panel.controls.itemById(CMD_ID)
    if old:
        old.deleteMe()
    panel.controls.addCommand(cmd_def)
    return None


def _drop_retry_handler():
    global _retry_handler
    if _retry_handler is not None:
        try:
            _ui.workspaceActivated.remove(_retry_handler)
        except Exception:
            log("could not remove the workspace handler:\n%s" % traceback.format_exc())
        _retry_handler = None


class _WorkspaceActivated(adsk.core.WorkspaceEventHandler):
    """Retries the menu entry once the UI has built its workspaces (see _setup_ui)."""

    def notify(self, args):
        try:
            problem = _add_toolbar_control()
            if problem:
                log("menu entry still not added (%s); will retry on the next workspace activation"
                    % problem)
                return
            log("menu entry added to Solid > Create")
            _drop_retry_handler()
        except Exception:
            log("menu entry retry failed:\n%s" % traceback.format_exc())


def _setup_ui():
    """Command and menu entry first, independent of the palette (which is created on first use).

    At Fusion startup the Design workspace or its Create panel may not exist yet. Then the
    reason is logged and the control is added on ui.workspaceActivated, which fires when
    Fusion activates its first workspace at the end of startup (and on every later switch,
    until the entry is in place)."""
    global _retry_handler
    try:
        stale = _ui.palettes.itemById(PALETTE_ID)   # left by an earlier run of the add-in
        if stale:
            stale.deleteMe()
    except Exception:
        log("could not remove an old palette:\n%s" % traceback.format_exc())
    _register_command()
    problem = _add_toolbar_control()
    if problem is None:
        log("menu entry added to Solid > Create")
        return
    log("menu entry not added yet (%s); will retry when a workspace is activated" % problem)
    handler = _WorkspaceActivated()
    _ui.workspaceActivated.add(handler)
    _handlers.append(handler)
    _retry_handler = handler


# ---------------------------------------------------------------- entry points
def run(context):
    global _app, _ui, _server, _event, _log_file, _send_failures, _dock_failed
    try:
        _app = adsk.core.Application.get()
        _ui = _app.userInterface
        _send_failures = 0
        _dock_failed = False
        cfg_dir = _config_dir()
        os.makedirs(os.path.join(cfg_dir, "logs"), exist_ok=True)
        _log_file = os.path.join(cfg_dir, "logs", "addin.log")
        log("starting")

        # The menu entry comes first and on its own: neither the palette (created when the
        # entry is clicked) nor a server failure may keep it out of Solid > Create.
        try:
            _setup_ui()
        except Exception:
            log("menu entry setup failed (the HTTP API is not affected):\n%s" % traceback.format_exc())

        config = _read_config()
        root = _repo_root(config)
        for sub in ("client", "server", "ops"):
            path = os.path.join(root, "driver", sub)
            if path not in sys.path:
                sys.path.insert(0, path)
        config.setdefault("families_roots", [os.path.join(root, "families")])

        import echoes_driver_server as srv
        srv = importlib.reload(srv)

        _event = _app.registerCustomEvent(EVENT_ID)
        handler = _JobEventHandler()
        _event.add(handler)
        _handlers.append(handler)

        # Published as _server only once it listens: a server that failed to bind must not
        # look alive to the palette or to the reload path.
        server = srv.DriverServer(_app, config=config,
                                  ops_dir=os.path.join(root, "driver", "ops"),
                                  state_dir=cfg_dir)
        server.on_job_finished = _job_finished
        server.on_progress = _job_progress
        server.on_diagnostic = log
        server.reload_info = _reload_info       # None unless this run() is an in-place reload
        try:
            _ensure_reload_hook()
            server.on_reload_request = _fire_reload
        except Exception:
            log("reload hook not registered (`echoes reload` will answer 501; the rest works):\n%s"
                % traceback.format_exc())
        port = server.start()
        _server = server
        log("server listening on 127.0.0.1:%d" % port)
        log("ready")
    except Exception:
        log("start failed:\n%s" % traceback.format_exc())


def stop(context):
    """Fusion stops the add-in: undo run(), including the reload event."""
    _teardown()
    _drop_reload_hook()


def _teardown():
    """Undo run() except the reload event: server, job event, workspace handler, palette,
    menu control, command. Each step tolerates its object being missing and a failure in one
    does not skip the rest. The in-place reload calls this from inside the reload event's
    handler, which is why that one event is left alone here (see _reload_in_place)."""
    global _server, _event, _palette, _handlers, _send_failures
    try:
        if _server is not None:
            _server.stop()
            _server = None
    except Exception:
        log("stop: %s" % traceback.format_exc())
    try:
        if _event is not None:
            _app.unregisterCustomEvent(EVENT_ID)
            _event = None
    except Exception:
        log("stop: %s" % traceback.format_exc())
    if _send_failures > 1:
        log("stop: %d palette messages could not be delivered this run" % _send_failures)
    _send_failures = 0
    if _ui:
        _drop_retry_handler()
        try:
            palette = _ui.palettes.itemById(PALETTE_ID)
            if palette:
                palette.deleteMe()
        except Exception:
            log("stop: %s" % traceback.format_exc())
        try:
            workspace = _ui.workspaces.itemById(WORKSPACE_ID)
            panel = workspace.toolbarPanels.itemById(PANEL_ID) if workspace else None
            control = panel.controls.itemById(CMD_ID) if panel else None
            if control:
                control.deleteMe()
        except Exception:
            log("stop: %s" % traceback.format_exc())
        try:
            cmd_def = _ui.commandDefinitions.itemById(CMD_ID)
            if cmd_def:
                cmd_def.deleteMe()
        except Exception:
            log("stop: %s" % traceback.format_exc())
    _palette = None
    _handlers = []


# ---------------------------------------------------------------- in-place reload
# A developer tool: `echoes reload` reloads this add-in inside a running Fusion, so a change to
# the add-in, the server, the client or the ops modules is live in seconds instead of after a
# Fusion restart. How it works, and why this way:
#
# * The HTTP request cannot be answered by a server that is torn down in the same job, so
#   POST /api/reload only answers {"reloading": true} and then fires a dedicated CustomEvent
#   (RELOAD_EVENT_ID). Its handler runs on Fusion's main thread, outside the HTTP server and
#   outside the job queue: _teardown() -> drop the driver's cached modules -> execute this
#   file again -> run(). No dialog anywhere; every problem goes to the add-in log.
# * Fusion loads this file as a module without an import spec (its sys.modules key is derived
#   from the file path), so importlib.reload cannot be used. Instead the new source is executed
#   into the SAME module namespace. Fusion keeps that module object, so its later stop() call
#   finds the new stop().
# * That namespace is emptied (dunders kept) and refilled while _reload_in_place is still running. A running function
#   keeps its own code; only its global lookups see new names. So everything it needs after the
#   exec is read into locals first, and the new generation is reached only through `ns[...]`.
# * The reload event and its handler object are registered once and survive reloads (kept in
#   _reload_hook, which survives because of the globals().get above). The handler that is
#   executing is therefore never unregistered or garbage-collected mid-call, and no second
#   reload event is ever registered. The handler's notify() looks up _reload_in_place in the
#   shared namespace, so the next reload runs the newest code. Fusion's own stop() unregisters it.
# * Fail closed: busy queue or code that does not compile -> refused before anything changes.
#   A failure after the teardown leaves the driver stopped (never two servers) and logs
#   RELOAD_FAILED_HINT with the traceback.
class _ReloadEventHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        try:
            _reload_in_place()
        except Exception:
            try:
                log("reload: FAILED: %s\n%s" % (RELOAD_FAILED_HINT, traceback.format_exc()))
            except Exception:
                pass


def _ensure_reload_hook():
    """Register the reload event once per module namespace; later generations reuse it."""
    global _reload_hook
    hook = _reload_hook
    if hook is not None and hook.get("owner") is globals() and hook.get("event") is not None:
        return hook
    try:
        _app.unregisterCustomEvent(RELOAD_EVENT_ID)     # left by an earlier module that never stopped
    except Exception:
        pass
    event = _app.registerCustomEvent(RELOAD_EVENT_ID)
    handler = _ReloadEventHandler()
    event.add(handler)
    _reload_hook = {"event": event, "handler": handler, "owner": globals()}
    return _reload_hook


def _drop_reload_hook():
    global _reload_hook
    if _reload_hook is None:
        return
    try:
        if _app:
            _app.unregisterCustomEvent(RELOAD_EVENT_ID)
    except Exception:
        log("stop: %s" % traceback.format_exc())
    _reload_hook = None


def _fire_reload():
    """Server callback, on an HTTP thread: only wakes the main thread (like a job wake-up)."""
    _app.fireCustomEvent(RELOAD_EVENT_ID, "")


def _compile_checked(addin_path, root):
    """Compile the add-in and every driver module before anything is torn down -> code object.
    A syntax error anywhere raises here, while the running driver is still intact."""
    with open(addin_path, "r", encoding="utf-8") as fh:
        code = compile(fh.read(), addin_path, "exec")
    for sub in ("client", "server", "ops"):
        folder = os.path.join(root, "driver", sub)
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if name.endswith(".py"):
                path = os.path.join(folder, name)
                with open(path, "r", encoding="utf-8") as fh:
                    compile(fh.read(), path, "exec")
    return code


def _purge_modules(roots, keep):
    """Drop every cached module whose file lies under one of ``roots`` (the driver's code and
    the design families), so the next import loads it fresh. ``keep`` (this module) stays."""
    prefixes = []
    for root in roots:
        if root:
            prefixes.append(os.path.normcase(os.path.realpath(root)).rstrip("\\/") + os.sep)
    purged = []
    for name, module in list(sys.modules.items()):
        if name == keep or name == "adsk" or name.startswith("adsk."):
            continue
        path = getattr(module, "__file__", None)
        if not isinstance(path, str):
            continue
        real = os.path.normcase(os.path.realpath(path))
        if any(real.startswith(p) for p in prefixes):
            sys.modules.pop(name, None)
            purged.append(name)
    return sorted(purged)


def _append_log_line(log_file, app, msg, _time=time, _open=open):
    """Log without this module's globals (used while the namespace is being replaced): the
    modules it needs are bound as defaults."""
    line = "EchoesDriver: %s" % msg
    try:
        if app:
            app.log(line)
    except Exception:
        pass
    try:
        if log_file:
            with _open(log_file, "a", encoding="utf-8") as fh:
                fh.write("%s %s\n" % (_time.strftime("%Y-%m-%d %H:%M:%S"), line))
    except Exception:
        pass


def _reload_in_place():
    """The restart sequence (main thread, reload event). See the block comment above."""
    ns = globals()
    server = _server
    log("reload: begin")
    if server is None:
        log("reload: refused, the server is not running. " + RELOAD_FAILED_HINT)
        return

    def refuse(reason):
        server.reload_state = {"status": "refused", "at": time.time(), "error": reason}
        log("reload: refused, nothing changed: %s" % reason)

    busy = server.pending()
    if busy:
        return refuse("%d job(s) running or queued" % busy)
    addin_path = os.path.abspath(ns["__file__"])
    try:
        root = _repo_root(_read_config())
        code = _compile_checked(addin_path, root)
    except Exception:
        return refuse("the new code does not load:\n%s" % traceback.format_exc())
    palette = _ui.palettes.itemById(PALETTE_ID) if _ui else None
    was_open = bool(palette is not None and palette.isVisible)
    families = getattr(server, "families", None)
    roots = [os.path.join(root, "driver"), os.path.dirname(addin_path)]
    roots += list(getattr(families, "families_roots", None) or [])
    roots += [lib.get("root") for lib in (getattr(families, "libraries", None) or [])
              if isinstance(lib, dict)]
    previous = {"start_id": getattr(server, "start_id", None),
                "started": getattr(server, "_start_time", None)}
    # Locals that must outlive the namespace swap below.
    hook, count, keep = _reload_hook, _reload_count + 1, ns.get("__name__")
    app, log_file, append_log = _app, _log_file, _append_log_line

    _teardown()
    purged = _purge_modules(roots, keep)
    append_log(log_file, app, "reload: old driver stopped; %d cached module(s) dropped: %s"
               % (len(purged), ", ".join(purged)))
    # ---- from here on this module's names belong to the NEW code: use ns[...] only.
    # Empty the namespace first (module dunders stay), so a name removed from the source does
    # not linger from the old generation; the hook and the count are handed over explicitly.
    # A failed load puts the old, already stopped generation back, so Fusion's stop() and a
    # Stop / Run in Utilities > Add-Ins still find a complete module.
    stopped = {n: v for n, v in ns.items() if not (n.startswith("__") and n.endswith("__"))}
    hint, tb = RELOAD_FAILED_HINT, traceback
    for name in stopped:
        del ns[name]
    ns["_reload_hook"], ns["_reload_count"] = hook, count
    try:
        exec(code, ns)
    except Exception:
        append_log(log_file, app, "reload: FAILED while loading the new add-in code: %s\n%s"
                   % (hint, tb.format_exc()))
        for name in [n for n in ns if not (n.startswith("__") and n.endswith("__"))]:
            del ns[name]
        ns.update(stopped)
        return
    # "complete": False until the palette step below is done; `echoes reload` waits for True.
    info = {"count": count, "previous": previous, "purged": purged, "palette_was_open": was_open,
            "palette_reopened": False, "complete": False, "at": time.time()}
    ns["_reload_hook"], ns["_reload_count"], ns["_reload_info"] = hook, count, info
    ns["run"](None)
    new_server = ns["_server"]
    if new_server is None:
        ns["log"]("reload: FAILED, the new server did not start (see 'start failed' above). "
                  + RELOAD_FAILED_HINT)
        return
    reopened = False
    if was_open:
        try:
            ns["_show_palette"]()
            reopened = True
        except Exception:
            ns["log"]("reload: could not reopen the palette:\n%s" % traceback.format_exc())
    ns["log"]("reload: done (reload %d this session); server %s replaces %s; palette %s"
              % (count, getattr(new_server, "start_id", None), previous["start_id"],
                 "reopened" if reopened else ("was closed" if not was_open else "NOT reopened")))
    info.update(palette_reopened=reopened, complete=True)     # logged first: the CLI reads the log next
    new_server.reload_info = info
