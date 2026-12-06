"""Build reproducible reporting overlays from the audited PR sources."""

import argparse
import json
from pathlib import Path

from pqc_bench.loader import load_pr_row
from pqc_bench.paths import BENCH
from .common import Builder, INVENTORY
from . import vectors


def build(row, source_root, inventory=INVENTORY):
    b = Builder(row, source_root, inventory)
    iid = row["instance_id"]
    if iid.startswith(("RustCrypto", "orion-rs")):
        return vectors.rust(b)
    if iid.startswith("cloudflare"):
        return vectors.go(b)
    if iid.startswith("openjdk"):
        return vectors.java(b)
    if iid.endswith("liboqs-1919"):
        return vectors.python_vectors(b)
    from . import scenarios

    return scenarios.build(b)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, default=BENCH / "instances.jsonl")
    p.add_argument("--source-root", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--instance-id", action="append")
    args = p.parse_args()
    ids = args.instance_id or [
        x["instance_id"] for x in json.loads(INVENTORY.read_text())["instances"]
    ]
    for iid in ids:
        catalog, patch = build(load_pr_row(args.manifest, iid), args.source_root / iid)
        output = args.output / iid
        output.mkdir(parents=True, exist_ok=False)
        (output / "catalog.json").write_text(json.dumps(catalog, indent=2) + "\n")
        (output / "reporting.patch").write_text(patch)
        print(iid, len(catalog["cases"]), flush=True)


if __name__ == "__main__":
    main()
