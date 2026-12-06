"""Run every NIST-standard direct-PQC implementation with focused and broad suites.

The runner does a complete preflight before the first test, builds each frozen
Docker image once, runs the focused benchmark command and the additional
broad/full command into separate workdirs, and incrementally records JSON and CSV
results. With `--push` it also publishes reproducibly tagged images to GHCR.

Entry point: `python3 run_implementation_suite.py`, or `main()` from here.

  config      where it reads and writes, and the broad-scope caveats it records
  helpers     timestamps, slugs, atomic JSON writes, subprocess capture
  rows        reading the manifest and choosing instances
  preflight   everything checked before the first test runs
  images      reusing a built image, and publishing it
  results     turning a finished phase into recorded JSON and CSV
  cli         argument parsing and the run loop
"""

from __future__ import annotations

from .cli import main, parse_args
from .config import DEFAULT_JSONL, DEFAULT_RESULTS_ROOT, PHASES, SCOPE_NOTES
from .images import image_ready_for_suite
from .rows import load_implementation_rows, selected_rows

__all__ = [
    "DEFAULT_JSONL",
    "DEFAULT_RESULTS_ROOT",
    "PHASES",
    "SCOPE_NOTES",
    "image_ready_for_suite",
    "load_implementation_rows",
    "main",
    "parse_args",
    "selected_rows",
]
