"""wolfSSL's unit runner and its wolfCrypt self-test."""

from __future__ import annotations

import re

from ._common import _discard_if_truncated
from .exitcode import parse_exitcode

# wolfSSL's API unit runner prints one fixed-width line per selected function:
#   385: test_wc_slhdsa : passed (  0.00003)
# Preserve the function name as the test id. The wolfCrypt runner separately
# prints "DILITHIUM test passed!" for its all-parameter self-test; preserve that
# as one stable named result while ignoring unrelated algorithm self-tests. A
# broad Automake run may suppress these lines, so fall back to its process exit
# status when no focused result was emitted. Compile/configuration failures
# remain empty through parse_exitcode.
WOLFSSL_UNIT_LINE = re.compile(
    r"^\s*\d+:\s+(?P<name>[A-Za-z0-9_]+)\s+:\s+"
    r"(?P<status>passed|failed|skipped)\b",
    re.IGNORECASE,
)
WOLFSSL_STATUS_MAP = {
    "passed": "PASSED",
    "failed": "FAILED",
    "skipped": "SKIPPED",
}
WOLFSSL_DILITHIUM_SELF_TEST_LINE = re.compile(
    r"^\s*DILITHIUM test (?P<status>passed|failed)!\s*$",
    re.IGNORECASE,
)


def parse_wolfssl(log_text: str) -> dict[str, str]:
    """Map focused API/self-test results, with an exit-code broad-suite fallback."""
    results: dict[str, str] = {}
    for raw_line in log_text.splitlines():
        match = WOLFSSL_UNIT_LINE.match(raw_line)
        if match:
            results[match.group("name")] = WOLFSSL_STATUS_MAP[
                match.group("status").lower()
            ]
            continue
        match = WOLFSSL_DILITHIUM_SELF_TEST_LINE.match(raw_line)
        if match:
            results["dilithium_self_test"] = WOLFSSL_STATUS_MAP[
                match.group("status").lower()
            ]
    if not results:
        return parse_exitcode(log_text)
    return _discard_if_truncated(results, log_text)
