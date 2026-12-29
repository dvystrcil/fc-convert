# SPDX-License-Identifier: GPL-3.0-or-later
# fc-convert: STL -> checked solid (.FCStd + .step) over HTTP (server.py), on FreeCAD.
#
#   bin/fetch-platform.sh                    # vt350's converter + Print Preflight's mesh check, at platform.lock's commits
#   docker build -t fc-convert .
#   docker run --rm -p 8645:8645 --read-only --tmpfs /tmp fc-convert
#   bin/smoke.sh fc-convert                  # the start-up check the deploy build runs
#
# FROM the batch lane's FreeCAD image (FreeCAD 26.3, the official AppImage, sha256-pinned and extracted; uid 1000):
# the same FreeCAD the vt350 tests and the lane use. It also carries xvfb, Fasteners and the batch runner, which
# this does not need; a slimmer base is a later step. Override BASE to pull through another registry name.
ARG BASE=harbor.sirddail.net/ai/gpu-batch-freecad:0.0.54@sha256:a447dc1e58c4aa32443583f8e5ee8d439bc26ddb2d76f6a6a676a95522e25b9a
FROM ${BASE}

USER root
WORKDIR /app
COPY LICENSE server.py convert_fc.py platform.lock /app/
COPY platform/ /app/platform/
RUN set -eu; \
    test -s /app/platform/freecad/stl2solid.py; \
    test -s /app/platform/print-preflight/print_preflight/chain/meshcheck.py; \
    test "$(sed -n 's/^commit=//p' /app/platform.lock)" = "$(cat /app/platform/COMMIT)"; \
    chmod -R a+rX /app

# HOME: FreeCAD writes its user config at start; server.py points HOME at each request's own temp directory, and
# this one is only for anything run by hand. With --read-only, /tmp must be a tmpfs / emptyDir.
ENV FC_CONVERT_FREECADCMD=/usr/local/bin/freecadcmd \
    FC_CONVERT_PORT=8645 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp
USER 1000:1000
EXPOSE 8645
ENTRYPOINT ["python3", "/app/server.py"]
LABEL org.opencontainers.image.title="fc-convert" \
      org.opencontainers.image.description="STL to a checked FreeCAD solid (.FCStd + .step) over HTTP" \
      org.opencontainers.image.licenses="GPL-3.0-or-later" \
      org.opencontainers.image.source="https://github.com/dvystrcil/fc-convert"
