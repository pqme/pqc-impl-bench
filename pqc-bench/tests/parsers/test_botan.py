"""Botan log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import botan_requested_groups, botan_silent_groups, get_parser, parse_botan

from .helpers import phase_log

class BotanParserTests(unittest.TestCase):
    def test_group_qualified_results_and_excluded_summary(self) -> None:
        log = phase_log(
            0,
            "Testing Botan 3.6.0 (unreleased, revision git:4996790e, ...)\n"
            "Properties:\n"
            "  CPU flags: rdtsc sse2 ssse3\n"
            "ml_kem_kat:\n"
            "ml_kem_acvp_kat_keygen:\n"
            "PQC ACVP KAT for ML-KEM KeyGen with parameters ML-KEM-512 "
            "ran 200 tests in 1.26 msec all ok\n"
            "ml_kem_acvp_kat_encap:\n"
            "PQC ACVP KAT for ML-KEM Encap with parameters ML-KEM-512 "
            "ran 75 tests in 1.45 msec 3 tests failed\n"
            "Tests complete ran 275 tests in 2.71 msec all tests ok\n",
        )
        # `ml_kem_kat` registered no runnable test, so it contributes no id.
        # The grand total is excluded by name and cannot mask the failing group.
        self.assertEqual(
            {
                "ml_kem_acvp_kat_keygen::PQC ACVP KAT for ML-KEM KeyGen with "
                "parameters ML-KEM-512": "PASSED",
                "ml_kem_acvp_kat_encap::PQC ACVP KAT for ML-KEM Encap with "
                "parameters ML-KEM-512": "FAILED",
            },
            parse_botan(log),
        )

    def test_elapsed_time_clause_is_optional(self) -> None:
        log = phase_log(0, "kyber_kat:\nKyber roundtrip ran 4 tests all ok")
        self.assertEqual({"kyber_kat::Kyber roundtrip": "PASSED"}, parse_botan(log))

    def test_absent_module_is_not_a_synthetic_failure(self) -> None:
        # At the base commit configure.py aborts before botan-test is built; the
        # phase must report no test rather than a failing algorithm test.
        log = phase_log(1, "  ERROR: Module not found: ml_kem")
        self.assertEqual({}, parse_botan(log))

    def test_run_without_per_test_lines_falls_back_to_exit_code(self) -> None:
        self.assertEqual(
            {"functional_test": "PASSED"},
            parse_botan(phase_log(0, "Tests complete ran 825 tests in 13.65 msec all tests ok")),
        )

    def test_all_green_but_nonzero_exit_is_discarded(self) -> None:
        # A runner that prints results and then dies (SIGSEGV here) must not be
        # reported as a clean pass; the phase collapses to the no-result signal.
        log = phase_log(
            139,
            "ml_kem_acvp_kat_keygen:\n"
            "PQC ACVP KAT for ML-KEM KeyGen with parameters ML-KEM-512 "
            "ran 200 tests in 1.26 msec all ok\n",
        )
        self.assertEqual({}, parse_botan(log))

    def test_nonzero_exit_explained_by_a_failure_is_kept(self) -> None:
        # botan-test exits non-zero when a test fails; that is the ordinary
        # failing-test case and the parsed rows stay.
        log = phase_log(
            1,
            "ml_kem_kat:\n"
            "PQC KAT for ML-KEM with parameters ML-KEM-512 "
            "ran 375 tests in 5.94 msec 2 tests failed\n",
        )
        self.assertEqual(
            {"ml_kem_kat::PQC KAT for ML-KEM with parameters ML-KEM-512": "FAILED"},
            parse_botan(log),
        )

    def test_requested_groups_read_from_command(self) -> None:
        cmd = (
            "python3 ./configure.py --minimized-build --enable-modules=ml_kem,aes "
            "&& make -j$(nproc) botan-test "
            "&& LD_LIBRARY_PATH=. ./botan-test ml_kem_kat ml_kem_acvp_kat_keygen"
        )
        self.assertEqual(
            ["ml_kem_kat", "ml_kem_acvp_kat_keygen"], botan_requested_groups(cmd)
        )
        # The broad suite names no group and is therefore never flagged.
        self.assertEqual(
            [], botan_requested_groups("make botan-test && ./botan-test")
        )

    def test_silent_group_is_reported(self) -> None:
        cmd = "./botan-test ml_kem_kat ml_kem_acvp_kat_keygen"
        results = {"ml_kem_acvp_kat_keygen::PQC ACVP KAT for ML-KEM KeyGen": "PASSED"}
        # ml_kem_kat registered but ran nothing -- a silent coverage gap, not a pass.
        self.assertEqual(["ml_kem_kat"], botan_silent_groups(cmd, results))
        results["ml_kem_kat::PQC KAT for ML-KEM"] = "PASSED"
        self.assertEqual([], botan_silent_groups(cmd, results))

    def test_registered(self) -> None:
        self.assertIs(get_parser("botan"), parse_botan)


if __name__ == "__main__":
    unittest.main()
