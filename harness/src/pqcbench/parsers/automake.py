"""Automake test harness (``make check``), as used by libgcrypt.

    PASS: t-kem
    FAIL: basic
    SKIP: t-dsa
    XFAIL: known-broken

Summary lines (``# PASS:  36``) start with ``#`` and are ignored. A leading ``./`` is dropped.
"""

from __future__ import annotations

import re

from pqcbench.parsers.base import ParseResult, TestStatus

_LINE = re.compile(r"^(?P<status>PASS|FAIL|XFAIL|XPASS|SKIP|ERROR):\s+(?P<name>\S+)")
_STATUS = {
    "PASS": TestStatus.PASSED,
    "FAIL": TestStatus.FAILED,
    "XFAIL": TestStatus.PASSED,
    "XPASS": TestStatus.FAILED,
    "SKIP": TestStatus.SKIPPED,
    "ERROR": TestStatus.ERROR,
}


def parse_automake(log: str) -> ParseResult:
    result = ParseResult()
    for raw in log.splitlines():
        match = _LINE.match(raw.strip())
        if match:
            result.record(match.group("name").removeprefix("./"), _STATUS[match.group("status")])
    return result
