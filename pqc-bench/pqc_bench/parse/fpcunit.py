"""FPCUnit's plain console format."""

from __future__ import annotations

import re

from ._common import EXITCODE_LINE, _discard_if_truncated

# FPCUnit's console runner (`--format=plain`) prints a tree: the synthetic
# `SuiteList` root, one line per registered suite class, then one line per test
# case indented beneath its class.
#
#   SuiteList Time:09.408 N:27 E:0 F:2 I:0
#     TTestMlDsa Time:09.408 N:27 E:0 F:2 I:0
#       01.263  TestConsistency44
#       00.003  TestKeyGenAcvp44  Failed: Crypto/Pqc/MlDsa/Acvp/keyGen_ML-DSA-44.txt: pk
#   Expected:
#   "True"
#         Exception:   Crypto/Pqc/MlDsa/Acvp/keyGen_ML-DSA-44.txt: pk
#         at   $00000000005505C2  ONVECTOR,  line 201 of ../src/Crypto/MlDsaTests.pas
#
# A bare `<time>  <Name>` line is a pass; a trailing `Failed:`, `Error:` or
# `Ignored test:` marker carries the verdict. Assertion text spills onto the
# following lines at column 0 ("Expected:", "True"), and the run ends with a
# "List of failures:" section repeating each failure as
# `Message: <Class>.<Test>: ...`. None of that noise carries a leading
# duration field, which is what the case pattern anchors on, so a message body
# cannot be mistaken for another result. `--format=plainnotiming` and
# `--skiptiming` drop that field and are therefore unparseable here; a recipe
# using this parser must ask for plain output with timings.
#
# Test names are Pascal identifiers, unique only within their suite class
# (several classes in one binary declare `TestAll`), so each id is qualified
# with the nearest enclosing class -- the same `<Class>.<Test>` form the
# runner's own `--list` and failure summary print.
#
# The two shapes below follow plaintestreport.pp rather than one observed run:
# `TimeFormat` renders a duration as `ss.zzz`, prefixed `mm:` past a minute and
# `hh:mm:` past an hour, so a slow case prints `01:23.456` and a bare-decimal
# pattern would drop it -- and dropping it would fail the case-count check
# below and discard the whole run. The ignored marker is spelled
# `Ignored test:`, not `Ignored:`; `Ignored:` is accepted too so that a runner
# version using the shorter spelling does not go unparsed.
_FPCUNIT_DURATION = r"(?:\d+:){0,2}\d+\.\d+"
FPCUNIT_SUITE_LINE = re.compile(
    r"^(?P<indent> *)(?P<name>\S+)(?: Time:" + _FPCUNIT_DURATION + r")?"
    r" N:\d+ E:\d+ F:\d+ I:\d+\s*$"
)
FPCUNIT_CASE_LINE = re.compile(
    r"^(?P<indent> *)" + _FPCUNIT_DURATION + r" {2}(?P<name>\S+)"
    r"(?: {2}(?P<status>Failed|Error|Ignored test|Ignored):.*)?$"
)
FPCUNIT_RUN_COUNT = re.compile(
    r"^Number of run tests:\s*(?P<count>\d+)\s*$", re.MULTILINE
)
# An ignored case is one the suite declined to run, like unittest's skip, so it
# is reported rather than dropped; the runner still counts it in `N`.
FPCUNIT_STATUS_MAP = {
    "Failed": "FAILED",
    "Error": "ERROR",
    "Ignored test": "SKIPPED",
    "Ignored": "SKIPPED",
}
# TProgressWriter.GetExitCode is `Ord(failures<>0) or 2*Ord(errors<>0)`, so the
# runner itself only ever exits 0, 1, 2 or 3.
_FPCUNIT_RUNNER_EXITS = (0, 1, 2, 3)


def parse_fpcunit(log_text: str) -> dict[str, str]:
    """Map `<Suite>.<Test>` -> PASSED|FAILED|ERROR|SKIPPED from FPCUnit plain output."""
    results: dict[str, str] = {}
    cases = 0
    suites: list[tuple[int, str]] = []
    for raw_line in log_text.splitlines():
        line = raw_line.rstrip()
        suite = FPCUNIT_SUITE_LINE.match(line)
        if suite:
            indent = len(suite.group("indent"))
            while suites and suites[-1][0] >= indent:
                suites.pop()
            suites.append((indent, suite.group("name")))
            continue
        m = FPCUNIT_CASE_LINE.match(line)
        if not m:
            continue
        indent = len(m.group("indent"))
        enclosing = [name for depth, name in suites if depth < indent]
        # `SuiteList` is the runner's synthetic root, not a declared class.
        qualifier = enclosing[-1] if enclosing and enclosing[-1] != "SuiteList" else ""
        name = m.group("name")
        test_id = f"{qualifier}.{name}" if qualifier else name
        results[test_id] = FPCUNIT_STATUS_MAP.get(m.group("status"), "PASSED")
        cases += 1

    # Each report closes with its own case count. A log carrying fewer cases
    # than it says it ran was cut off mid-stream, or the pattern above has
    # drifted from the format; neither is safe to score, so report nothing
    # rather than a partial sweep that reads as complete. The counts are summed
    # because one command may invoke the runner several times -- once per
    # `--suite=` -- and append the reports.
    claimed = FPCUNIT_RUN_COUNT.findall(log_text)
    if claimed and cases != sum(int(count) for count in claimed):
        return {}

    # A finished report always ends with that trailer, so its absence next to a
    # non-zero exit is a run that stopped mid-stream. _discard_if_truncated
    # alone would keep such a log whenever a failing row had already been
    # printed, because the row "explains" the exit status; here the missing
    # trailer says the run never reached its own summary, which it cannot
    # explain. An exit code the runner does not produce itself means the same.
    exit_match = EXITCODE_LINE.search(log_text)
    if exit_match is not None:
        code = int(exit_match.group(1))
        if code not in _FPCUNIT_RUNNER_EXITS:
            return {}
        if code != 0 and not claimed:
            return {}
    return _discard_if_truncated(results, log_text)
