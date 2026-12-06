"""Stream UTF-8 JSONL without an extra in-memory copy of the entire file.

Missing files and malformed JSON raise normally; callers own any policy for
optional inputs or skipped records. Raw lines retain whitespace and line endings
(with Python's universal newline normalization) for row partitioning.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def iter_lines(path: Path) -> Iterator[str]:
    """Yield physical lines, including blanks, while keeping the file open."""
    with path.open(encoding="utf-8") as source:
        yield from source


def iter_jsonl(path: Path, *, resolve_artifacts: bool = True) -> Iterator[Any]:
    """Decode nonblank lines lazily; do not suppress invalid input."""
    for line in iter_lines(path):
        if line.strip():
            row = json.loads(line)
            if resolve_artifacts and isinstance(row, dict):
                from pqc_bench.artifacts import resolve_row
                row = resolve_row(row, path)
            yield row
