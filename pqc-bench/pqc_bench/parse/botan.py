"""`botan-test` output, plus the helpers that tell which groups a
test command asked for and which of them stayed silent."""

from __future__ import annotations

import re

from ._common import PRE_TEST_FAILURE, _discard_if_truncated
from .exitcode import parse_exitcode

# Botan compiles every test into a single `botan-test` binary; `./botan-test
# <group>...` runs only the named groups (BOTAN_REGISTER_TEST("ml_kem_kat", ...)).
# Its stdout reporter prints the group name as a bare header, then one line per
# registered test object inside that group:
#   ml_kem_acvp_kat_keygen:
#   PQC ACVP KAT for ML-KEM KeyGen with parameters ML-KEM-1024 ran 200 tests in 2.96 msec all ok
#   PQC ACVP KAT for ML-KEM Encap with parameters ML-KEM-512 ran 75 tests in 1.45 msec 3 tests failed
# and closes with a grand total that shares the same line shape:
#   Tests complete ran 825 tests in 13.65 msec all tests ok
# The total is excluded by name, so an "all tests ok" summary can never mask a
# group that failed (and its "all tests ok" spelling differs from a result's
# "all ok" anyway). The elapsed-time clause is optional because botan omits it
# when timing is unavailable.
#
# Ids are "<group>::<test name>", following the cargo/go convention here: a
# result name is only unique within its group, and the group is what the recipe's
# test_command actually selects. Botan buffers each group's results under its own
# header, so the most recently seen header owns the following result lines.
#
# A group that registers no runnable test prints its header and nothing else --
# e.g. `ml_kem_kat:` under --minimized-build, where the group's .vec data is not
# installed. That contributes no id at all rather than a vacuous PASSED, so a
# group that silently stops running is visible as a disappearing test rather than
# a passing one.
#
# configure/build failures ("ERROR: Module not found: ml_kem" at the base commit)
# emit no result lines; the exit-code fallback then returns an empty map through
# PRE_TEST_FAILURE, keeping "the module does not exist yet" distinct from "the
# algorithm is wrong". The fallback also covers a broad `./botan-test` run whose
# reporter is reconfigured to print nothing per test.
BOTAN_GROUP = re.compile(r"^(?P<group>[A-Za-z0-9_][A-Za-z0-9_./-]*):\s*$")
BOTAN_RESULT = re.compile(
    r"^(?P<name>\S.*?)\s+ran\s+\d+\s+tests?"
    r"(?:\s+in\s+[\d.]+\s+\w+)?\s+"
    r"(?P<status>all ok|\d+\s+tests?\s+failed)\s*$"
)
BOTAN_SUMMARY_NAME = "Tests complete"


def parse_botan(log_text: str) -> dict[str, str]:
    """Map "<group>::<test>" -> PASSED|FAILED from `botan-test` output."""
    results: dict[str, str] = {}
    group = ""
    for raw_line in log_text.splitlines():
        line = raw_line.rstrip()
        header = BOTAN_GROUP.match(line)
        if header:
            group = header.group("group")
            continue
        m = BOTAN_RESULT.match(line)
        if not m:
            continue
        name = m.group("name")
        if name == BOTAN_SUMMARY_NAME:
            continue
        test_id = f"{group}::{name}" if group else name
        results[test_id] = "PASSED" if m.group("status") == "all ok" else "FAILED"
    if not results:
        return parse_exitcode(log_text)
    return _discard_if_truncated(results, log_text)


# `./botan-test <group>...` runs exactly the groups named on the command line,
# and a group that is registered but has nothing runnable prints its header and
# no results at all. `ml_kem_kat` did that whenever the recipe forgot the `aes`
# module its seed DRBG needs: the phase still exited 0 and the remaining groups
# still passed, so the run looked clean while testing less than the recipe asked
# for. Nothing in a parsed result map can reveal that -- the missing group is
# simply absent -- so the requested groups are recovered from the command and
# compared against the groups that reported, letting the runner reject a silent
# gap instead of shipping it.
#
# Only meaningful for the fix phase (R3), where every requested group is expected
# to run: at R1/R2 the module under test legitimately does not exist yet. A bare
# `./botan-test` (the broad suite) names no group and is therefore never flagged.
BOTAN_TEST_INVOCATION = re.compile(r"\./botan-test\s+(?P<groups>[^&|;<>\n]*)")
BOTAN_GROUP_TOKEN = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")


def botan_requested_groups(test_command: str) -> list[str]:
    """Group names a recipe's test command passes to `./botan-test`."""
    m = BOTAN_TEST_INVOCATION.search(test_command)
    if not m:
        return []
    return [
        token
        for token in m.group("groups").split()
        if BOTAN_GROUP_TOKEN.match(token)
    ]


def botan_silent_groups(test_command: str, results: dict[str, str]) -> list[str]:
    """Requested botan groups that reported no test in `results`."""
    reported = {tid.split("::", 1)[0] for tid in results if "::" in tid}
    return [g for g in botan_requested_groups(test_command) if g not in reported]
