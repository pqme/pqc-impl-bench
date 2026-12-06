"""`unittest discover -v` output. Named for the parser key "unittest";
the module keeps a suffix so it cannot shadow the stdlib package."""

from __future__ import annotations

import re

# unittest discover -v emits lines like:
#   test_foo (module.path.TestClass.test_foo) ... ok
#   test_foo (module.path.TestClass) ... ok          # older style
#   test_foo (module.path.TestClass.test_foo) ... FAIL
#   test_foo (module.path.TestClass.test_foo) ... ERROR
#   test_foo (module.path.TestClass.test_foo) ... skipped 'reason'
UNITTEST_LINE = re.compile(
    r"^(?P<method>\w+)\s+\((?P<dotted>[\w\.]+)\)\s+\.\.\.\s+"
    r"(?P<status>ok|FAIL|ERROR|skipped(?:\s+'[^']*')?|expected failure|unexpected success)\s*$"
)

STATUS_MAP = {
    "ok": "PASSED",
    "FAIL": "FAILED",
    "ERROR": "ERROR",
    "expected failure": "PASSED",
    "unexpected success": "FAILED",
}


def parse_unittest(log_text: str) -> dict[str, str]:
    """Map test_id → PASSED|FAILED|ERROR|SKIPPED."""
    results: dict[str, str] = {}
    for raw_line in log_text.splitlines():
        line = raw_line.rstrip()
        m = UNITTEST_LINE.match(line)
        if not m:
            continue
        method = m.group("method")
        dotted = m.group("dotted")
        status_raw = m.group("status")
        if status_raw.startswith("skipped"):
            status = "SKIPPED"
        else:
            status = STATUS_MAP.get(status_raw, status_raw.upper())
        # unittest's dotted form may or may not already include the method
        # name; normalise to "module.Class.method".
        if dotted.endswith("." + method):
            test_id = dotted
        else:
            test_id = f"{dotted}.{method}"
        results[test_id] = status
    return results
