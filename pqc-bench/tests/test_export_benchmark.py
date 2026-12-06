"""Regression tests for benchmark-export classification and dataset selection."""

from __future__ import annotations

import json
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch


from pqc_bench.export import (
    DATASETS,
    TEMPORARILY_DISABLED_INSTANCE_IDS,
    export_output_paths,
    instance_rows,
    instance_sheets,
    language_of,
    nist_revision_status,
    pqc_family,
    select_dataset_instances,
    summary_sheets,
)

ROOT = Path(__file__).resolve().parents[2]
BENCH = Path(__file__).resolve().parents[1]


class ExportLanguageTests(unittest.TestCase):

    def test_normal_extension_inference_is_unchanged(self) -> None:
        row = {
            "instance_id": "example__c-1",
            "changedFilePaths": ["src/a.c", "include/a.h"],
            "prPrimaryLanguage": "C",
        }
        self.assertEqual(language_of(row, {}), "C")

    def test_orion_mlkem_is_labelled_rust(self) -> None:
        row = {
            "instance_id": "orion-rs__orion-431",
            "changedFilePaths": [],
            "prPrimaryLanguage": "",
        }
        self.assertEqual(language_of(row, {}), "Rust")


class ExportFamilyTests(unittest.TestCase):
    def test_openjdk_jep_497_is_labelled_ml_dsa(self) -> None:
        row = {
            "instance_id": "openjdk__jdk-21364",
            "repo": "openjdk/jdk",
            "title": (
                "8298387: Implement JEP 497: Quantum-Resistant "
                "Module-Lattice-Based Digital Signature Algorithm"
            ),
        }
        self.assertEqual("ML-DSA", pqc_family(row))

    def test_openjdk_jep_496_is_labelled_ml_kem(self) -> None:
        row = {
            "instance_id": "openjdk__jdk-21478",
            "repo": "openjdk/jdk",
            "title": (
                "8298390: Implement JEP 496: Quantum-Resistant "
                "Module-Lattice-Based Key Encapsulation Mechanism"
            ),
        }
        self.assertEqual("ML-KEM", pqc_family(row))


class ExportNistRevisionTests(unittest.TestCase):
    def test_representative_revision_categories(self) -> None:
        expected = {
            "cloudflare__circl-470": "final-fips",
            "orion-rs__orion-431": "final-fips",
            "example__unknown-1": "not-applicable",
        }
        for instance_id, status in expected.items():
            with self.subTest(instance_id=instance_id):
                self.assertEqual(
                    nist_revision_status({"instance_id": instance_id}), status
                )

    def test_default_manifest_revision_distribution(self) -> None:
        source = (
            ROOT
            / "pqc-bench"
            / "instances.direct_pqc.implementations.nist_standard.jsonl"
        )
        rows = [json.loads(line) for line in source.read_text().splitlines() if line]
        self.assertEqual(
            Counter(nist_revision_status(row) for row in rows),
            Counter(
                {
                    "final-fips": 15,
                }
            ),
        )


class ExportRowTests(unittest.TestCase):
    def test_transition_counts_are_separate_from_grading_targets(self) -> None:
        for strict, stable in (
            ('R2_FAIL_TO_R3_PASS', 'PASS_TO_PASS'),
            ('R2_FAIL_TO_R3_PASS', 'R2_PASS_TO_R3_PASS'),
        ):
            with self.subTest(strict=strict):
                row = {
                    'instance_id': 'example__repo-1', 'repo': 'example/repo',
                    'number': 1, 'FAIL_TO_PASS': ['flipped', 'new1', 'new2'],
                    'PASS_TO_PASS': ['stable'],
                    'pqc_bench': {'counts': {strict: 1, stable: 1, 'R2_NOT_RUN_TO_R3_PASS': 2}},
                }
                exported = instance_rows([row], {}, {})[0]
                self.assertEqual(exported['eval_targets'], 3)
                self.assertEqual(exported['R2_FAIL_TO_R3_PASS'], 1)
                self.assertEqual(exported['R2_PASS_TO_R3_PASS'], 1)
                self.assertEqual(exported['flip_type'], 'mixed')
                self.assertNotIn('FAIL_TO_PASS', exported)
                self.assertNotIn('PASS_TO_PASS', exported)

    def test_ambiguous_legacy_counts_are_not_exported_as_strict_failures(self) -> None:
        for legacy in ('FAIL_TO_PASS', 'R2_NONPASS_TO_R3_PASS', 'PASS_TO_FAIL', 'FAIL_TO_FAIL'):
            with self.subTest(legacy=legacy):
                row = {'instance_id': 'example__repo-1', 'repo': 'example/repo',
                       'number': 1, 'pqc_bench': {'counts': {legacy: 1}}}
                with self.assertRaisesRegex(ValueError, 'original R2/R3 outcomes'):
                    instance_rows([row], {}, {})

    def test_mixed_pr_and_commit_identifiers_sort_without_type_error(self) -> None:
        rows = instance_rows(
            [
                {
                    "instance_id": "openjdk__jdk-21478",
                    "repo": "openjdk/jdk",
                    "number": "13987b42",
                    "primaryLanguage": "Java",
                },
                {
                    "instance_id": "openjdk__jdk-21364",
                    "repo": "openjdk/jdk",
                    "number": 21364,
                    "primaryLanguage": "Java",
                },
            ],
            {},
            {},
        )
        self.assertEqual(
            ["openjdk__jdk-21364", "openjdk__jdk-21478"],
            [row["instance_id"] for row in rows],
        )


class ExportDatasetSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = [
            {"instance_id": "example__implementation-1"},
            {"instance_id": "example__fix-1"},
            {"instance_id": "example__integration-1"},
        ]

        labels = patch.dict("pqc_bench.taxonomy._PQC_RELATION_BY_INSTANCE", {
            "example__implementation-1": "implements", "example__fix-1": "fixes-algorithm",
            "example__integration-1": "integration",
        })
        labels.start()
        self.addCleanup(labels.stop)

    def test_direct_implementations_contains_only_implementation_tasks(self) -> None:
        selected = select_dataset_instances(self.rows, "direct-implementations")
        self.assertEqual(
            [row["instance_id"] for row in selected],
            ["example__implementation-1"],
        )

    def test_direct_fixes_contains_only_algorithm_fix_tasks(self) -> None:
        selected = select_dataset_instances(self.rows, "direct-fixes")
        self.assertEqual(
            [row["instance_id"] for row in selected],
            ["example__fix-1"],
        )

    def test_unfiltered_direct_keeps_all_relation_classes(self) -> None:
        selected = select_dataset_instances(self.rows, "direct")
        self.assertIs(selected, self.rows)

    def test_default_direct_source_is_nist_standard_implementations(self) -> None:
        self.assertEqual(
            DATASETS["direct"][0],
            "instances.direct_pqc.implementations.nist_standard.jsonl",
        )

    def test_no_instances_are_temporarily_disabled(self) -> None:
        self.assertEqual(TEMPORARILY_DISABLED_INSTANCE_IDS, set())

    def test_default_outputs_are_written_under_results_directory(self) -> None:
        # Resolved from the installation, not from the caller's root: the package
        # no longer assumes it sits in a directory named "pqc-bench".
        direct_xlsx, direct_csv = export_output_paths(ROOT, "direct")
        results = BENCH / "benchmark_export_results"
        self.assertEqual(direct_xlsx, results / "benchmark_export.xlsx")
        self.assertEqual(direct_csv, results)

        surrounding_xlsx, surrounding_csv = export_output_paths(
            ROOT, "surrounding"
        )
        self.assertEqual(
            surrounding_xlsx,
            results / "benchmark_export_surrounding.xlsx",
        )
        self.assertEqual(
            surrounding_csv,
            results / "benchmark_export_surrounding_csv",
        )

    def test_explicit_output_keeps_sibling_csv_directory(self) -> None:
        xlsx, csv_dir = export_output_paths(ROOT, "direct", "/tmp/custom.xlsx")
        self.assertEqual(xlsx, Path("/tmp/custom.xlsx"))
        self.assertEqual(csv_dir, Path("/tmp/custom_csv"))

    def test_combined_direct_export_temporarily_has_only_implementations_tab(self) -> None:
        rows = [
            {"instance_id": "implementation", "pqc_relation": "implements"},
            {"instance_id": "fix", "pqc_relation": "fixes-algorithm"},
            {"instance_id": "integration", "pqc_relation": "integration"},
        ]
        sheets = instance_sheets(rows, "direct")
        self.assertEqual(list(sheets), ["Implementations"])
        self.assertEqual(len(sheets["Implementations"]), 1)

    def test_filtered_exports_do_not_duplicate_relation_tabs(self) -> None:
        sheets = instance_sheets(
            [{"instance_id": "implementation", "pqc_relation": "implements"}],
            "direct-implementations",
        )
        self.assertEqual(list(sheets), ["Instances"])


class ExportSummarySheetTests(unittest.TestCase):
    def test_combined_direct_export_temporarily_has_only_implementation_summary(self) -> None:
        rows = [
            {"pqc_relation": "implements"},
            {"pqc_relation": "implements"},
            {"pqc_relation": "fixes-algorithm"},
            {"pqc_relation": "integration"},
        ]

        def fake_blocks(selected, _ni_rows, _annotations):
            return [("Totals", [("Integrated instances", len(selected))])]

        with patch(
            "pqc_bench.export.summary.summary_blocks",
            side_effect=fake_blocks,
        ):
            summaries = summary_sheets(rows, [], {}, "direct")

        self.assertEqual(list(summaries), ["Implementations Summary"])
        self.assertEqual(summaries["Implementations Summary"][0][1][0][1], 2)

    def test_filtered_export_has_only_its_summary_tab(self) -> None:
        with patch(
            "pqc_bench.export.summary.summary_blocks",
            return_value=[("Totals", [("Integrated instances", 1)])],
        ):
            summaries = summary_sheets(
                [{"pqc_relation": "implements"}], [], {}, "direct-implementations"
            )
        self.assertEqual(list(summaries), ["Summary"])


if __name__ == "__main__":
    unittest.main()
