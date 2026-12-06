"""FPCUnit log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import get_parser, parse_fpcunit

from .helpers import phase_log

class FPCUnitParserTests(unittest.TestCase):
    # Captured from CryptoLib4Pascal's FPCUnit console runner:
    #   bin/CryptoLib --suite=TTestMlDsa --format=plain
    PASSING = (
        "SuiteList Time:09.134 N:3 E:0 F:0 I:0\n"
        "  TTestMlDsa Time:09.134 N:3 E:0 F:0 I:0\n"
        "    01.256  TestConsistency44\n"
        "    00.016  TestKeyGenAcvp44\n"
        "    00.004  TestMlDsaKatSigWithContext\n"
        "\n"
        "Number of run tests: 3\n"
        "Number of errors:    0\n"
        "Number of failures:  0\n"
    )

    def test_cases_are_qualified_by_their_suite_class(self) -> None:
        self.assertEqual(
            {
                "TTestMlDsa.TestConsistency44": "PASSED",
                "TTestMlDsa.TestKeyGenAcvp44": "PASSED",
                "TTestMlDsa.TestMlDsaKatSigWithContext": "PASSED",
            },
            parse_fpcunit(phase_log(0, self.PASSING)),
        )

    def test_failure_and_error_markers_and_their_spilled_messages(self) -> None:
        # An assertion message continues at column 0, and the trailing
        # "List of failures:" block repeats it as "<Class>.<Test>: ...". Neither
        # may be read as a further case.
        log = phase_log(
            1,
            "SuiteList Time:09.635 N:3 E:1 F:1 I:0\n"
            "  TTestMlDsa Time:09.635 N:3 E:1 F:1 I:0\n"
            "    00.003  TestKeyGenAcvp44  Failed: Acvp/keyGen_ML-DSA-44.txt: pk\n"
            "Expected:\n"
            '"True"\n'
            "But was:\n"
            '"False"\n'
            "      Exception:   Acvp/keyGen_ML-DSA-44.txt: pk\n"
            "      at   $00000000005505C2  ONVECTOR,  line 201 of MlDsaTests.pas\n"
            "    00.000  TestSigVer  Error: Exception\n"
            "      Exception:   Test resource not found: Pqc/MlDsa/ML-DSA-sigVer.txt\n"
            "    00.008  TestSigVerAcvp44\n"
            "\n"
            "Number of run tests: 3\n"
            "Number of errors:    1\n"
            "Number of failures:  1\n"
            "\n"
            "List of failures:\n"
            "  Failure: \n"
            "    Message:           TTestMlDsa.TestKeyGenAcvp44: Acvp/keyGen.txt: pk\n"
            "    Exception class:   EAssertionFailedError\n"
            "        at   $00000000005505C2  ONVECTOR,  line 201 of MlDsaTests.pas\n",
        )
        self.assertEqual(
            {
                "TTestMlDsa.TestKeyGenAcvp44": "FAILED",
                "TTestMlDsa.TestSigVer": "ERROR",
                "TTestMlDsa.TestSigVerAcvp44": "PASSED",
            },
            parse_fpcunit(log),
        )

    def test_same_test_name_in_two_suites_stays_distinct(self) -> None:
        log = phase_log(
            0,
            "SuiteList Time:00.100 N:2 E:0 F:0 I:0\n"
            "  TAsn1GeneratorTest Time:00.050 N:1 E:0 F:0 I:0\n"
            "    00.050  TestAll\n"
            "  TTestMlKem Time:00.050 N:1 E:0 F:0 I:0\n"
            "    00.050  TestAll\n"
            "\n"
            "Number of run tests: 2\n",
        )
        self.assertEqual(
            {
                "TAsn1GeneratorTest.TestAll": "PASSED",
                "TTestMlKem.TestAll": "PASSED",
            },
            parse_fpcunit(log),
        )

    def test_ignored_case_uses_the_runners_own_spelling(self) -> None:
        # plaintestreport.pp writes "Ignored test: ", not "Ignored: ". Missing
        # that cost the whole report, not just the one case: the skipped line
        # matched nothing, so the parsed count fell short of the trailer's and
        # the case-count check discarded every result in the log.
        log = phase_log(
            0,
            "SuiteList Time:00.100 N:2 E:0 F:0 I:1\n"
            "  TTestMlDsa Time:00.100 N:2 E:0 F:0 I:1\n"
            "    00.050  TestSigVer\n"
            "    00.000  TestSigGen  Ignored test: not applicable to this build\n"
            "\n"
            "Number of run tests: 2\n",
        )
        self.assertEqual(
            {"TTestMlDsa.TestSigVer": "PASSED", "TTestMlDsa.TestSigGen": "SKIPPED"},
            parse_fpcunit(log),
        )

    def test_durations_past_a_minute_carry_a_colon(self) -> None:
        # TimeFormat prefixes mm: past a minute and hh:mm: past an hour, on the
        # suite footer as well as the case lines.
        log = phase_log(
            0,
            "SuiteList Time:1:02:03.004 N:2 E:0 F:0 I:0\n"
            "  TTestSlhDsaFast Time:01:23.456 N:2 E:0 F:0 I:0\n"
            "    01:23.456  TestSlowOne\n"
            "    1:02:03.004  TestSlowerOne\n"
            "\n"
            "Number of run tests: 2\n",
        )
        self.assertEqual(
            {
                "TTestSlhDsaFast.TestSlowOne": "PASSED",
                "TTestSlhDsaFast.TestSlowerOne": "PASSED",
            },
            parse_fpcunit(log),
        )

    def test_failure_before_an_unfinished_report_is_discarded(self) -> None:
        # A failing row would otherwise explain the non-zero exit, but the
        # report never reached its own trailer, so the sweep is incomplete and
        # the rows printed before it stopped cannot be scored.
        log = phase_log(
            1,
            "SuiteList Time:09.134 N:27 E:0 F:1 I:0\n"
            "  TTestMlDsa Time:09.134 N:27 E:0 F:1 I:0\n"
            "    01.256  TestConsistency44\n"
            "    00.003  TestKeyGenAcvp44  Failed: Acvp/keyGen_ML-DSA-44.txt: pk\n",
        )
        self.assertEqual({}, parse_fpcunit(log))

    def test_exit_code_the_runner_cannot_produce_is_discarded(self) -> None:
        # 0-3 are the only statuses GetExitCode yields; 139 is a crash, so the
        # complete-looking report it printed first is not trustworthy.
        self.assertEqual({}, parse_fpcunit(phase_log(139, self.PASSING)))

    def test_log_cut_off_mid_run_yields_empty(self) -> None:
        # Two cases printed, 27 claimed: the runner died part-way, so the green
        # rows must not be reported as a complete sweep.
        log = phase_log(
            137,
            "SuiteList Time:09.134 N:27 E:0 F:0 I:0\n"
            "  TTestMlDsa Time:09.134 N:27 E:0 F:0 I:0\n"
            "    01.256  TestConsistency44\n"
            "    02.004  TestConsistency65\n"
            "Number of run tests: 27\n",
        )
        self.assertEqual({}, parse_fpcunit(log))

    def test_build_failure_yields_empty(self) -> None:
        log = phase_log(1, "ClpXof.pas(38,33) Error: (5000) Identifier not found \"IXOFStream\"")
        self.assertEqual({}, parse_fpcunit(log))

    def test_all_green_but_nonzero_exit_is_discarded(self) -> None:
        self.assertEqual({}, parse_fpcunit(phase_log(2, self.PASSING)))

    def test_two_suite_reports_in_one_log_are_both_kept(self) -> None:
        # `--suite=` takes one class, so a broad command chains several runs and
        # the log holds one report per run; the case counts must add up.
        log = phase_log(
            0,
            "SuiteList Time:00.100 N:1 E:0 F:0 I:0\n"
            "  TTestMlDsa Time:00.100 N:1 E:0 F:0 I:0\n"
            "    00.100  TestSigGen\n"
            "Number of run tests: 1\n"
            "SuiteList Time:00.200 N:1 E:0 F:0 I:0\n"
            "  TTestMlKem Time:00.200 N:1 E:0 F:0 I:0\n"
            "    00.200  TestEncapsulate\n"
            "Number of run tests: 1\n",
        )
        self.assertEqual(
            {
                "TTestMlDsa.TestSigGen": "PASSED",
                "TTestMlKem.TestEncapsulate": "PASSED",
            },
            parse_fpcunit(log),
        )

    def test_registered(self) -> None:
        self.assertIs(get_parser("fpcunit"), parse_fpcunit)


if __name__ == "__main__":
    unittest.main()
