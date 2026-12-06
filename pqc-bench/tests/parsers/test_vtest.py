"""VTest log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import get_parser, parse_vtest

from .helpers import phase_log

class VTestParserTests(unittest.TestCase):
    def test_per_function_results_ignore_file_and_summary_lines(self) -> None:
        log = (
            "=== exit_code: 1\n"
            "compilation took: 414.960 ms, compilation speed: 107448 vlines/s\n"
            "running tests in: /repo/vlib/x/crypto/mldsa/mldsa_test.v\n"
            "     OK    [ 1/3]   121.558 ms    37 asserts | x.crypto.mldsa.test_keygen()\n"
            "     OK    [ 2/3]     0.000 ms     1 assert  | x.crypto.mldsa.test_field_mul()\n"
            "   > assert 1 == 2\n"
            "      FAIL  [ 3/3]     0.020 ms     1 assert  | x.crypto.mldsa.test_broken()\n"
            '     Summary for running V tests in "mldsa_test.v": 2 passed, 3 total.\n'
            "OK     830.406 ms vlib/x/crypto/mldsa/mldsa_test.v\n"
        )
        self.assertEqual(
            {
                "vlib/x/crypto/mldsa/mldsa_test.v::x.crypto.mldsa.test_keygen": "PASSED",
                "vlib/x/crypto/mldsa/mldsa_test.v::x.crypto.mldsa.test_field_mul": "PASSED",
                "vlib/x/crypto/mldsa/mldsa_test.v::x.crypto.mldsa.test_broken": "FAILED",
            },
            parse_vtest(log),
        )

    def test_counterless_no_asserts_and_duplicate_names_are_preserved(self) -> None:
        log = (
            "=== exit_code: 0\n"
            "running tests in: /repo/vlib/crypto/aes/aes_test.v\n"
            "     OK       0.023 ms     2 asserts | main.test_short_messages()\n"
            "running tests in: /repo/vlib/crypto/sha1/sha1_test.v\n"
            "     OK       0.017 ms    NO asserts | main.test_short_messages()\n"
        )
        self.assertEqual(
            {
                "vlib/crypto/aes/aes_test.v::main.test_short_messages": "PASSED",
                "vlib/crypto/sha1/sha1_test.v::main.test_short_messages": "PASSED",
            },
            parse_vtest(log),
        )

    def test_compile_failure_yields_empty(self) -> None:
        log = (
            "=== exit_code: 1\n"
            "vlib/x/crypto/mldsa/mldsa_test.v:5:1: error: unknown module `x.crypto.mldsa`\n"
        )
        self.assertEqual({}, parse_vtest(log))

    def test_all_green_but_nonzero_exit_is_discarded(self) -> None:
        log = (
            "=== exit_code: 137\n"
            "     OK    [ 1/1]   1.000 ms    2 asserts | x.crypto.mldsa.test_keygen()\n"
        )
        self.assertEqual({}, parse_vtest(log))

    def test_failure_before_abnormal_termination_is_discarded(self) -> None:
        log = (
            "=== exit_code: 137\n"
            "running tests in: /repo/vlib/x/crypto/mldsa/mldsa_test.v\n"
            "   FAIL [1/2] 1.000 ms 1 assert | x.crypto.mldsa.test_one()\n"
        )
        self.assertEqual({}, parse_vtest(log))

    def test_normal_failure_is_kept(self) -> None:
        log = (
            "=== exit_code: 1\n"
            "running tests in: ./vlib/x/crypto/mldsa/mldsa_test.v\n"
            "   FAIL [1/1] 1.000 ms 1 assert | x.crypto.mldsa.test_one()\n"
        )
        self.assertEqual(
            {
                "vlib/x/crypto/mldsa/mldsa_test.v::x.crypto.mldsa.test_one": "FAILED",
            },
            parse_vtest(log),
        )

    def test_registered(self) -> None:
        self.assertIs(get_parser("vtest"), parse_vtest)


if __name__ == "__main__":
    unittest.main()
