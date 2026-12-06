"""V ``v -stats test <file>_test.v`` output.

With ``-stats`` each test function reports a line, and the runner then reports the file:

         OK    [ 1/13]     0.021 ms     4 asserts | x.crypto.mldsa.test_field_add_sub()
        FAIL   [ 2/13]     0.050 ms     1 assert  | x.crypto.mldsa.test_field_mul()
     OK    [1/1]  4312.109 ms vlib/x/crypto/mldsa/mldsa_test.v

Names are ``<test file>::<module.function>``. Function results are attributed to the next
file line; if none appears (a crash), to the last ``*_test.v`` path seen anywhere.
Format status: unverified against a real log until the gold-patch gate captures one.
"""

from __future__ import annotations

import re

from pqcbench.parsers.base import ParseResult, TestStatus

_FUNCTION = re.compile(r"^\s*(?P<status>OK|FAIL|SKIP)\b.*?\|\s*(?P<fn>[\w.]+)\(\)\s*$")
_FILE = re.compile(r"^\s*(?P<status>OK|FAIL|SKIP)\b.*?\s(?P<file>\S+_test\.v)\s*$")
_ANY_FILE = re.compile(r"(?P<file>[\w./-]+_test\.v)")
_STATUS = {"OK": TestStatus.PASSED, "FAIL": TestStatus.FAILED, "SKIP": TestStatus.SKIPPED}


def parse_vtest(log: str) -> ParseResult:
    result = ParseResult()
    pending: list[tuple[str, TestStatus]] = []
    last_file: str | None = None
    for raw in log.splitlines():
        line = raw.rstrip()
        function = _FUNCTION.match(line)
        if function:
            pending.append((function.group("fn"), _STATUS[function.group("status")]))
            continue
        file_line = _FILE.match(line)
        if file_line:
            last_file = file_line.group("file")
            for name, status in pending:
                result.record(f"{last_file}::{name}", status)
            pending = []
            continue
        seen = _ANY_FILE.search(line)
        if seen:
            last_file = seen.group("file")
    if pending:
        if last_file is None:
            result.warnings.append("function results without any test file path")
        for name, status in pending:
            result.record(f"{last_file}::{name}" if last_file else name, status)
    return result
