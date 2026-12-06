"""Import paths for the test suite, in one place instead of ten.

The harness is stdlib-only and nothing here is installed, so the suite has to put
two directories on `sys.path` itself. Each test file used to do its own
`sys.path.insert`, in two different styles for the same directory. Doing it here
means `pytest` works from this directory with no `PYTHONPATH` set.

  pqc-bench/                  `pqc_bench`, and the root scripts the suite imports
                              (`run_implementation_suite`, `run_instance`)
  pqc-bench/acvp/experiments  the ACVP experiment runners, which are scripts
                              rather than a package and import each other by
                              sibling name

The repository root is no longer needed: nothing under pqc-bench imports
`scraper` any more.

The experiments directory is frozen (see acvp/experiments/README.md), so its own
`sys.path.insert` calls stay where they are; this only covers the first import
from a test.
"""

from __future__ import annotations

import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent

for _path in (BENCH, BENCH / "acvp/experiments"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
