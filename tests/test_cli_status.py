import contextlib
import io
import unittest

from devqueue.cli import _print_status


class StatusDisplayTests(unittest.TestCase):
    def render(self, actual, verified=False):
        data = {
            "version": "test", "jobs": [],
            "policy": {
                "backend": "systemd", "enforcement": True,
                "heavy_cpu_percent": 70, "common_cpu_percent": 100,
                "actual_cpu_percent": actual, "quota_verified": verified,
            },
            "memory": {"available": 0, "heavy_cap": 0, "common_cap": 0, "reserve": 0},
        }
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            _print_status(data)
        return output.getvalue()

    def test_recovery_does_not_claim_common_restored_before_kernel_confirms(self):
        output = self.render({"heavy": 70.0, "common": 30.0})
        self.assertIn("common 30%", output)
        self.assertNotIn("common 100%", output)
        self.assertIn("unverified or differ", output)

    def test_missing_measurement_is_unknown_instead_of_assumed_one_hundred(self):
        output = self.render({"heavy": None, "common": None})
        self.assertIn("heavy unknown | common unknown", output)

    def test_verified_idle_policy_has_no_mismatch_warning(self):
        output = self.render({"heavy": 70.0, "common": 100.0}, verified=True)
        self.assertIn("common 100%", output)
        self.assertNotIn("unverified or differ", output)


if __name__ == "__main__":
    unittest.main()
