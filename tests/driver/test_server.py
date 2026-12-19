"""Offline tests for the driver server: security, routes, job queue, family discovery."""
import json
import os
import shutil
import socket
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness
from harness import ServerCase, srv


class SecurityTests(ServerCase):
    def test_health_needs_no_token_and_leaks_nothing(self):
        status, _h, body = self.request("GET", "/api/health", token=False)
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"ok", "name", "version", "pending"})
        self.assertEqual(body["name"], "echoes-driver")
        self.assertNotIn(self.server.token, str(body))

    def test_token_required_everywhere_else(self):
        for method, path in (("GET", "/api/models"), ("GET", "/api/documents"), ("GET", "/api/result/x"),
                             ("GET", "/api/introspect"), ("POST", "/api/exec"), ("POST", "/api/clear")):
            status, _h, body = self.request(method, path, body={} if method == "POST" else None, token=False)
            self.assertEqual(status, 401, (method, path))
            self.assertFalse(body["ok"])
        status, _h, _b = self.request("GET", "/api/models", token="wrong-token")
        self.assertEqual(status, 401)
        status, _h, _b = self.request("GET", "/api/models")
        self.assertEqual(status, 200)

    def test_post_requires_json_content_type(self):
        for ctype in ("text/plain", "application/x-www-form-urlencoded", None):
            status, _h, body = self.request("POST", "/api/exec", raw=b'{"code": "pass"}', ctype=ctype)
            self.assertEqual(status, 415, ctype)
            self.assertFalse(body["ok"])
        status, _h, _b = self.request("POST", "/api/exec", raw=b'{"code": "pass"}',
                                      ctype="application/json; charset=utf-8")
        self.assertEqual(status, 200)

    def test_bad_host_is_refused(self):
        for host in ("evil.example.com", "127.0.0.1:1", "localhost", "127.0.0.1.evil.com:%d" % self.port):
            status, _h, _b = self.request("GET", "/api/health", host=host, token=False)
            self.assertEqual(status, 403, host)
        status, _h, _b = self.request("GET", "/api/health", host="localhost:%d" % self.port, token=False)
        self.assertEqual(status, 200)

    def test_no_cors_header_ever_and_options_refused(self):
        responses = [self.request("GET", "/api/health", token=False),
                     self.request("GET", "/api/models"),
                     self.request("GET", "/api/models", token=False),
                     self.request("GET", "/api/nope"),
                     self.request("GET", "/api/health", host="evil.com", token=False),
                     self.request("POST", "/api/exec", raw=b"{", headers={"Origin": "http://evil.example"}),
                     self.request("OPTIONS", "/api/exec", token=False,
                                  headers={"Origin": "http://evil.example",
                                           "Access-Control-Request-Method": "POST"})]
        for status, hdrs, _b in responses:
            self.assertFalse([k for k in hdrs if k.startswith("access-control-")], hdrs)
        self.assertEqual(responses[-1][0], 403)

    def test_malformed_json_is_400_json(self):
        for raw in (b"{not json", b"[1, 2]", b'"str"', b"\xff\xfe"):
            status, hdrs, body = self.request("POST", "/api/exec", raw=raw)
            self.assertEqual(status, 400, raw)
            self.assertEqual(hdrs["content-type"], "application/json")
            self.assertFalse(body["ok"])

    def test_unknown_route_and_method(self):
        self.assertEqual(self.request("GET", "/api/nope")[0], 404)
        self.assertEqual(self.request("PUT", "/api/exec", body={})[0], 405)

    def test_server_json_written_and_removed(self):
        import json
        path = os.path.join(self.state, "server.json")
        with open(path) as fh:
            info = json.load(fh)
        self.assertEqual(info["port"], self.port)
        self.assertEqual(info["token"], self.server.token)
        self.assertEqual(info["pid"], os.getpid())
        self.assertGreaterEqual(len(info["token"]), 40)
        self.server.stop()
        self.assertFalse(os.path.exists(path))


class ExecDisabledTests(ServerCase):
    config_extra = {"allow_exec": False}

    def test_exec_is_forbidden(self):
        status, _h, body = self.exec_code("print(1)")
        self.assertEqual(status, 403)
        self.assertIn("allow_exec", body["error"])
        self.assertEqual(self.server.pending(), 0)


class ExecConfigTests(unittest.TestCase):
    """allow_exec must be a real JSON boolean; exec runs only on an explicit true."""

    def make(self, config):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        return srv.DriverServer(harness.PumpApp(), config=config, ops_dir=harness.OPS, state_dir=tmp)

    def test_malformed_boolean_stops_the_server_from_starting(self):
        for bad in ("false", "true", "no", 0, 1, None, [], {}):
            with self.assertRaises(ValueError) as ctx:
                self.make({"allow_exec": bad})
            self.assertIn("allow_exec", str(ctx.exception))
            self.assertIn("true or false", str(ctx.exception))

    def test_only_an_explicit_true_enables_exec(self):
        self.assertIs(self.make({"allow_exec": True}).allow_exec, True)
        self.assertIs(self.make({"allow_exec": False}).allow_exec, False)
        self.assertIs(self.make({}).allow_exec, False)              # absent: off, never assumed on


class HttpHardeningTests(ServerCase):
    def configure_server(self, server):
        server.max_queued_jobs = 2
        server.max_concurrent_requests = 3

    def raw_exchange(self, head, expect_reply=True, timeout=10):
        """Send only ``head`` (no body) and return the raw reply bytes."""
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=timeout)
        self.addCleanup(sock.close)
        sock.sendall(head)
        chunks = []
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        except (ConnectionError, socket.timeout):
            if expect_reply and not chunks:
                raise
        return b"".join(chunks)

    def post_head(self, length, token=None, host=None):
        lines = ["POST /api/exec HTTP/1.1", "Host: %s" % (host or "127.0.0.1:%d" % self.port),
                 "Content-Type: application/json", "Content-Length: %d" % length]
        if token:
            lines.append("X-Echoes-Token: %s" % token)
        return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")

    def test_unauthenticated_post_is_rejected_without_reading_the_body(self):
        # The client announces a large body and sends none of it. A server that read the
        # body first would block here; it must answer 401 from the headers alone.
        started = time.monotonic()
        reply = self.raw_exchange(self.post_head(srv.MAX_BODY_BYTES))
        self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(reply.startswith(b"HTTP/1.0 401"), reply[:80])
        self.assertIn(b"X-Echoes-Token", reply)
        reply = self.raw_exchange(self.post_head(srv.MAX_BODY_BYTES, token="wrong"))
        self.assertTrue(reply.startswith(b"HTTP/1.0 401"), reply[:80])
        reply = self.raw_exchange(self.post_head(srv.MAX_BODY_BYTES, token=self.server.token,
                                                 host="evil.example.com"))
        self.assertTrue(reply.startswith(b"HTTP/1.0 403"), reply[:80])
        self.assertEqual(self.server.pending(), 0)

    def test_body_limit_still_applies_to_authenticated_requests(self):
        reply = self.raw_exchange(self.post_head(srv.MAX_BODY_BYTES + 1, token=self.server.token))
        self.assertTrue(reply.startswith(b"HTTP/1.0 413"), reply[:80])
        self.assertEqual(srv.MAX_BODY_BYTES, 8 * 1024 * 1024)

    def test_queue_full_is_429_and_queues_nothing(self):
        self.app.server = None                                  # jobs are queued but never run
        for _ in range(2):
            status, _h, body = self.exec_code("pass", wait=False)
            self.assertEqual(status, 200, body)
        status, hdrs, body = self.exec_code("pass", wait=False)
        self.assertEqual(status, 429)
        self.assertEqual(hdrs["content-type"], "application/json")
        self.assertFalse(body["ok"])
        self.assertIn("queue is full", body["error"])
        self.assertEqual(self.server.queue_state()["queued"], 2)
        self.assertEqual(self.server.queue_state()["max_queued"], 2)
        status, _h, body = self.request("POST", "/api/clear", {"wait": False})
        self.assertEqual(status, 429)
        with self.assertRaises(srv.ApiError) as ctx:            # the palette path: same limit
            self.server.enqueue("clear", {})
        self.assertEqual(ctx.exception.status, 429)

    def test_read_timeout_is_configured_on_every_connection(self):
        self.assertGreater(srv.SOCKET_READ_TIMEOUT_S, 0)
        self.assertLessEqual(srv.SOCKET_READ_TIMEOUT_S, 60)
        self.assertEqual(self.server.read_timeout_s, srv.SOCKET_READ_TIMEOUT_S)
        self.assertEqual(self.server._httpd.RequestHandlerClass.timeout, srv.SOCKET_READ_TIMEOUT_S)

    def test_concurrent_requests_are_bounded_with_503(self):
        self.assertEqual(self.server._httpd.max_concurrent, 3)
        idle = []
        for _ in range(3):                                      # three clients that send nothing
            sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
            self.addCleanup(sock.close)
            idle.append(sock)
        deadline = time.time() + 5
        status = None
        while time.time() < deadline:                           # the accept loop takes them one by one
            status, hdrs, body = self.request("GET", "/api/health", token=False)
            if status == 503:
                break
            time.sleep(0.05)
        self.assertEqual(status, 503)
        self.assertEqual(hdrs["content-type"], "application/json")
        self.assertIn("server busy", body["error"])
        for sock in idle:
            sock.close()
        deadline = time.time() + 5
        while time.time() < deadline and status != 200:         # slots are released again
            status, _h, _b = self.request("GET", "/api/health", token=False)
            time.sleep(0.05)
        self.assertEqual(status, 200)


class SlowClientTests(ServerCase):
    def configure_server(self, server):
        server.read_timeout_s = 0.5

    def test_a_stalled_body_is_dropped_after_the_read_timeout(self):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.addCleanup(sock.close)
        sock.sendall(("POST /api/exec HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-Echoes-Token: %s\r\n"
                      "Content-Type: application/json\r\nContent-Length: 100\r\n\r\n{"
                      % (self.port, self.server.token)).encode("ascii"))
        started = time.monotonic()
        reply = b""
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            reply += chunk
        self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(reply.startswith(b"HTTP/1.0 408"), reply[:80])
        self.assertEqual(self.server.pending(), 0)


class ExecTests(ServerCase):
    def test_exec_waits_and_returns_stdout_and_result(self):
        status, _h, job = self.exec_code("print('hi')\n_result = {'a': 1}")
        self.assertEqual(status, 200)
        self.assertEqual(job["status"], "done")
        self.assertIn("hi", job["stdout"])
        self.assertEqual(job["result"], {"a": 1})
        self.assertNotIn("payload", job)
        self.assertTrue(os.path.isfile(job["log_file"]))
        self.assertTrue(job["log_file"].startswith(os.path.join(self.state, "logs")))

    def test_no_wait_then_poll(self):
        status, _h, queued = self.exec_code("print('x')", wait=False)
        self.assertEqual(status, 200)
        job = self.server.wait(queued["job_id"], 10)
        self.assertEqual(job["status"], "done")
        status, _h, res = self.request("GET", "/api/result/%s" % queued["job_id"])
        self.assertEqual((status, res["status"]), (200, "done"))
        self.assertEqual(self.request("GET", "/api/result/nosuchjob")[0], 404)

    def test_exception_becomes_job_error(self):
        _s, _h, job = self.exec_code("raise RuntimeError('boom')")
        self.assertEqual(job["status"], "error")
        self.assertIn("boom", job["error"])

    def test_code_is_data_not_interpolated(self):
        marker = os.path.join(self.tmp, "m.txt")
        _s, _h, job = self.request("POST", "/api/export_render", {"render_dir": os.path.join(self.tmp, 'x"; open(r"%s","w")' % os.path.basename(marker))})
        self.assertFalse(os.path.exists(marker))

    def test_bad_exec_bodies(self):
        self.assertEqual(self.request("POST", "/api/exec", {})[0], 400)
        self.assertEqual(self.request("POST", "/api/exec", {"code": 5})[0], 400)
        self.assertEqual(self.request("POST", "/api/exec", {"code": "pass", "timeout": -1})[0], 400)
        self.assertEqual(self.request("POST", "/api/exec", {"code": "pass", "wait": "yes"})[0], 400)

    def test_wait_timeout_is_504(self):
        status, _h, body = self.exec_code("import time; time.sleep(1.5)", timeout=0.2)
        self.assertEqual(status, 504)
        self.assertEqual(body["status"], "timeout")
        self.assertEqual(self.server.wait(body["job_id"], 10)["status"], "done")


class JobQueueTests(ServerCase):
    def test_finished_jobs_are_evicted_newest_kept(self):
        old = srv.KEEP_FINISHED_JOBS
        srv.KEEP_FINISHED_JOBS = 3
        self.addCleanup(setattr, srv, "KEEP_FINISHED_JOBS", old)
        ids = [self.exec_code("pass")[2]["job_id"] for _ in range(7)]
        time.sleep(0.2)
        alive = [i for i in ids if self.server.get_job(i)]
        self.assertEqual(alive, ids[-3:])

    def test_stdout_is_capped_with_marker(self):
        old = srv.MAX_STDOUT_CHARS
        srv.MAX_STDOUT_CHARS = 100
        self.addCleanup(setattr, srv, "MAX_STDOUT_CHARS", old)
        _s, _h, job = self.exec_code("print('x' * 5000)")
        self.assertLess(len(job["stdout"]), 400)
        self.assertIn("truncated", job["stdout"])

    def test_running_job_exposes_partial_stdout(self):
        _s, _h, queued = self.exec_code(
            "import time\nprint('first', flush=True)\ntime.sleep(1.0)\nprint('second')", wait=False)
        deadline = time.time() + 5
        seen = False
        while time.time() < deadline:
            view = self.server.get_job(queued["job_id"])
            if view["status"] == "running" and "first" in view["stdout"] and "second" not in view["stdout"]:
                seen = True
                break
            time.sleep(0.02)
        self.assertTrue(seen)

    def test_reentrant_call_does_not_start_second_job(self):
        _s, _h, a = self.exec_code("driver.process_next_job(); print(driver.pending())", wait=False)
        _s, _h, b = self.exec_code("pass", wait=False)
        self.server.wait(a["job_id"], 10)
        self.assertEqual(self.server.wait(b["job_id"], 10)["status"], "done")


class FamilyTests(ServerCase):
    def module(self):
        return sys.modules["gizmo_model"]

    def test_models_discovered_from_root(self):
        _s, _h, body = self.request("GET", "/api/models")
        self.assertEqual(body["models"], [{"id": "gizmo", "family": "gizmo_family", "source": "builtin",
                                           "generate": True}])

    def test_discovery_skips_underscored_and_base_and_first_root_wins(self):
        other = os.path.join(self.tmp, "second")
        harness.write_family(other, "second_family", "gizmo")
        with open(os.path.join(other, "second_family", "02_models", "_private_model.py"), "w") as fh:
            fh.write("")
        with open(os.path.join(other, "second_family", "02_models", "base_model.py"), "w") as fh:
            fh.write("")
        found = srv.discover_models([self.families_root, other, os.path.join(self.tmp, "missing")])
        self.assertEqual([(m["id"], m["family"]) for m in found], [("gizmo", "gizmo_family")])

    def test_schema_route_and_cache(self):
        s1 = self.request("GET", "/api/schema/gizmo")
        s2 = self.request("GET", "/api/schema/gizmo")
        self.assertEqual(s1[0], 200)
        self.assertEqual(s1[2]["schema"]["model_name"], "Gizmo")
        self.assertEqual(s2[2]["schema"], s1[2]["schema"])
        self.assertEqual(len(self.module().CALLS), 1)          # second answer came from the cache

    def test_schema_reloads_when_a_source_file_changes(self):
        self.request("GET", "/api/schema/gizmo")
        path = os.path.join(self.families_root, "gizmo_family", "02_models", "gizmo_model.py")
        with open(path) as fh:
            text = fh.read()
        with open(path, "w") as fh:
            fh.write(text.replace('"model_name": "Gizmo"', '"model_name": "Gizmo2"') + "\n# edit\n")
        _s, _h, body = self.request("GET", "/api/schema/gizmo")
        self.assertEqual(body["schema"]["model_name"], "Gizmo2")

    def test_unknown_and_invalid_model_ids(self):
        self.assertEqual(self.request("GET", "/api/schema/nope")[0], 404)
        self.assertEqual(self.request("GET", "/api/schema/..%2f..%2fetc")[0], 400)
        self.assertEqual(self.request("POST", "/api/generate", {"model_id": "nope"})[0], 404)
        self.assertEqual(self.request("POST", "/api/generate", {})[0], 400)

    def test_generate_applies_schema_keys_and_reports_unknown(self):
        self.app.activeProduct = self.app.add_owned_document("scratch", "echoes", "tok").design
        _s, _h, job = self.request("POST", "/api/generate", {"model_id": "gizmo", "size": 7, "bogus": 1})
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(job["result"]["ignored_keys"], ["bogus"])
        built = self.module().BUILT[-1]
        self.assertEqual(built["size"], 7)
        self.assertNotIn("bogus", built)
        self.assertTrue(built["enable_g"])

    def test_queue_route_reports_state_without_touching_fusion(self):
        status, _h, body = self.request("GET", "/api/queue")
        self.assertEqual(status, 200)
        self.assertEqual(body["queued"], 0)
        self.assertIsNone(body["running"])
        self.assertEqual(body["max_queued"], srv.MAX_QUEUED_JOBS)
        self.assertEqual(set(body["stats"]), {"fires", "fire_errors", "events", "last_fire_error"})

    def test_generate_refuses_a_document_the_driver_does_not_own(self):
        from test_document_ops import FakeDesign
        self.app.activeProduct = FakeDesign()
        status, _h, job = self.request("POST", "/api/generate", {"model_id": "gizmo"})
        self.assertEqual((status, job["status"]), (409, "error"), job)
        self.assertIn("refusing to generate", job["error"])
        self.assertIn("ensure", job["error"])                   # the message names the way out
        built = getattr(sys.modules.get("gizmo_model"), "BUILT", [])
        self.assertEqual(len(built), 0)

    def test_generate_refuses_a_document_another_addin_marked_owner(self):
        doc = self.app.add_foreign_owner_document("UserDesign")
        self.app.activeProduct = doc.design
        status, _h, res = self.request("POST", "/api/generate", {"model_id": "gizmo"})
        self.assertEqual(status, 409)
        self.assertIn("not created by the driver", res["error"])

    def test_generate_has_no_ownership_override(self):
        doc = self.app.add_plain_document("UserDesign")
        self.app.activeProduct = doc.design
        for body in ({"model_id": "gizmo", "force": True}, {"model_id": "gizmo", "force": False},
                     {"params": {"model_id": "gizmo", "force": True}},
                     {"force": True, "params": {"model_id": "gizmo"}}):
            status, _h, res = self.request("POST", "/api/generate", body)
            self.assertEqual(status, 400, body)
            self.assertIn("'force' is not supported", res["error"])
        # Not even inside a driver-owned document is the key accepted.
        self.app.activeProduct = self.app.add_owned_document("scratch", "echoes", "tok").design
        status, _h, res = self.request("POST", "/api/generate", {"model_id": "gizmo", "force": True})
        self.assertEqual(status, 400)
        # The palette queues jobs directly; the job itself refuses too.
        self.app.activeProduct = doc.design
        for payload, code in (({"model_id": "gizmo", "force": True}, 400), ({"model_id": "gizmo"}, 409)):
            job = self.server.wait(self.server.enqueue("generate", payload), 10)
            self.assertEqual((job["status"], job["status_code"]), ("error", code), job)
        self.assertEqual(len(getattr(sys.modules.get("gizmo_model"), "BUILT", [])), 0)
        self.assertEqual(self.server.pending(), 0)

    def test_generate_works_after_creating_a_driver_document(self):
        user = self.app.add_plain_document("UserDesign")
        user.activate()
        status, _h, _job = self.request("POST", "/api/generate", {"model_id": "gizmo"})
        self.assertEqual(status, 409)
        _s, _h, job = self.request("POST", "/api/documents", {"action": "ensure", "token": "t1", "name": "scratch"})
        self.assertTrue(job["result"]["created"], job)
        status, _h, job = self.request("POST", "/api/generate", {"model_id": "gizmo", "size": 3})
        self.assertEqual((status, job["status"]), (200, "done"), job)
        self.assertEqual(self.module().BUILT[-1]["size"], 3)
        self.assertEqual(user.design.rootComponent.attributes.count, 0)   # the user's document is untouched

    def test_a_family_that_declares_generate_unsupported_fails_loudly(self):
        path = os.path.join(self.families_root, "gizmo_family", "02_models", "gizmo_model.py")
        with open(path, "w") as fh:
            fh.write("GENERATE_UNSUPPORTED = 'run `echoes verify gizmo` instead.'\nBUILT = []\n\n\n"
                     "def get_model_schema():\n    return {'model_name': 'Gizmo', 'components': []}\n\n\n"
                     "class GizmoModel(object):\n    def build_artifact(self, params):\n        BUILT.append(1)\n")
        self.app.activeProduct = self.app.add_owned_document("scratch", "echoes", "tok").design
        status, _h, job = self.request("POST", "/api/generate", {"model_id": "gizmo"})
        self.assertEqual((status, job["status"]), (501, "error"), job)
        self.assertIn("generate is not available for gizmo", job["error"])
        self.assertIn("echoes verify gizmo", job["error"])
        self.assertIn("Nothing was built", job["error"])
        self.assertEqual(self.module().BUILT, [])
        # the palette path queues the job directly and gets the same answer
        job = self.server.wait(self.server.enqueue("generate", {"model_id": "gizmo"}), 10)
        self.assertEqual((job["status"], job["status_code"]), ("error", 501), job)
        # the schema is still served, so the palette can show the family
        self.assertEqual(self.request("GET", "/api/schema/gizmo")[0], 200)

    def test_the_icefinder_model_declares_generate_unsupported_and_names_the_way_out(self):
        path = os.path.join(harness.REPO, "families", "icefinder", "02_models", "icefinder_v0_model.py")
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        self.assertRegex(src, r"(?m)^GENERATE_UNSUPPORTED = \(")
        self.assertIn("echoes verify icefinder", src)
        self.assertNotRegex(src, r"class \w+\((base_model\.)?BaseModel\)")   # else the reason would be a lie

    def test_generate_without_a_design_is_409(self):
        _s, _h, job = self.request("POST", "/api/generate", {"model_id": "gizmo"})
        self.assertEqual(job["status"], "error")

    def test_reload_order_follows_imports(self):
        fams = self.server.families
        entry = fams.find("gizmo")
        fams.load_model("gizmo")
        order = fams._reload_modules(entry)
        self.assertLess(order.index("gizmo"), order.index("gizmo_model"))
        self.assertLess(order.index("base_model"), order.index("gizmo_model"))


class ClearGuardTests(ServerCase):
    def setUp(self):
        super().setUp()
        import base_model
        calls = []
        orig = base_model.BaseModel.clear_all
        base_model.BaseModel.clear_all = lambda self: calls.append(1) or True
        self.addCleanup(setattr, base_model.BaseModel, "clear_all", orig)
        orig_init = base_model.BaseModel.__init__
        base_model.BaseModel.__init__ = lambda self, root: None
        self.addCleanup(setattr, base_model.BaseModel, "__init__", orig_init)
        self.calls = calls

    def test_refuses_a_document_the_driver_did_not_create(self):
        doc = self.app.add_plain_document("UserDesign")
        self.app.activeProduct = doc.design
        status, _h, body = self.request("POST", "/api/clear", {})
        self.assertEqual(status, 409)
        self.assertIn("not created by the driver", body["error"])
        self.assertEqual(self.calls, [])

    def test_there_is_no_override_for_an_unowned_document(self):
        doc = self.app.add_plain_document("UserDesign")
        self.app.activeProduct = doc.design
        for body in ({"force": True}, {"force": False}, {"force": "yes", "model_id": "gizmo"}):
            status, _h, res = self.request("POST", "/api/clear", body)
            self.assertEqual(status, 400, body)
            self.assertIn("'force' is not supported", res["error"])
        # The palette queues jobs directly; the job itself refuses too.
        for payload, code in (({"force": True}, 400), ({}, 409), ({"model_id": "gizmo"}, 409)):
            job = self.server.wait(self.server.enqueue("clear", payload), 10)
            self.assertEqual((job["status"], job["status_code"]), ("error", code), job)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.server.pending(), 0)

    def test_force_is_refused_even_in_a_driver_owned_document(self):
        doc = self.app.add_owned_document("scratch", "echoes", "tok")
        self.app.activeProduct = doc.design
        status, _h, res = self.request("POST", "/api/clear", {"force": True})
        self.assertEqual(status, 400)
        self.assertEqual(self.calls, [])

    def test_clear_works_after_creating_a_driver_document(self):
        self.app.add_plain_document("UserDesign").activate()
        self.assertEqual(self.request("POST", "/api/clear", {})[0], 409)
        _s, _h, job = self.request("POST", "/api/documents", {"action": "ensure", "token": "t1", "name": "scratch"})
        self.assertTrue(job["result"]["created"], job)
        status, _h, body = self.request("POST", "/api/clear", {})
        self.assertEqual((status, body["status"]), (200, "done"), body)
        self.assertEqual(self.calls, [1])

    def test_refuses_a_document_another_addin_marked_owner(self):
        doc = self.app.add_foreign_owner_document("UserDesign")
        self.app.activeProduct = doc.design
        status, _h, body = self.request("POST", "/api/clear", {})
        self.assertEqual(status, 409)
        self.assertIn("not created by the driver", body["error"])
        self.assertEqual(self.calls, [])

    def test_clears_a_driver_owned_document(self):
        doc = self.app.add_owned_document("scratch", "echoes", "tok")
        self.app.activeProduct = doc.design
        status, _h, body = self.request("POST", "/api/clear", {})
        self.assertEqual((status, body["status"]), (200, "done"))
        self.assertEqual(self.calls, [1])

    def test_a_saved_document_with_owner_attrs_is_never_cleared_or_built_into(self):
        doc = self.app.add_owned_document("MySavedDesign", "echoes", "tok")
        doc.save_as_user()
        doc.activate()
        self.app.activeProduct = doc.design
        status, _h, body = self.request("POST", "/api/clear", {})
        self.assertEqual(status, 409, body)
        self.assertIn("saved", body["error"])
        status, _h, body = self.request("POST", "/api/generate", {"model_id": "gizmo"})
        self.assertEqual(status, 409, body)
        self.assertIn("saved", body["error"])
        self.assertEqual(self.calls, [])
        self.assertEqual(len(getattr(sys.modules.get("gizmo_model"), "BUILT", [])), 0)


class DocumentsAndFocusRouteTests(ServerCase):
    def test_documents_list_and_ensure_and_close(self):
        self.app.add_plain_document("UserDesign")
        _s, _h, job = self.request("GET", "/api/documents")
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"]["group"], "echoes")
        self.assertEqual(len(job["result"]["documents"]), 1)
        _s, _h, job = self.request("POST", "/api/documents", {"action": "ensure", "token": "t1", "name": "scratch"})
        self.assertTrue(job["result"]["created"])
        _s, _h, job = self.request("POST", "/api/documents", {"action": "close", "token": "t1"})
        self.assertTrue(job["result"]["closed"])
        self.assertEqual(self.app.documents.count, 1)

    def test_documents_validation(self):
        self.assertEqual(self.request("POST", "/api/documents", {"action": "explode"})[0], 400)
        _s, _h, job = self.request("POST", "/api/documents", {"action": "ensure", "name": "x"})
        self.assertEqual(job["status"], "error")
        self.assertIn("'token' field required", job["error"])

    def test_focus_request_validation(self):
        for body, words in (({}, "needs 'area'"), ({"area": ""}, "'area' must be"),
                            ({"ghost": 0.9}, "'ghost' must be"), ({"overlay": "s"}, "'on' must be"),
                            ({"component": "c", "area": "a"}, "cannot be combined")):
            status, _h, res = self.request("POST", "/api/focus", body)
            self.assertEqual(status, 400, body)
            self.assertIn(words, res["error"])
        self.assertEqual(srv.focus_request_payload({}, "GET"), ({"action": "get"}, None))
        p, err = srv.focus_request_payload({"component": " lid ", "ghost": 0.3}, "POST")
        self.assertEqual(p, {"action": "set", "component": "lid", "ghost": 0.3})

    def test_documents_never_activate_or_close_a_foreign_document(self):
        """A user's document carrying `echoes/owner == <token>` (no driver mark, or a mark
        naming another group) is not driver-owned: ensure makes a new document instead of
        activating it, and close refuses with 409."""
        import document_ops
        for mark in (None, "SOMEONE_ELSE"):
            foreign = self.app.add_foreign_owner_document("User-%s" % mark, group="echoes", value="t-%s" % mark)
            if mark:
                foreign.design.rootComponent.attributes.add(document_ops.DRIVER_GROUP,
                                                            document_ops.DRIVER_MARK, mark)
            token = "t-%s" % mark
            status, _h, job = self.request("POST", "/api/documents", {"action": "close", "token": token})
            self.assertEqual((status, job["status"]), (409, "error"), job)
            self.assertIn("nothing was closed", job["error"])
            self.assertFalse(foreign.closed)
            before = self.app.documents.count
            status, _h, job = self.request("POST", "/api/documents",
                                           {"action": "ensure", "token": token, "name": "scratch"})
            self.assertEqual(status, 200, job)
            self.assertTrue(job["result"]["created"], job)
            self.assertEqual(self.app.documents.count, before + 1)
            self.assertNotIn(foreign.name, self.app.activated)
            self.assertFalse(foreign.closed)
            # close now closes the driver's own document, never the user's twin
            status, _h, job = self.request("POST", "/api/documents", {"action": "close", "token": token})
            self.assertEqual(status, 200, job)
            self.assertFalse(foreign.closed)
            self.assertEqual(self.app.documents.count, before)

    def test_ensure_fails_loudly_when_activation_fails(self):
        user = self.app.add_plain_document("UserDesign")
        owned = self.app.add_owned_document("scratch", "echoes", "t1")
        user.activate()
        for attr in ("activate_ok", "activate_lies"):
            setattr(owned, attr, attr == "activate_lies")
            status, _h, job = self.request("POST", "/api/documents",
                                           {"action": "ensure", "token": "t1", "name": "scratch"})
            self.assertEqual((status, job["status"]), (409, "error"), (attr, job))
            self.assertIs(self.app.activeDocument, user)
            owned.activate_ok, owned.activate_lies = True, False
        # a payload's ensure_scratch raises as well, so nothing after it runs
        owned2 = self.app.add_owned_document("s2", "echoes", "scratch-s2")
        owned2.activate_ok = False
        _s, _h, job = self.exec_code("driver.ensure_scratch('s2')\nprint('BUILT')")
        self.assertEqual(job["status"], "error")
        self.assertNotIn("BUILT", job["stdout"])
        self.assertIn("did not activate", job["error"])

    def test_scratch_design_is_the_proven_active_design(self):
        user = self.app.add_plain_document("UserDesign")
        info = self.server.ensure_scratch("mine")
        self.assertIs(self.server.scratch_design(info), self.app.activeDocument.design)
        user.activate()
        import document_ops
        with self.assertRaises(document_ops.DocumentOwnershipError):
            self.server.scratch_design(info)
        with self.assertRaises(document_ops.DocumentOwnershipError):
            self.server.scratch_design()

    def focus_world(self, owned, declare=False):
        import threading
        import document_ops
        from test_focus_ops import FakeWorld, install_fake_adsk as install_focus_adsk
        world = FakeWorld(declare=declare)
        install_focus_adsk(self, world.app)
        world.app.fireCustomEvent = lambda ev, data="": threading.Thread(
            target=self.server.process_next_job, daemon=True).start()
        if owned == "owned":
            world.root.attributes.add("echoes", document_ops.OWNER_ATTR, "tok")
            world.root.attributes.add(document_ops.DRIVER_GROUP, document_ops.DRIVER_MARK, "echoes")
        elif owned == "owner_only":
            world.root.attributes.add("echoes", document_ops.OWNER_ATTR, "tok")
        elif owned == "wrong_mark":
            world.root.attributes.add("echoes", document_ops.OWNER_ATTR, "tok")
            world.root.attributes.add(document_ops.DRIVER_GROUP, document_ops.DRIVER_MARK, "OTHER")
        self.server.app = world.app
        return world

    def snapshot(self, world):
        bodies = list(world.bodies.values()) + [world.stray]
        return ([(b.opacity, b.isLightBulbOn) for b in bodies],
                [(o.component.name, o.isLightBulbOn) for o in world.root.occurrences.items],
                sorted((a.groupName, a.name, a.value) for a in world.root.attributes._items))

    def test_focus_state_can_be_read_on_any_document(self):
        for owned in ("plain", "owner_only", "owned"):
            world = self.focus_world(owned)
            status, _h, res = self.request("GET", "/api/focus")
            self.assertEqual(status, 200, res)
            self.assertTrue(res["ok"])
            self.assertEqual(res["areas"], [])

    def test_every_focus_write_is_refused_on_a_document_the_driver_does_not_own(self):
        bodies = ({"area": "off"}, {"area": "lid_seam"}, {"ghost": 0.3}, {"component": "off"},
                  {"component": "lid"}, {"overlay": "study", "on": True})
        for owned in ("plain", "owner_only", "wrong_mark"):
            for declare in (False, True):
                world = self.focus_world(owned, declare=declare)
                for b in world.bodies.values():
                    b.opacity = 0.4                             # the user's own view settings
                before = self.snapshot(world)
                n_occ = world.root.occurrences.count
                for body in bodies:
                    status, _h, res = self.request("POST", "/api/focus", body)
                    self.assertEqual(status, 409, (owned, declare, body, res))
                    self.assertFalse(res["ok"])
                    self.assertIn("not created by the driver", res["error"])
                    # the palette path queues the job directly: the job itself refuses
                    payload, err = srv.focus_request_payload(body, "POST")
                    self.assertIsNone(err)
                    job = self.server.wait(self.server.enqueue("focus", payload, reply="job_result"), 10)
                    self.assertEqual((job["status"], job["status_code"]), ("error", 409), job)
                self.assertEqual(self.snapshot(world), before, (owned, declare))
                self.assertEqual(world.root.occurrences.count, n_occ)
                self.assertEqual(world.focus_comps(), [])

    def test_focus_off_runs_on_a_driver_owned_document(self):
        world = self.focus_world("owned")
        for b in world.bodies.values():
            b.opacity = 0.4
        status, _h, res = self.request("POST", "/api/focus", {"area": "off"})
        self.assertEqual(status, 200, res)
        self.assertTrue(res["ok"])
        self.assertEqual([b.opacity for b in world.bodies.values()], [1.0] * len(world.bodies))

    def switching_world(self, switch_after):
        """An owned world whose app reports the owned design for the first `switch_after` reads of
        activeProduct and a FOREIGN (user) design after that: the active document switches between
        the ownership check and the write."""
        from test_focus_ops import App, FakeWorld
        world = self.focus_world("owned", declare=True)
        foreign = FakeWorld(declare=True)
        for b in list(foreign.bodies.values()) + [foreign.stray]:
            b.opacity = 0.4                                     # the user's own view settings

        class SwitchingApp(App):
            def __init__(self):
                self.reads = 0
                App.__init__(self, world.design)

            @property
            def activeProduct(self):
                self.reads += 1
                return world.design if self.reads <= switch_after else foreign.design

            @activeProduct.setter
            def activeProduct(self, _value):
                pass

        app = SwitchingApp()
        app.fireCustomEvent = world.app.fireCustomEvent
        self.server.app = app
        return world, foreign, app

    def test_focus_write_refuses_when_the_active_document_switches_after_the_check(self):
        for body in ({"area": "off"}, {"area": "lid_corner"}, {"ghost": 0.3}):
            world, foreign, _app = self.switching_world(switch_after=1)
            before_owned, before_foreign = self.snapshot(world), self.snapshot(foreign)
            status, _h, res = self.request("POST", "/api/focus", body)
            self.assertEqual(status, 409, (body, res))
            self.assertIn("active document changed", res["error"])
            self.assertEqual(self.snapshot(foreign), before_foreign, body)
            self.assertEqual(self.snapshot(world), before_owned, body)
            self.assertEqual(foreign.focus_comps(), [])

    def test_focus_write_goes_to_the_checked_design_never_a_later_active_product(self):
        # the switch happens only after every read the server makes: the writes must still land on
        # the checked design, and the foreign design must stay untouched.
        world, foreign, app = self.switching_world(switch_after=2)
        before_foreign = self.snapshot(foreign)
        status, _h, res = self.request("POST", "/api/focus", {"area": "lid_corner"})
        self.assertEqual(status, 200, res)
        self.assertTrue(res["ok"], res)
        self.assertEqual(world.stored("focus_active"), "lid_corner")
        self.assertNotEqual(world.focus_comps(), [])            # the area's review component was built here
        self.assertEqual(self.snapshot(foreign), before_foreign)
        self.assertEqual(foreign.focus_comps(), [])
        self.assertEqual(app.reads, 2)

    def test_focus_write_without_a_design_is_409(self):
        world = self.focus_world("owned")
        world.app.activeProduct = None
        status, _h, res = self.request("POST", "/api/focus", {"area": "off"})
        self.assertEqual(status, 409, res)


class RenderTests(ServerCase):
    def test_render_dir_is_data_and_png_path_is_ours(self):
        saved = []

        class Viewport:
            def saveAsImageFile(self, path, w, h):
                saved.append(path)
                open(path, "wb").close()
                return True
        self.app.activeViewport = Viewport()
        weird = os.path.join(self.tmp, "a b", "it's \"x\"") if os.name != "nt" else os.path.join(self.tmp, "a b", "it's")
        status, _h, job = self.request("POST", "/api/export_render", {"render_dir": weird})
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(os.path.dirname(job["result"]["path"]), weird)
        self.assertTrue(os.path.isfile(saved[0]))

    def test_no_viewport_is_an_error(self):
        status, _h, job = self.request("POST", "/api/export_render", {})
        self.assertEqual(status, 409)


# ---------------------------------------------------------------- developer reload route
class ReloadRouteTests(ServerCase):
    """POST /api/reload: same Host + token checks, gated like exec, refused while busy,
    answered BEFORE the add-in's reload hook is woken."""

    def setUp(self):
        super().setUp()
        self.fired = []
        self.server.on_reload_request = lambda: self.fired.append(time.time())

    def test_needs_token_and_host(self):
        self.assertEqual(self.request("POST", "/api/reload", {}, token=False)[0], 401)
        self.assertEqual(self.request("POST", "/api/reload", {}, host="evil.example:%d" % self.port)[0], 403)
        self.assertEqual(self.request("GET", "/api/reload", token="wrong")[0], 401)
        self.assertEqual(self.fired, [])

    def test_answers_before_the_reload_is_fired(self):
        import threading
        release = threading.Event()
        answered = []

        def hook():                              # blocks until the test has its answer
            self.fired.append(time.time())
            release.wait(10)
        self.server.on_reload_request = hook
        t0 = time.time()
        status, _h, body = self.request("POST", "/api/reload", {})
        answered.append(time.time())
        release.set()
        self.assertEqual(status, 200, body)
        self.assertTrue(body["reloading"])
        self.assertEqual(body["start_id"], self.server.start_id)
        self.assertLess(answered[0] - t0, 5)     # not held back by the blocked hook
        deadline = time.time() + 5
        while not self.fired and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(len(self.fired), 1)
        self.assertEqual(self.server.reload_state["status"], "requested")
        # a second request while the first is pending is refused, nothing fired again
        status, _h, body = self.request("POST", "/api/reload", {})
        self.assertEqual(status, 409, body)
        self.assertIn("already requested", body["error"])
        self.assertEqual(len(self.fired), 1)

    def test_refused_while_a_job_waits(self):
        self.app.server = None                   # nothing processes the queue: the job stays queued
        job_id = self.server.enqueue("schema", {"model_id": "gizmo"})
        status, _h, body = self.request("POST", "/api/reload", {})
        self.assertEqual(status, 409, body)
        self.assertIn("1 job(s) running or queued", body["error"])
        self.assertIn("Nothing was changed", body["error"])
        self.assertEqual(self.fired, [])
        self.assertIsNone(self.server.reload_state)
        self.assertEqual(self.server.get_job(job_id)["status"], "queued")

    def test_no_hook_is_501(self):
        self.server.on_reload_request = None
        status, _h, body = self.request("POST", "/api/reload", {})
        self.assertEqual(status, 501, body)
        self.assertIn("Utilities > Add-Ins", body["error"])

    def test_a_failing_wake_up_is_recorded(self):
        def hook():
            raise RuntimeError("no main thread")
        self.server.on_reload_request = hook
        self.assertEqual(self.request("POST", "/api/reload", {})[0], 200)
        deadline = time.time() + 5
        while (self.server.reload_state or {}).get("status") != "failed" and time.time() < deadline:
            time.sleep(0.01)
        _s, _h, body = self.request("GET", "/api/reload")
        self.assertEqual(body["reload_state"]["status"], "failed")
        self.assertIn("no main thread", body["reload_state"]["error"])

    def test_start_id_is_in_server_json_and_get_reload_not_in_health(self):
        with open(os.path.join(self.state, "server.json")) as fh:
            info = json.load(fh)
        self.assertEqual(info["start_id"], self.server.start_id)
        self.assertRegex(self.server.start_id, r"^[0-9a-f]{12}$")
        _s, _h, body = self.request("GET", "/api/reload")
        self.assertEqual((body["start_id"], body["reload_info"]), (self.server.start_id, None))
        _s, _h, health = self.request("GET", "/api/health", token=False)
        self.assertNotIn("start_id", health)
        other = srv.DriverServer(self.app, config={"allow_exec": True}, state_dir=os.path.join(self.tmp, "s2"))
        other.start(port=0)
        self.addCleanup(other.stop)
        self.assertNotEqual(other.start_id, self.server.start_id)


class ReloadDisabledTests(ServerCase):
    config_extra = {"allow_exec": False}

    def test_reload_is_gated_like_exec(self):
        fired = []
        self.server.on_reload_request = lambda: fired.append(1)
        status, _h, body = self.request("POST", "/api/reload", {})
        self.assertEqual(status, 403, body)
        self.assertIn("reload is disabled", body["error"])
        self.assertIn("allow_exec", body["error"])
        self.assertEqual(fired, [])
        self.assertEqual(self.request("GET", "/api/reload")[0], 200)    # reading the state is not gated


# ---------------------------------------------------------------- what the panel can build
class GenerateUnsupportedListingTests(ServerCase):
    def write_unsupported(self, text="GENERATE_UNSUPPORTED = 'run `echoes verify gizmo` instead.'\n"):
        path = os.path.join(self.families_root, "gizmo_family", "02_models", "gizmo_model.py")
        with open(path, "a") as fh:
            fh.write("\n" + text)
        st = os.stat(path)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))   # a new stamp for the cache
        return path

    def test_api_models_marks_a_model_generate_cannot_build(self):
        self.write_unsupported()
        _s, _h, body = self.request("GET", "/api/models")
        self.assertEqual(body["models"], [{"id": "gizmo", "family": "gizmo_family", "source": "builtin",
                                           "generate": False,
                                           "generate_hint": "run `echoes verify gizmo` instead.",
                                           "generate_command": "echoes verify gizmo"}])
        # a direct generate still refuses, with the same reason
        self.app.activeProduct = self.app.add_owned_document("scratch", "echoes", "tok").design
        status, _h, job = self.request("POST", "/api/generate", {"model_id": "gizmo"})
        self.assertEqual(status, 501, job)
        self.assertIn("echoes verify gizmo", job["error"])

    def test_the_flag_must_be_a_string_literal(self):
        self.write_unsupported("GENERATE_UNSUPPORTED = 'a' + 'b'\n")
        status, _h, body = self.request("GET", "/api/models")
        self.assertEqual(status, 500, body)
        self.assertIn("plain string literal", body["error"])

    def test_the_real_icefinder_model_is_marked(self):
        import echoes_families
        path = os.path.join(harness.REPO, "families", "icefinder", "02_models", "icefinder_v0_model.py")
        self.assertIn("echoes verify icefinder", echoes_families.generate_unsupported(path))
        hello = os.path.join(harness.REPO, "families", "hello_box", "02_models", "hello_box_model.py")
        self.assertIsNone(echoes_families.generate_unsupported(hello))


if __name__ == "__main__":
    unittest.main()
