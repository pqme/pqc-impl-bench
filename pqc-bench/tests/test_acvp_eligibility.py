"""Unit tests for the instance/vector-set eligibility guard.

The failure this prevents is the worst kind the harness can produce: a
confident, plausible conformance score for something that was never examined.
Matching a driver by repo alone let the ML-KEM driver run against
cloudflare__circl-512 — an SLH-DSA instance — and report "75/75, 100%
conformant", because circl had gained ML-KEM by that later base commit.
"""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch
from pathlib import Path

from pqc_bench.acvp import eligibility

MANIFEST = Path(__file__).resolve().parents[1] / (
    "instances.direct_pqc.implementations.nist_standard.jsonl"
)


def _rows() -> dict[str, dict]:
    if not MANIFEST.exists():
        return {}
    return {
        json.loads(line)["instance_id"]: json.loads(line)
        for line in MANIFEST.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


class VectorSetParsingTests(unittest.TestCase):
    def test_family_from_name(self) -> None:
        self.assertEqual(eligibility.vector_set_family("ML-KEM-keyGen-FIPS203"), "ML-KEM")
        self.assertEqual(eligibility.vector_set_family("ML-DSA-sigVer-FIPS204"), "ML-DSA")
        self.assertEqual(
            eligibility.vector_set_family("SLH-DSA-sigGen-FIPS205"), "SLH-DSA/SPHINCS+"
        )

    def test_unrecognised_family_is_empty(self) -> None:
        self.assertEqual(eligibility.vector_set_family("AES-GCM"), "")

    def test_revision_from_name(self) -> None:
        for name in ("ML-KEM-keyGen-FIPS203", "ML-DSA-sigGen-FIPS204", "SLH-DSA-keyGen-FIPS205"):
            self.assertEqual(eligibility.vector_set_revision(name), eligibility.FINAL_FIPS)

    def test_non_final_revision_is_empty(self) -> None:
        self.assertEqual(eligibility.vector_set_revision("ML-KEM-keyGen-ipd"), "")

    def test_technical_revisions_still_test_the_final_standard(self) -> None:
        # A -trN suffix revises the ACVP test registration, not the standard:
        # tr1 adds seed-format decapsulation keys. Matching on a bare
        # endswith("FIPS203") missed these, so they resolved to no revision and
        # the revision check was skipped entirely.
        for name in ("ML-KEM-encapDecap-FIPS203-tr1",
                     "ML-DSA-sigGen-FIPS204-tr1",
                     "SLH-DSA-sigGen-FIPS205-tr2"):
            with self.subTest(name=name):
                self.assertEqual(eligibility.vector_set_revision(name), eligibility.FINAL_FIPS)

    def test_technical_revisions_keep_their_family(self) -> None:
        self.assertEqual(
            eligibility.vector_set_family("ML-KEM-encapDecap-FIPS203-tr1"), "ML-KEM"
        )


class SyntheticRowTests(unittest.TestCase):
    """Rules checked against hand-built rows, independent of the manifest."""

    def _row(self, instance_id: str, title: str, repo: str = "acme/lib") -> dict:
        return {"instance_id": instance_id, "title": title, "repo": repo}

    def test_matching_family_and_final_revision_is_allowed(self) -> None:
        # Not in the revision table, so nist_revision_status supplies its
        # default; this asserts the family rule in isolation.
        row = self._row("acme__lib-1", "Add ML-KEM support")
        self.assertEqual(eligibility.instance_families(row), ("ML-KEM",))

    def test_unknown_vector_set_is_refused(self) -> None:
        verdict = eligibility.check(self._row("acme__lib-1", "Add ML-KEM"), "AES-GCM")
        self.assertFalse(verdict.ok)
        self.assertIn("cannot tell which PQC family", verdict.reason)

    def test_family_mismatch_is_refused(self) -> None:
        verdict = eligibility.check(
            self._row("acme__lib-1", "Add SLH-DSA support"), "ML-KEM-keyGen-FIPS203"
        )
        self.assertFalse(verdict.ok)
        self.assertIn("tests ML-KEM", verdict.reason)
        self.assertIn("unrelated code", verdict.reason)


class ManifestTests(unittest.TestCase):
    """The real instances this guard was written for."""

    def setUp(self) -> None:
        self.rows = _rows()
        if not self.rows:
            self.skipTest("gitignored manifest is not available")

    def test_the_false_positive_case_is_refused(self) -> None:
        # circl-512 is SLH-DSA; ML-KEM is present at its base commit only
        # because circl merged it earlier, so it scored a meaningless 100%.
        verdict = eligibility.check(self.rows["cloudflare__circl-512"], "ML-KEM-keyGen-FIPS203")
        self.assertFalse(verdict.ok)
        self.assertIn("SLH-DSA", verdict.reason)

    def test_the_legitimate_pairing_is_allowed(self) -> None:
        self.assertTrue(
            eligibility.check(self.rows["cloudflare__circl-470"], "ML-KEM-keyGen-FIPS203").ok
        )

    @patch("pqc_bench.acvp.eligibility.nist_revision_status", return_value="initial-public-draft")
    def test_a_technical_revision_does_not_bypass_the_draft_check(self, _revision) -> None:
        # The hole this closes: -tr1 names resolved to no revision, so a
        # draft-era instance was refused for FIPS203 but ALLOWED for
        # FIPS203-tr1 — grading it against final-standard vectors.
        draft = {"instance_id": "example__draft-1", "title": "Add ML-KEM"}
        self.assertFalse(eligibility.check(draft, "ML-KEM-encapDecap-FIPS203").ok)
        verdict = eligibility.check(draft, "ML-KEM-encapDecap-FIPS203-tr1")
        self.assertFalse(verdict.ok, "a -trN set must not bypass the revision check")
        self.assertIn("initial-public-draft", verdict.reason)

    def test_final_fips_instances_may_use_a_technical_revision(self) -> None:
        self.assertTrue(
            eligibility.check(self.rows["cloudflare__circl-470"],
                              "ML-KEM-encapDecap-FIPS203-tr1").ok
        )

    @patch("pqc_bench.acvp.eligibility.nist_revision_status", return_value="initial-public-draft")
    def test_draft_revision_is_refused_even_when_the_family_matches(self, _revision) -> None:
        # golang__go-550215 IS ML-KEM, but targets the initial public draft;
        # final-standard vectors would test a specification it never claimed.
        verdict = eligibility.check({"instance_id": "example__draft-1", "title": "Add ML-KEM"}, "ML-KEM-keyGen-FIPS203")
        self.assertFalse(verdict.ok)
        self.assertIn("initial-public-draft", verdict.reason)
        self.assertIn("round-submission KATs", verdict.reason)

    def test_every_final_fips_ml_kem_instance_is_allowed(self) -> None:
        allowed = [
            iid for iid, row in self.rows.items()
            if eligibility.check(row, "ML-KEM-keyGen-FIPS203").ok
        ]
        self.assertIn("cloudflare__circl-470", allowed)
        self.assertIn("openjdk__jdk-21478", allowed)
        # And nothing from another family sneaks in.
        self.assertNotIn("cloudflare__circl-512", allowed)
        self.assertNotIn("cloudflare__circl-480", allowed)


if __name__ == "__main__":
    unittest.main()
