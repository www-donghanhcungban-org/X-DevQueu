import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from devqueue import cli, outside, widget
from devqueue.server import Daemon


class FakeRegistry:
    def __init__(self):
        self.values = {}

    def get(self, name):
        return self.values.get(name)

    def set(self, name, value):
        self.values[name] = value

    def delete(self, name):
        return self.values.pop(name, None) is not None


class InstallTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.source, self.dest = root / "widget_src.py", root / "dest" / "DevqWidget"
        self.source.write_text("code-v1", encoding="utf-8")
        self.registry = FakeRegistry()

    def install(self, **kwargs):
        return widget.install(self.dest, self.registry, "C:/Py/pythonw.exe", self.source, **kwargs)

    def test_install_copies_file_writes_default_config_and_registers_autostart(self):
        command = self.install()
        self.assertEqual(self.registry.get("DevqWidget"), command)
        self.assertEqual(command, f'"C:/Py/pythonw.exe" "{self.dest / "taskbar_widget.py"}"')
        self.assertEqual((self.dest / "taskbar_widget.py").read_text(encoding="utf-8"), "code-v1")
        self.assertEqual(json.loads((self.dest / "config.json").read_text(encoding="utf-8")), widget.DEFAULTS)

    def test_update_keeps_user_config_unless_reset(self):
        self.install()
        (self.dest / "config.json").write_text('{"size": 30}', encoding="utf-8")
        self.source.write_text("code-v2", encoding="utf-8")
        self.install()
        self.assertEqual((self.dest / "taskbar_widget.py").read_text(encoding="utf-8"), "code-v2")
        self.assertEqual((self.dest / "config.json").read_text(encoding="utf-8"), '{"size": 30}')
        self.install(reset_config=True)
        self.assertEqual(json.loads((self.dest / "config.json").read_text(encoding="utf-8")), widget.DEFAULTS)

    def test_installing_from_the_installed_copy_does_not_copy_onto_itself(self):
        self.install()
        installed = self.dest / "taskbar_widget.py"
        widget.install(self.dest, self.registry, "P", installed)
        self.assertEqual(installed.read_text(encoding="utf-8"), "code-v1")

    def test_default_source_is_this_module(self):
        widget.install(self.dest, self.registry, "P")
        self.assertEqual((self.dest / "taskbar_widget.py").read_text(encoding="utf-8"),
                         Path(widget.__file__).read_text(encoding="utf-8"))
        self.assertEqual((self.dest / widget.NATURE_FILE).read_text(encoding="utf-8"),
                         Path(widget.__file__).with_name(widget.NATURE_FILE).read_text(encoding="utf-8"))

    def test_scene_module_is_copied_beside_the_widget_and_updated(self):
        nature = self.source.with_name(widget.NATURE_FILE)
        nature.write_text("scenes-v1", encoding="utf-8")
        self.install()
        self.assertEqual((self.dest / widget.NATURE_FILE).read_text(encoding="utf-8"), "scenes-v1")
        nature.write_text("scenes-v2", encoding="utf-8")
        self.install()
        self.assertEqual((self.dest / widget.NATURE_FILE).read_text(encoding="utf-8"), "scenes-v2")
        widget.install(self.dest, self.registry, "P", self.dest / "taskbar_widget.py")  # cài lại từ bản đã cài
        self.assertEqual((self.dest / widget.NATURE_FILE).read_text(encoding="utf-8"), "scenes-v2")

    def test_status_reports_state(self):
        self.assertEqual(widget.status(self.dest, self.registry), {"files": False, "config": False, "autostart": None})
        command = self.install()
        self.assertEqual(widget.status(self.dest, self.registry), {"files": True, "config": True, "autostart": command})

    def test_uninstall_removes_key_and_optionally_folder(self):
        self.assertEqual(widget.uninstall(self.dest, self.registry, purge=True), (False, False))
        self.install()
        self.assertEqual(widget.uninstall(self.dest, self.registry), (True, False))
        self.assertTrue(self.dest.is_dir())
        self.install()
        self.assertEqual(widget.uninstall(self.dest, self.registry, purge=True), (True, True))
        self.assertFalse(self.dest.exists())
        self.assertIsNone(self.registry.get("DevqWidget"))

    def test_default_dest_and_pythonw(self):
        with mock.patch.dict(widget.os.environ, {"LOCALAPPDATA": "/L"}):
            self.assertEqual(widget.default_dest(), Path("/L") / "DevqWidget")
        with mock.patch.dict(widget.os.environ, {"LOCALAPPDATA": ""}):
            self.assertEqual(widget.default_dest().name, "DevqWidget")
        self.assertTrue(Path(widget.pythonw_path()).is_file())
        with mock.patch.object(Path, "is_file", return_value=True):
            self.assertTrue(widget.pythonw_path().endswith("pythonw.exe"))
        self.assertIn("taskbar_widget.py", widget.run_command(Path("D"), "P"))


class CliTests(unittest.TestCase):
    """`cli()` với mọi phần phụ thuộc Windows được thay bằng bản giả."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dest = Path(self._tmp.name) / "DevqWidget"
        self.registry = FakeRegistry()
        self.calls = []

    def run_cli(self, argv, *, stopped=False, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = widget.cli(argv, windows=True, registry=self.registry, dest=self.dest, pythonw="P",
                              stop=lambda: stopped, wait=lambda: self.calls.append("wait"),
                              launch=lambda *a: self.calls.append("launch"), **kwargs)
        return code, out.getvalue()

    def test_install_status_uninstall_flow(self):
        code, text = self.run_cli(["status"])
        self.assertEqual(code, 0)
        self.assertIn("chưa có widget", text)
        self.assertIn("Tự khởi động: tắt", text)
        code, text = self.run_cli(["install"])
        self.assertEqual((code, self.calls), (0, []))  # không có bản đang chạy, không --start: không mở
        self.assertIn("Đã cài vào", text)
        self.assertIn("có widget", self.run_cli(["status"])[1])
        code, text = self.run_cli(["uninstall", "--purge"])
        self.assertIn("đã xoá; thư mục cài: đã xoá", text)
        self.assertIn("không có; thư mục cài: giữ nguyên", self.run_cli(["uninstall"])[1])

    def test_install_restarts_a_running_widget_and_start_flag_launches(self):
        self.run_cli(["install"], stopped=True)
        self.assertEqual(self.calls, ["wait", "launch"])
        self.calls.clear()
        self.run_cli(["install", "--start", "--reset-config"])
        self.assertEqual(self.calls, ["launch"])

    def test_uninstall_waits_for_a_running_widget(self):
        self.run_cli(["uninstall"], stopped=True)
        self.assertEqual(self.calls, ["wait"])

    def test_run_loads_config_and_passes_it_to_the_runner(self):
        seen = []
        config = Path(self._tmp.name) / "c.json"
        config.write_text('{"size": 36}', encoding="utf-8")
        self.assertEqual(self.run_cli(["run", str(config)], runner=lambda c: seen.append(c) or 0)[0], 0)
        self.assertEqual(seen[0]["size"], 36)
        self.run_cli([], runner=lambda c: seen.append(c) or 0)  # không đối số = run, cấu hình mặc định cạnh module
        self.assertEqual(seen[1]["size"], widget.DEFAULTS["size"])

    def test_non_windows_forwards_or_refuses_run(self):
        forwarded = []
        code = widget.cli(["install", "--start"], windows=False, forwarder=lambda argv: forwarded.append(argv) or 7)
        self.assertEqual((code, forwarded), (7, [["install", "--start"]]))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(widget.cli(["run"], windows=False, forwarder=lambda argv: 0), 2)
        self.assertIn("devq widget install --start", err.getvalue())
        with mock.patch.object(widget.sys, "platform", "linux"):  # mặc định: nhận biết hệ điều hành
            self.assertEqual(widget.cli(["status"], forwarder=lambda argv: 9), 9)

    def test_unknown_action_is_rejected_by_argparse(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            widget.parse_args(["explode"])


class ForwardTests(unittest.TestCase):
    def test_runs_the_same_command_with_windows_python(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            return mock.Mock(stdout="\\\\wsl$\\Ubuntu\\x\\widget.py\n", returncode=3)

        code = widget.forward(["status"], which=lambda name: "/mnt/c/Py/python.exe", runner=runner)
        self.assertEqual(code, 3)
        self.assertEqual(calls[0][:2], ["wslpath", "-w"])
        self.assertEqual(calls[1], ["/mnt/c/Py/python.exe", "\\\\wsl$\\Ubuntu\\x\\widget.py", "status"])

    def test_reports_missing_python_and_failed_path_conversion(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(widget.forward(["status"], which=lambda name: None), 1)
            self.assertIn("python.exe", err.getvalue())

            def broken(argv, **kwargs):
                raise subprocess.CalledProcessError(1, argv)
            self.assertEqual(widget.forward(["status"], which=lambda name: "/p/python.exe", runner=broken), 1)
            self.assertIn("đường dẫn", err.getvalue())


class DevqCommandTests(unittest.TestCase):
    def test_devq_widget_passes_arguments_through(self):
        with mock.patch("devqueue.widget.cli", return_value=5) as widget_cli:
            self.assertEqual(cli.main(["widget", "install", "--start"]), 5)
            self.assertEqual(cli.main(["widget", "--help"]), 5)  # cờ ở đầu cũng được chuyển nguyên
        self.assertEqual([call.args[0] for call in widget_cli.call_args_list], [["install", "--start"], ["--help"]])

    def test_devq_widget_reads_process_arguments_when_none_given(self):
        with mock.patch("devqueue.widget.cli", return_value=0) as widget_cli, \
                mock.patch.object(sys, "argv", ["devq", "widget", "status"]):
            self.assertEqual(cli.main(), 0)
        widget_cli.assert_called_once_with(["status"])

    def test_widget_is_listed_in_devq_help(self):
        self.assertIn("widget", cli.parser().format_help())
        self.assertEqual(cli.parser().parse_args(["widget"]).action, "widget")


class ContractTests(unittest.TestCase):
    """Widget đọc JSON do chính devq tạo ra; đổi định dạng ở devq phải làm các test này đỏ."""

    def test_widget_reads_real_daemon_status(self):
        with tempfile.TemporaryDirectory() as state:
            daemon = Daemon(Path(state), "plain-test", {})
            self.addCleanup(daemon.lock_file.close)
            data = json.loads(json.dumps(daemon.status()))
        summary = widget.summarize(data)
        self.assertTrue(summary["ok"])
        self.assertEqual((summary["running"], summary["queued"]), (0, 0))
        self.assertIn("jobs", data)
        self.assertIn("policy", data)

    def test_widget_reads_real_outside_sample(self):
        data = json.loads(json.dumps(outside.sample(0.05, 0.0)))
        parsed = widget.summarize_outside(data)
        self.assertTrue(parsed["ok"])
        self.assertGreaterEqual(parsed["cpu"], 0.0)

    def test_widget_commands_match_cli_options(self):
        parser = cli.parser()
        args = parser.parse_args(["status", "--json"])
        self.assertTrue(args.json)
        args = parser.parse_args(["outside", "--json", "--seconds", "1", "--threshold", "10"])
        self.assertEqual((args.json, args.seconds, args.threshold), (True, 1.0, 10.0))


if __name__ == "__main__":
    unittest.main()
