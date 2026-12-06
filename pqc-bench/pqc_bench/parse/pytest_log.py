"""pytest `-rA` / `-v` output. Named for the parser key "pytest"; the module
keeps a suffix so it cannot shadow the installed package."""

from __future__ import annotations

import re

from ._common import EXITCODE_LINE, _discard_if_truncated

# pytest with `-rA` prints a short-summary block, one line per test:
#   PASSED tests/test_x.py::TestY::test_z
#   FAILED tests/test_x.py::test_w - AssertionError: ...
#   XFAIL  tests/test_x.py::test_v
# The node id can contain spaces when a parametrization uses a custom id (e.g.
# PQClean's "clean implementation of ml-dsa-44"), so the id runs to end-of-line —
# except FAILED/ERROR lines append " - <message>". Capture the id non-greedily up
# to that optional trailing " - ..." rather than stopping at the first space.
PYTEST_LINE = re.compile(
    r"^(?P<status>PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\s+"
    r"(?P<test_id>.+?)"
    r"(?:\s+-\s.*)?$"
)

PYTEST_STATUS_MAP = {
    "PASSED": "PASSED",
    "FAILED": "FAILED",
    "ERROR": "ERROR",
    "SKIPPED": "SKIPPED",
    "XFAIL": "PASSED",   # expected failure → treated as passing
    "XPASS": "FAILED",   # unexpected pass → treated as failing
}


def parse_pytest(log_text: str) -> dict[str, str]:
    """Map test_id → PASSED|FAILED|ERROR|SKIPPED from a pytest `-rA` summary."""
    results: dict[str, str] = {}
    for raw_line in log_text.splitlines():
        m = PYTEST_LINE.match(raw_line.rstrip())
        if not m:
            continue
        status = m.group("status")
        test_id = m.group("test_id")
        # Pytest also emits aggregate skip explanations such as
        # ``SKIPPED [5] tests/test_kat.py:14: Not enabled``. Those lines are
        # summaries, not collected node IDs, and otherwise become synthetic
        # failed tests when they occur only in R3. Keep other IDs without ``::``
        # because collection-level errors may legitimately use a file path.
        if status == "SKIPPED" and re.match(r"^\[\d+\]\s", test_id):
            continue
        results[test_id] = PYTEST_STATUS_MAP[status]
    # Pytest reserves exit 0 for a completed passing run and exit 1 for a
    # completed run with test failures. Other nonzero statuses mean collection,
    # usage, internal, interruption, or harness failure; any rows printed before
    # such an exit are partial and must not be frozen as complete results.
    exit_match = EXITCODE_LINE.search(log_text)
    if exit_match is not None and int(exit_match.group(1)) not in (0, 1):
        return {}
    return _discard_if_truncated(results, log_text)
