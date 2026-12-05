"""Safety checks of the Bash integration: ownership, symlinks, rollback, malformed configuration."""
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest import mock

from devqueue import integration


class IntegrationSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.launcher = self.root / "devq"
        self.launcher.write_text("#!/bin/sh\nexit 0\n")
        self.launcher.chmod(0o755)
        self.rc = self.root / "bashrc"
        self.rc.write_text("# rc\n")
        self.state = self.root / "state"
        patcher = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "config"), "HOME": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def enable(self, **kwargs):
        return integration.enable(kwargs.get("launcher", self.launcher), self.state, kwargs.get("rc", self.rc))

    def config_path(self):
        return integration.auto_config_path()

    def rewrite_config(self, **changes):
        data = json.loads(self.config_path().read_text())
        data.update(changes)
        self.config_path().write_text(json.dumps(data))

    # --- path and file helpers
    def test_paths_with_line_breaks_are_refused(self):
        with self.assertRaises(ValueError):
            integration._absolute("/tmp/a\nb")

    def test_snapshot_refuses_non_regular_and_foreign_files(self):
        with self.assertRaisesRegex(RuntimeError, "regular file"):
            integration._snapshot(self.root)
        file = self.root / "f"
        file.write_text("x")
        with mock.patch.object(integration.os, "getuid", return_value=os.getuid() + 1):
            with self.assertRaisesRegex(RuntimeError, "regular file"):
                integration._snapshot(file)

    def test_directory_checks(self):
        real = self.root / "real"
        real.mkdir(mode=0o700)
        link = self.root / "link"
        link.symlink_to(real)
        with self.assertRaisesRegex(RuntimeError, "symlink"):
            integration._directory(link)
        open_dir = self.root / "open"
        open_dir.mkdir()
        open_dir.chmod(0o777)
        with self.assertRaisesRegex(RuntimeError, "writable by other users"):
            integration._directory(open_dir)
        with mock.patch.object(integration.os, "getuid", return_value=os.getuid() + 1):
            with self.assertRaisesRegex(RuntimeError, "another user"):
                integration._directory(real)

    def test_lock_must_be_a_regular_file(self):
        config = self.config_path()
        config.parent.mkdir(parents=True, mode=0o700)
        os.mkfifo(config.parent / "auto.lock")
        with self.assertRaisesRegex(RuntimeError, "Invalid integration lock"):
            with integration._locked():
                pass

    # --- _apply rollback
    def test_apply_detects_a_concurrent_edit(self):
        target = self.root / "t"
        target.write_text("new-from-someone-else")
        with self.assertRaisesRegex(RuntimeError, "changed during"):
            integration._apply([(target, (b"old", 0o600), (b"x", 0o600))])

    def test_apply_rolls_back_but_never_undoes_a_concurrent_edit(self):
        first, second, third = self.root / "a", self.root / "b", self.root / "c"
        first.write_bytes(b"old")
        first.chmod(0o600)
        real = integration._atomic_write

        def writer(path, data, mode):
            if path == third:
                raise OSError("disk full")
            real(path, data, mode)
        with mock.patch.object(integration, "_atomic_write", writer):
            with self.assertRaises(OSError):
                integration._apply([(first, (b"old", 0o600), (b"new", 0o600)),
                                    (second, None, (b"created", 0o600)),
                                    (third, None, (b"never", 0o600))])
        self.assertEqual(first.read_bytes(), b"old")  # restored
        self.assertFalse(second.exists())  # created file removed again
        # A third party edits the file after our replacement: rollback must leave it alone.
        first.write_bytes(b"old")
        first.chmod(0o600)

        def sabotage(path, data, mode):
            if path == third:
                first.write_bytes(b"someone else")
                raise OSError("disk full")
            real(path, data, mode)
        with mock.patch.object(integration, "_atomic_write", sabotage):
            with self.assertRaises(OSError):
                integration._apply([(first, (b"old", 0o600), (b"new", 0o600)),
                                    (third, None, (b"never", 0o600))])
        self.assertEqual(first.read_bytes(), b"someone else")

    # --- configuration decoding
    def test_malformed_configuration_is_rejected(self):
        self.enable()
        self.config_path().write_text("{not json")
        with self.assertRaisesRegex(RuntimeError, "invalid JSON"):
            integration.load_auto_config()
        self.enable_fresh()
        self.rewrite_config(launcher="relative/devq")
        with self.assertRaisesRegex(RuntimeError, "Invalid integration configuration path"):
            integration.load_auto_config()
        self.enable_fresh()
        self.rewrite_config(shim_dir=str(self.root / "elsewhere"))
        with self.assertRaisesRegex(RuntimeError, "shim directory does not belong"):
            integration.load_auto_config()

    def enable_fresh(self):
        self.config_path().unlink()
        for stray in (self.config_path().parent / "auto").rglob("*"):
            pass
        self.rc.write_text("# rc\n")
        try:
            self.enable()
        except RuntimeError:  # a managed block remains in the rc from the earlier enable
            self.rc.write_text("# rc\n")
            self.enable()

    def test_edit_rules_needs_a_configuration(self):
        with self.assertRaisesRegex(RuntimeError, "not configured"):
            integration.edit_rules(add_rules=[{"tool": "x", "args": []}])

    def test_unsafe_tool_names_are_refused(self):
        with self.assertRaisesRegex(ValueError, "tool names"):
            integration._tools([{"tool": "bad name", "args": []}])

    def test_rc_block_at_end_of_file_without_trailing_blank_line(self):
        text = integration.BEGIN_MARKER + "\nx\n" + integration.END_MARKER + "\n"
        self.assertEqual(integration._rc_sections(text), ("", "", True))

    # --- enable / disable / status guards
    def test_enable_guards(self):
        with self.assertRaisesRegex(RuntimeError, "executable DevQueue launcher"):
            self.enable(launcher=self.root / "missing")
        auto_dir = self.config_path().parent / "auto"
        with self.assertRaisesRegex(ValueError, "outside DevQueue's managed"):
            self.enable(rc=auto_dir / "inside")
        self.rc.chmod(0o444)
        with self.assertRaisesRegex(RuntimeError, "read-only"):
            self.enable()
        self.rc.chmod(0o644)
        self.enable()
        other = self.root / "other-rc"
        other.write_text("")
        with self.assertRaisesRegex(RuntimeError, "another Bash rc file"):
            self.enable(rc=other)

    def test_enable_refuses_a_block_without_configuration_and_stray_files(self):
        self.enable()
        self.config_path().unlink()
        with self.assertRaisesRegex(RuntimeError, "without its configuration"):
            self.enable()
        self.rc.write_text("# rc\n")
        (self.config_path().parent / "auto" / "stray.txt").write_text("x")
        with self.assertRaisesRegex(RuntimeError, "Unexpected file"):
            self.enable()

    def test_disable_paths(self):
        self.assertFalse(integration.disable()["installed"])  # nothing to disable
        self.assertFalse(integration.status()["installed"])
        self.enable()
        with self.assertRaisesRegex(RuntimeError, "not the one owned"):
            integration.disable(self.root / "other-rc")
        self.rc.unlink()  # rc vanished: disabling still succeeds
        self.assertFalse(integration.disable()["enabled"])

    def test_the_config_file_is_private(self):
        self.enable()
        self.assertEqual(stat.S_IMODE(self.config_path().stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
