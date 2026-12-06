"""Last resort: no per-test output at all, only the phase exit code."""

from __future__ import annotations

from ._common import EXITCODE_LINE, PRE_TEST_FAILURE

def parse_exitcode(log_text: str) -> dict[str, str]:
    """Map the whole command to one PASSED|FAILED via its process exit status.

    Returns an empty map when execution failed before a test ran, so absence of an
    implementation is not mistaken for a genuine failing algorithm test.
    """
    m = EXITCODE_LINE.search(log_text)
    if m is None:
        return {}
    if int(m.group(1)) == 0:
        return {"functional_test": "PASSED"}
    if PRE_TEST_FAILURE.search(log_text):
        return {}
    return {"functional_test": "FAILED"}
