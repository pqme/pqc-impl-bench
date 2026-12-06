"""WolfSSL log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import get_parser, parse_wolfssl

from .helpers import phase_log

class WolfSSLParserTests(unittest.TestCase):
    def test_named_api_results(self) -> None:
        log = phase_log(
            1,
            "  Begin Group: slhdsa\n"
            "    385: test_wc_slhdsa : passed (  0.00003)\n"
            "    386: test_wc_slhdsa_sizes : failed (  0.00001)\n"
            "    387: test_wc_slhdsa_make_key : skipped (  0.00000)",
        )
        self.assertEqual(
            {
                "test_wc_slhdsa": "PASSED",
                "test_wc_slhdsa_sizes": "FAILED",
                "test_wc_slhdsa_make_key": "SKIPPED",
            },
            parse_wolfssl(log),
        )

    def test_broad_suite_falls_back_to_exit_code(self) -> None:
        self.assertEqual(
            {"functional_test": "PASSED"},
            parse_wolfssl(phase_log(0, "PASS: scripts/unit.test")),
        )

    def test_dilithium_self_test_is_a_named_result(self) -> None:
        log = phase_log(
            0,
            "AES test passed!\n"
            "DILITHIUM test passed!\n"
            "RSA test passed!",
        )
        self.assertEqual(
            {"dilithium_self_test": "PASSED"},
            parse_wolfssl(log),
        )
        self.assertEqual(
            {"dilithium_self_test": "FAILED"},
            parse_wolfssl(phase_log(1, "DILITHIUM test failed!")),
        )

    def test_compile_failure_is_not_synthetic_failure(self) -> None:
        self.assertEqual(
            {},
            parse_wolfssl(phase_log(2, "slhdsa.c:10:2: error: unknown type name")),
        )

    def test_registered(self) -> None:
        self.assertIs(get_parser("wolfssl"), parse_wolfssl)


if __name__ == "__main__":
    unittest.main()
