"""Owned-file changes and actual Bash startup, without touching the host shell."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from devqueue import integration


FAKE_LAUNCHER = r'''
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
assert args[0] == "--state-dir"
assert args[2] == "auto"
verb = args[3]
record = {"verb": verb, "args": args, "managed": os.environ.get("TEST_MANAGED", "")}
with open(os.environ["TEST_AUTO_LOG"], "a") as stream:
    stream.write(json.dumps(record) + "\n")
if verb == "needs-session":
    mode = os.environ.get("TEST_NEEDS_SESSION", "already")
    if mode == "error":
        sys.exit(2)
    sys.exit(0 if mode == "need" and not os.environ.get("TEST_MANAGED") else 1)
if verb == "enter":
    env = dict(os.environ, TEST_MANAGED="1", DEVQUEUE_AUTO_SHELL="1")
    shell = args[args.index("--shell") + 1]
    rc = args[args.index("--rc-file") + 1]
    os.execve(shell, [shell, "--noprofile", "--rcfile", rc, "-i"], env)
if verb == "dispatch":
    sys.exit(int(os.environ.get("TEST_DISPATCH_EXIT", "0")))
sys.exit(99)
'''


@unittest.skipUnless(sys.platform == "linux" and shutil.which("bash"), "Integration targets Linux Bash")
class AutoIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="devq-auto-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "home $literal 'quoted'"
        self.home.mkdir()
        self.config_home = self.root / "config $literal 'quoted'"
        self.state = self.root / "state $literal 'quoted'"
        self.rc = self.home / "custom bashrc"
        self.log = self.root / "calls.jsonl"
        self.trace = self.root / "rc-trace"
        self.launcher = self.root / "prefix $literal 'quoted'/bin/devq"
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_text("#!" + sys.executable + "\n" + FAKE_LAUNCHER)
        self.launcher.chmod(0o755)
        self.bash = shutil.which("bash")
        env = {
            "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.config_home),
            "TEST_AUTO_LOG": str(self.log), "TEST_RC_TRACE": str(self.trace),
            "TEST_NEEDS_SESSION": "already", "TEST_DISPATCH_EXIT": "0",
            "PATH": "/usr/bin:/bin", "TERM": "dumb", "PS1": "", "PS2": "",
        }
        self.environment = patch.dict(os.environ, env)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def enable(self):
        return integration.enable(self.launcher, self.state, self.rc)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def shell(self, commands, *, interactive=True):
        argv = [self.bash, "--noprofile", "--rcfile", str(self.rc)]
        if interactive:
            argv.append("-i")
        return subprocess.run(argv, input=commands, text=True, capture_output=True,
                              env=dict(os.environ), timeout=10)

    def test_enable_is_idempotent_and_disable_restores_exact_bytes_and_mode(self):
        original = b"# my Bash settings\r\nexport EDITOR=vim\r\n# no final newline"
        self.rc.write_bytes(original)
        self.rc.chmod(0o640)
        first = self.enable()
        rc_enabled = self.rc.read_bytes()
        config_enabled = integration.auto_config_path().read_bytes()
        backup = Path(first["last_rc_backup"])
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.rc.stat().st_mode), 0o640)
        second = self.enable()
        self.assertEqual(first, second)
        self.assertEqual(self.rc.read_bytes(), rc_enabled)
        self.assertEqual(integration.auto_config_path().read_bytes(), config_enabled)
        self.assertEqual(len(list(backup.parent.iterdir())), 1)
        self.assertTrue(rc_enabled.startswith(integration.BEGIN_MARKER.encode()))
        self.assertEqual(rc_enabled.count(integration.BEGIN_MARKER.encode()), 1)
        result = integration.disable(self.rc)
        self.assertFalse(result["enabled"])
        self.assertFalse(result["rc_hook_installed"])
        self.assertEqual(self.rc.read_bytes(), original)
        self.assertEqual(stat.S_IMODE(self.rc.stat().st_mode), 0o640)
        self.assertTrue((Path(result["shim_dir"]) / "npm").exists())
        self.assertEqual(integration.disable(self.rc), result)

    def test_disable_preserves_edits_outside_block_and_removes_only_created_empty_rc(self):
        self.enable()
        self.assertTrue(self.rc.exists())
        integration.disable(self.rc)
        self.assertFalse(self.rc.exists())
        self.enable()
        self.rc.write_bytes(b"# added before\n" + self.rc.read_bytes() + b"# added after\n")
        integration.disable(self.rc)
        self.assertEqual(self.rc.read_bytes(), b"# added before\n# added after\n")

    def test_existing_rules_survive_reenable_and_install_new_custom_tool(self):
        self.enable()
        config_path = integration.auto_config_path()
        config = integration.load_auto_config()
        config["rules"] = [
            {"tool": "npm", "args": ["run", "custom heavy"]},
            {"tool": "my-build.tool", "args": ["literal $ARG; value"]},
        ]
        config["user_note"] = "keep this too"
        config_path.write_text(json.dumps(config))
        updated = self.enable()
        self.assertEqual(updated["rules"], config["rules"])
        self.assertEqual(updated["user_note"], "keep this too")
        self.assertTrue((Path(updated["shim_dir"]) / "my-build.tool").is_file())
        result = self.shell("my-build.tool 'literal $ARG; value'\nexit $?\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        dispatch = [call for call in self.calls() if call["verb"] == "dispatch"]
        self.assertEqual(dispatch[0]["args"][-4:], ["--tool", "my-build.tool", "--", "literal $ARG; value"])

    def test_shell_and_child_shim_preserve_literal_arguments_and_return_code(self):
        self.rc.write_text("# User settings remain below the managed block.\n")
        result = self.enable()
        syntax = subprocess.run([self.bash, "-n", result["shell_script"]], capture_output=True, text=True)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)
        arguments = ["test", "a b", "$literal", "'quoted'", "; touch NEVER", "", "line\nbreak"]
        with patch.dict(os.environ, {"TEST_DISPATCH_EXIT": "23"}):
            shell = self.shell("npm " + shlex.join(arguments) + "\nexit $?\n")
            self.assertEqual(shell.returncode, 23, shell.stderr)
            child = subprocess.run([str(Path(result["shim_dir"]) / "npm"), *arguments],
                                   text=True, capture_output=True, env=dict(os.environ), timeout=10)
            self.assertEqual(child.returncode, 23, child.stderr)
        dispatch = [call for call in self.calls() if call["verb"] == "dispatch"]
        self.assertEqual(len(dispatch), 2)
        for call in dispatch:
            self.assertEqual(call["args"], ["--state-dir", str(self.state), "auto", "dispatch", "--tool", "npm", "--", *arguments])
        self.assertFalse((self.root / "NEVER").exists())

    def test_auto_entry_runs_original_rc_once_and_does_not_reenter_for_nested_bash(self):
        self.rc.write_text('printf "rc\\n" >> "$TEST_RC_TRACE"\n')
        self.enable()
        child_command = shlex.join([self.bash, "--noprofile", "--rcfile", str(self.rc), "-i", "-c", "exit 0"])
        with patch.dict(os.environ, {"TEST_NEEDS_SESSION": "need"}):
            result = self.shell('printf "managed=%s\\n" "$TEST_MANAGED"\n' + child_command + "\nexit 17\n")
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertIn("managed=1", result.stdout)
        self.assertEqual(self.trace.read_text().splitlines(), ["rc", "rc"])
        verbs = [call["verb"] for call in self.calls()]
        self.assertEqual(verbs.count("enter"), 1)
        # The nested "-i -c" shell skips the probe entirely (it must run its command).
        self.assertEqual(verbs.count("needs-session"), 2)
        entered = next(call for call in self.calls() if call["verb"] == "enter")
        self.assertIn(str(self.rc), entered["args"])

    def test_interactive_bash_dash_c_runs_its_command_instead_of_entering_a_session(self):
        self.rc.write_text("")
        self.enable()
        with patch.dict(os.environ, {"TEST_NEEDS_SESSION": "need"}):
            result = subprocess.run(
                [self.bash, "--noprofile", "--rcfile", str(self.rc), "-i", "-c", 'echo RAN-COMMAND'],
                text=True, capture_output=True, env=dict(os.environ), timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("RAN-COMMAND", result.stdout)
        self.assertNotIn("enter", [call["verb"] for call in self.calls()])

    def test_unavailable_session_probe_keeps_original_shell_usable(self):
        self.rc.write_text('printf "rc\\n" >> "$TEST_RC_TRACE"\n')
        self.enable()
        with patch.dict(os.environ, {"TEST_NEEDS_SESSION": "error"}):
            result = self.shell('printf "still-usable\\n"\nexit 0\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("still-usable", result.stdout)
        self.assertIn("auto session is unavailable", result.stderr)
        self.assertEqual(self.trace.read_text(), "rc\n")
        self.assertNotIn("enter", [call["verb"] for call in self.calls()])

    def test_user_functions_and_aliases_survive_repeated_source_and_path_changes(self):
        result = self.enable()
        script = shlex.quote(result["shell_script"])
        commands = (
            'npm() { printf "user-function\\n"; }\n'
            'alias pytest=\'printf "user-alias\\n"\'\n'
            f'. {script}\n'
            'npm test\npytest\n'
            'PATH=/some/activated/toolchain/bin:/usr/bin:/bin\n'
            'cargo test\nexit $?\n'
        )
        shell = self.shell(commands)
        self.assertEqual(shell.returncode, 0, shell.stderr)
        self.assertIn("user-function", shell.stdout)
        self.assertIn("user-alias", shell.stdout)
        self.assertNotIn("syntax error", shell.stderr)
        dispatch = [call for call in self.calls() if call["verb"] == "dispatch"]
        self.assertEqual([call["args"][-3] for call in dispatch], ["cargo"])

    def test_noninteractive_source_does_not_redirect_or_change_path(self):
        result = self.enable()
        command = f'. {shlex.quote(result["shell_script"])}; printf "%s" "$PATH"'
        shell = subprocess.run([self.bash, "--noprofile", "--norc", "-c", command],
                               text=True, capture_output=True, env=dict(os.environ), timeout=10)
        self.assertEqual(shell.returncode, 0, shell.stderr)
        self.assertEqual(shell.stdout, os.environ["PATH"])
        self.assertEqual(self.calls(), [])

    def test_collisions_and_symlinks_are_refused_before_rc_changes(self):
        for collision in ("config", "root", "rc_symlink", "script", "shim"):
            with self.subTest(collision=collision), tempfile.TemporaryDirectory(dir=self.root) as directory:
                sandbox = Path(directory)
                with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(sandbox / "config")}):
                    rc = sandbox / "bashrc"
                    rc.write_text("# preserve exactly\n")
                    config = integration.auto_config_path()
                    root = config.parent / "auto"
                    if collision == "config":
                        config.parent.mkdir(parents=True)
                        config.write_text('{"unrelated": true}\n')
                    elif collision == "root":
                        root.mkdir(parents=True)
                        (root / "user-file").write_text("unrelated")
                    elif collision == "rc_symlink":
                        rc.rename(sandbox / "real-bashrc")
                        rc.symlink_to(sandbox / "real-bashrc")
                    else:
                        integration.enable(self.launcher, self.state, rc)
                        target = root / ("auto.bash" if collision == "script" else "bin/npm")
                        target.write_text("# unrelated replacement\n")
                    previous = rc.read_bytes()
                    with self.assertRaises(RuntimeError):
                        integration.enable(self.launcher, self.state, rc)
                    self.assertEqual(rc.read_bytes(), previous)

    def test_corrupt_or_duplicate_markers_cannot_overwrite_shell_config(self):
        for malformed in (
            integration.BEGIN_MARKER + "\nuser content\n",
            integration.END_MARKER + "\n" + integration.BEGIN_MARKER,
            integration.BEGIN_MARKER + "\n" + integration.BEGIN_MARKER + "\n" + integration.END_MARKER,
            "echo '" + integration.BEGIN_MARKER + "'\n",
        ):
            with self.subTest(malformed=malformed):
                self.rc.write_text(malformed)
                with self.assertRaisesRegex(RuntimeError, "markers"):
                    self.enable()
                self.assertEqual(self.rc.read_text(), malformed)

    def test_failed_atomic_install_restores_prior_config_and_rc(self):
        self.rc.write_text("# unchanged user config\n")
        self.enable()
        rc_before = self.rc.read_bytes()
        config_before = integration.auto_config_path().read_bytes()
        script = Path(integration.status()["shell_script"])
        script_before = script.read_bytes()
        original_write = integration._atomic_write
        failed = False

        def fail_once(path, data, mode):
            nonlocal failed
            if path == self.rc and not failed:
                failed = True
                raise OSError("simulated rc write failure")
            return original_write(path, data, mode)

        # A user edit outside the block forces an RC update only if the managed
        # block is stale; changing its harmless managed comment simulates that.
        self.rc.write_bytes(rc_before.replace(b"# Managed by X-DevQueu;", b"# Previously managed by X-DevQueu;"))
        stale_rc = self.rc.read_bytes()
        with patch.object(integration, "_atomic_write", side_effect=fail_once):
            with self.assertRaisesRegex(OSError, "simulated rc"):
                integration.enable(self.launcher, self.state / "new", self.rc)
        self.assertTrue(failed)
        self.assertEqual(self.rc.read_bytes(), stale_rc)
        self.assertEqual(integration.auto_config_path().read_bytes(), config_before)
        self.assertEqual(script.read_bytes(), script_before)

    def test_custom_shell_keywords_do_not_break_bash_or_override_essential_builtins(self):
        result = self.enable()
        config = integration.load_auto_config()
        config["rules"] = [{"tool": name, "args": []} for name in ("if", "command", "export", "printf")]
        integration.auto_config_path().write_text(json.dumps(config))
        result = self.enable()
        shell = self.shell('printf "usable:%s\\n" "$(type -t command)"\nexit 0\n')
        self.assertEqual(shell.returncode, 0, shell.stderr)
        self.assertIn("usable:builtin", shell.stdout)
        self.assertNotIn("syntax error", shell.stderr)


if __name__ == "__main__":
    unittest.main()
