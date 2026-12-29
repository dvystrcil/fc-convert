# SPDX-License-Identifier: GPL-3.0-or-later
"""bin/fetch-platform.sh against a small git repository made here. Needs git; no network, no FreeCAD."""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Repositories(unittest.TestCase):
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


class FetchPlatform(Repositories):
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


class TwoSources(Repositories):
    """platform.lock can name more than one repository: a block for each, starting at its repo= line."""
    def setUp(self):
        super().setUp()
        self.write("platform/freecad/mesh.py", "first\n")
        self.first, self.src = self.src, os.path.join(os.path.dirname(self.src), "second")
        os.makedirs(os.path.join(self.src, "pkg"))
        self.write("pkg/check.py", "second\n")
        self.shas = {}
        for src in (self.first, self.src):
            self.src = src
            self.git("init", "-q"); self.git("add", "."); self.git("commit", "-q", "-m", "x")
            self.shas[os.path.basename(src)] = self.git("rev-parse", "HEAD")
        self.lock()

    def lock(self):
        with open(os.path.join(self.here, "platform.lock"), "w") as f:
            f.write(f"# note\nrepo=file://{self.first}\ncommit={self.shas['src']}\nfiles=platform/freecad/mesh.py\n\n"
                    f"repo=file://{self.src}\ncommit={self.shas['second']}\ninto=platform/other\nfiles=pkg/check.py\n")

    def run_it(self, *args):
        return subprocess.run(["sh", os.path.join(self.here, "bin/fetch-platform.sh"), *args], capture_output=True, text=True)

    def test_each_source_brings_its_files(self):
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.got(), self.got("platform/other/pkg/check.py")), ("first\n", "second\n"))
        self.assertEqual(self.got("platform/COMMIT").split(), [self.shas["src"], self.shas["second"]])

    def test_bump_moves_only_the_named_source(self):
        self.write("pkg/check.py", "newer\n"); self.git("commit", "-qam", "y"); new = self.git("rev-parse", "HEAD")
        r = self.run_it("--bump", "second", new)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.got(), self.got("platform/other/pkg/check.py")), ("first\n", "newer\n"))
        self.assertIn(self.shas["src"], self.got("platform.lock"))

    def test_bump_refuses_a_source_that_is_not_there(self):
        before = self.got("platform.lock")
        r = self.run_it("--bump", "third", "a" * 40)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("third", r.stderr)
        self.assertEqual(self.got("platform.lock"), before)


if __name__ == "__main__":
    unittest.main()
