"""`v -stats test` output."""

from __future__ import annotations

import re

from ._common import EXITCODE_LINE, _discard_if_truncated

# V's test runner prints one aggregate line per _test.v file by default, but with
# `-stats` it prints one line per test *function*:
#   OK    [ 1/13]  121.558 ms   37 asserts | x.crypto.mldsa.test_keygen_sign_verify()
#   OK                 0.023 ms    2 asserts | main.test_aes()
#   OK                 0.017 ms   NO asserts | main.test_cfb_stream_cipher()
# The [n/m] counter is omitted for files containing one test function, and V uses
# "NO asserts" for a function with none. Leading whitespace and the singular
# assert noun also vary. A preceding "running tests in:" banner identifies the
# source file. Include that repo-relative path in every id because broad V suites
# commonly contain repeated names such as main.test_short_messages.
#
# Per-file summary lines ("OK  830.406 ms vlib/.../mldsa_test.v") have no pipe and
# are ignored, as is the "Summary for running V tests" tally. A compile failure
# prints no function line, so the phase yields an empty map. SKIP is mapped
# defensively; only OK and FAIL were observed in practice.
VTEST_STATUS_MAP = {"OK": "PASSED", "FAIL": "FAILED", "SKIP": "SKIPPED"}
VTEST_RUNNING = re.compile(r"^\s*running tests in:\s*(?P<path>.+?)\s*$")
VTEST_LINE = re.compile(
    r"^\s*(?P<status>OK|FAIL|SKIP)\s+"
    r"(?:\[\s*\d+/\d+\]\s+)?[\d.]+\s*ms\s+"
    r"(?:\d+\s+asserts?|NO\s+asserts)\s*\|\s*(?P<name>\S+?)\(\)\s*$"
)


def _vtest_repo_path(path: str) -> str:
    """Normalise the V runner's test-file banner to a stable repository path."""
    path = path.replace("\\", "/")
    if "/repo/" in path:
        return path.split("/repo/", 1)[1]
    return path.removeprefix("./")


def parse_vtest(log_text: str) -> dict[str, str]:
    """Map source-file-qualified function -> status from `v -stats test`."""
    results: dict[str, str] = {}
    current_file: str | None = None
    for line in log_text.splitlines():
        line = line.rstrip()
        running = VTEST_RUNNING.match(line)
        if running:
            current_file = _vtest_repo_path(running.group("path"))
            continue
        m = VTEST_LINE.match(line)
        if not m:
            continue
        name = m.group("name")
        test_id = f"{current_file}::{name}" if current_file else name
        results[test_id] = VTEST_STATUS_MAP[m.group("status")]

    # V uses 1 for ordinary test/compilation failure. Any other nonzero code is
    # an interrupted or crashed harness, so rows printed before it stopped are
    # partial even if one of them already says FAIL.
    exit_match = EXITCODE_LINE.search(log_text)
    if exit_match is not None and int(exit_match.group(1)) not in (0, 1):
        return {}
    return _discard_if_truncated(results, log_text)
