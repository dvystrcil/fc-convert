#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Fetch the vt350 files named in platform.lock, at its pinned commit, into ./platform/ (gitignored).
# Run before the tests and before `docker build`; refuses a fetched commit that is not the pinned one.
#   bin/fetch-platform.sh               fetch
#   bin/fetch-platform.sh --bump SHA    move the pin to SHA (a full 40-character commit), then fetch
set -eu
cd "$(dirname "$0")/.."
if [ "${1:-}" = "--bump" ]; then
  echo "$2" | grep -Eq '^[0-9a-f]{40}$' || { echo "fetch-platform: --bump needs a full commit sha" >&2; exit 2; }
  sed -i "s/^commit=.*/commit=$2/" platform.lock
fi
repo=$(sed -n 's/^repo=//p' platform.lock)
commit=$(sed -n 's/^commit=//p' platform.lock)
files=$(sed -n 's/^files=//p' platform.lock)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git -C "$tmp" init -q
git -C "$tmp" fetch -q --depth 1 "$repo" "$commit"
got=$(git -C "$tmp" rev-parse FETCH_HEAD)
[ "$got" = "$commit" ] || { echo "fetch-platform: fetched $got, pinned $commit" >&2; exit 1; }
rm -rf platform
for f in $files; do
  mkdir -p "$(dirname "$f")"
  # A path can be a link to another file in vt350 (vt350#465); `git show` would write the link's text. Follow it.
  # The answer is "<sha> blob <size>"; a missing file, or a link to nothing or out of the repository, says so instead.
  found=$(echo "FETCH_HEAD:$f" | git -C "$tmp" cat-file --batch-check --follow-symlinks | head -n 1)
  case "$found" in
    *" blob "*) git -C "$tmp" cat-file blob "${found%% *}" > "$f" ;;
    *) echo "fetch-platform: $f at $commit is not a file, or a link that leads to none in vt350 (git: $found)" >&2; exit 1 ;;
  esac
done
echo "$commit" > platform/COMMIT
echo "fetch-platform: vt350 $commit -> platform/ ($files)"
