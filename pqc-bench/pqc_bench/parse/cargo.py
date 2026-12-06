"""`cargo test` output, including its two-line pending form."""

from __future__ import annotations

import re

from ._common import _discard_if_truncated

# Rust's libtest harness (`cargo test`) prints one line per test:
#   test algebra::test::decompose ... ok
#   test test::many_round_trip ... FAILED
#   test src/lib.rs - Signature (line 80) ... ok      # doctest
#   test result: FAILED. 10 passed; 1 failed; 0 ignored; ...
# A *compilation* failure prints no `test … ` lines at all, so the run yields an
# empty map — the caller sees R2 with zero tests, which is itself the signal
# that the test binary never built (e.g. a needed derive landed in the wrong
# patch). We tag each id with its source binary prefix when cargo emits the
# `Running <path>` banner, to keep names unique across lib/integration targets.
CARGO_RUNNING = re.compile(r"^\s*(?:Running|Doc-tests)\s+(?P<target>\S+)")
CARGO_LINE = re.compile(
    r"^test\s+(?P<name>.+?)\s+\.\.\.\s+(?P<status>ok|FAILED|ignored)\s*$"
)
CARGO_PENDING_LINE = re.compile(r"^test\s+(?P<name>.+?)\s+\.\.\.")
CARGO_PENDING_STATUS = re.compile(r"^(?P<status>ok|FAILED|ignored)\s*$")

CARGO_STATUS_MAP = {"ok": "PASSED", "FAILED": "FAILED", "ignored": "SKIPPED"}


def parse_cargo(log_text: str) -> dict[str, str]:
    """Map test_id → PASSED|FAILED|SKIPPED from `cargo test` libtest output."""
    results: dict[str, str] = {}
    target = ""
    pending_test: str | None = None
    for raw_line in log_text.splitlines():
        line = raw_line.rstrip()
        running = CARGO_RUNNING.match(line)
        if running:
            # e.g. "Running unittests src/lib.rs (target/debug/deps/ml_dsa-abc123)"
            # → use the crate/dep stem as a stable prefix.
            target = running.group("target").rsplit("/", 1)[-1].split("-")[0]
            pending_test = None
            continue
        m = CARGO_LINE.match(line)
        if not m:
            pending = CARGO_PENDING_LINE.match(line)
            if pending:
                pending_test = pending.group("name")
                continue
            if pending_test:
                status = CARGO_PENDING_STATUS.match(line.strip())
                if status:
                    test_id = f"{target}::{pending_test}" if target else pending_test
                    results[test_id] = CARGO_STATUS_MAP[status.group("status")]
                    pending_test = None
            continue
        name = m.group("name")
        test_id = f"{target}::{name}" if target else name
        results[test_id] = CARGO_STATUS_MAP[m.group("status")]
        pending_test = None
    return _discard_if_truncated(results, log_text)
