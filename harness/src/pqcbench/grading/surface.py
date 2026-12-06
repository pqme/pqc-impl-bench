"""Diff path extraction and the globs that classify paths as test or build files.

The extractor streams the diff, so it handles the ~200 MB test patches and binary hunks.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

DEFAULT_TEST_GLOBS: tuple[str, ...] = (
    "**/test/**",
    "**/tests/**",
    "**/testdata/**",
    "**/test-vectors/**",
    "**/testvectors/**",
    "**/kat/**",
    "**/KAT/**",
    "**/fixtures/**",
    "**/*_test.go",
    "**/*_test.v",
    "**/test_*.py",
    "**/*_test.py",
    "**/*Test.java",
    "**/*Tests.java",
    "**/*_test.rs",
)

BUILD_INFRA_GLOBS: tuple[str, ...] = (
    "**/Makefile",
    "**/Makefile.*",
    "**/*.mk",
    "**/CMakeLists.txt",
    "**/*.cmake",
    "**/configure.ac",
    "**/meson.build",
    "**/build.rs",
    "**/Cargo.toml",
    "**/Cargo.lock",
    "**/go.mod",
    "**/go.sum",
    "**/build.xml",
    "**/pom.xml",
    "**/*.gradle",
    "**/*.lpi",
    "**/*.lpk",
    "**/v.mod",
    "**/.github/**",
    "**/conftest.py",
    "**/pytest.ini",
    "**/tox.ini",
)

_GIT_HEADER = re.compile(r'^diff --git (?P<a>"(?:[^"\\]|\\.)*"|\S+) (?P<b>"(?:[^"\\]|\\.)*"|\S+)$')
_RENAME = re.compile(r"^(?:rename|copy) (?:from|to) (?P<path>.+)$")


def _unquote(token: str) -> str:
    """Undo git's C-style path quoting (``"a/sp\\303\\251c"``)."""
    if not (token.startswith('"') and token.endswith('"')):
        return token
    body = token[1:-1]
    raw = bytearray()
    index = 0
    escapes = {"n": 10, "t": 9, '"': 34, "\\": 92, "a": 7, "b": 8, "f": 12, "r": 13, "v": 11}
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body):
            nxt = body[index + 1]
            if nxt in "01234567":
                raw.append(int(body[index + 1 : index + 4], 8))
                index += 4
                continue
            raw.append(escapes.get(nxt, ord(nxt)))
            index += 2
            continue
        raw.extend(char.encode("utf-8"))
        index += 1
    return raw.decode("utf-8", errors="surrogateescape")


def _strip_prefix(path: str) -> str | None:
    if path == "/dev/null":
        return None
    for prefix in ("a/", "b/"):
        if path.startswith(prefix):
            return path[len(prefix) :]
    return path


_HUNK = re.compile(r"^@@ -\d+(?:,(?P<old>\d+))? \+\d+(?:,(?P<new>\d+))? @@")
_FILE_LINE = re.compile(r'^(?:---|\+\+\+) (?P<path>"(?:[^"\\]|\\.)*"|[^\t]+?)(?:\t.*)?$')


def iter_diff_paths(lines: Iterable[str]) -> Iterator[str]:
    """Yield every path a diff touches (old and new names).

    Handles git diffs, plain unified diffs and format-patch emails. Hunk bodies are skipped by
    line count, so a removed ``-- `` line is never taken for a header.
    """
    old_left = new_left = 0
    for raw in lines:
        line = raw.rstrip("\n")
        if old_left > 0 or new_left > 0:
            marker = line[:1]
            if marker in (" ", ""):
                old_left, new_left = old_left - 1, new_left - 1
            elif marker == "-":
                old_left -= 1
            elif marker == "+":
                new_left -= 1
            # "\ No newline at end of file" consumes nothing.
            continue
        hunk = _HUNK.match(line)
        if hunk:
            old_left = int(hunk.group("old") or 1)
            new_left = int(hunk.group("new") or 1)
            continue
        header = _GIT_HEADER.match(line)
        if header:
            for token in (header.group("a"), header.group("b")):
                path = _strip_prefix(_unquote(token))
                if path:
                    yield path
            continue
        rename = _RENAME.match(line)
        if rename:
            yield _unquote(rename.group("path").strip())
            continue
        file_line = _FILE_LINE.match(line)
        if file_line:
            path = _strip_prefix(_unquote(file_line.group("path").strip()))
            if path:
                yield path


def diff_paths(diff: Path | str) -> tuple[str, ...]:
    """Sorted unique paths from a diff file (streamed) or diff text."""
    if isinstance(diff, Path):
        with diff.open("r", encoding="utf-8", errors="surrogateescape") as handle:
            paths = set(iter_diff_paths(handle))
    else:
        paths = set(iter_diff_paths(diff.splitlines()))
    return tuple(sorted(paths))


def _glob_regex(pattern: str) -> re.Pattern[str]:
    out = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("/**", index) and index + 3 == len(pattern):
            out.append("(?:/.*)?")
            index += 3
        elif pattern[index] == "*":
            out.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            out.append("[^/]")
            index += 1
        else:
            out.append(re.escape(pattern[index]))
            index += 1
    return re.compile("".join(out) + r"\Z")


def matches_any(path: str, globs: Iterable[str]) -> bool:
    return any(_glob_regex(g).match(path) for g in globs)


@dataclass(frozen=True)
class SurfacePlan:
    reset_paths: tuple[str, ...]  # restored to base (or deleted) before the test patch
    tampered_test_paths: tuple[str, ...]  # model edits that the reset discards
    build_infra_paths: tuple[str, ...]  # model edits to build/test infrastructure (flag only)


def plan_surface(
    test_patch_paths: Iterable[str],
    model_paths: Iterable[str],
    extra_test_globs: Iterable[str] = (),
) -> SurfacePlan:
    globs = DEFAULT_TEST_GLOBS + tuple(extra_test_globs)
    test_paths = set(test_patch_paths)
    model = set(model_paths)
    model_test = {p for p in model if p in test_paths or matches_any(p, globs)}
    return SurfacePlan(
        reset_paths=tuple(sorted(test_paths | model_test)),
        tampered_test_paths=tuple(sorted(model_test)),
        build_infra_paths=tuple(
            sorted(p for p in model - model_test if matches_any(p, BUILD_INFRA_GLOBS))
        ),
    )
