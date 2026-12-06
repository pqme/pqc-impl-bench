"""One discoverable command interface over the existing benchmark workflows."""

from __future__ import annotations

import argparse
import importlib
import sys

# Import the selected workflow only: help and offline utilities need no Docker,
# inference dependencies, credentials, or loaded benchmark data.
COMMANDS = {
    "evaluate": ("pqc_bench.evaluate", "main", "Score model patches against frozen individual PR targets"),
    "cases": ("pqc_bench.individual_adapters.cli", "main", "Report individual PR cases for the workshop instances"),
    "run": (
        "pqc_bench.run_instance",
        "main",
        "Evaluate repository tests for one instance",
    ),
    "suite": (
        "pqc_bench.suite.cli",
        "main",
        "Evaluate focused and broader test suites",
    ),
    "acvp": ("pqc_bench.acvp.cli", "run", "Grade against published NIST vectors"),
    "export": ("pqc_bench.export.cli", "main", "Export benchmark tables"),
    "stage": ("pqc_bench.stage_instance", "main", "Prepare a candidate instance"),
    "verify": (
        "pqc_bench.verify_patch_reconstruction",
        "main",
        "Verify reconstructed patch contents",
    ),
    "fetch-vectors": (
        "pqc_bench.acvp.fetch_vectors",
        "main",
        "Fetch pinned ACVP vector sets",
    ),
    "fetch-deps": (
        "pqc_bench.acvp.fetch_deps",
        "main",
        "Fetch ACVP driver dependencies",
    ),
    "split-relations": (
        "pqc_bench.dataset.split_by_pqc_relation",
        "main",
        "Partition by PQC relation",
    ),
    "split-nist": (
        "pqc_bench.dataset.split_nist_implementations",
        "main",
        "Partition by standardized family",
    ),
    "findings": (
        "pqc_bench.acvp.findings",
        "main",
        "Generate or check findings tables",
    ),
    "catalog": ("pqc_bench.catalog", "main", "List and validate instance metadata"),
    "artifacts": (
        "pqc_bench.artifacts",
        "main",
        "Pack, verify, or restore a compact manifest",
    ),
}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        prog="pqc-bench",
        description=__doc__,
        epilog="Commands:\n"
        + "\n".join(f"  {name:18} {item[2]}" for name, item in COMMANDS.items())
        + "\n\nUse pqc-bench COMMAND --help for workflow options.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("command", metavar="COMMAND", nargs="?", help="Workflow to run")
    if not args or args[0] in ("-h", "--help"):
        parser.print_help()
        return 0
    if args[0] not in COMMANDS:
        parser.error(f"unknown command: {args[0]}")
    module, function, _ = COMMANDS[args[0]]
    entry = getattr(importlib.import_module(module), function)
    previous = sys.argv
    try:
        sys.argv = [f"pqc-bench {args[0]}", *args[1:]]
        return entry() or 0
    finally:
        sys.argv = previous
