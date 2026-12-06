"""OpenJDK jtreg results (via ``make test TEST=...``).

    Passed: sun/security/provider/acvp/Launcher.java
    FAILED: sun/security/provider/acvp/Launcher.java
    Error:  sun/security/provider/acvp/Launcher.java

or the per-test block ``TEST: <path>`` ... ``TEST RESULT: Passed. ...``. The ``make test``
summary table (``jtreg:test/jdk/... 1 1 0 0``) is ignored: its paths carry a suite prefix
the frozen names do not.
"""

from __future__ import annotations

import re

from pqcbench.parsers.base import ParseResult, TestStatus

_LINE = re.compile(r"^(?P<status>Passed|FAILED|Error):\s+(?P<name>\S.*[/\\]\S*)\s*$")
_TEST = re.compile(r"^TEST:\s+(?P<name>\S.*?)\s*$")
_TEST_RESULT = re.compile(r"^TEST RESULT:\s+(?P<status>Passed|Failed|Error)\b")
_STATUS = {
    "Passed": TestStatus.PASSED,
    "FAILED": TestStatus.FAILED,
    "Failed": TestStatus.FAILED,
    "Error": TestStatus.ERROR,
}


def parse_jtreg(log: str) -> ParseResult:
    result = ParseResult()
    current: str | None = None
    for raw in log.splitlines():
        line = raw.rstrip()
        test = _TEST.match(line)
        if test:
            current = test.group("name")
            continue
        outcome = _TEST_RESULT.match(line)
        if outcome and current:
            result.record(current, _STATUS[outcome.group("status")])
            current = None
            continue
        match = _LINE.match(line)
        if match:
            result.record(match.group("name"), _STATUS[match.group("status")])
    return result
