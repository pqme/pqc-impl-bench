#!/usr/bin/env python3
"""Validate an instance against NIST ACVP vectors, independently of its tests."""

from pqc_bench.acvp.cli import run


if __name__ == "__main__":
    raise SystemExit(run())
