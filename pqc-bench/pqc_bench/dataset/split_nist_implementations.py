#!/usr/bin/env python3
"""Split direct-PQC implementation instances by NIST standardization status.

Only rows labelled ``implements`` are considered.  Their original JSONL text is
preserved and written to one of two outputs:

* ``instances.direct_pqc.implementations.nist_standard.jsonl``
* ``instances.direct_pqc.implementations.non_nist.jsonl``

The classification is deliberately family-level.  It identifies implementations
of algorithm families standardized in NIST FIPS 203/204/205 or SP 800-208; it does
not claim that every historical implementation matches the final revision of the
standard.  For example, an older Kyber or Dilithium implementation belongs to a
standardized family even when its patch predates the final FIPS publication.

Family and relation labels come from ``pqc_bench.taxonomy``, keeping this split in
lockstep with the benchmark export.

Usage:
    python3 -m pqc_bench.dataset.split_nist_implementations
    python3 -m pqc_bench.dataset.split_nist_implementations --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Iterable

from pqc_bench.jsonl import iter_lines
from pqc_bench.artifacts import REFERENCE
from pqc_bench.paths import BENCH
ROOT = BENCH.parent

from pqc_bench.taxonomy import pqc_family, pqc_relation


DEFAULT_INPUT = BENCH / "instances.direct_pqc.jsonl"
DEFAULT_NIST_OUTPUT = (
    BENCH / "instances.direct_pqc.implementations.nist_standard.jsonl"
)
DEFAULT_NON_NIST_OUTPUT = (
    BENCH / "instances.direct_pqc.implementations.non_nist.jsonl"
)

# Published NIST post-quantum algorithm standards:
#   FIPS 203: ML-KEM
#   FIPS 204: ML-DSA
#   FIPS 205: SLH-DSA
#   SP 800-208: LMS and XMSS stateful hash-based signatures
# Keep the spelling synchronized with pqc_bench.taxonomy.pqc_family().
NIST_STANDARD_FAMILIES = frozenset(
    {"ML-KEM", "ML-DSA", "SLH-DSA/SPHINCS+", "LMS/XMSS"}
)


def family_components(family: str) -> tuple[str, ...]:
    """Return the individual families in a pipe-separated export label."""
    return tuple(part.strip() for part in family.split("|") if part.strip())


def is_nist_standard_family(family: str) -> bool:
    """Whether every component of a non-empty family label is standardized."""
    components = family_components(family)
    return bool(components) and all(
        component in NIST_STANDARD_FAMILIES for component in components
    )


def split_lines(
    lines: Iterable[str],
) -> tuple[list[str], list[str], list[str], Counter[str], Counter[str]]:
    """Partition implementation rows while preserving their original JSON text."""
    nist: list[str] = []
    non_nist: list[str] = []
    ignored: list[str] = []
    nist_families: Counter[str] = Counter()
    non_nist_families: Counter[str] = Counter()

    for raw_line in lines:
        line = raw_line.rstrip("\n")
        if not line.strip():
            continue
        row = json.loads(line)
        if REFERENCE in row:
            raise ValueError("Restore a compact manifest before partitioning it")
        if pqc_relation(row) != "implements":
            ignored.append(row.get("instance_id", "?"))
            continue

        family = pqc_family(row)
        if is_nist_standard_family(family):
            nist.append(line)
            nist_families[family] += 1
        else:
            non_nist.append(line)
            non_nist_families[family] += 1

    return nist, non_nist, ignored, nist_families, non_nist_families


def _display_path(path: Path) -> Path:
    try:
        return path.resolve().relative_to(ROOT)
    except ValueError:
        return path


def _write_jsonl(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as output:
        output.writelines(f"{line}\n" for line in lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--nist-out", type=Path, default=DEFAULT_NIST_OUTPUT)
    parser.add_argument("--non-nist-out", type=Path, default=DEFAULT_NON_NIST_OUTPUT)
    parser.add_argument(
        "--dry-run", action="store_true", help="Print counts without writing files."
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.input.exists():
        print(f"error: {args.input} not found", file=sys.stderr)
        return 1
    if args.nist_out.resolve() == args.non_nist_out.resolve():
        print("error: --nist-out and --non-nist-out must differ", file=sys.stderr)
        return 2

    source_count = 0

    def counted_lines() -> Iterable[str]:
        nonlocal source_count
        for line in iter_lines(args.input):
            source_count += 1
            yield line

    nist, non_nist, ignored, nist_families, non_nist_families = split_lines(
        counted_lines()
    )

    print(f"read {source_count} rows from {_display_path(args.input)}")
    print(f"  implementation rows       : {len(nist) + len(non_nist)}")
    print(f"  NIST-standardized families: {len(nist)}")
    print(f"  other families            : {len(non_nist)}")
    print(f"  ignored non-implementations: {len(ignored)}")
    print("  standardized family labels:")
    for family, count in sorted(nist_families.items()):
        print(f"    {family:24} {count:3}")
    print("  other family labels:")
    for family, count in sorted(non_nist_families.items()):
        print(f"    {family:24} {count:3}")

    if args.dry_run:
        print("(dry run - no files written)")
        return 0

    _write_jsonl(args.nist_out, nist)
    _write_jsonl(args.non_nist_out, non_nist)
    print(f"wrote {_display_path(args.nist_out)} ({len(nist)})")
    print(f"wrote {_display_path(args.non_nist_out)} ({len(non_nist)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
