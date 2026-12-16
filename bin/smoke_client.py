# SPDX-License-Identifier: GPL-3.0-or-later
# Run inside the fc-convert container by bin/smoke.sh: waits for /healthz, then converts two meshes.
import io, json, struct, sys, time, urllib.error, urllib.request, zipfile

URL = "http://127.0.0.1:8645"


def stl(drop=0):
    p = [(x, y, z) for z in (0, 10) for y in (0, 10) for x in (0, 10)]
    tris = []
    for a, b, c, d in [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]:
        tris += [(p[a], p[b], p[c]), (p[a], p[c], p[d])]
    tris = tris[:len(tris) - drop]
    return b"smoke".ljust(80) + struct.pack("<I", len(tris)) + b"".join(
        struct.pack("<12fH", 0, 0, 0, *t[0], *t[1], *t[2], 0) for t in tris)


def post(body):
    req = urllib.request.Request(URL + "/convert?name=cube", data=body, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r: return r.status, r.read()
    except urllib.error.HTTPError as e:
        with e: return e.code, e.read()


for _ in range(60):
    try:
        with urllib.request.urlopen(URL + "/healthz", timeout=2) as r:
            if json.load(r).get("ok"): break
    except OSError:
        time.sleep(1)
else:
    sys.exit("smoke: /healthz never answered")
print("smoke: healthz ok")
status, body = post(stl())
assert status == 200, (status, body[:500])
z = zipfile.ZipFile(io.BytesIO(body))
assert sorted(z.namelist()) == ["cube.FCStd", "cube.step", "report.json"], z.namelist()
rep = json.loads(z.read("report.json"))
assert rep["ok"] and rep["solids"] == 1 and rep["faces"] == 6 and abs(rep["volume_mm3"] - 1000) < 0.1, rep
print(f"smoke: cube -> 200, {rep['faces']} faces, {rep['volume_mm3']} mm3")
status, body = post(stl(drop=1))
rep = json.loads(body)
assert status == 422 and "not closed" in rep["reason"], (status, rep)
print(f"smoke: open cube -> 422 ({rep['reason'][:60]}...)")
print("SMOKE-OK")
