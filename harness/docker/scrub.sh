#!/bin/sh
# Leave only the base commit: detached HEAD, no refs, remotes, stashes or reflogs.
# Untracked files are kept on purpose: images carry pre-built artifacts.
set -eu
base="$1"
rm -f /tmp/test.patch /tmp/fix.patch
top=$(git rev-parse --show-toplevel)
cd "$top"
gitdir=$(git rev-parse --absolute-git-dir)
test ! -s "$gitdir/objects/info/alternates" || { echo "alternates present" >&2; exit 3; }
test "$(git rev-parse HEAD)" = "$base" || { echo "HEAD is not the base commit" >&2; exit 4; }
git update-ref --no-deref HEAD "$base"
for remote in $(git remote); do git remote remove "$remote"; done
git stash clear 2>/dev/null || true
git for-each-ref --format='%(refname)' | while read -r ref; do git update-ref -d "$ref"; done
rm -f "$gitdir/FETCH_HEAD" "$gitdir/ORIG_HEAD" "$gitdir/MERGE_HEAD" "$gitdir/CHERRY_PICK_HEAD" \
      "$gitdir/packed-refs"
git worktree prune
git reflog expire --expire=now --expire-unreachable=now --all
rm -rf "$gitdir/logs" "$gitdir/refs/original"
git -c gc.reflogExpire=now -c gc.reflogExpireUnreachable=now gc --prune=now --quiet
test -z "$(git for-each-ref)"
