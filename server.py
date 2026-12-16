# SPDX-License-Identifier: GPL-3.0-or-later
"""fc-convert: an STL in, a checked solid out (.FCStd + .step), over HTTP. Python stdlib only; the conversion runs
in FreeCAD (convert_fc.py, one freecadcmd process per request).

  POST /convert?repair=0|1&refine=0|1&scale=F&name=STEM   body: the STL (binary or ASCII)
       200  application/zip: <STEM>.FCStd, <STEM>.step, report.json
       422  application/json: report.json, the mesh refused, with the reason ("... crosses itself ...")
       400  bad parameters or an empty body          413  body over FC_CONVERT_MAX_BYTES
       503  another conversion is running (Retry-After)   504  timed out (FC_CONVERT_TIMEOUT)
       500  the converter crashed (no report)
  GET  /healthz   200 {"ok": true}

One conversion at a time (FreeCAD is memory-hungry, and the pod's memory limit is sized for one). Each runs in its
own temp directory, deleted afterwards, with HOME pointed there (FreeCAD writes its user config at start), so the
root filesystem can be read-only. The STL is untrusted input to FreeCAD's C++ parser: run this non-root, with no
egress, behind a NetworkPolicy that lets in only fc-viewer.

Settings (environment):
  FC_CONVERT_HOST [0.0.0.0]   FC_CONVERT_PORT [8645]
  FC_CONVERT_FREECADCMD [freecadcmd]   the FreeCAD command-line binary
  FC_CONVERT_TIMEOUT [300]             seconds per conversion; the process group is killed after it
  FC_CONVERT_MAX_BYTES [104857600]     largest STL accepted (100 MiB)
  FC_CONVERT_MAX_FACETS [50000]        refused above this: time grows faster than the count (40k: ~160 s)
  FC_CONVERT_WORK [system temp]        where the per-request directories go
"""
import io, json, os, re, shutil, signal, subprocess, sys, tempfile, threading, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "convert_fc.py")
LOCK = threading.Lock()


def setting(name, default, kind=str):
    v = os.environ.get(name)
    return default if v in (None, "") else kind(v)


def params(query):
    """the request's options, checked; -> dict, or raises ValueError with what is wrong"""
    q = {k: v[-1] for k, v in parse_qs(query, keep_blank_values=True).items()}
    unknown = set(q) - {"repair", "refine", "scale", "name"}
    if unknown: raise ValueError(f"unknown parameter(s): {', '.join(sorted(unknown))}")
    out = {}
    for k, default in (("repair", "0"), ("refine", "1")):
        v = q.get(k, default)
        if v not in ("0", "1"): raise ValueError(f"{k} must be 0 or 1, not {v!r}")
        out[k] = v
    if q.get("scale"):
        try: sc = float(q["scale"])
        except ValueError: raise ValueError(f"scale must be a number, not {q['scale']!r}")
        if not 1e-6 < sc < 1e6: raise ValueError(f"scale {sc} is out of range")
        out["scale"] = repr(sc)
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", q.get("name") or "part").strip("._") or "part"
    out["name"] = name[:80]
    return out


def convert(stl_bytes, opts):
    """run one conversion; -> (http status, content type, body bytes)"""
    work = tempfile.mkdtemp(prefix="fc-convert-", dir=setting("FC_CONVERT_WORK", None))
    try:
        stl = os.path.join(work, "input.stl")
        with open(stl, "wb") as f: f.write(stl_bytes)
        out = os.path.join(work, "out"); os.mkdir(out)
        env = {k: v for k, v in os.environ.items() if not k.startswith("FCC_")}
        env.update(HOME=work, FCC_IN=stl, FCC_OUT=out, FCC_STEM=opts["name"], FCC_REPAIR=opts["repair"],
                   FCC_REFINE=opts["refine"], FCC_MAX_FACETS=str(setting("FC_CONVERT_MAX_FACETS", 50000, int)))
        if "scale" in opts: env["FCC_SCALE"] = opts["scale"]
        timeout = setting("FC_CONVERT_TIMEOUT", 300, float)
        cmd = [setting("FC_CONVERT_FREECADCMD", "freecadcmd"), SCRIPT]
        p = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, start_new_session=True)
        try:
            tail = p.communicate(timeout=timeout)[0][-4000:].decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL); p.communicate()
            return 504, "application/json", jbytes({"ok": False, "reason": f"timed out after {timeout:g} s"})
        finally:
            try: os.killpg(p.pid, signal.SIGKILL)       # anything the job left running
            except ProcessLookupError: pass
        rp = os.path.join(out, "report.json")
        if not os.path.exists(rp):
            return 500, "application/json", jbytes({"ok": False, "reason": f"converter crashed (exit {p.returncode})",
                                                    "log": tail.splitlines()[-20:]})
        with open(rp, "rb") as f: report = json.load(f)
        if not report.get("ok"):
            return 422, "application/json", jbytes(report)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for fn in report["files"] + ["report.json"]:
                z.write(os.path.join(out, fn), fn)
        return 200, "application/zip", buf.getvalue()
    finally:
        shutil.rmtree(work, ignore_errors=True)


def jbytes(o):
    return (json.dumps(o, indent=1) + "\n").encode()


class Handler(BaseHTTPRequestHandler):
    server_version = "fc-convert"

    def send(self, status, ctype, body, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def fail(self, status, reason, extra=None):
        self.send(status, "application/json", jbytes({"ok": False, "reason": reason}), extra)

    def do_GET(self):
        if urlsplit(self.path).path == "/healthz":
            return self.send(200, "application/json", jbytes({"ok": True}))
        self.fail(404, "not found")

    def do_POST(self):
        u = urlsplit(self.path)
        if u.path != "/convert": return self.fail(404, "not found")
        try: opts = params(u.query)
        except ValueError as e: return self.fail(400, str(e))
        try: n = int(self.headers.get("Content-Length") or "0")
        except ValueError: return self.fail(400, "bad Content-Length")
        if n <= 0: return self.fail(400, "send the STL as the request body")
        limit = setting("FC_CONVERT_MAX_BYTES", 100 * 1024 * 1024, int)
        if n > limit:
            self.close_connection = True
            return self.fail(413, f"STL is {n} bytes; the limit is {limit}")
        body = self.rfile.read(n)
        if not LOCK.acquire(blocking=False):
            return self.fail(503, "another conversion is running", {"Retry-After": "10"})
        try:
            status, ctype, out = convert(body, opts)
        finally:
            LOCK.release()
        headers = {"Content-Disposition": f'attachment; filename="{opts["name"]}.zip"'} if status == 200 else None
        self.send(status, ctype, out, headers)

    def log_message(self, fmt, *args):
        sys.stderr.write("fc-convert: %s %s\n" % (self.address_string(), fmt % args))


def main():
    host, port = setting("FC_CONVERT_HOST", "0.0.0.0"), setting("FC_CONVERT_PORT", 8645, int)
    srv = ThreadingHTTPServer((host, port), Handler)
    sys.stderr.write(f"fc-convert: listening on {host}:{port}\n")
    srv.serve_forever()


if __name__ == "__main__":
    main()
