"""OpenSSL ``make test`` (Perl TAP harness): one summary line per recipe.

    03-test_internal_ml_kem.t ............ ok
    30-test_ml_dsa.t ..................... Dubious, test returned 1 (wstat 256, 0x100)
    30-test_ml_dsa.t ..................... Failed 2/14 subtests
    70-test_tls13.t ...................... skipped: test_tls13 needs TLSv1.3 enabled

Names are recipe file names. Build or configure failures print no such lines.
"""

from __future__ import annotations

import re

from pqcbench.parsers.base import ParseResult, TestStatus

_LINE = re.compile(
    r"^(?P<name>\S+\.t)\s+\.*\s*(?P<status>ok|skipped\b.*|Dubious\b.*|Failed\b.*|not ok\b.*)$",
    re.IGNORECASE,
)


def parse_openssl_tap(log: str) -> ParseResult:
    result = ParseResult()
    for raw in log.splitlines():
        match = _LINE.match(raw.rstrip())
        if not match:
            continue
        status = match.group("status").lower()
        if status == "ok":
            parsed = TestStatus.PASSED
        elif status.startswith("skipped"):
            parsed = TestStatus.SKIPPED
        else:
            parsed = TestStatus.FAILED
        result.record(match.group("name"), parsed)
    return result
