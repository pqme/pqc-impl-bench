"""Botan ``botan-test`` output.

The runner prints a header per registered test, then one result line per test case:

    ml_kem_acvp_kat_encap:
    PQC ACVP KAT for ML-KEM Encap with parameters ML-KEM-512 ran 25 tests in 3.21 msec all ok
    PQC ACVP KAT for ML-KEM Encap with parameters ML-KEM-768 ran 25 tests in 3.40 msec 2 FAILED

Names are ``<registered test>::<case description>``. Descriptions contain spaces.
Format status: unverified against a real log until the gold-patch gate captures one.
"""

from __future__ import annotations

import re

from pqcbench.parsers.base import ParseResult, TestStatus

_HEADER = re.compile(r"^(?P<test>[a-z][a-z0-9_]*):\s*$")
_RESULT = re.compile(
    r"^(?P<who>\S.*?)\s+ran\s+\d+\s+tests?(?:\s+in\s+[\d.]+\s+\w+)?\s+"
    r"(?P<outcome>all ok|\d+\s+FAILED)\b"
)


def parse_botan(log: str) -> ParseResult:
    result = ParseResult()
    current: str | None = None
    for raw in log.splitlines():
        line = raw.rstrip()
        header = _HEADER.match(line)
        if header:
            current = header.group("test")
            continue
        match = _RESULT.match(line)
        if not match:
            continue
        who = match.group("who")
        status = TestStatus.PASSED if match.group("outcome") == "all ok" else TestStatus.FAILED
        if current is None:
            result.warnings.append(f"result before any test header: {who!r}")
        result.record(f"{current}::{who}" if current else who, status)
    return result
