# SPDX-License-Identifier: GPL-3.0-or-later
"""bin/fetch-platform.sh against a small git repository made here. Needs git; no network, no FreeCAD."""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FetchPlatform(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.src, self.here = os.path.join(t.name, "src"), os.path.join(t.name, "here")
        os.makedirs(os.path.join(self.src, "platform/freecad"))
        os.makedirs(os.path.join(self.src, "platform/new/home"))
        os.makedirs(os.path.join(self.here, "bin"))
        shutil.copy(os.path.join(ROOT, "bin/fetch-platform.sh"), os.path.join(self.here, "bin"))

    def git(self, *args):
        cmd = ["git", "-C", self.src, "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.hooksPath=/dev/null",
               "-c", "commit.gpgsign=false", *args]
        return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()

    def fetch(self, path="platform/freecad/mesh.py"):
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "x")
        with open(os.path.join(self.here, "platform.lock"), "w") as f:
            f.write(f"repo=file://{self.src}\ncommit={self.git('rev-parse', 'HEAD')}\nfiles={path}\n")
        return subprocess.run(["sh", os.path.join(self.here, "bin/fetch-platform.sh")], capture_output=True, text=True)

    def write(self, path, text):
        with open(os.path.join(self.src, path), "w") as f:
            f.write(text)

    def got(self, path="platform/freecad/mesh.py"):
        with open(os.path.join(self.here, path)) as f:
            return f.read()

    def test_a_plain_file_comes_as_it_is(self):
        self.write("platform/freecad/mesh.py", "code = 1\n")
        r = self.fetch()
        self.assertEqual((r.returncode, self.got()), (0, "code = 1\n"), r.stderr)

    def test_a_link_brings_the_file_it_points_to(self):
        self.write("platform/new/home/mesh.py", "code = 2\n")
        os.symlink("../new/home/mesh.py", os.path.join(self.src, "platform/freecad/mesh.py"))
        r = self.fetch()
        self.assertEqual((r.returncode, self.got()), (0, "code = 2\n"), r.stderr)

    def test_a_link_to_nothing_or_out_of_the_repository_is_refused(self):
        for target in ("../new/home/gone.py", "/etc/hostname", "../../../outside.py"):
            with self.subTest(target):
                link = os.path.join(self.src, "platform/freecad/mesh.py")
                if os.path.lexists(link):
                    os.remove(link)
                os.symlink(target, link)
                r = self.fetch()
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("platform/freecad/mesh.py", r.stderr)

    def test_a_missing_file_is_refused(self):
        self.write("platform/freecad/other.py", "x\n")
        r = self.fetch()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("platform/freecad/mesh.py", r.stderr)


if __name__ == "__main__":
    unittest.main()
