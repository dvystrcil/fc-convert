# SPDX-License-Identifier: GPL-3.0-or-later
"""The real conversion, through the server and FreeCAD. Needs FC_CONVERT_FREECADCMD (a freecadcmd) and
platform/ fetched (bin/fetch-platform.sh). Without FC_CONVERT_FREECADCMD these tests are not defined (not skipped),
so a run that should have them must check the count: CI asserts the number of tests ran (.github/workflows)."""
import io, json, os, sys, tempfile, threading, unittest, urllib.error, urllib.request, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
import stl  # noqa: E402

if os.environ.get("FC_CONVERT_FREECADCMD"):

    class RealConversion(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            if not os.path.exists(os.path.join(ROOT, "platform", "freecad", "stl2solid.py")):
                raise RuntimeError("platform/ is missing: run bin/fetch-platform.sh")
            cls.srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
            cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"
            threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

        @classmethod
        def tearDownClass(cls):
            cls.srv.shutdown(); cls.srv.server_close()

        def post(self, body, query=""):
            req = urllib.request.Request(self.url + "/convert" + query, data=body, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=300) as r: return r.status, r.read()
            except urllib.error.HTTPError as e:
                with e: return e.code, e.read()

        def solid(self, body):
            z = zipfile.ZipFile(io.BytesIO(body))
            return z, json.loads(z.read("report.json"))

        def test_cube_becomes_one_solid_with_flat_faces(self):
            status, body = self.post(stl.cube(10), "?name=cube")
            self.assertEqual(status, 200, body[:500])
            z, rep = self.solid(body)
            self.assertEqual(sorted(z.namelist()), ["cube.FCStd", "cube.step", "report.json"])
            self.assertEqual((rep["ok"], rep["solids"], rep["faces"]), (True, 1, 6))   # refined: 12 triangles -> 6
            self.assertAlmostEqual(rep["volume_mm3"], 1000.0, places=1)
            self.assertEqual(rep["size_mm"], [10.0, 10.0, 10.0])
            self.assertTrue(z.read("cube.step").startswith(b"ISO-10303-21"))
            self.assertTrue(z.read("cube.FCStd").startswith(b"PK"))
            self.assertFalse(any("/tmp" in l or "fc-convert-" in l for l in rep["log"]), rep["log"])

        def test_unrefined_keeps_the_triangles(self):
            status, body = self.post(stl.cube(10), "?refine=0")
            self.assertEqual(status, 200, body[:500])
            self.assertEqual(self.solid(body)[1]["faces"], 12)

        def test_open_mesh_is_refused_then_repaired(self):
            status, body = self.post(stl.open_cube(10))
            self.assertEqual(status, 422, body[:500])
            rep = json.loads(body)
            self.assertFalse(rep["ok"]); self.assertIn("not closed", rep["reason"]); self.assertIn("repair=1", rep["reason"])
            self.assertNotIn("input.stl", rep["reason"]); self.assertNotIn("/", rep["reason"])
            status, body = self.post(stl.open_cube(10), "?repair=1")
            self.assertEqual(status, 200, body[:500])
            self.assertAlmostEqual(self.solid(body)[1]["volume_mm3"], 1000.0, places=1)

        def test_self_crossing_mesh_is_refused(self):
            status, body = self.post(stl.folded_cube(10))
            self.assertEqual(status, 422, body[:500])
            self.assertIn("crosses itself (8 crossings)", json.loads(body)["reason"])

        def test_metres_are_refused_unless_scaled(self):
            status, body = self.post(stl.cube(0.05))
            self.assertEqual(status, 422, body[:500])
            why = json.loads(body)["reason"]
            self.assertIn("metres", why); self.assertIn("scale=1000", why); self.assertNotIn("STL2SOLID", why)
            status, body = self.post(stl.cube(0.05), "?scale=1000")
            self.assertEqual(status, 200, body[:500])
            self.assertEqual(self.solid(body)[1]["size_mm"], [50.0, 50.0, 50.0])

        def test_facet_cap(self):
            old = os.environ.get("FC_CONVERT_MAX_FACETS")
            os.environ["FC_CONVERT_MAX_FACETS"] = "10"
            try:
                status, body = self.post(stl.cube(10))
            finally:
                if old is None: os.environ.pop("FC_CONVERT_MAX_FACETS")
                else: os.environ["FC_CONVERT_MAX_FACETS"] = old
            self.assertEqual(status, 422, body[:500])
            self.assertIn("12", json.loads(body)["reason"])

        def test_not_an_stl_is_refused(self):
            status, body = self.post(b"hello, this is not a mesh\n")
            self.assertIn(status, (422,), body[:500])
            self.assertFalse(json.loads(body)["ok"])


if __name__ == "__main__":
    unittest.main()
