"""wolfSSL API unit tests and the wolfCrypt self-test binary.

``tests/unit.test`` prints one line per API function:

    385: test_wc_slhdsa                                     : passed (  0.00003)

``wolfcrypt/test/testwolfcrypt`` prints one line per algorithm self-test:

    DILITHIUM  test passed!
    AES        test failed!

Self-tests are named ``<algorithm>_self_test`` in lower snake case (``dilithium_self_test``).
Extra names are harmless: the verdict only looks up the frozen test names.
"""

from __future__ import annotations

import re

from pqcbench.parsers.base import ParseResult, TestStatus

_UNIT = re.compile(
    r"^\s*\d+:\s+(?P<name>[A-Za-z0-9_]+)\s+:\s+(?P<status>passed|failed|skipped)\b", re.IGNORECASE
)
_SELF_TEST = re.compile(
    r"^(?P<alg>[A-Za-z0-9][A-Za-z0-9 _/+.-]*?)\s+test\s+(?P<status>passed|failed)!", re.IGNORECASE
)
_UNIT_STATUS = {
    "passed": TestStatus.PASSED,
    "failed": TestStatus.FAILED,
    "skipped": TestStatus.SKIPPED,
}


def _self_test_name(algorithm: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", algorithm.lower()).strip("_") + "_self_test"


def parse_wolfssl(log: str) -> ParseResult:
    result = ParseResult()
    for raw in log.splitlines():
        line = raw.rstrip()
        unit = _UNIT.match(line)
        if unit:
            result.record(unit.group("name"), _UNIT_STATUS[unit.group("status").lower()])
            continue
        self_test = _SELF_TEST.match(line.strip())
        if self_test:
            status = (
                TestStatus.PASSED
                if self_test.group("status").lower() == "passed"
                else TestStatus.FAILED
            )
            result.record(_self_test_name(self_test.group("alg")), status)
    return result
