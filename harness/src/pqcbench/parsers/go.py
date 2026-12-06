"""``go test -json`` events.

    {"Action":"pass","Package":"github.com/cloudflare/circl/kem/mlkem","Test":"TestACVP/keyGen"}

Names are ``<package>::<test>``; subtests keep their ``/`` path. Package-level events (no
``Test``) are ignored, so a package that fails to compile contributes no tests.
"""

from __future__ import annotations

import json

from pqcbench.parsers.base import ParseResult, TestStatus

_STATUS = {"pass": TestStatus.PASSED, "fail": TestStatus.FAILED, "skip": TestStatus.SKIPPED}


def parse_go(log: str) -> ParseResult:
    result = ParseResult()
    for raw in log.splitlines():
        line = raw.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        action, test = event.get("Action"), event.get("Test")
        if not test or action not in _STATUS:
            continue
        package = event.get("Package", "")
        result.record(f"{package}::{test}" if package else str(test), _STATUS[action])
    return result
