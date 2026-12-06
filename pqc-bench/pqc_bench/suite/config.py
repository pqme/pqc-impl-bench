"""Where the suite reads and writes, and the broad-scope caveats it records."""

from __future__ import annotations

from pqc_bench.catalog import column as catalog_column

import re

from pqc_bench.paths import BENCH

DEFAULT_JSONL = BENCH / "instances.direct_pqc.implementations.nist_standard.jsonl"
DEFAULT_RESULTS_ROOT = BENCH / "results" / "implementation-suites"
PHASES = ("r1_base", "r2_test_patch", "r3_test_and_fix")
EXIT_RE = re.compile(r"^=== exit_code: (-?\d+)$", re.MULTILINE)

# These broad runs intentionally stop short of an unrelated or known-broken
# repository-wide suite. The reason is included in plan.json and result.json.
SCOPE_NOTES = catalog_column("broad_scope_note")
