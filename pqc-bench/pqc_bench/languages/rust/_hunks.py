"""Peeling a mixed src file into its implementation and test halves."""

from __future__ import annotations

import re

from pqc_bench.diffs import (
    file_header,
    hunk_header,
    hunks,
)
from ._policy import _is_atomic_file_change
# A hunk is a *test* hunk when its section heading or body shows a test scope.
_HEADING_TEST = re.compile(
    r"\b(?:pub\s+)?mod\s+(?:\w+_)?tests?\b|#\[\s*cfg\s*\(\s*test\s*\)\s*\]|#\[\s*test\s*\]"
)


_BODY_TEST = re.compile(
    r"^[-+ ].*(?:#\[\s*cfg\s*\(\s*test\s*\)\s*\]|#\[\s*(?:[\w:]+::)?test\b|"
    r"\bmod\s+(?:\w+_)?tests?\s*\{|(?:_|\b)tests?::|\bproptest!|\bquickcheck!|\brstest\b)"
)


# A *changed* line (its content, prefix stripped) that is test-support, i.e.
# production code that only affects whether the tests compile, never whether an
# assertion passes: trait-derive edits. Kept deliberately narrow; the build
# oracle catches anything this misses.
_TEST_SUPPORT = re.compile(r"^#\[\s*derive\s*\(")


def _is_test_hunk(hunk: str) -> bool:
    *_, heading = hunk_header(hunk)
    if _HEADING_TEST.search(heading):
        return True
    return any(_BODY_TEST.match(line) for line in hunk.split("\n"))


def _split_mixed_hunk(hunk: str) -> list[tuple[str, str]]:
    """Split one production hunk into disjoint (category, hunk_text) sub-hunks.

    category is "test" (test-support derive change) or "fix" (logic). When a
    hunk holds both, it is cut at the midpoint of the context run separating the
    two change groups, so each side gets a self-contained hunk with matching
    context (disjoint line ranges → both apply cleanly in sequence).
    """
    old_start, _, new_start, _, heading = hunk_header(hunk)
    body = hunk.split("\n")[1:]
    # Drop a trailing empty string produced by the split's final newline.
    while body and body[-1] == "":
        body.pop()

    # Annotate every body line with its old/new line number and category.
    old_ln, new_ln = old_start, new_start
    rows: list[dict] = []
    for i, line in enumerate(body):
        kind = line[:1]
        cat = None
        if kind in ("+", "-"):
            cat = "fix"
            if _TEST_SUPPORT.match(line[1:].strip()):
                # A `#[derive(...)]` is only test-support when it annotates
                # PRE-EXISTING code (the next line is context) — e.g. a Debug
                # derive added above an existing struct that the new test needs.
                # The same derive added above NEW code (the next line is also
                # `+`) is part of that new production item and must stay with the
                # fix; peeling it would orphan a fragment inside the fix's added
                # block and break the test-first/fix-second split.
                nxt = body[i + 1] if i + 1 < len(body) else ""
                cat = "test" if (kind == "-" or nxt[:1] == " ") else "fix"
        rows.append({"line": line, "kind": kind, "cat": cat,
                     "old": old_ln if kind in (" ", "-") else None,
                     "new": new_ln if kind in (" ", "+") else None,
                     # old/new cursor *before* this row, defined for every row so
                     # a pure-insertion (or pure-deletion) segment can still anchor
                     # its header on the correct axis.
                     "old_before": old_ln, "new_before": new_ln})
        if kind in (" ", "-"):
            old_ln += 1
        if kind in (" ", "+"):
            new_ln += 1

    change_cats = {r["cat"] for r in rows if r["cat"] is not None}
    if len(change_cats) <= 1:
        # Pure hunk: whole thing is one category (logic if no derive markers).
        cat = "test" if change_cats == {"test"} else "fix"
        return [(cat, hunk if hunk.endswith("\n") else hunk + "\n")]

    # Mixed: assign each context line to the nearest change group, cutting
    # context runs between differing groups at their midpoint.
    change_idx = [i for i, r in enumerate(rows) if r["cat"] is not None]
    for i, r in enumerate(rows):
        if r["cat"] is not None:
            continue
        prev = max((j for j in change_idx if j < i), default=None)
        nxt = min((j for j in change_idx if j > i), default=None)
        if prev is None:
            r["cat"] = rows[nxt]["cat"]
        elif nxt is None:
            r["cat"] = rows[prev]["cat"]
        elif rows[prev]["cat"] == rows[nxt]["cat"]:
            r["cat"] = rows[prev]["cat"]
        else:
            r["cat"] = rows[prev]["cat"] if (i - prev) <= (nxt - i) else rows[nxt]["cat"]

    # Coalesce consecutive same-category rows into segments → one hunk each.
    out: list[tuple[str, str]] = []
    seg: list[dict] = []

    def flush() -> None:
        if not seg:
            return
        o_lines = [r for r in seg if r["kind"] in (" ", "-")]
        n_lines = [r for r in seg if r["kind"] in (" ", "+")]
        # A segment with context/deletions starts at its first old line; a pure
        # insertion owns no old line, so anchor it after the preceding old line
        # (git's `-X,0` convention) via the old cursor at the segment start.
        # Symmetric for a pure deletion on the new side. The old fallback used the
        # *other* axis's number, yielding impossible headers like `@@ -158,0 …`
        # (a new-line number as an old start) that `git apply` rejects.
        o_start = o_lines[0]["old"] if o_lines else max(seg[0]["old_before"] - 1, 0)
        n_start = n_lines[0]["new"] if n_lines else max(seg[0]["new_before"] - 1, 0)
        hdr = f"@@ -{o_start},{len(o_lines)} +{n_start},{len(n_lines)} @@{heading}"
        out.append((seg[0]["cat"], hdr + "\n" + "\n".join(r["line"] for r in seg) + "\n"))

    for r in rows:
        if seg and r["cat"] != seg[0]["cat"]:
            flush()
            seg = []
        seg.append(r)
    flush()
    return out


def split_rust_file(file_diff: str) -> tuple[str | None, str | None]:
    """Split ONE file's diff (with header) into (fix_diff, test_diff)."""
    header = file_header(file_diff)
    if _is_atomic_file_change(header):
        # A newly-created, deleted, or renamed source file cannot be divided
        # into independent test/fix hunks: both sides would try to perform the
        # same file-level operation. Keep it atomic and let path-level
        # classification decide before this function.
        return file_diff.rstrip("\n") + "\n", None

    fix_hunks: list[str] = []
    test_hunks: list[str] = []
    for hunk in hunks(file_diff):
        if _is_test_hunk(hunk):
            test_hunks.append(hunk if hunk.endswith("\n") else hunk + "\n")
            continue
        for cat, sub in _split_mixed_hunk(hunk):
            (test_hunks if cat == "test" else fix_hunks).append(sub)

    # `git apply` requires a file's hunks in ascending old-line order; splitting a
    # mixed hunk can route interleaved fix/test segments to the two sides out of
    # order, so sort each side by old start (stable: ties keep body order).
    fix_hunks.sort(key=lambda h: hunk_header(h)[0])
    test_hunks.sort(key=lambda h: hunk_header(h)[0])

    fix = header + "\n" + "".join(fix_hunks) if fix_hunks else None
    test = header + "\n" + "".join(test_hunks) if test_hunks else None
    return fix, test
