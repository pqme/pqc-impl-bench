"""Jtreg log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import get_parser, parse_jtreg

from .helpers import phase_log

class JtregParserTests(unittest.TestCase):
    def test_pass_fail_error_and_aggregate_lines(self) -> None:
        log = (
            "Passed: sun/security/provider/acvp/Launcher.java\n"
            "FAILED: sun/security/provider/all/Deterministic.java\n"
            "Error: sun/security/provider/SomeSetup.java\n"
            "Error: Some tests failed or other problems occurred.\n"
            "Test results: passed: 1; failed: 1; error: 1\n"
        )
        self.assertEqual(
            {
                "sun/security/provider/acvp/Launcher.java": "PASSED",
                "sun/security/provider/all/Deterministic.java": "FAILED",
                "sun/security/provider/SomeSetup.java": "ERROR",
            },
            parse_jtreg(log),
        )

    def test_verbose_failure_pairs_test_with_result(self) -> None:
        log = (
            "TEST: sun/security/provider/acvp/Launcher.java\n"
            "ACTION: main -- Failed. Execution failed\n"
            "TEST RESULT: Failed. Execution failed: `main' threw exception\n"
            "Test results: failed: 1\n"
            "Error: Some tests failed or other problems occurred.\n"
        )
        self.assertEqual(
            {"sun/security/provider/acvp/Launcher.java": "FAILED"},
            parse_jtreg(log),
        )

    def test_build_failure_yields_empty(self) -> None:
        self.assertEqual(
            {},
            parse_jtreg("configure: error: Could not find a valid Boot JDK"),
        )

    def test_registered(self) -> None:
        self.assertIs(get_parser("jtreg"), parse_jtreg)


if __name__ == "__main__":
    unittest.main()
