#!/usr/bin/env python3
"""Vendor the crates that ACVP drivers pin, for fully offline container builds.

ACVP containers run with networking disabled. A driver whose build needs crates
the benchmark image does not cache commits a Cargo.lock. This script downloads
exactly those crates from crates.io, checks each against the lockfile's SHA-256
checksum, and unpacks them under acvp/deps/cargo, which the service mounts
read-only.

    python3 fetch_acvp_deps.py          # fetch anything missing
    python3 fetch_acvp_deps.py --list   # show what the lockfiles pin

Like the vectors, the crates are fetched locally rather than committed.
"""

from __future__ import annotations

import argparse
import sys
import urllib.request

from pqc_bench.acvp import deps


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true",
                        help="Print each pinned crate and whether it is installed.")
    args = parser.parse_args()

    crates = sorted({crate for lock in deps.lockfiles() for crate in deps.locked_crates(lock)})
    if args.list:
        for crate in crates:
            state = "ok     " if deps.is_installed(crate) else "missing"
            print(f"{state} {crate.directory_name}")
        return 0

    fetched = 0
    for crate in crates:
        if deps.is_installed(crate):
            continue
        with urllib.request.urlopen(crate.url, timeout=60) as response:
            deps.install(crate, response.read())
        fetched += 1
        print(f"[deps] {crate.directory_name}")
    print(f"[deps] {len(crates)} crates pinned, {fetched} fetched → {deps.CARGO_VENDOR_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
