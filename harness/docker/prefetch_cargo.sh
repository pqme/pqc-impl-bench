#!/bin/sh
# Fill the Cargo cache for base + gold + tests, then restore every touched path to the base.
# Patches are read from the mounted /pqcbench/patches and never stored in the image.
set -eu
base="$1"
cd "$(git rev-parse --show-toplevel)"
lock_backup=""
if [ -e Cargo.lock ]; then lock_backup=/tmp/pqcbench-Cargo.lock; cp -p Cargo.lock "$lock_backup"; fi
git apply /pqcbench/patches/test.patch
git apply /pqcbench/patches/fix.patch
cargo fetch
while IFS= read -r path; do
  [ -n "$path" ] || continue
  if git cat-file -e "$base:$path" 2>/dev/null; then
    git checkout -q "$base" -- "$path"
  else
    rm -rf -- "$path"
  fi
done < /pqcbench/patches/paths.txt
if [ -n "$lock_backup" ]; then mv "$lock_backup" Cargo.lock; else rm -f Cargo.lock; fi
git diff --quiet "$base" || { echo "tracked files differ from base after prefetch" >&2; exit 5; }
