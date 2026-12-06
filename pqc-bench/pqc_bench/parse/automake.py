"""Automake's `make check` PASS:/FAIL: lines."""

from __future__ import annotations

import re

from ._common import EXITCODE_LINE, _discard_if_truncated

# GNU Automake's test harness prints one line per test program:
#   PASS: t-mlkem
#   FAIL: t-kem
#   SKIP: t-x448
# plus an end-of-run summary such as "All 36 tests passed" or "2 of 36 tests
# failed". Some Automake versions instead use counters prefixed with "# " (for
# example, "# PASS: 36"). None of those summaries match the result expression
# below. XFAIL is an expected failure and counts as passing; XPASS is an
# unexpected pass and counts as failing, mirroring the pytest map. Test ids are
# the program names as Automake reports them.
#
# `make check` stops at the first test that fails to BUILD unless it is run with
# -k, in which case other programs may still run and report. A build-only failure
# with otherwise green rows is nevertheless discarded by `_discard_if_truncated`:
# those rows do not prove that the suite completed. `-k` is still useful when an
# ordinary failing test explains the nonzero exit and the remaining programs can
# provide regression evidence.
AUTOMAKE_STATUS_MAP = {
    "PASS": "PASSED",
    "FAIL": "FAILED",
    "SKIP": "SKIPPED",
    "XFAIL": "PASSED",
    "XPASS": "FAILED",
    "ERROR": "ERROR",
}
AUTOMAKE_LINE = re.compile(
    r"^(?P<status>PASS|FAIL|SKIP|XFAIL|XPASS|ERROR):\s+(?P<name>\S+)\s*$"
)


def parse_automake(log_text: str) -> dict[str, str]:
    """Map test program -> status from an Automake `make check` run."""
    results: dict[str, str] = {}
    for line in log_text.splitlines():
        m = AUTOMAKE_LINE.match(line.rstrip())
        if not m:
            continue
        results[m.group("name")] = AUTOMAKE_STATUS_MAP[m.group("status")]

    # Automake test failures normally surface through `make` as exit 1 or 2.
    # Any other nonzero status is an execution failure (for example 137 after a
    # SIGKILL), so even a FAIL line printed before termination is only a partial
    # result and must not be frozen as a completed run.
    exit_match = EXITCODE_LINE.search(log_text)
    if exit_match is not None and int(exit_match.group(1)) not in (0, 1, 2):
        return {}
    return _discard_if_truncated(results, log_text)
