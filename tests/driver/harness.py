"""Shared test harness: a real server on an ephemeral port, driven by a fake Fusion app.

The fake app's ``fireCustomEvent`` runs ``process_next_job`` on a separate thread, which
is what Fusion's CustomEvent does on its main thread, so every request goes through the
real queue.
"""
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
OPS = os.path.join(REPO, "driver", "ops")
for _sub in ("client", "server"):
    _p = os.path.join(REPO, "driver", _sub)
    if _p not in sys.path:
        sys.path.insert(0, _p)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if OPS not in sys.path:
    sys.path.insert(0, OPS)

import echoes_driver_server as srv                              # noqa: E402
from test_document_ops import FakeApp, install_fake_adsk        # noqa: E402

GIZMO_COMPONENT = "class Gizmo:\n    pass\n"
GIZMO_MODEL = '''
import base_model
import gizmo

CALLS = []
BUILT = []


def get_model_schema():
    CALLS.append(1)
    return {"model_name": "Gizmo", "components": [{
        "id": "g", "enabled_by_default": True, "param_key_enable": "enable_g",
        "params": [{"key": "size", "type": "float", "default": 5.0}]}]}


class GizmoModel(base_model.BaseModel):
    get_model_schema = staticmethod(get_model_schema)

    def __init__(self, root):
        self.root = root

    def build_artifact(self, params):
        BUILT.append(params.to_dict())
        return True
'''


def write_family(root, name="gizmo_family", model="gizmo"):
    os.makedirs(os.path.join(root, name, "01_components"))
    os.makedirs(os.path.join(root, name, "02_models"))
    with open(os.path.join(root, name, "01_components", model + ".py"), "w") as fh:
        fh.write(GIZMO_COMPONENT)
    with open(os.path.join(root, name, "02_models", model + "_model.py"), "w") as fh:
        fh.write(GIZMO_MODEL)


class PumpApp(FakeApp):
    """FakeApp whose CustomEvent runs the queued job on another thread."""

    def __init__(self):
        super().__init__()
        self.server = None
        self._product = None
        self.activeViewport = None

    @property
    def activeProduct(self):
        """A product a test assigned, else the design of the active document (what Fusion
        reports after the driver creates and activates a scratch document)."""
        if self._product is not None:
            return self._product
        return self._active.design if self._active is not None else None

    @activeProduct.setter
    def activeProduct(self, value):
        self._product = value

    def fireCustomEvent(self, event_id, payload=""):
        super().fireCustomEvent(event_id, payload)
        if self.server is not None:
            threading.Thread(target=self.server.process_next_job, daemon=True).start()


class ServerCase(unittest.TestCase):
    config_extra = {}

    def setUp(self):
        install_fake_adsk(self)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.families_root = os.path.join(self.tmp, "families")
        write_family(self.families_root)
        self.state = os.path.join(self.tmp, "state")
        self.app = PumpApp()
        # Exec is on only when config says so explicitly, as `echoes install` writes it.
        config = dict({"families_roots": [self.families_root], "allow_exec": True}, **self.config_extra)
        self.server = srv.DriverServer(self.app, config=config, ops_dir=OPS, state_dir=self.state)
        self.app.server = self.server
        self.configure_server(self.server)
        self.port = self.server.start(port=0)
        self.addCleanup(self._cleanup_modules)
        self.addCleanup(self.server.stop)

    def configure_server(self, server):
        """Hook: adjust limits on the server before it starts listening."""

    def _cleanup_modules(self):
        for name in ("gizmo", "gizmo_model"):
            sys.modules.pop(name, None)

    def request(self, method, path, body=None, headers=None, token=True, host=None, raw=None,
                ctype="application/json"):
        """-> (status, response headers dict, parsed JSON | None)."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.putrequest(method, path, skip_host=True)
            conn.putheader("Host", host or "127.0.0.1:%d" % self.port)
            if token:
                conn.putheader("X-Echoes-Token", token if isinstance(token, str) else self.server.token)
            data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
            if method == "POST":
                if ctype:
                    conn.putheader("Content-Type", ctype)
                conn.putheader("Content-Length", str(len(data or b"")))
            for k, v in (headers or {}).items():
                conn.putheader(k, v)
            conn.endheaders(data if method == "POST" else None)
            resp = conn.getresponse()
            text = resp.read().decode("utf-8")
            hdrs = {k.lower(): v for k, v in resp.getheaders()}
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = None
            return resp.status, hdrs, parsed
        finally:
            conn.close()

    def exec_code(self, code, **extra):
        return self.request("POST", "/api/exec", dict({"code": code}, **extra))
