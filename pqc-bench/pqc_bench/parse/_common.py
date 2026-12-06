"""Shared truncation guard: a run that stopped mid-stream is not a result."""

from __future__ import annotations

import re

# `exitcode`: for suites that don't emit structured per-test output — typically
# make-based C crypto tests where a single binary runs a batch of checks in main()
# and signals overall pass/fail only through its process exit status (0 = pass).
# run_phase records that status as `=== exit_code: N` at the top of every phase
# log, so the whole test command collapses to one logical test with a stable id
# ("functional_test") so R1/R2/R3 categorisation compares like-for-like.
#
# A non-zero exit is ambiguous: the test ran and failed, or execution stopped
# before a test could run. We must not conflate the two. Pre-test failures include
# compiler/linker errors, a missing scheme directory, a requested Botan module
# that is absent at the base commit, or JUnit being asked to run classes introduced
# by the fix. These phases return an empty map, so a later passing phase is
# categorised R2_NOT_RUN_TO_R3_PASS rather than as a spurious R2_FAIL_TO_R3_PASS.
#
# A bare `make: *** ... Error N` is deliberately not enough: make also emits it
# when a test invoked by a recipe runs and returns non-zero. A real build break
# must include one of the unambiguous markers below.
EXITCODE_LINE = re.compile(r"^=== exit_code:\s*(-?\d+)", re.MULTILINE)
PRE_TEST_FAILURE = re.compile(
    r"(?m)^(?:"
    r".*: error: "  # gcc/clang compile error
    r"|.*: fatal error: "  # missing header, etc.
    r"|.*undefined reference to "  # linker error
    r"|/usr/bin/ld: "  # linker error
    r"|cc1(?:plus)?: "  # compiler driver error
    r"|/bin/sh:\s+\d+:\s+cd: can't cd to "  # requested PQClean scheme is absent
    r"|\s*ERROR: Module not found: "  # Botan configure: requested module absent
    r"|Could not find class: "  # JUnitCore: requested test class absent
    r")"
)


# A parser that finds per-test lines normally ignores the process exit status:
# the lines themselves carry pass/fail. That breaks down when a runner dies
# part-way -- a SIGSEGV, an OOM kill, or a harness error raised after the last
# result was printed. The log then holds only green rows while the exit status
# says the run never finished, and reporting those rows as passes presents a
# truncated run as a clean one.
#
# So an all-green result set whose phase exited non-zero is discarded, collapsing
# it to the same empty "nothing trustworthy here" map a build failure produces.
# A non-zero exit that *is* explained by a parsed non-passing row is the ordinary
# failing-test case (both botan-test and wolfSSL's unit runner exit non-zero when
# a test fails) and is kept untouched, as is any log with no exit-code header.
_TRUSTED_WHEN_GREEN = ("PASSED", "SKIPPED")


def _discard_if_truncated(results: dict[str, str], log_text: str) -> dict[str, str]:
    """Drop an all-passing result set whose process exited non-zero."""
    if not results:
        return results
    m = EXITCODE_LINE.search(log_text)
    if m is None or int(m.group(1)) == 0:
        return results
    if any(status not in _TRUSTED_WHEN_GREEN for status in results.values()):
        return results
    return {}
