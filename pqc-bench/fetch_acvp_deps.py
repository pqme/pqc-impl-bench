#!/usr/bin/env python3
"""Vendor the third-party crates the ACVP drivers build against."""

from pqc_bench.acvp.fetch_deps import main


if __name__ == "__main__":
    raise SystemExit(main())
