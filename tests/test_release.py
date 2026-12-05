import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
import zipfile

from scripts.build_release import build


class ReleaseArchiveTests(unittest.TestCase):
    def test_archives_match_committed_tree_and_are_reproducible(self):
        with tempfile.TemporaryDirectory(prefix="devq-release-") as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            def git(*args):
                return subprocess.run(["git", "-C", str(source), *args],
                                      capture_output=True, text=True, check=True).stdout.strip()
            git("init", "--initial-branch=main")
            (source / "devqueue").mkdir()
            (source / "devqueue/__init__.py").write_text('__version__ = "1.2.3"\n')
            (source / "install.py").write_text("# committed installer\n")
            git("add", "devqueue", "install.py")
            git("-c", "user.name=Release test", "-c", "user.email=test@example.invalid",
                "commit", "-m", "fixture")
            # Neither an uncommitted secret nor a modified tracked file may leak
            # into an artifact claiming to be built from the committed source.
            (source / ".env").write_text("PRIVATE_TEST_VALUE=do-not-package\n")
            (source / "install.py").write_text("# local change, not the tested commit\n")
            first = build(source, root / "first")
            second = build(source, root / "second")
            self.assertEqual(first, second)
            self.assertEqual(first["commit"], git("rev-parse", "HEAD"))
            for artifact in first["artifacts"]:
                contents = (root / "first" / artifact["name"]).read_bytes()
                self.assertEqual(hashlib.sha256(contents).hexdigest(), artifact["sha256"])
                self.assertEqual(contents, (root / "second" / artifact["name"]).read_bytes())
            with zipfile.ZipFile(root / "first/X-DevQueu-1.2.3.zip") as archive:
                self.assertEqual(archive.read("X-DevQueu-1.2.3/install.py"), b"# committed installer\n")
                self.assertFalse(any(name.endswith(".env") or "/.git/" in name for name in archive.namelist()))
            with tarfile.open(root / "first/X-DevQueu-1.2.3.tar.gz", "r:gz") as archive:
                self.assertEqual(archive.extractfile("X-DevQueu-1.2.3/install.py").read(),
                                 b"# committed installer\n")
            manifest = json.loads((root / "first/release-manifest.json").read_text())
            self.assertEqual(manifest, first)


if __name__ == "__main__":
    unittest.main()
