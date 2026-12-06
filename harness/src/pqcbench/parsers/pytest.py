"""Status-prefixed result lines: pytest ``-rA`` summaries and the shell-loop runners.

The ``pytest`` parser label covers several producers that share one line shape:

    PASSED tests/test_acvp_vectors.py::test_acvp_vec_kem_keygen[ML-KEM-512]
    FAILED tests/test_kat.py::test_kem[ML-KEM-512] - AssertionError: ...
    PASSED functest::dilithium2                       (PQClean shell loop)
    FAILED junit::peergos.server.tests.fips203.FIPS203Tests   (Peergos shell loop)
    PASSED test_sig::SLH_DSA_PURE_SHA2_128S            (liboqs shell loop)

IDs may contain spaces (custom parametrize ids), so the id runs to end of line except for a
trailing `` - <message>`` on failures. ``SKIPPED [3] file.py:12: reason`` is an aggregate
summary, not a test id, and is ignored.
"""

from __future__ import annotations

import re

from pqcbench.parsers.base import ParseResult, TestStatus

_LINE = re.compile(
    r"^(?P<status>PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\s+(?P<id>.+?)(?:\s+-\s.*)?$"
)
_AGGREGATE_SKIP = re.compile(r"^\[\d+\]\s")
_STATUS = {
    "PASSED": TestStatus.PASSED,
    "FAILED": TestStatus.FAILED,
    "ERROR": TestStatus.ERROR,
    "SKIPPED": TestStatus.SKIPPED,
    "XFAIL": TestStatus.PASSED,  # expected failure behaved as expected
    "XPASS": TestStatus.FAILED,  # unexpected pass
}


def parse_pytest(log: str) -> ParseResult:
    result = ParseResult()
    for raw in log.splitlines():
        match = _LINE.match(raw.rstrip())
        if not match:
            continue
        status, test_id = match.group("status"), match.group("id")
        if status == "SKIPPED" and _AGGREGATE_SKIP.match(test_id):
            continue
        result.record(test_id, _STATUS[status])
    return result
