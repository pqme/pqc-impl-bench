"""Unit tests for the three-outcome model.

The property that matters most: `conformance_rate` is None — never 0.0 — when
nothing was graded. A NOT_RUN silently scored as 0% would mark a correct
implementation as broken, which is the failure this package exists to avoid.
"""

from __future__ import annotations

import unittest

from pqc_bench.acvp.grading import not_run_reason
from pqc_bench.acvp.outcomes import (
    EXIT_COMPLETED,
    NOT_RUN_KEY,
    NOT_RUN_VALUE,
    CaseResult,
    ConformanceReport,
    RunStatus,
)


def _report(status: RunStatus, **kwargs) -> ConformanceReport:
    return ConformanceReport(
        instance_id="repo__thing-1",
        algorithm="ML-KEM-keyGen-FIPS203",
        image="pqc-bench/repo__thing-1:v0",
        status=status,
        **kwargs,
    )


class NotRunSignallingTests(unittest.TestCase):
    """NOT_RUN travels in the driver's output, never in its exit code.

    A Go runtime panic exits 2, and so does Python's argparse on a usage error.
    When 2 meant NOT_RUN, a crashing implementation was filed as "not
    gradeable" instead of "broken" — quietly removing real failures from the
    denominator. Only exit 0 is now a claim of output at all.
    """

    def test_only_zero_signals_output(self) -> None:
        self.assertEqual(EXIT_COMPLETED, 0)

    def test_sentinel_is_recognised(self) -> None:
        reason = not_run_reason({NOT_RUN_KEY: NOT_RUN_VALUE, "reason": "scheme absent"})
        self.assertEqual(reason, "scheme absent")

    def test_sentinel_without_reason_still_reports_one(self) -> None:
        self.assertTrue(not_run_reason({NOT_RUN_KEY: NOT_RUN_VALUE}))

    def test_a_normal_response_is_not_a_sentinel(self) -> None:
        self.assertIsNone(not_run_reason({"testGroups": [{"tgId": 1, "tests": []}]}))

    def test_non_objects_are_not_sentinels(self) -> None:
        # A driver printing a bare string must not be able to claim NOT_RUN.
        for value in ("NOT_RUN", ["NOT_RUN"], 2, None):
            self.assertIsNone(not_run_reason(value))


class ConformanceRateTests(unittest.TestCase):
    def test_rate_for_completed_run(self) -> None:
        report = _report(RunStatus.COMPLETED, total=75, passed=75, failed=0)
        self.assertEqual(report.conformance_rate, 100.0)
        self.assertTrue(report.gradeable)

    def test_partial_rate(self) -> None:
        report = _report(RunStatus.COMPLETED, total=75, passed=60, failed=15)
        self.assertAlmostEqual(report.conformance_rate, 80.0)

    def test_not_run_has_no_rate(self) -> None:
        report = _report(RunStatus.NOT_RUN, detail="scheme not registered")
        self.assertIsNone(report.conformance_rate)
        self.assertFalse(report.gradeable)

    def test_error_has_no_rate(self) -> None:
        self.assertIsNone(_report(RunStatus.ERROR, detail="docker missing").conformance_rate)

    def test_empty_run_has_no_rate(self) -> None:
        self.assertIsNone(_report(RunStatus.COMPLETED, total=0).conformance_rate)


class InterfaceContractTests(unittest.TestCase):
    def test_contract_source_is_serialised(self) -> None:
        report = _report(RunStatus.COMPLETED)
        report.interface_stability = "strong"
        report.interface_contract = "prompt"
        report.interface_issue = "repo__thing-1"
        payload = report.to_dict()
        self.assertEqual("strong", payload["interface_stability"])
        self.assertEqual("prompt", payload["interface_contract"])
        self.assertEqual("repo__thing-1", payload["interface_issue"])


class SerialisationTests(unittest.TestCase):
    def test_patch_context_fallback_is_serialised(self) -> None:
        report = _report(RunStatus.COMPLETED)
        self.assertFalse(report.to_dict()["patch_context_relaxed"])
        report.patch_context_relaxed = True
        self.assertTrue(report.to_dict()["patch_context_relaxed"])

    def test_not_run_serialises_rate_as_null(self) -> None:
        payload = _report(RunStatus.NOT_RUN, detail="absent").to_dict()
        self.assertIsNone(payload["conformance_rate"])
        self.assertEqual(payload["status"], "NOT_RUN")

    def test_failures_are_capped(self) -> None:
        failures = [CaseResult(1, i, False, "mismatch") for i in range(500)]
        payload = _report(
            RunStatus.COMPLETED, total=500, passed=0, failed=500, failures=failures
        ).to_dict()
        self.assertEqual(len(payload["failures"]), 20)
        # The counts still reflect every case, only the detail list is trimmed.
        self.assertEqual(payload["failed"], 500)


if __name__ == "__main__":
    unittest.main()


class ExitCodeTests(unittest.TestCase):
    """The CLI's exit codes are a contract; CI gates depend on them.

    The property that matters: code 1 means "the implementation computed wrong
    answers" and nothing else. A missing driver or a drifted vector file must
    never land there.
    """

    def test_codes_are_distinct_per_outcome(self) -> None:  # noqa: D102
        from pqc_bench.acvp import cli as run_acvp

        conformant = _report(RunStatus.COMPLETED, total=75, passed=75, failed=0)
        wrong = _report(RunStatus.COMPLETED, total=75, passed=60, failed=15)
        absent = _report(RunStatus.NOT_RUN, detail="scheme not registered")
        broken = _report(RunStatus.ERROR, detail="docker not found")

        self.assertEqual(run_acvp.exit_code_for(conformant), run_acvp.EXIT_CONFORMANT)
        self.assertEqual(run_acvp.exit_code_for(wrong), run_acvp.EXIT_NONCONFORMANT)
        self.assertEqual(run_acvp.exit_code_for(absent), run_acvp.EXIT_NOT_GRADEABLE)
        self.assertEqual(run_acvp.exit_code_for(broken), run_acvp.EXIT_HARNESS_ERROR)

        codes = {
            run_acvp.EXIT_CONFORMANT, run_acvp.EXIT_NONCONFORMANT,
            run_acvp.EXIT_NOT_GRADEABLE, run_acvp.EXIT_HARNESS_ERROR,
            run_acvp.EXIT_CONFIG_ERROR,
        }
        self.assertEqual(len(codes), 5, "exit codes must not collide")


class ScopeReportingTests(unittest.TestCase):
    """A partial run must never read as full conformance.

    `total` counts only graded cases, so a driver claiming half a vector set
    would otherwise show "100%" — technically true of its own scope, and
    thoroughly misleading about the ACVP mode.
    """

    def test_full_scope_when_nothing_excluded(self) -> None:
        self.assertTrue(_report(RunStatus.COMPLETED, total=75, passed=75,
                                published_cases=75).full_scope)

    def test_narrowed_scope_is_flagged(self) -> None:
        report = _report(RunStatus.COMPLETED, total=105, passed=105,
                         excluded_cases=60, published_cases=165)
        self.assertFalse(report.full_scope)
        # The rate is still 100 — of the claimed scope. The flag is what stops
        # that number being read as full-mode conformance.
        self.assertEqual(report.conformance_rate, 100.0)

    def test_published_total_is_serialised(self) -> None:
        payload = _report(RunStatus.COMPLETED, total=105, passed=105,
                          excluded_cases=60, published_cases=165).to_dict()
        self.assertEqual(payload["published_cases"], 165)
        self.assertEqual(payload["excluded_cases"], 60)


class DescribeTests(unittest.TestCase):
    """The terminal line carries the scope limit, not just the JSON."""

    def test_full_scope_says_conformant(self) -> None:
        from pqc_bench.acvp import cli as run_acvp
        line = run_acvp.describe(_report(RunStatus.COMPLETED, total=75, passed=75,
                                         published_cases=75))
        self.assertIn("75/75 cases passed", line)
        self.assertIn("conformant", line)

    def test_narrowed_scope_disclaims_full_conformance(self) -> None:
        from pqc_bench.acvp import cli as run_acvp
        line = run_acvp.describe(_report(
            RunStatus.COMPLETED, total=105, passed=105,
            excluded_cases=60, published_cases=165,
            scope_filter={"function": ["encapsulation", "decapsulation"]},
            excluded_note="key checks unverified",
        ))
        self.assertIn("claimed-scope", line)
        self.assertIn("60/165 published cases excluded", line)
        self.assertIn("NOT full", line)

    def test_long_excluded_note_is_truncated(self) -> None:
        from pqc_bench.acvp import cli as run_acvp
        line = run_acvp.describe(_report(
            RunStatus.COMPLETED, total=1, passed=1, excluded_cases=1,
            published_cases=2, excluded_note="word " * 200,
        ))
        self.assertIn("full note in the report", line)
        self.assertLess(max(len(part) for part in line.splitlines()), 220)


class MissingPatchTests(unittest.TestCase):
    """A patch path that does not exist is a configuration error.

    run_identity() hashes the patch before service.validate's own existence
    check runs, so an absent file raised FileNotFoundError and exited 1 — the
    code reserved for genuine conformance failures.
    """

    def test_absent_patch_raises_system_exit_not_file_error(self) -> None:
        from pqc_bench.acvp import cli as run_acvp
        from pathlib import Path

        with self.assertRaises(SystemExit) as ctx:
            run_acvp.run_identity(gold=False, patch=Path("/nonexistent/x.patch"), label=None)
        self.assertIn("patch not found", str(ctx.exception))

    def test_present_patch_yields_a_digest_run_id(self) -> None:
        from pqc_bench.acvp import cli as run_acvp
        import tempfile
        from pathlib import Path

        with tempfile.NamedTemporaryFile(suffix=".patch", delete=False) as handle:
            handle.write(b"diff --git a/x b/x\n")
            path = Path(handle.name)
        self.addCleanup(path.unlink)
        run_id = run_acvp.run_identity(gold=False, patch=path, label=None)
        self.assertTrue(run_id.startswith("patch-"))
        self.assertEqual(len(run_id), len("patch-") + 12)

    def test_label_wins_and_is_filesystem_safe(self) -> None:
        from pqc_bench.acvp import cli as run_acvp
        from pathlib import Path

        run_id = run_acvp.run_identity(gold=True, patch=Path("/nope"), label="gpt/4o mini")
        self.assertEqual(run_id, "gpt-4o-mini")


class ForcedPairingTests(unittest.TestCase):
    """An overridden eligibility check must stay visible in the output.

    A forced pairing can measure code unrelated to the instance, so the caveat
    has to travel with the number — the same reason a partial scope is named on
    the score line rather than only in the JSON.
    """

    def test_forced_flag_is_serialised(self) -> None:
        report = _report(RunStatus.COMPLETED, total=75, passed=75, published_cases=75)
        report.pairing_forced = True
        self.assertTrue(report.to_dict()["pairing_forced"])

    def test_default_is_not_forced(self) -> None:
        self.assertFalse(_report(RunStatus.COMPLETED).to_dict()["pairing_forced"])

    def test_describe_warns_on_a_forced_pairing(self) -> None:
        from pqc_bench.acvp import cli as run_acvp

        report = _report(RunStatus.COMPLETED, total=75, passed=75, published_cases=75)
        report.pairing_forced = True
        line = run_acvp.describe(report)
        self.assertTrue(line.startswith("FORCED PAIRING"))
        self.assertIn("may measure unrelated code", line)
