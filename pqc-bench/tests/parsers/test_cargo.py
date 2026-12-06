"""Cargo log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import get_parser, parse_cargo

from .helpers import phase_log

class CargoParserTests(unittest.TestCase):
    def test_green_rows_are_discarded_when_a_later_target_does_not_compile(self) -> None:
        log = phase_log(
            101,
            "running 1 test\n"
            "test test_kat_sha2_128f ... ok\n"
            "error: could not compile `slh-dsa` (lib test) due to 1 previous error",
        )
        self.assertEqual({}, parse_cargo(log))

    def test_nonzero_exit_explained_by_a_test_failure_is_kept(self) -> None:
        log = phase_log(101, "test tests::round_trip ... FAILED")
        self.assertEqual({"tests::round_trip": "FAILED"}, parse_cargo(log))

    def test_registered(self) -> None:
        self.assertIs(get_parser("cargo"), parse_cargo)


if __name__ == "__main__":
    unittest.main()
