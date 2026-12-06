"""Unit tests for conformance report persistence.

Two properties matter. Every run leaves a file without needing a flag, so a
result is auditable rather than living in terminal scrollback. And the
aggregate is keyed and sorted, so re-running an instance updates its row rather
than leaving two contradictory ones — the same discipline the benchmark
manifest uses.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pqc_bench.acvp import store
from pqc_bench.acvp.outcomes import CaseResult, ConformanceReport, RunStatus


def _report(instance_id: str, algorithm: str = "ML-KEM-keyGen-FIPS203", **kwargs) -> ConformanceReport:
    defaults = dict(
        image=f"pqc-bench/{instance_id}:v0",
        status=RunStatus.COMPLETED,
        total=75,
        passed=75,
        failed=0,
    )
    defaults.update(kwargs)
    return ConformanceReport(instance_id=instance_id, algorithm=algorithm, **defaults)


class RunReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.results = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_report_is_written_per_instance_algorithm_and_run(self) -> None:
        path = store.write_run_report(_report("acme__lib-1", run_id="gold"), self.results)
        self.assertTrue(path.exists())
        self.assertEqual(path.name, "gold.json")
        self.assertEqual(path.parent.name, "ML-KEM-keyGen-FIPS203")
        self.assertEqual(path.parent.parent.name, "acme__lib-1")

    def test_different_runs_do_not_overwrite_each_other(self) -> None:
        # base, gold and each model patch must coexist; before run_id they all
        # wrote to one path and only the last survived.
        for run in ("base", "gold", "patch-abc123def456"):
            store.write_run_report(_report("acme__lib-1", run_id=run), self.results)
        written = sorted(
            p.name for p in (self.results / "acme__lib-1" / "ML-KEM-keyGen-FIPS203").iterdir()
        )
        self.assertEqual(written, ["base.json", "gold.json", "patch-abc123def456.json"])

    def test_rerun_overwrites_rather_than_accumulating(self) -> None:
        store.write_run_report(_report("acme__lib-1", passed=75, failed=0), self.results)
        store.write_run_report(_report("acme__lib-1", passed=70, failed=5), self.results)
        payload = json.loads(store.report_path(_report("acme__lib-1"), self.results).read_text())
        self.assertEqual(payload["failed"], 5)

    def test_same_run_id_overwrites(self) -> None:
        store.write_run_report(_report("acme__lib-1", run_id="gold", failed=0), self.results)
        store.write_run_report(_report("acme__lib-1", run_id="gold", failed=9), self.results)
        payload = json.loads(
            store.report_path(_report("acme__lib-1", run_id="gold"), self.results).read_text()
        )
        self.assertEqual(payload["failed"], 9)

    def test_run_report_keeps_failure_detail(self) -> None:
        report = _report(
            "acme__lib-1", passed=74, failed=1,
            failures=[CaseResult(1, 7, False, "ek: mismatch")],
        )
        payload = json.loads(store.write_run_report(report, self.results).read_text())
        self.assertEqual(len(payload["failures"]), 1)
        self.assertEqual(payload["failures"][0]["tcId"], 7)


class AggregateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.results = Path(self._tmp.name)
        self.aggregate = self.results / store.AGGREGATE_NAME
        self.addCleanup(self._tmp.cleanup)

    def _rows(self) -> list[dict]:
        return [json.loads(line) for line in self.aggregate.read_text().splitlines() if line.strip()]

    def test_rerunning_an_instance_updates_its_row(self) -> None:
        store.upsert_aggregate(_report("acme__lib-1", passed=75, failed=0), self.aggregate, self.results)
        store.upsert_aggregate(_report("acme__lib-1", passed=60, failed=15), self.aggregate, self.results)
        rows = self._rows()
        self.assertEqual(len(rows), 1, "re-running must not duplicate the row")
        self.assertEqual(rows[0]["failed"], 15)

    def test_different_runs_are_separate_rows(self) -> None:
        # Grading several models against one instance must keep every result.
        for run in ("base", "gold", "patch-deadbeef0000"):
            store.upsert_aggregate(_report("acme__lib-1", run_id=run), self.aggregate, self.results)
        self.assertEqual(len(self._rows()), 3)

    def test_different_vector_sets_are_separate_rows(self) -> None:
        # One instance can be validated against several algorithms; those are
        # distinct results, not overwrites of each other.
        store.upsert_aggregate(_report("acme__lib-1", "ML-KEM-keyGen-FIPS203"), self.aggregate, self.results)
        store.upsert_aggregate(_report("acme__lib-1", "ML-DSA-sigVer-FIPS204"), self.aggregate, self.results)
        self.assertEqual(len(self._rows()), 2)

    def test_rows_are_sorted_for_stable_diffs(self) -> None:
        for instance in ("zeta__z-3", "alpha__a-1", "mu__m-2"):
            store.upsert_aggregate(_report(instance), self.aggregate, self.results)
        ids = [row["instance_id"] for row in self._rows()]
        self.assertEqual(ids, sorted(ids))

    def test_aggregate_row_is_compact_and_links_to_the_report(self) -> None:
        report = _report("acme__lib-1", passed=0, failed=75,
                         failures=[CaseResult(1, i, False, "mismatch") for i in range(5)])
        store.upsert_aggregate(report, self.aggregate, self.results)
        row = self._rows()[0]
        self.assertNotIn("failures", row, "bulky detail belongs in the per-run report")
        self.assertEqual(row["report"], "acme__lib-1/ML-KEM-keyGen-FIPS203/base.json")

    def test_report_path_is_relative_so_the_file_is_portable(self) -> None:
        store.upsert_aggregate(_report("acme__lib-1"), self.aggregate, self.results)
        self.assertFalse(Path(self._rows()[0]["report"]).is_absolute())

    def test_not_run_row_records_no_rate(self) -> None:
        store.upsert_aggregate(
            _report("acme__lib-1", status=RunStatus.NOT_RUN, total=0, passed=0,
                    detail="scheme not registered"),
            self.aggregate, self.results,
        )
        self.assertIsNone(self._rows()[0]["conformance_rate"])

    def test_corrupt_aggregate_is_reported_with_its_line(self) -> None:
        self.aggregate.write_text('{"instance_id": "a"}\nnot json\n', encoding="utf-8")
        with self.assertRaises(SystemExit) as ctx:
            store.upsert_aggregate(_report("acme__lib-1"), self.aggregate, self.results)
        self.assertIn(":2:", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()


class DefaultPathTests(unittest.TestCase):
    """Package-relative defaults must resolve to the bench root, not the module.

    cli.py sits two levels down in pqc_bench/acvp/, so a path built from its own
    directory silently points at the package instead of the benchmark root —
    which is exactly what happened when the CLI moved into the package.
    """

    def test_default_manifest_resolves_to_the_bench_root(self) -> None:
        from pqc_bench.acvp import cli

        self.assertEqual(cli.DEFAULT_MANIFEST.parent.name, "pqc-bench")
        self.assertEqual(
            cli.DEFAULT_MANIFEST.name,
            "instances.direct_pqc.implementations.nist_standard.jsonl",
        )

    def test_results_and_vectors_share_that_root(self) -> None:
        from pqc_bench.acvp import cli, drivers, store, vectors

        root = cli.DEFAULT_MANIFEST.parent
        # results/acvp/ and acvp/vectors/ are both two levels below the root.
        self.assertEqual(store.DEFAULT_RESULTS_DIR.parent.parent, root)
        self.assertEqual(vectors.VECTORS_DIR.parent.parent, root)
        self.assertEqual(drivers.DRIVERS_DIR.parent.parent, root)
