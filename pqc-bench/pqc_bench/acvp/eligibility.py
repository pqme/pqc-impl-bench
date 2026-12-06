"""Decide whether an (instance, vector set) pairing is meaningful at all.

Without this check, `run_acvp.py` matched a driver by **repo alone**. Because
cloudflare/circl gained ML-KEM early, running the ML-KEM driver against
`cloudflare__circl-512` — an SLH-DSA instance — reported "75/75, 100%
conformant". The number was real ML-KEM conformance and said nothing whatever
about the instance under test. A confident, plausible score for something never
examined is the most dangerous output this harness can produce, so a mismatched
pairing is refused before Docker starts rather than allowed to yield a figure.

Two conditions, both drawn from data the project already maintains:

1. **Family.** The vector set's algorithm must be one the instance implements
   (`pqc_family` in `pqc_bench.taxonomy`).

2. **Specification revision.** ACVP publishes vectors for the *final* FIPS
   203/204/205 standards. Grading an initial-public-draft or round-submission
   instance against them tests a specification that instance never targeted.
   Do not substitute final-standard test vectors for an earlier draft.

The caller may override with an explicit flag; overrides are recorded in the
report so a forced pairing is never mistaken for a checked one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pqc_bench.taxonomy import nist_revision_status, pqc_family

# Vector-set name prefix -> the family name the taxonomy uses.
_FAMILY_BY_PREFIX = {
    "ML-KEM-": "ML-KEM",
    "ML-DSA-": "ML-DSA",
    "SLH-DSA-": "SLH-DSA/SPHINCS+",
    "LMS-": "LMS/XMSS",
    "XMSS-": "LMS/XMSS",
}

# Vector-set names ending in a published FIPS number, optionally followed by an
# ACVP technical revision (e.g. "ML-KEM-encapDecap-FIPS203-tr1"). A -trN suffix
# revises the *test registration* — tr1 adds seed-format decapsulation keys —
# not the standard, so those sets still test the final FIPS specification.
#
# Matching on a bare `endswith(("FIPS203", ...))` silently missed the -trN
# forms: they resolved to no revision, which skipped the revision check
# entirely and let a draft-era instance be graded against final-standard
# vectors — the exact substitution this module exists to prevent.
_FINAL_REVISION = re.compile(r"FIPS20[345](-tr\d+)?$")
FINAL_FIPS = "final-fips"


@dataclass(frozen=True)
class Eligibility:
    """Whether this pairing may run, and why not when it may not."""

    ok: bool
    reason: str = ""


def vector_set_family(algorithm: str) -> str:
    """The PQC family a vector set tests, or "" when unrecognised."""
    for prefix, family in _FAMILY_BY_PREFIX.items():
        if algorithm.startswith(prefix):
            return family
    return ""


def vector_set_revision(algorithm: str) -> str:
    """The specification revision a vector set tests, or "" when unrecognised."""
    return FINAL_FIPS if _FINAL_REVISION.search(algorithm) else ""


def instance_families(row: dict) -> tuple[str, ...]:
    """Families an instance implements. Several for a hybrid or multi-algorithm PR."""
    return tuple(f for f in pqc_family(row).split("|") if f)


def check(row: dict, algorithm: str) -> Eligibility:
    """Is it meaningful to grade this instance with this vector set?"""
    instance_id = row.get("instance_id", "<unknown>")

    family = vector_set_family(algorithm)
    if not family:
        return Eligibility(
            False,
            f"cannot tell which PQC family {algorithm!r} tests, so it cannot be "
            f"matched against {instance_id}. Add its prefix to _FAMILY_BY_PREFIX.",
        )

    families = instance_families(row)
    if family not in families:
        listed = " | ".join(families) or "no PQC family"
        return Eligibility(
            False,
            f"{instance_id} implements {listed}, but {algorithm} tests {family}. "
            "Grading it would measure unrelated code that happens to exist in "
            "this repository.",
        )

    revision = vector_set_revision(algorithm)
    status = nist_revision_status(row)
    if revision == FINAL_FIPS and status != FINAL_FIPS:
        return Eligibility(
            False,
            f"{instance_id} targets {status}, but {algorithm} tests the final "
            "standard. ACVP publishes no vectors for that revision; use the "
            "round-submission KATs instead.",
        )

    return Eligibility(True)
