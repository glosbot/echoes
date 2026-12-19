"""Offline tests for echoes_client (stdlib client) against the real server."""
import os
import unittest
from unittest import mock

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import harness
from harness import ServerCase

import echoes_client as ec


class ParseVerifyTests(unittest.TestCase):
    def test_finds_the_single_line(self):
        out = 'noise\nVERIFY:{"pass": true, "errors": []}\nmore\n'
        self.assertEqual(ec.parse_verify(out), {"pass": True, "errors": []})

    def test_none_when_absent_or_empty(self):
        self.assertIsNone(ec.parse_verify(""))
        self.assertIsNone(ec.parse_verify(None))
        self.assertIsNone(ec.parse_verify("VERIFY: not json at all\nthe VERIFY:{} inline"))

    def test_two_lines_are_ambiguous(self):
        with self.assertRaises(ValueError):
            ec.parse_verify('VERIFY:{"pass": true}\nVERIFY:{"pass": false}')

    def test_handles_crlf(self):
        self.assertEqual(ec.parse_verify('VERIFY:{"pass": false, "errors": ["x"]}\r\n')["errors"], ["x"])


class EndpointTests(unittest.TestCase):
    def test_not_running_without_server_json(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {ec.ENV_CONFIG_DIR: tmp}, clear=False):
            os.environ.pop(ec.ENV_URL, None)
            os.environ.pop(ec.ENV_TOKEN, None)
            with self.assertRaises(ec.DriverNotRunning) as cm:
                ec.endpoint()
            self.assertIn("server.json", str(cm.exception))

    def test_env_overrides(self):
        with mock.patch.dict(os.environ, {ec.ENV_URL: "http://127.0.0.1:9/", ec.ENV_TOKEN: "t"}):
            self.assertEqual(ec.endpoint(), {"base_url": "http://127.0.0.1:9", "token": "t"})

    def test_config_dir_and_port(self):
        with mock.patch.dict(os.environ, {ec.ENV_CONFIG_DIR: "/x/y"}):
            self.assertEqual(ec.config_dir(), "/x/y")
        with mock.patch.dict(os.environ, {ec.ENV_PORT: "12345"}):
            self.assertEqual(ec.configured_port({}), 12345)
        env = dict(os.environ)
        env.pop(ec.ENV_PORT, None)
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(ec.configured_port({}), 18195)
            self.assertEqual(ec.configured_port({"port": 20000}), 20000)


class LiveClientTests(ServerCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {ec.ENV_CONFIG_DIR: self.state})
        patcher.start()
        self.addCleanup(patcher.stop)
        for k in (ec.ENV_URL, ec.ENV_TOKEN):
            os.environ.pop(k, None)

    def test_endpoint_reads_server_json(self):
        ep = ec.endpoint()
        self.assertEqual(ep["base_url"], "http://127.0.0.1:%d" % self.port)
        self.assertEqual(ep["token"], self.server.token)

    def test_call_and_health(self):
        self.assertTrue(ec.health()["ok"])
        self.assertEqual(ec.call("GET", "/api/models")["models"][0]["id"], "gizmo")

    def test_call_raises_driver_error_with_status_and_body(self):
        with self.assertRaises(ec.DriverError) as cm:
            ec.call("GET", "/api/result/nosuchjob")
        self.assertEqual(cm.exception.status, 404)
        self.assertIn("not found", cm.exception.body["error"])

    def test_wrong_token_is_401(self):
        with mock.patch.dict(os.environ, {ec.ENV_TOKEN: "bad"}):
            with self.assertRaises(ec.DriverError) as cm:
                ec.call("GET", "/api/models")
        self.assertEqual(cm.exception.status, 401)

    def test_submit_and_wait(self):
        job_id = ec.submit_exec("print('VERIFY:{\"pass\": true, \"errors\": []}')")
        res = ec.wait_result(job_id, deadline_s=20, poll_s=0.05)
        self.assertEqual(res["status"], "done")
        self.assertTrue(ec.parse_verify(res["stdout"])["pass"])

    def test_wait_result_times_out_without_hot_looping(self):
        calls, sleeps = [], []
        with mock.patch.object(ec, "call", side_effect=lambda *a, **k: calls.append(1) or {"status": "running"}), \
                mock.patch.object(ec.time, "sleep", side_effect=lambda s: sleeps.append(s)), \
                mock.patch.object(ec.time, "monotonic", side_effect=iter([0, 0, 0.6, 1.2, 1.8, 2.4, 3.0, 99])):
            with self.assertRaises(ec.DriverTimeout):
                ec.wait_result("j", deadline_s=2, poll_s=1.0)
        self.assertEqual(len(calls), len(sleeps) + 1)           # one status check per poll
        self.assertTrue(all(s == 1.0 for s in sleeps))

    def test_not_running_when_nothing_listens(self):
        with mock.patch.dict(os.environ, {ec.ENV_URL: "http://127.0.0.1:1", ec.ENV_TOKEN: "t"}):
            with self.assertRaises(ec.DriverNotRunning):
                ec.call("GET", "/api/models", timeout=2)


if __name__ == "__main__":
    unittest.main()
