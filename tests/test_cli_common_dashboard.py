"""Coverage for the thin layers: state/config helpers, the RPC client, the dashboard and CLI plumbing."""
import base64
import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest import mock

from devqueue import cli, common, dashboard, outside


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class CommonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_state_directory_precedence(self):
        with mock.patch.dict(os.environ, {"DEVQUEUE_STATE_DIR": str(self.root / "env"), "XDG_STATE_HOME": str(self.root / "xdg")}):
            self.assertEqual(common.state_directory(str(self.root / "arg")), (self.root / "arg").resolve())
            self.assertEqual(common.state_directory(), (self.root / "env").resolve())
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "xdg")}, clear=True):
            self.assertEqual(common.state_directory(), (self.root / "xdg/devqueue").resolve())

    def test_load_config(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root)}):
            self.assertEqual(common.load_config(), {})
            (self.root / "devqueue").mkdir()
            (self.root / "devqueue/config.json").write_text('{"default_timeout_seconds": 5}')
            self.assertEqual(common.load_config(), {"default_timeout_seconds": 5})
            (self.root / "devqueue/config.json").write_text("[1]")
            with self.assertRaises(ValueError):
                common.load_config()

    def test_human_bytes(self):
        self.assertEqual(common.human_bytes(None), "—")
        self.assertEqual(common.human_bytes(512 * 1024), "512 KiB")
        self.assertEqual(common.human_bytes(3 * 1024 ** 2), "3.0 MiB")
        self.assertEqual(common.human_bytes(5 * 1024 ** 3), "5.0 GiB")
        self.assertEqual(common.human_bytes(2 * 1024 ** 4), "2.0 TiB")

    def serve_once(self, reply: bytes):
        path = self.root / "queue.sock"
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(path))
        server.listen(1)
        self.addCleanup(server.close)
        seen = []

        def handle():
            connection, _ = server.accept()
            with connection:
                seen.append(connection.makefile("rb").readline())
                connection.sendall(reply)
        thread = threading.Thread(target=handle, daemon=True)
        thread.start()
        return seen, thread

    def test_rpc_round_trip_and_error_paths(self):
        seen, thread = self.serve_once(b'{"ok": true, "result": {"x": 1}}\n')
        self.assertEqual(common.rpc(self.root, {"action": "status"}), {"x": 1})
        thread.join(5)
        self.assertEqual(json.loads(seen[0]), {"action": "status"})
        for reply, message in ((b'{"ok": false, "error": "nope"}\n', "nope"), (b"no newline", "Invalid response")):
            with self.subTest(reply):
                (self.root / "queue.sock").unlink()
                _, thread = self.serve_once(reply)
                with self.assertRaisesRegex(RuntimeError, message):
                    common.rpc(self.root, {"action": "status"})
                thread.join(5)

    def test_rpc_rejects_oversized_requests_long_paths_and_missing_daemon(self):
        with self.assertRaises(ValueError):
            common.rpc(self.root, {"x": "a" * (common.MAX_MESSAGE + 1)})
        with self.assertRaises(ValueError):
            common.rpc(self.root / ("d" * 120), {"action": "status"})
        with self.assertRaisesRegex(RuntimeError, "not running"):
            common.rpc(self.root, {"action": "status"})


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.port = free_port()
        self.servers = []
        real = dashboard.ThreadingHTTPServer

        def capture(*args, **kwargs):
            server = real(*args, **kwargs)
            self.servers.append(server)
            return server
        out = io.StringIO()
        self.rpc = mock.Mock(return_value={"jobs": []})

        def run():
            with contextlib.redirect_stdout(out), \
                    mock.patch.object(dashboard, "ThreadingHTTPServer", capture), \
                    mock.patch.object(dashboard, "rpc", self.rpc):
                dashboard.serve_dashboard(Path(self.tmp.name), self.port)
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        for _ in range(100):
            if self.servers and out.getvalue():
                break
            threading.Event().wait(0.05)
        self.addCleanup(self.stop)
        self.token = out.getvalue().strip().rsplit("#", 1)[1]

    def stop(self):
        for server in self.servers:
            server.shutdown()
        self.thread.join(5)

    def get(self, path, host=None, token=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if token:
            headers["X-DevQueue-Token"] = token
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()

    def test_static_assets_have_hardening_headers(self):
        status, headers, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"<", body)
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.get("/dashboard.css")[0], 200)
        self.assertEqual(self.get("/dashboard.js")[0], 200)

    def test_status_needs_the_token_and_a_loopback_host(self):
        self.assertEqual(self.get("/api/status")[0], 401)
        self.assertEqual(self.get("/api/status", token="wrong")[0], 401)
        status, _, body = self.get("/api/status", token=self.token)
        self.assertEqual((status, json.loads(body)), (200, {"jobs": []}))
        self.assertEqual(self.get("/", host="evil.example")[0], 403)
        self.assertEqual(self.get("/missing")[0], 404)

    def test_daemon_errors_become_503_with_the_message(self):
        self.rpc.side_effect = RuntimeError("daemon down")
        status, _, body = self.get("/api/status", token=self.token)
        self.assertEqual((status, json.loads(body)), (503, {"error": "daemon down"}))

    def test_invalid_port_is_rejected(self):
        with self.assertRaises(ValueError):
            dashboard.serve_dashboard(Path(self.tmp.name), 80)


class CliPlumbingTests(unittest.TestCase):
    STATUS = {
        "version": "9.9", "waiting_reason": "RAM", "error": None,
        "policy": {"backend": "systemd", "enforcement": True, "quota_verified": False,
                   "actual_cpu_percent": {"heavy": 70, "common": 30}},
        "memory": {"available": 4 * 1024 ** 3, "heavy_cap": 2 * 1024 ** 3, "common_cap": 1024 ** 3, "reserve": 1024 ** 2},
        "jobs": [{"id": "a" * 32, "state": "queued", "session": "s", "command": ["echo", "hi there"]}],
    }

    def capture(self, function, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = function(*args)
        return result, out.getvalue()

    def test_command_requires_something_after_the_separator(self):
        self.assertEqual(cli._command(["--", "echo"]), ["echo"])
        with self.assertRaises(ValueError):
            cli._command(["--"])

    def test_print_status_enforced_and_test_backends(self):
        _, text = self.capture(cli._print_status, self.STATUS)
        for expected in ("DevQueue 9.9", "heavy 70% | common 30%", "unverified", "WAITING: RAM", "'hi there'"):
            self.assertIn(expected, text)
        plain = json.loads(json.dumps(self.STATUS))
        plain["policy"] = {"backend": "plain-test", "heavy_cpu_percent": 70, "common_cpu_percent": 30}
        plain.update(jobs=[], error="boom", waiting_reason=None)
        _, text = self.capture(cli._print_status, plain)
        self.assertIn("not enforced", text)
        self.assertIn("BLOCKED: boom", text)
        self.assertIn("No jobs yet.", text)

    def log_reply(self, state, data=b"", exit_code=0, error=None):
        return {"state": state, "offset": len(data), "exit_code": exit_code, "error": error,
                "data_base64": base64.b64encode(data).decode()}

    def test_follow_streams_output_and_returns_the_exit_code(self):
        replies = [self.log_reply("running", b"hello\n"), self.log_reply("succeeded", b"", 7)]
        stdout = mock.Mock(buffer=io.BytesIO())
        with mock.patch.object(cli, "rpc", side_effect=replies), mock.patch.object(cli.time, "sleep"), \
                mock.patch.object(cli.sys, "stdout", stdout), mock.patch.object(cli.sys, "stderr", io.StringIO()):
            self.assertEqual(cli._follow(Path("/s"), "id"), 7)
        self.assertEqual(stdout.buffer.getvalue(), b"hello\n")

    def test_follow_maps_cancelled_and_blocked_states(self):
        for reply, expected in ((self.log_reply("cancelled", exit_code=None), 130),
                                (self.log_reply("failed", exit_code=None, error="x"), 125),
                                (self.log_reply("blocked", error="stuck"), 125)):
            with self.subTest(reply["state"]), mock.patch.object(cli, "rpc", return_value=reply), \
                    mock.patch.object(cli.time, "sleep"), mock.patch.object(cli.sys, "stderr", io.StringIO()), \
                    mock.patch.object(cli.sys, "stdout", io.StringIO()):
                self.assertEqual(cli._follow(Path("/s"), "id"), expected)

    def test_follow_without_wait_returns_when_no_new_data(self):
        with mock.patch.object(cli, "rpc", return_value=self.log_reply("running")), mock.patch.object(cli.sys, "stdout", io.StringIO()):
            self.assertEqual(cli._follow(Path("/s"), "id", wait=False), 0)

    def test_run_submits_with_session_memory_and_timeout(self):
        args = mock.Mock(command=["--", "echo", "x"], session="mine", memory=123, timeout=9.0, detach=False)
        calls = []

        def fake_rpc(state, request):
            calls.append(request)
            return {"id": "j", "session": "mine"}
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.object(cli, "rpc", fake_rpc), \
                mock.patch.object(cli, "_follow", return_value=3) as follow, mock.patch.object(cli.sys, "stderr", io.StringIO()):
            os.environ.pop("DEVQUEUE_JOB_ID", None)
            self.assertEqual(cli._run(Path("/s"), args), 3)
        request = calls[0]
        self.assertEqual((request["session"], request["command"], request["memory_bytes"], request["timeout"]),
                         ("mine", ["echo", "x"], 123, 9.0))
        follow.assert_called_once()
        args.detach = True
        with mock.patch.object(cli, "rpc", fake_rpc), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DEVQUEUE_JOB_ID", None)
            _, text = self.capture(cli._run, Path("/s"), args)
        self.assertEqual(text.strip(), "j")

    def test_run_inside_an_inactive_grant_is_refused(self):
        args = mock.Mock(command=["echo"], detach=False)
        with mock.patch.dict(os.environ, {"DEVQUEUE_JOB_ID": "x"}), \
                mock.patch.object(cli, "rpc", return_value={"state": "succeeded", "unit": "u"}):
            with self.assertRaisesRegex(RuntimeError, "no longer active"):
                cli._run(Path("/s"), args)

    def test_main_dispatches_light_commands(self):
        with mock.patch.object(cli, "diagnose", return_value={"ready": True, "checks": []}):
            self.assertEqual(self.capture(cli.main, ["doctor"])[0], 0)
        with mock.patch.object(cli, "diagnose", return_value={"ready": False, "checks": []}):
            self.assertEqual(self.capture(cli.main, ["doctor"])[0], 2)
        with mock.patch.object(cli, "rpc", return_value=self.STATUS):
            result, text = self.capture(cli.main, ["status", "--json"])
            self.assertEqual((result, json.loads(text)["version"]), (0, "9.9"))
            with mock.patch.object(outside, "sample", return_value={"outside_cpu_percent": 0, "inside_cpu_percent": 0,
                                                                    "threshold": 30, "groups": []}):
                result, text = self.capture(cli.main, ["status", "--outside"])
            self.assertIn("nothing above the CPU threshold", text)
        with mock.patch("devqueue.agent_hook.main", return_value=0) as hook:
            self.assertEqual(cli.main(["agent-hook"]), 0)
        hook.assert_called_once()


class OutsideReportTests(unittest.TestCase):
    DATA = {"outside_cpu_percent": 120.0, "inside_cpu_percent": 5.0, "threshold": 30.0,
            "groups": [{"name": "python3", "cpu_percent": 120.0, "processes": 4, "rss_bytes": 2 ** 30,
                        "example": "python3 -m unittest", "cgroup": "init.scope"}]}

    def test_report_text_json_and_exit_codes(self):
        with mock.patch.object(outside, "sample", return_value=self.DATA):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(outside.report(0, 30, False), 3)
            self.assertIn("python3 x4", out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                outside.report(0, 30, True)
            self.assertEqual(json.loads(out.getvalue())["groups"][0]["name"], "python3")
        quiet = dict(self.DATA, groups=[])
        with mock.patch.object(outside, "sample", return_value=quiet), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(outside.report(0, 30, False), 0)

    def test_real_snapshot_sees_this_process(self):
        self.assertIn(os.getpid(), outside._snapshot())


if __name__ == "__main__":
    unittest.main()
