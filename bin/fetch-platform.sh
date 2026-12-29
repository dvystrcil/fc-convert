#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Fetch the files that platform.lock names, each source at its pinned commit, into ./platform/ (gitignored).
# Run before the tests and before `docker build`; refuses a fetched commit that is not the pinned one.
#   bin/fetch-platform.sh                    fetch
#   bin/fetch-platform.sh --bump NAME SHA    move one source's pin to SHA (a full 40-character commit), then fetch.
#                                            NAME is the last part of its repo= line, such as vt350
set -eu
cd "$(dirname "$0")/.."
if [ "${1:-}" = "--bump" ]; then
  name=${2:-}
  echo "${3:-}" | grep -Eq '^[0-9a-f]{40}$' || { echo "fetch-platform: --bump needs a name and a full commit sha" >&2; exit 2; }
  awk -v name="$name" -v sha="$3" '
    /^repo=/ { n = split($0, part, "/"); mine = (part[n] == name) }
    /^commit=/ && mine { $0 = "commit=" sha; found = 1 }
    { print }
    END { exit !found }' platform.lock > platform.lock.new \
    || { rm -f platform.lock.new; echo "fetch-platform: no source named $name in platform.lock" >&2; exit 2; }
  mv platform.lock.new platform.lock
fi
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
rm -rf platform
mkdir platform
# one line for each source: repo, commit, the folder its files go into, the files
awk -F= '
  function out() { if (repo != "") print repo, commit, into, files }
  /^repo=/ { out(); repo = $2; commit = ""; into = "."; files = "" }
  /^commit=/ { commit = $2 } /^into=/ { into = $2 } /^files=/ { files = $2 }
  END { out() }' platform.lock > "$tmp/sources"
while read -r repo commit into files; do
  git init -q --bare "$tmp/git"
  git -C "$tmp/git" fetch -q --depth 1 "$repo" "$commit"
  got=$(git -C "$tmp/git" rev-parse FETCH_HEAD)
  [ "$got" = "$commit" ] || { echo "fetch-platform: fetched $got, pinned $commit" >&2; exit 1; }
  for f in $files; do
    mkdir -p "$(dirname "$into/$f")"
    # A path can be a link to another file in the repository (vt350#465); `git show` would write the link's text. Follow it.
    # The answer is "<sha> blob <size>"; a missing file, or a link to nothing or out of the repository, says so instead.
    found=$(echo "FETCH_HEAD:$f" | git -C "$tmp/git" cat-file --batch-check --follow-symlinks | head -n 1)
    case "$found" in
      *" blob "*) git -C "$tmp/git" cat-file blob "${found%% *}" > "$into/$f" ;;
      *) echo "fetch-platform: $f at $commit is not a file, or a link that leads to none in ${repo##*/} (git: $found)" >&2; exit 1 ;;
    esac
  done
  echo "$commit" >> platform/COMMIT
  echo "fetch-platform: ${repo##*/} $commit -> $into ($files)"
  rm -rf "$tmp/git"
done < "$tmp/sources"
[ -s platform/COMMIT ] || { echo "fetch-platform: no source in platform.lock" >&2; exit 1; }
