import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import updater as u


class Updates(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.origin = root / "origin"
        self.local = root / "local"
        self.enterContext(patch.object(u, "ROOT", self.local))
        self.enterContext(patch.object(u, "URL", str(self.origin)))
        subprocess.run(["git", "init", "-q", "-b", "main", self.origin], check=True)
        (self.origin / "test_fixture.py").write_text("import unittest\nclass Smoke(unittest.TestCase):\n    def test_ok(self): pass\n")
        self.old = self.commit("server = 1")
        subprocess.run(["git", "clone", "-q", self.origin, self.local], check=True)
        self.new = self.commit("server = 2")

    def commit(self, code):
        (self.origin / "server.py").write_text(code)
        u.git("add", ".", cwd=self.origin)
        u.git("-c", "user.name=test", "-c", "user.email=test@example.org",
              "commit", "-qm", "fixture", cwd=self.origin)
        return u.git("rev-parse", "HEAD", cwd=self.origin)

    def test_stage_apply(self):
        u.stage(self.new)
        self.assertEqual(u.revision("HEAD"), self.old)
        u.apply(self.new)
        self.assertEqual(u.status(), dict(checkout=self.new, staged=None,
                                         previous=self.old, dirty=False))

        u.rollback(self.old)
        self.assertEqual(u.revision("HEAD"), self.old)

    def test_bad_request(self):
        for value in ("--help", self.old):
            with self.assertRaises(ValueError):
                u.stage(value)
        self.assertIsNone(u.revision(u.STAGED))

    def test_no_activation_on_failure(self):
        bad = self.commit("raise ImportError()")
        u.stage(bad)
        with self.assertRaises(RuntimeError):
            u.apply(bad)
        self.assertEqual(u.revision("HEAD"), self.old)

    def test_local_changes(self):
        u.stage(self.new)
        (self.local / "server.py").write_text("local")
        with self.assertRaises(RuntimeError):
            u.apply(self.new)

    def test_latest(self):
        self.assertEqual(u.stage()["staged"], self.new)
        self.assertEqual(u.revision("HEAD"), self.old)
        newer = self.commit("server = 3")
        with self.assertRaises(ValueError):
            u.stage(self.new)
        self.assertEqual(u.revision(u.STAGED), self.new)
        self.assertEqual(u.stage()["staged"], newer)
        with self.assertRaises(ValueError):
            u.apply(self.new)

    def test_current(self):
        u.stage()
        u.git("merge", "--ff-only", self.new)
        self.assertIsNone(u.stage()["staged"])
        self.assertIsNone(u.revision(u.STAGED))

    def test_diverged(self):
        (self.local / "extra").write_text("local")
        u.git("add", "extra")
        u.git("-c", "user.name=test", "-c", "user.email=test@example.org",
              "commit", "-qm", "diverged")
        with self.assertRaises(RuntimeError):
            u.stage()
        self.assertIsNone(u.revision(u.STAGED))
