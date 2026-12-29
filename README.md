# fc-convert

Turn an STL into a checked solid: a FreeCAD file (`.FCStd`) and a STEP file, over HTTP. It is the converter behind
[fc-viewer](https://github.com/dvystrcil/fc-viewer)'s **Make solid** button
([fc-viewer#44](https://github.com/dvystrcil/fc-viewer/issues/44)). fc-viewer calls it over HTTP and stays MIT.
fc-convert runs FreeCAD and is [GPL-3.0-or-later](LICENSE).

An STL is only triangles. It has no solid, no faces a CAD tool can pick, and no units. fc-convert refuses a mesh it
can't make into one valid solid, and says why. It never writes a file it can't vouch for.

```mermaid
flowchart LR
  B[browser] -->|Make solid| V[fc-viewer]
  V -->|POST /convert, the STL| C[fc-convert]
  C -->|freecadcmd convert_fc.py| S[vt350 stl2solid.py]
  C -->|200 zip: .FCStd + .step + report.json<br/>422 report: the reason| V
```

## What the conversion does

The conversion is vt350's
[`platform/freecad/stl2solid.py`](https://github.com/dvystrcil/vt350/blob/main/platform/freecad/stl2solid.py),
with the mesh check of [Print Preflight](https://github.com/dvystrcil/fc-print-preflight). Both are fetched at the commits pinned in
[`platform.lock`](platform.lock). It works in four steps:

1. It checks the mesh: closed, manifold, and not crossing itself. With `repair=1` it first removes duplicates and
   crossing triangles, and fills small holes (up to 10 edges). A bigger opening is a real gap, so it is not patched.
2. It sews one face per triangle into a solid.
3. With `refine=1` (the default), it merges coplanar triangles, so a flat side becomes one face. A curved side
   stays faceted: this does not rebuild real cylinders.
4. It checks the result: one valid solid whose volume matches the mesh's within 0.1 %, and files that read back.

Several closed bodies in one STL are made into one solid each and fused. A part under 1 mm across was almost surely
written in metres. It is refused unless you give a scale.

**Limits:** 50,000 triangles, 100 MiB, 300 s, one conversion at a time. Units are read as millimetres.
Time grows faster than the triangle count. On a curved part (a sphere, where no faces merge), 5,000 triangles take
about 8 s, 20,000 about 45 s and 40,000 about 160 s. Peak memory stays under 1 GB at 40,000.

## API

```
POST /convert?repair=0|1&refine=0|1&scale=F&name=STEM      body: the STL (binary or ASCII)
GET  /healthz
```

| Answer | When | Body |
| --- | --- | --- |
| 200 | converted | zip: `STEM.FCStd`, `STEM.step`, `report.json` |
| 422 | the mesh is refused | `report.json`, with the reason |
| 400 | bad parameters, or an empty body | `{"ok": false, "reason": ...}` |
| 413 | the STL is over the size limit | the same |
| 503 | another conversion is running (`Retry-After: 10`) | the same |
| 504 | timed out | the same |
| 500 | the converter crashed | the same, with the log's tail |

`report.json` for a solid:
`{"ok": true, "files": [...], "solids": 1, "faces": 6, "volume_mm3": 1000.0, "size_mm": [10, 10, 10], "log": [...]}`.

For a refused mesh: `{"ok": false, "reason": "not closed (holes or missing triangles): the mesh is not a closed,
manifold, non-intersecting solid (try repair=1)", "log": [...]}`.

`scale` multiplies the mesh before the checks (1000 for metres, 25.4 for inches). `name` sets the file names; it is
cut to letters, digits, `.`, `_` and `-`.

## Run it

```sh
bin/fetch-platform.sh                       # the converter and the mesh check at platform.lock's commits, into platform/
docker build -t fc-convert .
docker run --rm -p 8645:8645 --read-only --tmpfs /tmp fc-convert
curl --data-binary @part.stl -o part.zip "http://localhost:8645/convert?name=part"
```

Without Docker: `FC_CONVERT_FREECADCMD=<path to freecadcmd> python3 server.py`.

Settings (environment):

| Variable | Default | |
| --- | --- | --- |
| `FC_CONVERT_HOST` / `FC_CONVERT_PORT` | `0.0.0.0` / `8645` | where it listens |
| `FC_CONVERT_FREECADCMD` | `freecadcmd` | the FreeCAD command-line binary |
| `FC_CONVERT_TIMEOUT` | `300` | seconds per conversion; the process group is killed after it |
| `FC_CONVERT_MAX_BYTES` | `104857600` | largest STL accepted |
| `FC_CONVERT_MAX_FACETS` | `50000` | refused above this |
| `FC_CONVERT_WORK` | system temp | where each request's directory goes (deleted afterwards) |

## Security

The STL is untrusted input to FreeCAD's C++ parser. Run the image as uid 1000 (its default), with a read-only root,
`/tmp` as a tmpfs or emptyDir, no egress, and a memory limit. Put a NetworkPolicy in front that lets in only
fc-viewer. Never expose fc-convert to the internet: fc-viewer's public mode offers no conversion.

## Tests

```sh
python3 -m unittest discover -s tests -v                                 # the API against a stub, the fetch script: no FreeCAD
FC_CONVERT_FREECADCMD=<freecadcmd> python3 -m unittest discover -s tests -v   # + the real conversion
bin/smoke.sh <image>                                                     # the image, run the way the pod runs it
```

CI ([`test.yaml`](.github/workflows/test.yaml)) runs all tests with FreeCAD 26.3 from the official AppImage.
It checks the test count, because the FreeCAD tests are only defined when FreeCAD is there.

## Updating the converter

`bin/fetch-platform.sh --bump vt350 <commit>` moves the pin and fetches; `--bump fc-print-preflight <commit>` moves the mesh check's.
vt350 names the oldest Print Preflight it takes, and the converter refuses an older one, so move both if it says so. Open a PR: CI runs the tests on the new code.
The image is built and deployed from [fc-viewer-deploy](https://github.com/dvystrcil/fc-viewer-deploy).

## Licence

[GPL-3.0-or-later](LICENSE), like the vt350 code it runs. FreeCAD is LGPL-2.1-or-later, and its licences are in the
base image under `/licenses/freecad`.
