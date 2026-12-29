# SPDX-License-Identifier: GPL-3.0-or-later
# convert_fc.py: one STL -> a checked solid as <stem>.FCStd + <stem>.step, and report.json. Run by server.py, one
# freecadcmd process per request, in that request's own work directory:
#
#   FCC_IN=<part.stl> FCC_OUT=<dir> FCC_STEM=<name> freecadcmd convert_fc.py
#   optional: FCC_REPAIR=1  FCC_REFINE=0  FCC_SCALE=1000  FCC_MAX_FACETS=200000
#   PLATFORM_FREECAD=<vt350's platform/freecad> (default: ./platform/freecad beside this file, and Print Preflight, whose
#   mesh check stl2solid.py uses, from ./platform/print-preflight; PRINT_PREFLIGHT names another folder)
#
# The conversion is vt350's platform/freecad/stl2solid.py (pinned by platform.lock): it refuses a mesh that is not
# closed, manifold and free of self-crossings, sews one face per triangle into a solid, merges coplanar triangles,
# and checks the volume and the written files. This file only drives it and writes the report:
#   {"ok": true,  "files": [...], "solids": 1, "faces": N, "volume_mm3": V, "size_mm": [x, y, z], "log": [...]}
#   {"ok": false, "reason": "<stl2solid's FAILED line>", "log": [...]}
# report.json is always written, also when this script itself fails; server.py treats a missing one as a crash.
import json, os, re, sys, traceback

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
if "PLATFORM_FREECAD" not in os.environ: os.environ.setdefault("PRINT_PREFLIGHT", os.path.join(HERE, "platform", "print-preflight"))
sys.path.insert(0, os.environ.get("PLATFORM_FREECAD", os.path.join(HERE, "platform", "freecad")))


def write_report(out, report):
    with open(os.path.join(out, "report.json"), "w") as f:
        json.dump(report, f, indent=1)


API_NAMES = (("STL2SOLID_REPAIR=1", "repair=1"), ("STL2SOLID_SCALE=", "scale="),
             ("platform/mesh/stl_fix.sh can try MeshFix", "a deeper repair (MeshFix, vt350's platform/mesh/stl_fix.sh) "
              "may fix it outside this service"))


def reason(lines, stl_name):
    """the refusal in words for the person who uploaded the STL: what the mesh check found (from stl2solid's last
    'read' or 'after repair' line), then stl2solid's own FAILED line, with the API's option names in it"""
    line = next((l for l in reversed(lines) if "FAILED" in l), "FAILED: refused")
    why = line.split("FAILED", 1)[-1].lstrip(": ").strip().replace(stl_name + ": ", "", 1)
    for env, api in API_NAMES: why = why.replace(env, api)
    check = next((l for l in reversed(lines) if l.strip().startswith(("read ", "after repair:"))), "")
    found = []
    if "closed False" in check: found.append("not closed (holes or missing triangles)")
    if "manifold False" in check: found.append("not manifold (edges shared by more than two triangles)")
    m = re.search(r"self-intersecting True( \((\d+) crossings\))?", check)
    if m: found.append(f"crosses itself ({m.group(2)} crossings)" if m.group(2) else "crosses itself")
    return (f"{'; '.join(found)}: " if found else "") + why


def run():
    stl, out, stem = os.environ["FCC_IN"], os.environ["FCC_OUT"], os.environ.get("FCC_STEM", "part")
    lines = []
    work = os.path.dirname(os.path.abspath(stl)) + os.sep
    def log(line):
        lines.append(line.replace(work, ""))           # the report names files, not the server's work paths
        os.write(1, (line + "\n").encode())
    report = {"ok": False, "reason": "", "log": lines}
    try:
        import Part
        import stl2solid
        scale = os.environ.get("FCC_SCALE")
        ok, targets = stl2solid.convert(
            stl, os.path.join(out, stem),
            do_repair=os.environ.get("FCC_REPAIR") == "1",
            refine=os.environ.get("FCC_REFINE", "1") != "0",
            max_facets=int(os.environ.get("FCC_MAX_FACETS", stl2solid.MAX_FACETS)),
            scale=float(scale) if scale else None,
            log=log)
        if ok:
            step = next(t for t in targets if t.lower().endswith((".step", ".stp")))
            s = Part.read(step)
            b = s.BoundBox
            report.update(ok=True, files=[os.path.basename(t) for t in targets], solids=len(s.Solids),
                          faces=len(s.Faces), volume_mm3=round(s.Volume, 3),
                          size_mm=[round(b.XLength, 3), round(b.YLength, 3), round(b.ZLength, 3)])
        else:
            report["reason"] = reason(lines, os.path.basename(stl))
    except Exception as e:
        report.update(ok=False, reason=f"converter error: {e}")
        log("".join(traceback.format_exception(e)))
    write_report(out, report)
    return 0 if report["ok"] else 1


if os.environ.get("FCC_IN"):
    code = run()
    os._exit(code)      # freecadcmd can hang or lose output on a normal exit (vt350 LESSONS.md)
