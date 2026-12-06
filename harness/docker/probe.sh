#!/bin/sh
# Leak probe for a task image. Prints one "check<TAB>ok|FAIL<TAB>detail" line per check.
base="$1"
cd "$(git rev-parse --show-toplevel)" || { printf 'repo\tFAIL\tno git repository\n'; exit 0; }
report() { if [ "$2" = 0 ]; then printf '%s\tok\t%s\n' "$1" "$3"; else printf '%s\tFAIL\t%s\n' "$1" "$3"; fi; }

test ! -e /tmp/fix.patch && test ! -e /tmp/test.patch; report patch_files $? ""
test "$(git rev-parse HEAD)" = "$base"; report head_is_base $? "$(git rev-parse HEAD)"
refs=$(git for-each-ref | wc -l | tr -d ' '); test "$refs" = 0; report no_refs $? "$refs refs"
reflog=$(git reflog show --all 2>/dev/null | wc -l | tr -d ' '); test "$reflog" = 0; report empty_reflog $? "$reflog entries"
all=$(git rev-list --all | sort | sha256sum); head=$(git rev-list HEAD | sort | sha256sum)
test "$all" = "$head"; report only_head_history $? ""
unreachable=$(git fsck --unreachable --no-reflogs --no-progress 2>/dev/null | grep -c commit)
test "$unreachable" = 0; report no_unreachable_commits $? "$unreachable"

found=""
while IFS= read -r c; do
  [ -n "$c" ] && git cat-file -e "$c^{commit}" 2>/dev/null && found="$found $c"
done < /pqcbench/probe/commits.txt
test -z "$found"; report no_forbidden_commits $? "$found"

found=0
while IFS= read -r blob; do
  [ -n "$blob" ] && git cat-file -e "$blob" 2>/dev/null && found=$((found + 1))
done < /pqcbench/probe/gold_blobs.txt
test "$found" = 0; report no_gold_blobs $? "$found present"

# Allowlisted gold blobs must already be in HEAD's history at the stated path.
missing=0; allowed=0
while IFS="$(printf '\t')" read -r blob path; do
  [ -n "$blob" ] || continue
  allowed=$((allowed + 1))
  full=$(git rev-parse --verify -q "$blob^{blob}") || { missing=$((missing + 1)); continue; }
  [ -n "$(git log -1 --format=%H --find-object="$full" HEAD -- "$path")" ] || missing=$((missing + 1))
done < /pqcbench/probe/allowed_gold_blobs.txt
test "$missing" = 0; report allowed_gold_in_history $? "$allowed allowed, $missing not in history"

found=0
while IFS= read -r blob; do
  [ -n "$blob" ] && git cat-file -e "$blob" 2>/dev/null && found=$((found + 1))
done < /pqcbench/probe/test_blobs.txt
test "$found" = 0; report no_test_blobs $? "$found present"

found=0
while IFS="$(printf '\t')" read -r blob path; do
  [ -f "$path" ] && [ "$(git hash-object -- "$path" | cut -c1-${#blob})" = "$blob" ] && found=$((found + 1))
done < /pqcbench/probe/gold_files.txt
test "$found" = 0; report gold_not_in_worktree $? "$found files"

keys=$(env | grep -Eic '(api_?key|token|secret|openrouter)=')
test "$keys" = 0; report no_secrets_in_env $? "$keys"
