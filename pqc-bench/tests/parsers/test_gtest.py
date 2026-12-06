"""GTest log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import get_parser, parse_gtest

from .helpers import phase_log

class GTestParserTests(unittest.TestCase):
    def test_ok_failed_skipped(self) -> None:
        log = (
            "[ RUN      ] PQDSAParameterTest.ParsePrivateKeySeed/0\n"
            "[       OK ] PQDSAParameterTest.ParsePrivateKeySeed/0 (5 ms)\n"
            "[ RUN      ] PQDSAParameterTest.ParsePrivateKeyBoth/1\n"
            "[  FAILED  ] PQDSAParameterTest.ParsePrivateKeyBoth/1 (3 ms)\n"
            "[  SKIPPED ] PQDSAParameterTest.SomethingElse (0 ms)\n"
        )
        self.assertEqual(
            {
                "PQDSAParameterTest.ParsePrivateKeySeed/0": "PASSED",
                "PQDSAParameterTest.ParsePrivateKeyBoth/1": "FAILED",
                "PQDSAParameterTest.SomethingElse": "SKIPPED",
            },
            parse_gtest(log),
        )

    def test_parametrized_failure_with_getparam(self) -> None:
        # gtest inserts ", where GetParam() = <...>" before the timing on a failing
        # parametrized test; the node name must still be captured (up to the comma).
        log = (
            "[  FAILED  ] All/PQDSAParameterTest.ParsePrivateKeyBoth/MLDSA44, "
            "where GetParam() = 136-byte object <4D-4C 44-53 ...> (0 ms)\n"
        )
        self.assertEqual(
            {"All/PQDSAParameterTest.ParsePrivateKeyBoth/MLDSA44": "FAILED"},
            parse_gtest(log),
        )

    def test_end_of_run_failure_summary_is_ignored(self) -> None:
        # The summary block reuses the [ FAILED ] tag without a (N ms) timing; it
        # must not leak "3" or the comma-listed names as tests.
        log = (
            "[  FAILED  ] All/PQDSAParameterTest.ParsePrivateKeyBoth/MLDSA44 (2 ms)\n"
            "[----------] 1 test from All/PQDSAParameterTest (2 ms total)\n"
            "[  PASSED  ] 33 tests.\n"
            "[  FAILED  ] 3 tests, listed below:\n"
            "[  FAILED  ] All/PQDSAParameterTest.ParsePrivateKeyBoth/MLDSA44\n"
        )
        self.assertEqual(
            {"All/PQDSAParameterTest.ParsePrivateKeyBoth/MLDSA44": "FAILED"},
            parse_gtest(log),
        )

    def test_build_failure_yields_empty(self) -> None:
        self.assertEqual({}, parse_gtest("ninja: build stopped: subcommand failed."))

    def test_registered(self) -> None:
        self.assertIs(get_parser("gtest"), parse_gtest)


if __name__ == "__main__":
    unittest.main()
