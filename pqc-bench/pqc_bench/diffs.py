"""Generic unified-diff mechanics, language-agnostic.

These are the *mechanics* of slicing and reassembling `git` unified diffs —
finding file sections and hunks, parsing/rebuilding headers, merging same-file
diffs — plus `is_test_path`, the path-only test classifier shared with the
dataset pipeline. They carry no language *policy* (what counts as a test hunk or
a test-support change); that lives in `pqc_bench.languages.*`.
"""

from __future__ import annotations

import re

_DIFF_AT = re.compile(r"^(?=diff --git )", re.M)
_HUNK_AT = re.compile(r"^(?=@@ )", re.M)
_HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")


def file_path(file_diff: str) -> str:
    """The `b/` path of a single file diff (the post-image filename)."""
    m = re.search(r"^diff --git a/\S+ b/(\S+)", file_diff, re.M)
    return m.group(1) if m else "?"


def file_header(file_diff: str) -> str:
    """The `diff --git`/index/---/+++ preamble, before the first @@ hunk."""
    parts = _HUNK_AT.split(file_diff, maxsplit=1)
    return parts[0].rstrip("\n")


def hunks(file_diff: str) -> list[str]:
    """The `@@ … @@` hunk chunks of one file diff (header excluded)."""
    return [p for p in _HUNK_AT.split(file_diff) if p.startswith("@@")]


def hunk_header(hunk: str) -> tuple[int, int, int, int, str]:
    """Parse `@@ -o,oc +n,nc @@ heading` → (o, oc, n, nc, heading)."""
    m = _HUNK_HEADER.match(hunk.split("\n", 1)[0])
    if not m:
        raise ValueError(f"bad hunk header: {hunk[:60]!r}")
    old_start = int(m.group(1))
    old_count = int(m.group(2) or "1")
    new_start = int(m.group(3))
    new_count = int(m.group(4) or "1")
    return old_start, old_count, new_start, new_count, m.group(5)


def split_file_diffs(text: str) -> list[str]:
    """Split a multi-file patch into its individual `diff --git` sections."""
    return [fd for fd in _DIFF_AT.split(text) if fd.strip()]


def diff_header(path: str, status: str, previous_filename: str | None = None) -> str:
    """Rebuild a `diff --git` preamble for one file (mirror of the TS synthesizer)."""
    old = previous_filename or path
    new = path
    lines = [f"diff --git a/{old} b/{new}"]
    if status == "added":
        lines += ["new file mode 100644", "--- /dev/null", f"+++ b/{new}"]
    elif status == "removed":
        lines += ["deleted file mode 100644", f"--- a/{old}", "+++ /dev/null"]
    elif status == "renamed":
        lines += [f"rename from {old}", f"rename to {new}", f"--- a/{old}", f"+++ b/{new}"]
    else:
        lines += [f"--- a/{old}", f"+++ b/{new}"]
    return "\n".join(lines)


def pure_rename_diff(path: str, previous_filename: str) -> str:
    """A body-less 100%-similarity rename hunk in git's native format.

    A file the PR only *renames* (e.g. `foo.rs` -> `foo.rs.todo`) carries no patch
    body from the GitHub API, so the file-level splitters would otherwise drop it
    and the frozen patch would not represent the PR. Emit the rename in the exact
    shape `git apply` accepts for a content-free move (no `---`/`+++`/hunks):

        diff --git a/OLD b/NEW
        similarity index 100%
        rename from OLD
        rename to NEW
    """
    return (
        f"diff --git a/{previous_filename} b/{path}\n"
        f"similarity index 100%\n"
        f"rename from {previous_filename}\n"
        f"rename to {path}"
    )


def merge_file_diffs(diffs: list[str]) -> str:
    """Merge several diffs of the *same* file into one header + sorted hunks."""
    if len(diffs) == 1:
        return diffs[0].rstrip("\n")
    header = file_header(diffs[0])
    pooled: list[str] = []
    for fd in diffs:
        pooled.extend(hunks(fd))
    pooled.sort(key=lambda h: hunk_header(h)[0])
    body = "".join(h if h.endswith("\n") else h + "\n" for h in pooled).rstrip("\n")
    return header + "\n" + body


def is_test_path(path: str) -> bool:
    """A test file by *location* — a faithful port of detect_tests.ts `isTestFile`.

    Such files are wholly test code, even when individual hunks carry no inline
    test marker, so a language splitter must keep them intact on the test side
    rather than hunk-split them. This mirrors the *exact* patterns the dataset
    pipeline uses to produce the "path" detection reason, so the harness's split
    decision cannot drift from how the synthesizer labels the same file. It is
    multi-language on purpose (not Rust-specific).
    """
    p = path.lower()
    padded = f"/{p}"
    file = p.rsplit("/", 1)[-1]
    return (
        "/test/" in padded or "/tests/" in padded or "/testing/" in padded
        or "/__tests__/" in padded or "/integration_test/" in padded
        or "/integration_tests/" in padded or "/integration-tests/" in padded
        or "/fuzz/" in padded or "/fuzzing/" in padded or "/fuzzer/" in padded
        or "/tests-" in padded or "/test-" in padded or "-tests/" in padded
        or file.startswith("test_") or file.startswith("test-")
        or file.endswith((
            "_test.py", "_test.go", "_test.rs", "_test.c", "_test.cc",
            "_test.cpp", "_tests.rs", "_tests.c", "_tests.cc", "_tests.cpp",
            "_spec.rb", "_test.rb", ".bats",
        ))
        or ("test" in file and file.endswith(".cmake"))
        or file.endswith((
            ".test.js", ".test.jsx", ".test.ts", ".test.tsx", ".test.cjs",
            ".test.mjs", ".spec.js", ".spec.jsx", ".spec.ts", ".spec.tsx",
            ".spec.cjs", ".spec.mjs",
        ))
    )
