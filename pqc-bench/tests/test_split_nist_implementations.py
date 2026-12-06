import json
import unittest
from unittest.mock import patch
from pathlib import Path

from pqc_bench.dataset import split_nist_implementations as splitter

ROOT = Path(__file__).resolve().parents[2]


class NistImplementationSplitTests(unittest.TestCase):
    def test_standardized_and_pending_families(self):
        self.assertTrue(splitter.is_nist_standard_family("ML-KEM"))
        self.assertTrue(splitter.is_nist_standard_family("ML-KEM|ML-DSA"))
        self.assertTrue(splitter.is_nist_standard_family("SLH-DSA/SPHINCS+"))
        self.assertTrue(splitter.is_nist_standard_family("LMS/XMSS"))
        self.assertFalse(splitter.is_nist_standard_family("Falcon"))
        self.assertFalse(splitter.is_nist_standard_family("HQC"))
        self.assertFalse(splitter.is_nist_standard_family("ML-KEM|hybrid"))
        self.assertFalse(splitter.is_nist_standard_family(""))

    @patch.dict("pqc_bench.taxonomy._PQC_RELATION_BY_INSTANCE", {"example__hqc-1": "implements", "example__fix-1": "fixes-algorithm"})
    def test_split_keeps_only_implementations_and_preserves_json(self):
        rows = [
            {"instance_id": "cloudflare__circl-470", "title": "Add ML-KEM", "repo": "cloudflare/circl"},
            {"instance_id": "example__hqc-1", "title": "Adds HQC", "repo": "open-quantum-safe/liboqs"},
            {"instance_id": "example__fix-1", "title": "Fix Kyber", "repo": "Argyle-Software/kyber"},
        ]
        lines = [json.dumps(row, separators=(",", ":")) for row in rows]
        nist, non_nist, ignored, _, _ = splitter.split_lines(lines)

        self.assertEqual(nist, [lines[0]])
        self.assertEqual(non_nist, [lines[1]])
        self.assertEqual(ignored, ["example__fix-1"])

    def test_current_manifest_partition_is_complete_and_disjoint(self):
        source = ROOT / "pqc-bench" / "instances.direct_pqc.jsonl"
        if not source.exists():
            self.skipTest("gitignored generated manifest is not available")
        lines = source.read_text(encoding="utf-8").splitlines()
        nist, non_nist, ignored, _, _ = splitter.split_lines(lines)
        nist_ids = {json.loads(line)["instance_id"] for line in nist}
        non_nist_ids = {json.loads(line)["instance_id"] for line in non_nist}

        self.assertFalse(nist_ids & non_nist_ids)
        self.assertEqual(len(nist) + len(non_nist) + len(ignored), len(lines))
        self.assertEqual(len(nist), 21)
        self.assertEqual(len(non_nist), 14)


if __name__ == "__main__":
    unittest.main()
