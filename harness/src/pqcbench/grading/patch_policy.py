"""Test-file policy applied to a model patch before grading.

Hidden test files are the paths the hidden test patch touches but the gold patch does not
(shared files, as in the reviewed Rust splits, stay editable, as in the pqc-bench runner).
- Any change to a hidden test file is dropped; an edit to an existing one is also flagged.
- An edit to any other existing test file (matching the test globs) is dropped and flagged.
- A new test file the hidden tests do not use is kept, so a build that references it still
  works; only the hidden tests are graded.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from pqcbench.grading.surface import DEFAULT_TEST_GLOBS, matches_any

_HEADER = re.compile(r'^diff --git "?a/(.+?)"? "?b/(.+?)"?$')


@dataclass(frozen=True)
class PolicyResult:
    graded_patch: str
    new_tests_discarded: tuple[str, ...] = ()  # new files that collide with hidden tests
    existing_tests_modified: tuple[str, ...] = ()
    kept_paths: tuple[str, ...] = field(default=())
    new_tests_kept: tuple[str, ...] = ()  # the agent's own new tests (kept, not graded)

    @property
    def discarded(self) -> tuple[str, ...]:
        return self.new_tests_discarded + self.existing_tests_modified


def created_paths(lines: Iterable[str]) -> set[str]:
    """Paths a git diff creates (``new file mode`` only appears in headers)."""
    created, current = set(), None
    for line in lines:
        if line.startswith("diff --git "):
            match = _HEADER.match(line.rstrip("\n"))
            current = match.group(2) if match else None
        elif line.startswith("new file mode") and current:
            created.add(current)
    return created


def touched_paths(lines: Iterable[str]) -> set[str]:
    """Old and new paths of every file a git diff touches."""
    touched = set()
    for line in lines:
        if line.startswith("diff --git ") and (match := _HEADER.match(line.rstrip("\n"))):
            touched.update(match.groups())
    return touched


def _chunks(patch: str) -> list[str]:
    parts = re.split(r"(?m)^(?=diff --git )", patch)
    return [p for p in parts if p]


def apply_test_file_policy(
    model_patch: str, test_paths: set[str], globs: Iterable[str] = DEFAULT_TEST_GLOBS
) -> PolicyResult:
    globs = tuple(globs)
    kept, collisions, existing, own_tests = [], [], [], []
    kept_paths = []
    for chunk in _chunks(model_patch):
        match = _HEADER.match(chunk.split("\n", 1)[0])
        if not match:  # preamble before the first file
            continue
        old, new = match.group(1), match.group(2)
        paths = {old, new}
        hidden = any(p in test_paths for p in paths)
        looks_like_test = any(matches_any(p, globs) for p in paths)
        is_new = bool(re.search(r"(?m)^new file mode", chunk.split("\n@@", 1)[0]))
        if not hidden and (not looks_like_test or is_new):
            kept.append(chunk)
            kept_paths.append(new)
            if looks_like_test:
                own_tests.append(new)
        elif is_new:
            collisions.append(new)
        else:
            existing.append(new)
    return PolicyResult(
        "".join(kept), tuple(collisions), tuple(existing), tuple(kept_paths), tuple(own_tests)
    )


def protected_test_paths(test_patch: Path, gold_patch: Path) -> set[str]:
    def read(path: Path) -> set[str]:
        with path.open(encoding="utf-8", errors="replace") as handle:
            return touched_paths(handle)

    return read(test_patch) - read(gold_patch)
