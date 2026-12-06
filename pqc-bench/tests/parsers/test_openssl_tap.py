"""OpenSSLTAP log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import get_parser, parse_openssl_tap

from .helpers import phase_log

class OpenSSLTAPParserTests(unittest.TestCase):
    def test_pass_fail_skip_and_aggregate_lines(self) -> None:
        log = (
            "03-test_internal_ml_kem.t ... ok\n"
            "30-test_ml_dsa.t ............ Dubious, test returned 1\n"
            "01-test_symbols.t ........... skipped: disabled in this build\n"
            "All tests successful.\n"
            "Files=3, Tests=5,  1 wallclock secs\n"
        )
        self.assertEqual(
            {
                "03-test_internal_ml_kem.t": "PASSED",
                "30-test_ml_dsa.t": "FAILED",
            },
            parse_openssl_tap(log),
        )

    def test_build_failure_yields_empty(self) -> None:
        self.assertEqual(
            {},
            parse_openssl_tap(
                "test/evp_extra_test.c:36:11: fatal error: crypto/ml_kem.h"
            ),
        )

    def test_registered(self) -> None:
        self.assertIs(get_parser("openssl-tap"), parse_openssl_tap)


if __name__ == "__main__":
    unittest.main()
