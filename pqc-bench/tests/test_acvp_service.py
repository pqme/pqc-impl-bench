"""Security-boundary tests for ACVP container execution."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pqc_bench.acvp import service, store, vectors
from pqc_bench.acvp.drivers import (
    MISSING_GROUP_ATTRIBUTE,
    PROMPT_CONTRACT,
    STRONG,
    Driver,
)
from pqc_bench.acvp.outcomes import RunStatus


class ContainerIsolationTests(unittest.TestCase):
    ALGORITHM = "ML-KEM-keyGen-FIPS203"

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.vectors_dir = self.root / "vectors"
        vector_set = self.vectors_dir / self.ALGORITHM
        vector_set.mkdir(parents=True)
        self.prompt = {
            "testGroups": [{"tgId": 1, "tests": [{"tcId": 1, "seed": "00"}]}]
        }
        self.expected = {
            "testGroups": [{"tgId": 1, "tests": [{"tcId": 1, "ek": "AA"}]}]
        }
        (vector_set / vectors.PROMPT_FILE).write_text(
            json.dumps(self.prompt), encoding="utf-8"
        )
        (vector_set / vectors.EXPECTED_FILE).write_text(
            json.dumps(self.expected), encoding="utf-8"
        )
        (self.vectors_dir / vectors.MANIFEST_NAME).write_text(
            json.dumps({
                "vector_sets": {self.ALGORITHM: {"commit": "a" * 40}}
            }),
            encoding="utf-8",
        )
        self.drivers_dir = self.root / "drivers"
        self.drivers_dir.mkdir()
        (self.drivers_dir / "adapter.py").write_text("# test adapter\n")
        self.driver = Driver(
            repo="acme/lib",
            algorithm=self.ALGORITHM,
            source="adapter.py",
            dest="/repo/adapter.py",
            build="",
            run="python /repo/adapter.py {prompt}",
            interface_stability=STRONG,
        )
        self.addCleanup(self.temp.cleanup)

    def test_container_receives_prompt_but_not_answer_key(self) -> None:
        mounted_vector_dir: Path | None = None

        def fake_docker(argv, **_kwargs):
            nonlocal mounted_vector_dir
            mounts = [argv[index + 1] for index, value in enumerate(argv) if value == "-v"]
            vector_mount = next(
                value for value in mounts if value.endswith(f":{service.VECTORS_MOUNT}:ro")
            )
            mounted_vector_dir = Path(
                vector_mount.removesuffix(f":{service.VECTORS_MOUNT}:ro")
            )
            self.assertEqual(
                self.prompt,
                json.loads(
                    (mounted_vector_dir / self.ALGORITHM / vectors.PROMPT_FILE)
                    .read_text(encoding="utf-8")
                ),
            )
            self.assertFalse(
                (mounted_vector_dir / self.ALGORITHM / vectors.EXPECTED_FILE).exists()
            )
            self.assertEqual(
                [], list(mounted_vector_dir.rglob(vectors.EXPECTED_FILE))
            )

            work_mount = next(
                value for value in mounts if value.endswith(f":{service.WORK_MOUNT}")
            )
            work = Path(work_mount.removesuffix(f":{service.WORK_MOUNT}"))
            (work / service.RESPONSE_NAME).write_text(
                json.dumps(self.expected), encoding="utf-8"
            )
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch.object(service.subprocess, "run", side_effect=fake_docker):
            report = service.validate(
                instance_id="acme__lib-1",
                repo="acme/lib",
                image="example",
                driver=self.driver,
                vectors_dir=self.vectors_dir,
                drivers_dir=self.drivers_dir,
                verify_digests=False,
            )

        self.assertIsNotNone(mounted_vector_dir)
        self.assertEqual(RunStatus.COMPLETED, report.status)
        self.assertEqual((1, 1, 0), (report.total, report.passed, report.failed))

    def test_persists_all_graded_cases_without_expanding_the_aggregate(self) -> None:
        # Repeated tcIds in different groups must remain distinct. Include more
        # failures than the preview cap, an omitted answer, and an excluded group.
        groups = [
            {"tgId": 1, "testType": "AFT", "tests": [
                {"tcId": i, "ek": "AA"} for i in range(1, 23)
            ]},
            {"tgId": 2, "testType": "AFT", "tests": [{"tcId": 1, "ek": "AA"}]},
            {"tgId": 3, "testType": "OTHER", "tests": [{"tcId": 1, "ek": "AA"}]},
        ]
        vector_dir = self.vectors_dir / self.ALGORITHM
        (vector_dir / vectors.EXPECTED_FILE).write_text(json.dumps({"testGroups": groups}))
        prompt_groups = [
            {**g, "tests": [{"tcId": t["tcId"], "seed": "00"} for t in g["tests"]]}
            for g in groups
        ]
        (vector_dir / vectors.PROMPT_FILE).write_text(
            json.dumps({"testGroups": prompt_groups})
        )
        driver = Driver(**{
            **self.driver.__dict__,
            "group_filter": {"testType": ("AFT",)},
            "scope_note": "AFT only",
        })
        response = {"testGroups": [
            {"tgId": 1, "tests": [
                {"tcId": i, "ek": "AA" if i == 1 else "BB"} for i in range(1, 22)
            ]},
            {"tgId": 2, "tests": [{"tcId": 1, "ek": "AA"}]},
        ]}

        def fake_docker(argv, **_kwargs):
            mounts = [argv[i + 1] for i, arg in enumerate(argv) if arg == "-v"]
            work_mount = next(m for m in mounts if m.endswith(f":{service.WORK_MOUNT}"))
            work = Path(work_mount.removesuffix(f":{service.WORK_MOUNT}"))
            (work / service.RESPONSE_NAME).write_text(json.dumps(response))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch.object(service.subprocess, "run", side_effect=fake_docker):
            report = service.validate(
                instance_id="acme__lib-1", repo="acme/lib", image="example",
                driver=driver, vectors_dir=self.vectors_dir,
                drivers_dir=self.drivers_dir, verify_digests=False,
            )
        payload = json.loads(store.write_run_report(report, self.root / "results").read_text())
        self.assertEqual("COMPLETED", payload["status"])
        self.assertEqual((23, 2, 21, 1), (
            payload["total"], payload["passed"], payload["failed"], payload["excluded_cases"]
        ))
        expected_cases = [
            {"tgId": 1, "tcId": i, "passed": i == 1,
             "detail": "" if i == 1 else "ek: mismatch"}
            for i in range(1, 22)
        ] + [
            {"tgId": 1, "tcId": 22, "passed": False,
             "detail": "driver produced no answer for this case"},
            {"tgId": 2, "tcId": 1, "passed": True, "detail": ""},
        ]
        self.assertEqual(expected_cases, payload["cases"])
        self.assertEqual(20, len(payload["failures"]))
        aggregate = self.root / "results" / store.AGGREGATE_NAME
        store.upsert_aggregate(report, aggregate, self.root / "results")
        row = json.loads(aggregate.read_text())
        self.assertNotIn("cases", row)
        self.assertNotIn("failures", row)
        self.assertEqual(21, row["failed"])
        self.assertTrue((self.root / "results" / row["report"]).is_file())

    def test_prompt_contract_cannot_be_reused_for_another_instance(self) -> None:
        driver = Driver(
            **{
                **self.driver.__dict__,
                "interface_contract": PROMPT_CONTRACT,
                "interface_issue": "acme__lib-expected",
            }
        )

        report = service.validate(
            instance_id="acme__lib-other",
            repo="acme/lib",
            image="example",
            driver=driver,
            vectors_dir=self.vectors_dir,
            drivers_dir=self.drivers_dir,
            verify_digests=False,
        )

        self.assertEqual(RunStatus.ERROR, report.status)
        self.assertIn("not the requested instance", report.detail)
        self.assertEqual([], report.to_dict()["cases"])

    def test_registered_unsupported_set_still_requires_requested_patch(self) -> None:
        driver = Driver(
            **{
                **self.driver.__dict__,
                "unsupported_reason": "expanded key output unavailable",
            }
        )
        missing = self.root / "missing.patch"

        report = service.validate(
            instance_id="acme__lib-1",
            repo="acme/lib",
            image="example",
            driver=driver,
            patch=missing,
            vectors_dir=self.vectors_dir,
            drivers_dir=self.drivers_dir,
            verify_digests=False,
        )

        self.assertEqual(RunStatus.ERROR, report.status)
        self.assertIn("patch not found", report.detail)

    def test_registered_unsupported_set_records_every_case_without_docker(self) -> None:
        driver = Driver(
            **{
                **self.driver.__dict__,
                "unsupported_reason": "expanded key output unavailable",
            }
        )

        with mock.patch.object(service.subprocess, "run") as docker:
            report = service.validate(
                instance_id="acme__lib-1",
                repo="acme/lib",
                image="example",
                driver=driver,
                vectors_dir=self.vectors_dir,
                drivers_dir=self.drivers_dir,
                verify_digests=False,
            )

        docker.assert_not_called()
        self.assertEqual(RunStatus.NOT_RUN, report.status)
        self.assertEqual((1, 1), (report.published_cases, report.excluded_cases))
        self.assertEqual("expanded key output unavailable", report.detail)
        self.assertEqual(report.detail, report.excluded_note)
        self.assertEqual([], report.to_dict()["cases"])


class ScopeFilterTests(unittest.TestCase):
    def test_missing_attribute_marker_combines_different_group_shapes(self) -> None:
        vector_set = SimpleNamespace(prompt={"testGroups": [
            {"tgId": 1, "preHash": "pure", "tests": [{}]},
            {"tgId": 2, "preHash": "preHash", "tests": [{}, {}]},
            {"tgId": 3, "externalMu": False, "tests": [{}, {}, {}]},
            {"tgId": 4, "externalMu": True, "tests": [{}, {}, {}, {}]},
        ]})
        driver = Driver(
            repo="acme/lib",
            algorithm="ML-DSA-sigGen-FIPS204",
            source="adapter",
            dest="/repo/adapter",
            build="",
            run="adapter {prompt}",
            interface_stability=STRONG,
            group_filter={
                "preHash": ("pure", MISSING_GROUP_ATTRIBUTE),
                "externalMu": (False, MISSING_GROUP_ATTRIBUTE),
            },
        )

        included, excluded = service._scope_groups(vector_set, driver)

        self.assertEqual({1, 3}, included)
        self.assertEqual(6, excluded)


class PatchApplicationTests(unittest.TestCase):
    DRIVER = Driver(
        repo="acme/lib",
        algorithm="ML-KEM-keyGen-FIPS203",
        source="adapter",
        dest="/repo/adapter",
        build="",
        run="adapter {prompt}",
        interface_stability=STRONG,
    )
    APPLY = f"{service.APPLY_PATCH} {service.WORK_MOUNT}/{service.PATCH_NAME}"

    def test_evaluated_patch_must_apply_strictly(self) -> None:
        script = service._container_script(self.DRIVER, apply_patch=True)
        self.assertIn(self.APPLY, script)
        self.assertNotIn("-C0", script)

    def test_gold_patch_is_retried_without_context(self) -> None:
        script = service._container_script(
            self.DRIVER, apply_patch=True, relax_patch_context=True
        )
        self.assertIn(f"{self.APPLY} ||", script)
        self.assertIn(
            f"{service.APPLY_PATCH} -C0 {service.WORK_MOUNT}/{service.PATCH_NAME}",
            script,
        )
        self.assertIn(
            f"touch {service.WORK_MOUNT}/{service.PATCH_CONTEXT_RELAXED_MARKER}",
            script,
        )


class DependencyMountTests(unittest.TestCase):
    def test_existing_deps_directory_is_mounted_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            deps = Path(tmp)
            argv = service._docker_argv(
                "image", deps, "true", deps, deps, deps_dir=deps
            )
        self.assertIn(f"{deps}:{service.DEPS_MOUNT}:ro", argv)
        self.assertEqual("none", argv[argv.index("--network") + 1])

    def test_absent_deps_directory_is_not_mounted(self) -> None:
        argv = service._docker_argv(
            "image", Path("/work"), "true", Path("/drivers"), Path("/vectors"),
            deps_dir=Path("/nonexistent/acvp-deps"),
        )
        self.assertFalse(any(value.endswith(f":{service.DEPS_MOUNT}:ro") for value in argv))


if __name__ == "__main__":
    unittest.main()
