"""Compare a driver's response against NIST's expected results.

The comparison is driven by the *answer key*, not by a per-algorithm table.
Whatever fields `expectedResults.json` carries for a test case are exactly the
fields the driver must reproduce:

    {"tcId": 1, "ek": "2826...", "dk": "89C3..."}   -> compare ek and dk as hex
    {"tcId": 1, "testPassed": false}                -> compare the boolean

This keeps one code path for every algorithm ACVP publishes, including vector
sets whose groups differ from one another (ML-KEM encapDecap holds both
encapsulation cases answered with a ciphertext and decapsulation cases answered
with a shared secret). Adding ML-DSA or SLH-DSA needs no change here at all.

Hex is compared case-insensitively because ACVP files use upper case while most
language runtimes emit lower case; that difference is not a conformance
failure. Everything else is compared for exact equality — a boolean verdict is
right or wrong, with no normalisation to hide behind.
"""

from __future__ import annotations

import re

from pqc_bench.acvp.outcomes import (
    NOT_RUN_KEY,
    NOT_RUN_REASON_KEY,
    NOT_RUN_VALUE,
    CaseResult,
)


class ResponseFormatError(Exception):
    """A driver's output is not a usable ACVP response document.

    Raised for structural defects - a missing tgId, a testGroups that is not a
    list - as opposed to wrong answers. The caller maps this to ERROR, never to
    a conformance failure: "your driver emits the wrong shape" and "your ML-KEM
    is wrong" are different problems and must not share a status.
    """

# Keys in an expected-result record that identify the case rather than answer
# it. Everything else in the record is treated as an answer the driver owes us.
_IDENTITY_KEYS = frozenset({"tcId"})

_HEX = re.compile(r"\A[0-9a-fA-F]*\Z")


def not_run_reason(document: object) -> str | None:
    """Return the reason when `document` is a driver's NOT_RUN sentinel.

    Drivers report an unreachable algorithm in their output rather than through
    an exit code, because runtime crashes share exit code 2 in several
    languages. See pqc_bench.acvp.outcomes for the rationale.
    """
    if not isinstance(document, dict):
        return None
    if document.get(NOT_RUN_KEY) != NOT_RUN_VALUE:
        return None
    reason = document.get(NOT_RUN_REASON_KEY, "")
    return str(reason) if reason else "driver reported the algorithm as unreachable"


def _index_by_case(document: object, origin: str) -> dict[tuple[int, int], dict]:
    """Flatten an ACVP document into {(tgId, tcId): test-record}.

    ACVP nests tests inside groups, and the (tgId, tcId) pair is the only
    identifier stable across the prompt, the expected results, and a driver's
    response. Flattening once here means the comparison never has to care about
    group ordering or how a driver chose to emit its groups.

    Every structural assumption is checked rather than assumed: an unchecked
    `group["tgId"]` would raise KeyError out of the grader and be reported as a
    conformance failure, blaming the implementation for a driver's bug.
    """
    if not isinstance(document, dict):
        raise ResponseFormatError(f"{origin} is {type(document).__name__}, expected an object")

    groups = document.get("testGroups")
    if not isinstance(groups, list):
        raise ResponseFormatError(
            f"{origin}.testGroups is {type(groups).__name__}, expected a list"
        )

    flat: dict[tuple[int, int], dict] = {}
    for position, group in enumerate(groups):
        if not isinstance(group, dict):
            raise ResponseFormatError(
                f"{origin}.testGroups[{position}] is {type(group).__name__}, expected an object"
            )
        tg_id = group.get("tgId")
        if not isinstance(tg_id, int) or isinstance(tg_id, bool):
            raise ResponseFormatError(
                f"{origin}.testGroups[{position}].tgId is {tg_id!r}, expected an integer"
            )
        tests = group.get("tests")
        if not isinstance(tests, list):
            raise ResponseFormatError(
                f"{origin} group {tg_id}: tests is {type(tests).__name__}, expected a list"
            )
        for index, test in enumerate(tests):
            if not isinstance(test, dict):
                raise ResponseFormatError(
                    f"{origin} group {tg_id}: tests[{index}] is "
                    f"{type(test).__name__}, expected an object"
                )
            tc_id = test.get("tcId")
            if not isinstance(tc_id, int) or isinstance(tc_id, bool):
                raise ResponseFormatError(
                    f"{origin} group {tg_id}: tests[{index}].tcId is {tc_id!r}, "
                    "expected an integer"
                )
            flat[(tg_id, tc_id)] = test
    return flat


def _values_match(expected, actual) -> bool:
    """True when `actual` answers `expected` correctly.

    Hex strings compare case-insensitively; every other type compares exactly.
    A type mismatch (driver emitted a string where a bool was expected) is a
    failure rather than a coercion — silently accepting "false" for False would
    let a broken driver look conformant.
    """
    if isinstance(expected, str) and isinstance(actual, str):
        if _HEX.match(expected) and _HEX.match(actual):
            return expected.lower() == actual.lower()
        return expected == actual
    if type(expected) is not type(actual):
        return False
    return expected == actual


def compare_case(expected: dict, actual: dict | None) -> tuple[bool, str]:
    """Grade one case. Returns (passed, human-readable detail)."""
    answer_keys = sorted(set(expected) - _IDENTITY_KEYS)
    if not answer_keys:
        # An expected record with nothing to check would silently "pass" every
        # case, so refuse it rather than inflate the score.
        return False, "expected result carries no answer fields"
    if actual is None:
        return False, "driver produced no answer for this case"

    wrong = []
    for key in answer_keys:
        if key not in actual:
            wrong.append(f"{key}: missing from response")
        elif not _values_match(expected[key], actual[key]):
            wrong.append(f"{key}: mismatch")
    if wrong:
        return False, "; ".join(wrong)
    return True, ""


def grade(
    response: dict,
    expected_results: dict,
    only_groups: set[int] | None = None,
) -> list[CaseResult]:
    """Grade a driver response against NIST's expected results.

    Iteration is driven by the expected results: every case NIST published must
    be answered. Extra cases invented by a driver are ignored rather than
    credited — a driver cannot improve its score by emitting more rows.

    `only_groups` restricts grading to those tgIds, used when a driver covers
    a subset of an ACVP set's functions. Excluded cases are not graded and not
    counted — the caller reports them separately, so a narrowed scope never
    inflates a conformance rate.

    Raises ResponseFormatError if either document is structurally unusable.
    """
    answers = _index_by_case(response, "response")
    truth = _index_by_case(expected_results, "expectedResults")

    results: list[CaseResult] = []
    for (tg_id, tc_id), expected in sorted(truth.items()):
        if only_groups is not None and tg_id not in only_groups:
            continue
        passed, detail = compare_case(expected, answers.get((tg_id, tc_id)))
        results.append(CaseResult(tg_id=tg_id, tc_id=tc_id, passed=passed, detail=detail))
    return results
