"""jtreg output, in both its summary and per-test forms."""

from __future__ import annotations

import re

# OpenJDK's jtreg harness prints one result line per test in verbose/summary
# output:
#   Passed: sun/security/provider/acvp/Launcher.java
#   FAILED: sun/security/provider/acvp/Launcher.java
#   Error:  sun/security/provider/acvp/Launcher.java
# `make test` also prints aggregate lines such as "Test results: passed: 1";
# requiring the colon immediately after the result word keeps those summaries
# out. A build/configuration failure emits no result lines and therefore yields
# the same empty-map no-test signal as cargo/go/ctest.
JTREG_LINE = re.compile(
    r"^(?P<status>Passed|FAILED|Error):\s+(?P<name>\S.*[/\\]\S.*)\s*$"
)
JTREG_STATUS_MAP = {"Passed": "PASSED", "FAILED": "FAILED", "Error": "ERROR"}
JTREG_TEST = re.compile(r"^TEST:\s+(?P<name>\S.*)\s*$")
JTREG_RESULT = re.compile(r"^TEST RESULT:\s+(?P<status>Passed|Failed|Error)\b")
JTREG_RESULT_STATUS_MAP = {
    "Passed": "PASSED",
    "Failed": "FAILED",
    "Error": "ERROR",
}


def parse_jtreg(log_text: str) -> dict[str, str]:
    """Map jtreg test path → PASSED|FAILED|ERROR."""
    results: dict[str, str] = {}
    current_test: str | None = None
    for raw_line in log_text.splitlines():
        line = raw_line.rstrip()
        test = JTREG_TEST.match(line)
        if test:
            current_test = test.group("name")
            continue
        result = JTREG_RESULT.match(line)
        if result and current_test:
            results[current_test] = JTREG_RESULT_STATUS_MAP[result.group("status")]
            current_test = None
            continue
        m = JTREG_LINE.match(line)
        if m:
            results[m.group("name")] = JTREG_STATUS_MAP[m.group("status")]
    return results
