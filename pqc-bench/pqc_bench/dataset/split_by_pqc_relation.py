#!/usr/bin/env python3
"""Split instances.jsonl into two files by PQC relation.

Category A — "directly PQC" (algorithm-level): the change edits a PQC algorithm's
own code — either writing it (`implements`) or correcting an existing
implementation's correctness/spec/validation (`fixes-algorithm`).

Category B — "surrounding" (everything else): `migration` (adopt/switch an app or
protocol to a PQC scheme), `integration` (API / protocol / serialization / config
/ tooling around a consumed primitive), and `non-pqc` (matched the crypto filters
but the change is classical crypto or app logic).

The per-instance labels come from
`pqc_bench.taxonomy._data._PQC_RELATION_BY_INSTANCE` through
`pqc_bench.taxonomy.pqc_relation`, so the split stays in lockstep with the export.
Relabel instances in the taxonomy module, not here.

Usage:
    python3 -m pqc_bench.dataset.split_by_pqc_relation            # writes both files
    python3 -m pqc_bench.dataset.split_by_pqc_relation --dry-run  # just print the counts
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter

from pqc_bench.jsonl import iter_lines
from pqc_bench.artifacts import REFERENCE
from pqc_bench.paths import BENCH
ROOT = BENCH.parent

from pqc_bench.taxonomy import (
    TEMPORARILY_DISABLED_INSTANCE_IDS,
    pqc_relation,
)

INSTANCES = BENCH / "instances.jsonl"
DIRECT_OUT = BENCH / "instances.direct_pqc.jsonl"
SURROUND_OUT = BENCH / "instances.surrounding.jsonl"

# Relations that count as "directly PQC" (algorithm-level).
DIRECT_RELATIONS = {"implements", "fixes-algorithm"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true",
                    help="Print the split counts without writing any files.")
    args = ap.parse_args()

    if not INSTANCES.exists():
        print(f"error: {INSTANCES} not found", file=sys.stderr)
        return 1

    direct: list[str] = []
    surround: list[str] = []
    by_rel: Counter = Counter()
    unlabelled: list[str] = []
    disabled: list[str] = []

    for raw_line in iter_lines(INSTANCES):
        line = raw_line.rstrip("\n")
        if not line.strip():
            continue
        row = json.loads(line)
        if REFERENCE in row:
            raise ValueError("Restore a compact manifest before partitioning it")
        if row.get("instance_id") in TEMPORARILY_DISABLED_INSTANCE_IDS:
            disabled.append(row.get("instance_id", "?"))
            continue
        rel = pqc_relation(row)
        by_rel[rel] += 1
        if rel == "unlabelled":
            unlabelled.append(row.get("instance_id", "?"))
        if rel in DIRECT_RELATIONS:
            direct.append(line)
        else:
            surround.append(line)

    # Report
    print(f"read {len(direct) + len(surround)} instances from {INSTANCES.name}")
    print("  by relation:")
    for rel in ("implements", "fixes-algorithm", "migration", "integration",
                "non-pqc", "unlabelled"):
        if by_rel.get(rel):
            bucket = "DIRECT" if rel in DIRECT_RELATIONS else "surrounding"
            print(f"    {rel:16} {by_rel[rel]:3}  ({bucket})")
    print(f"  -> directly PQC : {len(direct)}")
    print(f"  -> surrounding  : {len(surround)}")
    if disabled:
        print(f"  -> disabled     : {len(disabled)} ({', '.join(disabled)})")
    if unlabelled:
        print(f"  WARNING: {len(unlabelled)} unlabelled instance(s) went to "
              f"'surrounding': {', '.join(unlabelled)}\n"
              f"  Add them to _PQC_RELATION_BY_INSTANCE in "
              f"pqc_bench/taxonomy/_data.py.")

    if args.dry_run:
        print("(dry run — no files written)")
        return 0

    with DIRECT_OUT.open("w", encoding="utf-8") as output:
        output.writelines(line + "\n" for line in direct)
    with SURROUND_OUT.open("w", encoding="utf-8") as output:
        output.writelines(line + "\n" for line in surround)
    print(f"wrote {DIRECT_OUT.relative_to(ROOT)} ({len(direct)})")
    print(f"wrote {SURROUND_OUT.relative_to(ROOT)} ({len(surround)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
