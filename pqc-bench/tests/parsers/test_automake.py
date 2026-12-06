"""Automake log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import get_parser, parse_automake

from .helpers import phase_log

class AutomakeParserTests(unittest.TestCase):
    def test_per_program_results_and_summary_block_is_ignored(self) -> None:
        log = (
            "=== exit_code: 1\n"
            "PASS: version\n"
            "PASS: t-secmem\n"
            "FAIL: t-mlkem\n"
            "SKIP: t-x448\n"
            "XFAIL: t-known-broken\n"
            "XPASS: t-surprise\n"
            "ERROR: t-setup\n"
            "# TOTAL: 7\n"
            "# PASS:  2\n"
            "# FAIL:  1\n"
        )
        self.assertEqual(
            {
                "version": "PASSED",
                "t-secmem": "PASSED",
                "t-mlkem": "FAILED",
                "t-x448": "SKIPPED",
                # An expected failure counts as passing, an unexpected pass as failing.
                "t-known-broken": "PASSED",
                "t-surprise": "FAILED",
                "t-setup": "ERROR",
            },
            parse_automake(log),
        )

    def test_build_failure_yields_empty(self) -> None:
        # `make check` that never builds a test program emits no result line.
        self.assertEqual(
            {},
            parse_automake("=== exit_code: 2\nmake: *** [Makefile:842: check] Error 1\n"),
        )

    def test_all_green_but_nonzero_exit_is_discarded(self) -> None:
        # A truncated run (killed part-way) must not read as a clean suite.
        log = "=== exit_code: 137\nPASS: version\nPASS: t-secmem\n"
        self.assertEqual({}, parse_automake(log))

    def test_failure_before_abnormal_termination_is_discarded(self) -> None:
        # A FAIL row does not make a process killed part-way into a complete run.
        log = "=== exit_code: 137\nPASS: version\nFAIL: t-mlkem\n"
        self.assertEqual({}, parse_automake(log))

    def test_nonzero_exit_explained_by_a_failure_is_kept(self) -> None:
        # GNU make commonly returns 2 when an Automake test program fails.
        log = "=== exit_code: 2\nPASS: version\nFAIL: t-mlkem\n"
        self.assertEqual(
            {"version": "PASSED", "t-mlkem": "FAILED"},
            parse_automake(log),
        )

    def test_registered(self) -> None:
        self.assertIs(get_parser("automake"), parse_automake)


if __name__ == "__main__":
    unittest.main()
