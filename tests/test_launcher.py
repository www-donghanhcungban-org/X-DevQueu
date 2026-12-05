"""Launcher v2: private runtime, no checkout import from the current directory, safe shim fallback."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from devqueue import auto_cli, integration

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("devqueue_install_under_test", ROOT / "install.py")
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.prefix = Path(self.tmp.name) / "prefix"
        self.app, self.launcher = installer.install(self.prefix, ROOT)

    def run_launcher(self, cwd, *args):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        return subprocess.run([str(self.launcher), *args], cwd=cwd, env=env,
                              capture_output=True, text=True, timeout=60)

    def test_launcher_uses_private_venv_not_the_installer_interpreter(self):
        text = self.launcher.read_text()
        python = installer.runtime_python(self.app.parent)
        self.assertIn(str(python), text)
        self.assertNotIn("-m devqueue", text)
        self.assertTrue(os.access(python, os.X_OK))
        self.assertEqual((self.app.parent / "python-path").read_text().strip(), str(python))
        self.assertEqual(self.launcher.read_text().splitlines()[1], "# DevQueue managed launcher v2")

    def test_running_inside_a_source_checkout_still_uses_the_installed_app(self):
        # A directory that shadows the package must not win over the installed copy.
        shadow = Path(self.tmp.name) / "checkout"
        (shadow / "devqueue").mkdir(parents=True)
        (shadow / "devqueue/__init__.py").write_text("")
        (shadow / "devqueue/__main__.py").write_text("raise SystemExit('SHADOW IMPORTED')\n")
        result = self.run_launcher(shadow, "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("devq", result.stdout)
        self.assertNotIn("SHADOW", result.stdout + result.stderr)

    def test_reinstall_keeps_working_venv_and_replaces_a_legacy_launcher(self):
        self.launcher.write_text("#!/bin/sh\n# DevQueue managed launcher v1\nexit 0\n")
        self.assertTrue(installer.owned_launcher(self.launcher))
        before = installer.runtime_python(self.app.parent).resolve()
        installer.install(self.prefix, ROOT)
        self.assertEqual(self.launcher.read_text().splitlines()[1], "# DevQueue managed launcher v2")
        self.assertEqual(installer.runtime_python(self.app.parent).resolve(), before)

    def test_broken_venv_is_recreated(self):
        python = installer.runtime_python(self.app.parent)
        python.unlink()
        installer.install(self.prefix, ROOT)
        self.assertTrue(os.access(python, os.X_OK))

    def test_auto_cli_accepts_v1_and_v2_launchers_only(self):
        for line, ok in (("v1", True), ("v2", True), ("v3", False)):
            with self.subTest(line):
                self.launcher.write_text(f"#!/bin/sh\n# DevQueue managed launcher {line}\n")
                self.launcher.chmod(0o755)
                app = self.prefix / "share/devqueue/app"
                if ok:
                    self.assertEqual(self._launcher_for(app), self.launcher)
                else:
                    with self.assertRaises(RuntimeError):
                        self._launcher_for(app)

    def _launcher_for(self, app):
        # installed_launcher() derives the app from auto_cli.__file__; point it at our temp copy.
        original = auto_cli.__file__
        auto_cli.__file__ = str(app / "devqueue/auto_cli.py")
        try:
            return auto_cli.installed_launcher()
        finally:
            auto_cli.__file__ = original

    def test_shim_falls_back_when_the_recorded_interpreter_is_gone(self):
        shim_dir = Path(self.tmp.name) / "shims"
        shim_dir.mkdir()
        real_dir = Path(self.tmp.name) / "real"
        real_dir.mkdir()
        (real_dir / "mytool").write_text("#!/bin/sh\necho REAL-TOOL\n")
        (real_dir / "mytool").chmod(0o755)
        shim = shim_dir / "mytool"
        shim.write_text(integration._shim(self.launcher, Path(self.tmp.name) / "state", "mytool", shim_dir))
        shim.chmod(0o755)
        env = {"PATH": f"{shim_dir}:{real_dir}:/usr/bin:/bin"}
        installer.runtime_python(self.app.parent).unlink()
        result = subprocess.run([str(shim)], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "REAL-TOOL"), result.stderr)

    def test_doctor_flags_a_missing_recorded_interpreter(self):
        from devqueue import backend
        original = backend.__file__
        backend.__file__ = str(self.app / "devqueue/backend.py")
        try:
            self.assertTrue(backend._runtime_python_check()["ok"])
            installer.runtime_python(self.app.parent).unlink()
            check = backend._runtime_python_check()
        finally:
            backend.__file__ = original
        self.assertFalse(check["ok"])
        self.assertIn("missing", check["detail"])


if __name__ == "__main__":
    unittest.main()
