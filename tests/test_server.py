# SPDX-License-Identifier: GPL-3.0-or-later
"""The HTTP API against a stub freecadcmd (no FreeCAD): python3 -m unittest discover -s tests"""
import io, json, os, sys, tempfile, threading, time, unittest, urllib.error, urllib.request, zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
import stl  # noqa: E402

# The stub stands in for `freecadcmd convert_fc.py`: what it does depends on a word in the STL's bytes.
STUB = r'''#!/usr/bin/env python3
import json, os, sys, time
data = open(os.environ["FCC_IN"], "rb").read()
out, stem = os.environ["FCC_OUT"], os.environ["FCC_STEM"]
opts = {k: os.environ.get("FCC_" + k.upper()) for k in ("repair", "refine", "scale", "max_facets")}
opts["home"] = os.environ.get("HOME")
open(os.path.join(out, "pid"), "w").write(str(os.getpid()))
if b"SLEEP" in data:
    open(os.environ["STUB_PIDFILE"], "w").write(str(os.getpid()))
    time.sleep(60)
if b"CRASH" in data:
    sys.exit(3)
if b"REFUSE" in data:
    json.dump({"ok": False, "reason": "crosses itself (12 self-intersections)", "log": [], "opts": opts},
              open(os.path.join(out, "report.json"), "w"))
    sys.exit(1)
for ext in (".FCStd", ".step"):
    open(os.path.join(out, stem + ext), "wb").write(b"stub " + ext.encode())
json.dump({"ok": True, "files": [stem + ".FCStd", stem + ".step"], "faces": 6, "volume_mm3": 1000.0,
           "opts": opts}, open(os.path.join(out, "report.json"), "w"))
'''


class ServerApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="fc-convert-test-")
        cls.stub = os.path.join(cls.tmp, "freecadcmd")
        with open(cls.stub, "w") as f: f.write(STUB)
        os.chmod(cls.stub, 0o755)
        cls.srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()
        import shutil; shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="work-", dir=self.tmp)
        self.env = {"FC_CONVERT_FREECADCMD": self.stub, "FC_CONVERT_WORK": self.work, "FC_CONVERT_TIMEOUT": "20",
                    "STUB_PIDFILE": os.path.join(self.tmp, "sleeper.pid")}
        self.old = {k: os.environ.get(k) for k in list(self.env) + ["FC_CONVERT_MAX_BYTES"]}
        os.environ.update(self.env)

    def tearDown(self):
        for k, v in self.old.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        import shutil; shutil.rmtree(self.work, ignore_errors=True)

    def post(self, body, query=""):
        req = urllib.request.Request(self.url + "/convert" + query, data=body, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as r: return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def test_healthz(self):
        with urllib.request.urlopen(self.url + "/healthz", timeout=10) as r:
            self.assertEqual((r.status, json.load(r)), (200, {"ok": True}))

    def test_converts_to_a_zip(self):
        status, headers, body = self.post(stl.cube(), "?name=my%20part")
        self.assertEqual(status, 200, body[:300])
        self.assertEqual(headers["Content-Type"], "application/zip")
        self.assertIn('filename="my_part.zip"', headers["Content-Disposition"])
        z = zipfile.ZipFile(io.BytesIO(body))
        self.assertEqual(sorted(z.namelist()), ["my_part.FCStd", "my_part.step", "report.json"])
        rep = json.loads(z.read("report.json"))
        self.assertEqual(rep["opts"]["repair"], "0"); self.assertEqual(rep["opts"]["refine"], "1")
        self.assertEqual(rep["opts"]["max_facets"], "50000")
        self.assertEqual(os.listdir(self.work), [], "the request's work directory is removed")

    def test_options_reach_the_converter(self):
        status, _, body = self.post(stl.cube(), "?repair=1&refine=0&scale=1000")
        self.assertEqual(status, 200)
        opts = json.loads(zipfile.ZipFile(io.BytesIO(body)).read("report.json"))["opts"]
        self.assertEqual((opts["repair"], opts["refine"], opts["scale"]), ("1", "0", "1000.0"))
        self.assertTrue(opts["home"].startswith(self.work), "HOME is the request's own directory")

    def test_refused_mesh_is_422_with_the_reason(self):
        status, headers, body = self.post(stl.cube() + b"REFUSE")
        self.assertEqual(status, 422)
        rep = json.loads(body)
        self.assertFalse(rep["ok"]); self.assertIn("self-intersections", rep["reason"])
        self.assertEqual(os.listdir(self.work), [])

    def test_bad_parameters_are_400(self):
        for q in ("?repair=2", "?refine=yes", "?scale=abc", "?scale=0", "?colour=red"):
            status, _, body = self.post(stl.cube(), q)
            self.assertEqual(status, 400, q)
            self.assertFalse(json.loads(body)["ok"])

    def test_empty_body_is_400(self):
        self.assertEqual(self.post(b"")[0], 400)

    def test_too_big_is_413(self):
        os.environ["FC_CONVERT_MAX_BYTES"] = "100"
        self.assertEqual(self.post(stl.cube())[0], 413)

    def test_name_is_sanitised(self):
        self.assertEqual(server.params("name=../../etc/passwd")["name"], "etc_passwd")
        self.assertEqual(server.params("name=")["name"], "part")
        self.assertEqual(server.params("name=a%2Fb c.stl")["name"], "a_b_c.stl")

    def test_crash_is_500(self):
        status, _, body = self.post(stl.cube() + b"CRASH")
        self.assertEqual(status, 500)
        self.assertIn("crashed", json.loads(body)["reason"])

    def test_timeout_is_504_and_the_process_is_killed(self):
        os.environ["FC_CONVERT_TIMEOUT"] = "1"
        t0 = time.monotonic()
        status, _, body = self.post(stl.cube() + b"SLEEP")
        self.assertEqual(status, 504)
        self.assertLess(time.monotonic() - t0, 15)
        self.assertIn("timed out", json.loads(body)["reason"])
        pid = int(open(self.env["STUB_PIDFILE"]).read())
        for _ in range(50):
            try: os.kill(pid, 0)
            except ProcessLookupError: break
            time.sleep(0.1)
        else:
            self.fail(f"the timed-out converter {pid} is still running")
        self.assertEqual(os.listdir(self.work), [])

    def test_busy_is_503(self):
        self.assertTrue(server.LOCK.acquire(blocking=False))
        try:
            status, headers, _ = self.post(stl.cube())
        finally:
            server.LOCK.release()
        self.assertEqual(status, 503)
        self.assertEqual(headers["Retry-After"], "10")

    def test_unknown_paths_are_404(self):
        self.assertEqual(self.post(stl.cube())[0], 200)
        req = urllib.request.Request(self.url + "/nope", data=b"x", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm: urllib.request.urlopen(req, timeout=10)
        self.assertEqual(cm.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
