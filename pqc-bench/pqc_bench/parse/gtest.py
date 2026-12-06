"""GoogleTest output."""

from __future__ import annotations

import re

# GoogleTest (`--gtest_*`) prints one result line per test, each ending in a
# `(N ms)` timing:
#   [       OK ] Suite.Test (12 ms)
#   [  FAILED  ] Suite.Test (3 ms)
#   [  SKIPPED ] Suite.Test (0 ms)
# Parametrized/typed tests append an instance suffix (Suite.Test/0, Inst/Suite.Test)
# and, on failure, gtest inserts ", where GetParam() = <...>" between the name and
# the timing:
#   [  FAILED  ] Inst/Suite.Test/0, where GetParam() = 136-byte object <...> (0 ms)
# so the name runs up to the first space or comma, and the mandatory trailing
# `(N ms)` may be preceded by arbitrary text. The end-of-run summary reuses the
# `[  FAILED  ]` tag WITHOUT a timing (`[  FAILED  ] 3 tests, listed below:` and a
# bare `[  FAILED  ] Suite.Test` per failure), so requiring `(N ms)` is what tells
# a real result line from the summary. A build failure prints no result lines →
# empty map (the no-test signal, like ctest).
GTEST_LINE = re.compile(
    r"^\[\s+(?P<status>OK|FAILED|SKIPPED)\s+\]\s+(?P<name>[^\s,]+).*\(\d+\s*ms\)\s*$"
)
GTEST_STATUS_MAP = {"OK": "PASSED", "FAILED": "FAILED", "SKIPPED": "SKIPPED"}


def parse_gtest(log_text: str) -> dict[str, str]:
    """Map test_id → PASSED|FAILED|SKIPPED from GoogleTest output."""
    results: dict[str, str] = {}
    for raw_line in log_text.splitlines():
        m = GTEST_LINE.match(raw_line)
        if m:
            results[m.group("name")] = GTEST_STATUS_MAP[m.group("status")]
    return results
