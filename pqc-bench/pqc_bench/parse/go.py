"""`go test -json` output."""

from __future__ import annotations

import json

# `go test -json` emits one JSON object per line; each test result is an event
#   {"Action":"pass|fail|skip", "Package":"go.dedis.ch/kyber/v3/share/...", "Test":"TestX"}
# (events without a "Test" key are package-level — ignored here, so a package
# that fails to compile contributes no test rows, which is itself the build-fail
# signal). Test ids are "<package>::<TestName>" to stay unique across packages.
GO_STATUS_MAP = {"pass": "PASSED", "fail": "FAILED", "skip": "SKIPPED"}


def parse_go(log_text: str) -> dict[str, str]:
    """Map test_id → PASSED|FAILED|SKIPPED from `go test -json` output."""
    results: dict[str, str] = {}
    for raw_line in log_text.splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        action = ev.get("Action")
        test = ev.get("Test")
        if not test or action not in GO_STATUS_MAP:
            continue
        pkg = ev.get("Package", "")
        test_id = f"{pkg}::{test}" if pkg else test
        results[test_id] = GO_STATUS_MAP[action]
    return results
