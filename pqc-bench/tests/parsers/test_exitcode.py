"""ExitCode log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import get_parser, parse_exitcode

from .helpers import phase_log

class ExitCodeParserTests(unittest.TestCase):
    def test_registered_under_exitcode(self) -> None:
        self.assertIs(get_parser("exitcode"), parse_exitcode)

    def test_zero_is_passed(self) -> None:
        self.assertEqual({"functional_test": "PASSED"}, parse_exitcode(phase_log(0)))

    def test_nonzero_is_failed(self) -> None:
        # A binary that ran and failed (e.g. mlkem-native's all-caps test error).
        log = phase_log(1, "ERROR test_invalid_pk\nERROR test_invalid_sk_b")
        self.assertEqual({"functional_test": "FAILED"}, parse_exitcode(log))

    def test_negative_exit_is_failed(self) -> None:
        # A crash (signal) is still a genuine run failure, not a build failure.
        self.assertEqual({"functional_test": "FAILED"}, parse_exitcode(phase_log(-11)))

    def test_compile_error_is_not_a_test_failure(self) -> None:
        # A build failure means the test never ran → empty map (not FAILED), so a
        # later passing phase is R2_NOT_RUN_TO_R3_PASS, not a spurious R2_FAIL_TO_R3_PASS.
        log = phase_log(2, "kem.c:12:5: error: unknown type name 'polyvec'")
        self.assertEqual({}, parse_exitcode(log))

    def test_make_wrapped_test_failure_is_failed(self) -> None:
        # A test invoked via `make quickcheck` that runs and fails makes make print
        # `make: *** ... Error 1` with no compiler error — that is a genuine test
        # failure (exit 2), NOT a build failure, so it must be FAILED, not empty.
        log = phase_log(
            2,
            "ERROR test_invalid_pk\nERROR test_invalid_sk_b\n"
            "make: *** [Makefile:18: quickcheck] Error 1",
        )
        self.assertEqual({"functional_test": "FAILED"}, parse_exitcode(log))

    def test_make_wrapped_compile_error_is_not_a_test_failure(self) -> None:
        # A real build break under make additionally prints a compiler error.
        log = phase_log(
            2,
            "kem.c:12:5: error: unknown type name 'polyvec'\n"
            "make: *** [Makefile:30: kem.o] Error 1",
        )
        self.assertEqual({}, parse_exitcode(log))

    def test_linker_error_is_not_a_test_failure(self) -> None:
        log = phase_log(1, "/usr/bin/ld: undefined reference to `check_pk'")
        self.assertEqual({}, parse_exitcode(log))

    def test_missing_pqclean_scheme_is_not_a_test_failure(self) -> None:
        log = phase_log(
            2,
            "/bin/sh: 1: cd: can't cd to ../crypto_sign/scheme/clean\n"
            "make: *** [Makefile:32: build-scheme] Error 2",
        )
        self.assertEqual({}, parse_exitcode(log))

    def test_missing_botan_module_is_not_a_test_failure(self) -> None:
        log = phase_log(1, "  ERROR: Module not found: frodokem")
        self.assertEqual({}, parse_exitcode(log))

    def test_missing_junit_classes_are_not_a_test_failure(self) -> None:
        log = phase_log(
            1,
            "JUnit version 4.11\n"
            "Could not find class: example.NewAlgorithmTests\n"
            "OK (0 tests)",
        )
        self.assertEqual({}, parse_exitcode(log))

    def test_missing_exit_code_is_empty(self) -> None:
        self.assertEqual({}, parse_exitcode("no header here"))


if __name__ == "__main__":
    unittest.main()
