"""Pytest log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import parse_pytest

from .helpers import phase_log

class PytestParserTests(unittest.TestCase):
    def test_simple_ids(self) -> None:
        log = (
            "PASSED tests/test_hash.py::test_sha256[abc]\n"
            "FAILED tests/test_hash.py::test_sha512[long] - AssertionError: x != y\n"
        )
        self.assertEqual(
            {
                "tests/test_hash.py::test_sha256[abc]": "PASSED",
                "tests/test_hash.py::test_sha512[long]": "FAILED",
            },
            parse_pytest(log),
        )

    def test_ids_with_spaces_are_not_truncated(self) -> None:
        # PQClean uses custom parametrization ids containing spaces; the node id
        # must be captured whole, not clipped at the first space.
        log = (
            "PASSED test_required_symbols.py::test_required_symbols"
            "[clean implementation of ml-kem-768]\n"
            "FAILED test_required_symbols.py::test_required_symbols"
            "[aarch64 implementation of ml-dsa-44] - AssertionError: missing symbol\n"
        )
        self.assertEqual(
            {
                "test_required_symbols.py::test_required_symbols"
                "[clean implementation of ml-kem-768]": "PASSED",
                "test_required_symbols.py::test_required_symbols"
                "[aarch64 implementation of ml-dsa-44]": "FAILED",
            },
            parse_pytest(log),
        )

    def test_aggregate_skip_explanations_are_not_test_ids(self) -> None:
        log = (
            "PASSED tests/test_kat.py::test_kem[NTRU-HPS-2048-509]\n"
            "SKIPPED [5] tests/test_kat.py:14: Not enabled\n"
            "ERROR tests/test_import.py - ImportError: missing dependency\n"
        )
        self.assertEqual(
            {
                "tests/test_kat.py::test_kem[NTRU-HPS-2048-509]": "PASSED",
                "tests/test_import.py": "ERROR",
            },
            parse_pytest(log),
        )

    def test_abnormal_termination_discards_partial_results(self) -> None:
        for status in ("PASSED", "FAILED"):
            with self.subTest(status=status):
                log = f"=== exit_code: 137\n{status} functest::one\n"
                self.assertEqual({}, parse_pytest(log))

    def test_normal_failure_exit_keeps_failed_results(self) -> None:
        log = "=== exit_code: 1\nFAILED functest::one\n"
        self.assertEqual({"functest::one": "FAILED"}, parse_pytest(log))


if __name__ == "__main__":
    unittest.main()
