import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from scripts import verify_wsl


class CommonSessionVerificationTests(unittest.TestCase):
    @staticmethod
    def result(command, changes=None):
        report = {
            "cgroup": "/user.slice/user-1000.slice/user@1000.service/devqueue.slice/devqueue-common.slice/devqueue-session-abc.scope",
            "session": command[command.index("--name") + 1],
            "job_marker_present": False,
        }
        report.update(changes or {})
        return subprocess.CompletedProcess(command, 0, json.dumps(report), "")

    def test_explicit_launcher_and_path_launch_directly_with_fresh_identity(self):
        def completed(command, **kwargs):
            return self.result(command)

        with patch.object(verify_wsl.subprocess, "run", side_effect=completed) as run, \
                patch.object(verify_wsl.shutil, "which", return_value="/installed/bin/devq") as which:
            first = verify_wsl.verify_common_session(Path("/state"), "/explicit/devq")
            which.assert_not_called()
            second = verify_wsl.verify_common_session(Path("/state"))
        self.assertNotEqual(first["session"], second["session"])
        self.assertEqual(run.call_args_list[0].args[0][:4], ["/explicit/devq", "--state-dir", "/state", "session"])
        self.assertEqual(run.call_args_list[1].args[0][0], "/installed/bin/devq")
        for call in run.call_args_list:
            self.assertEqual(call.kwargs, {"text": True, "capture_output": True, "timeout": 20})

    def test_wrong_scope_or_heavy_identity_is_rejected(self):
        cases = [
            {"cgroup": "/init.scope"},
            {"cgroup": "/devqueue-common.slice/devqueue-heavy.slice/job.scope"},
            {"cgroup": "relative/devqueue-common.slice"},
            {"session": "inherited-session"},
            {"job_marker_present": True},
            {"job_marker_present": None},
        ]
        for changes in cases:
            with self.subTest(changes=changes):
                def completed(command, **kwargs):
                    return self.result(command, changes)

                with patch.object(verify_wsl.subprocess, "run", side_effect=completed):
                    with self.assertRaises(RuntimeError):
                        verify_wsl.verify_common_session(Path("/state"), "/installed/devq")

    def test_command_failure_timeout_and_bad_report_are_actionable(self):
        cases = [
            subprocess.CompletedProcess([], 1, "", "Permission denied"),
            subprocess.CompletedProcess([], 0, "invalid report", ""),
            subprocess.TimeoutExpired("devq", 20),
            FileNotFoundError("missing devq"),
        ]
        for outcome in cases:
            with self.subTest(outcome=outcome):
                arguments = {"side_effect": outcome} if isinstance(outcome, Exception) else {"return_value": outcome}
                with patch.object(verify_wsl.subprocess, "run", **arguments):
                    with self.assertRaises(RuntimeError) as error:
                        verify_wsl.verify_common_session(Path("/state"), "/installed/devq")
                self.assertTrue(str(error.exception))

    def test_unavailable_cli_fails_before_launch(self):
        with patch.object(verify_wsl.shutil, "which", return_value=None), \
                patch.object(verify_wsl.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "--devq"):
                verify_wsl.verify_common_session(Path("/state"))
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
