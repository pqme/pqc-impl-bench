"""Rust libtest output from ``cargo test``.

    test kem::mlkem::nist_keygen::test_acvp_mlkem_encapdecap ... ok
    test nist ... FAILED
    test slow_case ... ignored, needs hardware

A test that prints to stdout can split the line: ``test foo ... `` then the status on a
later line. Names are bare (no crate/target prefix), matching the frozen lists.
"""

from __future__ import annotations

import re

from pqcbench.parsers.base import ParseResult, TestStatus

_LINE = re.compile(r"^test\s+(?P<name>.+?)\s+\.\.\.\s+(?P<status>ok|FAILED|ignored)\b")
_PENDING = re.compile(r"^test\s+(?P<name>.+?)\s+\.\.\.\s*$")
_LATE_STATUS = re.compile(r"^(?P<status>ok|FAILED|ignored)\b")
_STATUS = {"ok": TestStatus.PASSED, "FAILED": TestStatus.FAILED, "ignored": TestStatus.SKIPPED}


def parse_cargo(log: str) -> ParseResult:
    result = ParseResult()
    pending: str | None = None
    for raw in log.splitlines():
        line = raw.rstrip()
        match = _LINE.match(line)
        if match:
            result.record(match.group("name"), _STATUS[match.group("status")])
            pending = None
            continue
        start = _PENDING.match(line)
        if start:
            pending = start.group("name")
            continue
        if pending is not None:
            late = _LATE_STATUS.match(line.strip())
            if late:
                result.record(pending, _STATUS[late.group("status")])
                pending = None
    return result
