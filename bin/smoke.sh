#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Start-up check of an fc-convert image, run the way the pod runs it: read-only root, /tmp a tmpfs, uid 1000,
# no network. Converts a cube (200, a zip with .FCStd + .step) and an open cube (422, "not closed").
# Last line SMOKE-OK only if every check passed.   bin/smoke.sh <image>
set -eu
img=$1
here=$(cd "$(dirname "$0")/.." && pwd)
name=fc-convert-smoke-$$
docker run -d --name "$name" --read-only --tmpfs /tmp:rw,size=512m --user 1000:1000 --network none \
  --memory 2g "$img" >/dev/null
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT
# The container has no network: talk to it from inside, with its own python.
docker exec -i "$name" python3 - < "$here/bin/smoke_client.py"
