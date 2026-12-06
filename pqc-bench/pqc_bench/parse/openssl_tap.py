"""OpenSSL's TAP harness output."""

from __future__ import annotations

import re

# OpenSSL test/run_tests.pl uses the Perl TAP harness and prints one summary
# line per recipe. Keep the recipe filename as the stable test id. Build or
# configuration failures occur before these lines and yield an empty result map.
OPENSSL_TAP_LINE = re.compile(
    r"^(?P<name>\S+\.t)\s+\.*\s+"
    r"(?P<status>ok|skipped(?::.*)?|Dubious(?:,.*)?|not ok(?:\s+.*)?)\s*$",
    re.IGNORECASE,
)


def parse_openssl_tap(log_text: str) -> dict[str, str]:
    """Map OpenSSL TAP recipe filename to PASSED|FAILED (skips omitted)."""
    results: dict[str, str] = {}
    for raw_line in log_text.splitlines():
        m = OPENSSL_TAP_LINE.match(raw_line.rstrip())
        if not m:
            continue
        status = m.group("status").lower()
        if status == "ok":
            parsed = "PASSED"
        elif status.startswith("skipped"):
            continue
        else:
            parsed = "FAILED"
        results[m.group("name")] = parsed
    return results
