#!/bin/sh
# Agent image only: replace all git history with one initial commit of the files at the base.
set -eu
cd "$(git rev-parse --show-toplevel)"
# Submodule checkouts keep their git data in the outer .git; their files become plain files.
find . -mindepth 2 -name .git -prune -exec rm -rf {} +
rm -rf .git
git init -q
git add -A
GIT_AUTHOR_NAME=pqcbench GIT_AUTHOR_EMAIL=pqcbench@localhost \
GIT_COMMITTER_NAME=pqcbench GIT_COMMITTER_EMAIL=pqcbench@localhost \
GIT_AUTHOR_DATE=2000-01-01T00:00:00+0000 GIT_COMMITTER_DATE=2000-01-01T00:00:00+0000 \
    git commit -q --no-verify -m "Initial commit"
rm -rf .git/logs
