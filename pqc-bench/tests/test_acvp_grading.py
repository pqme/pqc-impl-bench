"""Unit tests for ACVP response grading.

The grader derives what to compare from the answer key rather than from a
per-algorithm table, so these tests pin that behaviour: hex answers, boolean
verdicts, and the several ways a driver can quietly under-answer.
"""

from __future__ import annotations

import unittest

from pqc_bench.acvp.grading import ResponseFormatError, compare_case, grade


def _document(*groups) -> dict:
    """Build an ACVP-shaped document from (tgId, [test-record, ...]) pairs."""
    return {"testGroups": [{"tgId": tg, "tests": tests} for tg, tests in groups]}


class CompareCaseTests(unittest.TestCase):
    def test_hex_compares_case_insensitively(self) -> None:
        # ACVP files use upper case; most runtimes emit lower case. That is a
        # formatting difference, not a conformance failure.
        passed, _ = compare_case({"tcId": 1, "ek": "ABCD"}, {"tcId": 1, "ek": "abcd"})
        self.assertTrue(passed)

    def test_wrong_bytes_fail(self) -> None:
        passed, detail = compare_case({"tcId": 1, "ek": "ABCD"}, {"tcId": 1, "ek": "ABCE"})
        self.assertFalse(passed)
        self.assertIn("ek", detail)

    def test_boolean_verdict(self) -> None:
        expected = {"tcId": 1, "testPassed": False}
        self.assertTrue(compare_case(expected, {"tcId": 1, "testPassed": False})[0])
        self.assertFalse(compare_case(expected, {"tcId": 1, "testPassed": True})[0])

    def test_string_is_not_coerced_to_boolean(self) -> None:
        # A driver emitting "false" instead of false must not look conformant.
        passed, _ = compare_case({"tcId": 1, "testPassed": False}, {"tcId": 1, "testPassed": "false"})
        self.assertFalse(passed)

    def test_missing_field_fails(self) -> None:
        passed, detail = compare_case({"tcId": 1, "ek": "AB", "dk": "CD"}, {"tcId": 1, "ek": "AB"})
        self.assertFalse(passed)
        self.assertIn("dk", detail)

    def test_absent_answer_fails(self) -> None:
        passed, detail = compare_case({"tcId": 1, "ek": "AB"}, None)
        self.assertFalse(passed)
        self.assertIn("no answer", detail)

    def test_answer_key_with_no_fields_is_rejected(self) -> None:
        # An expected record carrying only tcId would otherwise pass vacuously.
        passed, detail = compare_case({"tcId": 1}, {"tcId": 1})
        self.assertFalse(passed)
        self.assertIn("no answer fields", detail)


class GradeTests(unittest.TestCase):
    def test_grades_every_published_case(self) -> None:
        expected = _document((1, [{"tcId": 1, "ek": "AA"}, {"tcId": 2, "ek": "BB"}]))
        response = _document((1, [{"tcId": 1, "ek": "AA"}, {"tcId": 2, "ek": "CC"}]))
        results = grade(response, expected)
        self.assertEqual([r.passed for r in results], [True, False])

    def test_group_id_disambiguates_reused_case_ids(self) -> None:
        # tcId is only unique within a group, so (tgId, tcId) is the key.
        expected = _document((1, [{"tcId": 1, "ek": "AA"}]), (2, [{"tcId": 1, "ek": "BB"}]))
        response = _document((1, [{"tcId": 1, "ek": "AA"}]), (2, [{"tcId": 1, "ek": "BB"}]))
        self.assertTrue(all(r.passed for r in grade(response, expected)))

    def test_missing_group_fails_rather_than_disappears(self) -> None:
        expected = _document((1, [{"tcId": 1, "ek": "AA"}]), (2, [{"tcId": 1, "ek": "BB"}]))
        response = _document((1, [{"tcId": 1, "ek": "AA"}]))
        results = grade(response, expected)
        self.assertEqual(len(results), 2)
        self.assertEqual([r.passed for r in results], [True, False])

    def test_extra_cases_earn_no_credit(self) -> None:
        # A driver cannot raise its score by inventing cases NIST did not ask.
        expected = _document((1, [{"tcId": 1, "ek": "AA"}]))
        response = _document((1, [{"tcId": 1, "ek": "AA"}, {"tcId": 99, "ek": "ZZ"}]))
        results = grade(response, expected)
        self.assertEqual(len(results), 1)


if __name__ == "__main__":
    unittest.main()


class MalformedResponseTests(unittest.TestCase):
    """A driver's structural bug must never look like a conformance failure.

    Before this, an unchecked `group["tgId"]` raised KeyError out of the
    grader, escaped run_acvp.py, and exited 1 — the code reserved for "the
    implementation computed wrong answers". Blaming the implementation for a
    driver defect is the worst outcome this package can produce.
    """

    EXPECTED = _document((1, [{"tcId": 1, "ek": "AA"}]))

    def _assert_rejected(self, response) -> None:
        with self.assertRaises(ResponseFormatError):
            grade(response, self.EXPECTED)

    def test_group_missing_tg_id(self) -> None:
        self._assert_rejected({"testGroups": [{"tests": [{"tcId": 1}]}]})

    def test_test_missing_tc_id(self) -> None:
        self._assert_rejected({"testGroups": [{"tgId": 1, "tests": [{"ek": "AA"}]}]})

    def test_test_groups_not_a_list(self) -> None:
        self._assert_rejected({"testGroups": {"tgId": 1}})
        self._assert_rejected({"testGroups": "oops"})

    def test_tests_not_a_list(self) -> None:
        self._assert_rejected({"testGroups": [{"tgId": 1, "tests": 5}]})

    def test_document_not_an_object(self) -> None:
        self._assert_rejected(["testGroups"])

    def test_booleans_are_not_valid_ids(self) -> None:
        # bool is an int subclass in Python; True must not pass as a tgId.
        self._assert_rejected({"testGroups": [{"tgId": True, "tests": []}]})

    def test_error_message_locates_the_problem(self) -> None:
        with self.assertRaises(ResponseFormatError) as ctx:
            grade({"testGroups": [{"tgId": 1, "tests": 5}]}, self.EXPECTED)
        self.assertIn("group 1", str(ctx.exception))


class ScopedGradingTests(unittest.TestCase):
    """A driver covering a subset of an ACVP set grades only what it claims."""

    EXPECTED = _document(
        (1, [{"tcId": 1, "ek": "AA"}]),
        (2, [{"tcId": 1, "testPassed": False}]),
    )

    def test_only_listed_groups_are_graded(self) -> None:
        # Group 2 would fail if graded; excluding it must not be a silent pass.
        response = _document((1, [{"tcId": 1, "ek": "AA"}]))
        results = grade(response, self.EXPECTED, only_groups={1})
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].passed)

    def test_none_means_grade_everything(self) -> None:
        response = _document((1, [{"tcId": 1, "ek": "AA"}]))
        self.assertEqual(len(grade(response, self.EXPECTED, None)), 2)
