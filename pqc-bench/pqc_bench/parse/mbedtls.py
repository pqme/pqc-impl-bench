"""Mbed TLS's test-suite output."""

from __future__ import annotations

import re

# mbedtls `test_suite_*` binaries print one fixed-width line per case:
#   PSA import/export raw: 1 bytes .................................... PASS
#   PSA generate key: raw data, 8 bits ............................... FAILED
#   <name> ...................................................... ----   (skipped)
# Descriptions that fill the output column are truncated and may have only one or
# zero leader dots. Some truncated descriptions collide, so the parser prefixes
# each case with its output ordinal to keep test IDs unique and stable across
# phases. Skipped lines still advance the ordinal even though they are omitted.
# The trailing summary ("PASSED (1982 / 1982 tests (334 skipped))") does not end
# in a standalone result status and therefore does not match.
# A `----` case is skipped (a feature not compiled in); like cargo/ctest we treat a
# skip as "did not run" and omit it, rather than emitting a SKIPPED status that the
# categoriser would score as a non-pass (a skip-in-both would otherwise land in
# R2_FAIL_TO_R3_FAIL; an omitted skip at R2 becomes R2_NOT_RUN_TO_R3_PASS in parsed evidence).
MBEDTLS_LINE = re.compile(
    r"^(?P<name>.+?)\s+(?:\.*\s+)?(?P<status>PASS|FAILED|----)\s*$"
)
MBEDTLS_STATUS_MAP = {"PASS": "PASSED", "FAILED": "FAILED"}


def parse_mbedtls(log_text: str) -> dict[str, str]:
    """Map test_id → PASSED|FAILED from mbedtls test_suite output (skips omitted)."""
    results: dict[str, str] = {}
    case_number = 0
    for raw_line in log_text.splitlines():
        m = MBEDTLS_LINE.match(raw_line.rstrip())
        if not m:
            continue
        case_number += 1
        status = m.group("status")
        if status in MBEDTLS_STATUS_MAP:
            name = m.group("name").rstrip(" .")
            test_id = f"{case_number:04d}:{name}"
            results[test_id] = MBEDTLS_STATUS_MAP[status]
    return results
