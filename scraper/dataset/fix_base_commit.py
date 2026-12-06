#!/usr/bin/env python3
"""Migrate stale `base_commit` values in already-generated dataset JSONL files.

WHY
---
The scraper derived `base_commit` from `mergeCommit.parents[0]`, which is the true
base only for a real *two-parent* merge commit. Rebase / squash / fast-forward /
merge-queue merges produce a *single-parent* "merge commit" whose parent is one of
the PR's own replayed commits — already containing the PR's changes — so
`base_commit` landed *after* the diff and the patches don't apply. `search_prs.ts`
now guards this (and `mergeRows()` prefers the fresh value), but rows produced
before the fix still carry the stale value, and this script repairs them in place.

RULE (mirrors the corrected scraper)
------------------------------------
    base_commit = parents[0]   if the merge commit has >= 2 parents (true merge)
                = baseRefOid    otherwise (single/zero-parent: rebase/squash/ff)

It only re-checks rows where `base_commit != baseRefOid` (a row already equal to
`baseRefOid` was produced by the fallback, which the corrected rule agrees with),
and queries the merge commit's parents with `gh api` (no clone). Changes are
applied with a *surgical* string replacement of just the `base_commit` value, so
the rest of each line is preserved byte-for-byte.

SAFETY
------
Dry-run by default — prints what it would change and exits without writing. Pass
`--write` to apply; the original file is copied to `<file>.bak` first. Requires an
authenticated `gh` CLI.

USAGE
-----
    # audit (no changes):
    python3 scraper/dataset/fix_base_commit.py filters/v8/rust_single_language.kept_prs.jsonl
    # apply:
    python3 scraper/dataset/fix_base_commit.py --write filters/v8/rust_single_language.kept_prs.jsonl
    # multiple files:
    python3 scraper/dataset/fix_base_commit.py --write a.jsonl b.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

SHA_RE = r"[0-9a-fA-F]{7,40}"


def _gh_available() -> bool:
    try:
        subprocess.run(["gh", "auth", "status"], capture_output=True, check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def merge_parents(repo: str, sha: str, cache: dict) -> list[str] | None:
    """Parent SHAs of a commit via `gh api`; None on failure. Cached."""
    key = (repo, sha)
    if key in cache:
        return cache[key]
    try:
        out = subprocess.run(
            ["gh", "api", f"repos/{repo}/commits/{sha}", "--jq", "[.parents[].sha]"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        parents = json.loads(out) if out else []
    except subprocess.CalledProcessError as exc:
        err = (exc.stderr or "").strip().splitlines()
        print(f"    ! gh api failed for {repo}@{sha[:10]}: {err[-1] if err else exc}",
              file=sys.stderr)
        parents = None
    cache[key] = parents
    return parents


def corrected_base(row: dict, cache: dict) -> tuple[str | None, str]:
    """Return (correct_base_or_None, reason)."""
    bc = row.get("base_commit")
    bro = row.get("baseRefOid")
    mc = row.get("mergeCommitOid")
    if not bc:
        return None, "row has no base_commit"
    if bc == bro:
        return bc, "already == baseRefOid (fallback path; correct)"
    if not mc:
        # Corrected rule: no merge commit -> 0 parents -> baseRefOid.
        return (bro, "no mergeCommitOid -> baseRefOid") if bro else (None, "no mergeCommitOid and no baseRefOid")
    parents = merge_parents(row["repo"], mc, cache)
    if parents is None:
        return None, "gh query failed"
    if len(parents) >= 2:
        return parents[0], f"true merge ({len(parents)} parents) -> parents[0]"
    if not bro:
        return None, f"{len(parents)}-parent merge but no baseRefOid"
    return bro, f"{len(parents)}-parent merge (rebase/squash/ff) -> baseRefOid"


def patch_base_commit(raw_line: str, old_sha: str, new_sha: str) -> tuple[str, int]:
    """Replace only the base_commit value in one raw JSONL line (format-preserving)."""
    pat = re.compile(r'("base_commit"\s*:\s*)"' + re.escape(old_sha) + r'"')
    return pat.subn(r'\1"' + new_sha + '"', raw_line, count=1)


def process(path: Path, write: bool, cache: dict) -> int:
    if not path.exists():
        print(f"skip (missing): {path}")
        return 0
    out_lines: list[str] = []
    changed = undetermined = 0
    for raw in path.read_text(encoding="utf-8").splitlines(keepends=True):
        if not raw.strip():
            out_lines.append(raw)
            continue
        row = json.loads(raw)
        iid = row.get("instance_id") or f'{row.get("repo")}-{row.get("number")}'
        new_base, reason = corrected_base(row, cache)
        old_base = row.get("base_commit")
        if new_base is None:
            undetermined += 1
            print(f"  ?? {iid}: undetermined ({reason}); leaving {str(old_base)[:10]}")
            out_lines.append(raw)
            continue
        if new_base == old_base:
            out_lines.append(raw)
            continue
        patched, n = patch_base_commit(raw, old_base, new_base)
        if n != 1:
            undetermined += 1
            print(f"  ?? {iid}: could not locate base_commit value in raw line; skipped")
            out_lines.append(raw)
            continue
        changed += 1
        print(f"  ✎ {iid}: {old_base[:10]} -> {new_base[:10]}  [{reason}]")
        out_lines.append(patched)
    verb = "changed" if write else "would change"
    print(f"{path}: {changed} {verb}, {undetermined} undetermined")
    if write and changed:
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
        path.write_text("".join(out_lines), encoding="utf-8")
        print(f"  wrote {path} (backup: {path.with_suffix(path.suffix + '.bak')})")
    return changed


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", type=Path, help="dataset JSONL file(s) to migrate")
    ap.add_argument("--write", action="store_true",
                    help="apply changes in place (keeps a .bak); default is dry-run")
    args = ap.parse_args()

    if not _gh_available():
        print("error: `gh` CLI not found or not authenticated (run `gh auth login`).",
              file=sys.stderr)
        return 2

    cache: dict = {}
    total = sum(process(p, args.write, cache) for p in args.files)
    print(f"\nTotal: {total} row(s) {'updated' if args.write else 'would be updated'} "
          f"(dry-run={not args.write}).")
    if total and not args.write:
        print("Re-run with --write to apply.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
