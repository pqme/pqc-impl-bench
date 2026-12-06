"""CTest summary output."""

from __future__ import annotations

import re

# `ctest` prints one line per test:
#   237/280 Test #237: s2n_strongly_preferred_groups_test ......   Passed   0.50 sec
#   154/280 Test #154: s2n_some_test .....................***Failed  1.20 sec
# Status tokens: "Passed", "***Failed", "***Timeout", "***Exception…", "***Not Run",
# "***Skipped". If the build fails, ctest prints no such lines → empty map (the
# build-failure signal, like cargo/go).
CTEST_LINE = re.compile(
    r"^\s*\d+/\d+\s+Test\s+#\d+:\s+(?P<name>\S+)\s+\.*\s*(?P<status>Passed|\*\*\*\S[^\n]*?)\s+[\d.]+\s+sec"
)


def parse_ctest(log_text: str) -> dict[str, str]:
    """Map test_id → PASSED|FAILED|SKIPPED from `ctest` output."""
    results: dict[str, str] = {}
    for raw_line in log_text.splitlines():
        m = CTEST_LINE.match(raw_line)
        if not m:
            continue
        status = m.group("status")
        if status == "Passed":
            results[m.group("name")] = "PASSED"
        elif "Skipped" in status or "Not Run" in status:
            results[m.group("name")] = "SKIPPED"
        else:
            results[m.group("name")] = "FAILED"
    return results
