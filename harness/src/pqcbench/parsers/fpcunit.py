"""FPCUnit console runner, ``--format=plain`` (Free Pascal / Lazarus).

    Time:00.120 N:3 E:0 F:1 I:0
      TTestMlDsa Time:00.120 N:3 E:0 F:1 I:0
        00.040  TestConsistency44
        00.041  TestConsistency65  Failed: Expected ...
    ...
    List of failures:
      Failure:
        Message:           TTestMlDsa.TestConsistency65: Expected ...

Names are ``<suite>.<test>``. A test is PASSED when listed without a failure/error marker
and not named in a ``List of failures`` / ``List of errors`` block.
Format status: unverified against a real log until the gold-patch gate captures one.
"""

from __future__ import annotations

import re

from pqcbench.parsers.base import ParseResult, TestStatus

_SUITE = re.compile(r"^\s*(?P<suite>T\w+)\s+Time:\S+\s+N:\d+")
_TEST = re.compile(r"^\s+\d+[:.]\d+(?:\.\d+)?\s+(?P<test>\w+)(?P<rest>.*)$")
_LIST = re.compile(r"^\s*List of (?P<kind>failures|errors)\s*:?\s*$", re.IGNORECASE)
_MESSAGE = re.compile(r"^\s*Message:\s+(?P<suite>T\w+)\.(?P<test>\w+)")


def parse_fpcunit(log: str) -> ParseResult:
    result = ParseResult()
    suite: str | None = None
    listing: TestStatus | None = None
    for raw in log.splitlines():
        line = raw.rstrip()
        header = _SUITE.match(line)
        if header:
            suite = header.group("suite")
            listing = None
            continue
        block = _LIST.match(line)
        if block:
            listing = (
                TestStatus.FAILED if block.group("kind").lower() == "failures" else TestStatus.ERROR
            )
            continue
        if listing is not None:
            message = _MESSAGE.match(line)
            if message:
                result.record(f"{message.group('suite')}.{message.group('test')}", listing)
            continue
        test = _TEST.match(line)
        if test and suite:
            rest = test.group("rest")
            if re.search(r"\bError\b", rest):
                status = TestStatus.ERROR
            elif re.search(r"\bFail(?:ed|ure)?\b", rest):
                status = TestStatus.FAILED
            else:
                status = TestStatus.PASSED
            result.record(f"{suite}.{test.group('test')}", status)
    return result
