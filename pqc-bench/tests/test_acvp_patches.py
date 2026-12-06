"""Modification patches must match their catalog, runners and pinned evidence."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import importlib.util
import json
import unittest
from pathlib import Path

BENCH = Path(__file__).resolve().parents[1]
PATCHES = BENCH / "acvp/patches"
FINDINGS = BENCH / "acvp/findings"
EXPERIMENTS = BENCH / "acvp/experiments"
EVIDENCE = FINDINGS / "evidence"

@dataclass(frozen=True)
class Recorded:
    """Which runner wrote an instance's evidence, and where it landed."""

    runner: str           # the per-instance experiment script
    shared: str | None    # the shared runner module it drives, if any
    report: str           # the evidence file under findings/evidence/<id>/


# The JDK's runner predates the shared modules. external_mu.py, internal_api.py
# and key_handling.py are siblings: see acvp/patches/README.md for why each
# kind of patch needs its own control suite.
RUNNERS = {
    "orion-rs__orion-654": Recorded(
        "orion_dsa_full.py", "full_scope.py", "full-scope-experiment.json"),
    "openjdk__jdk-21364": Recorded(
        "openjdk_external_mu.py", None, "external-mu-experiment.json"),
    "cloudflare__circl-480": Recorded(
        "circl_external_mu.py", "external_mu.py", "external-mu-experiment.json"),
    "RustCrypto__signatures-877": Recorded(
        "rustcrypto_external_mu.py", "external_mu.py", "external-mu-experiment.json"),
    "Xor-el__CryptoLib4Pascal-115": Recorded(
        "pascal_external_mu.py", "external_mu.py", "external-mu-experiment.json"),
    "open-quantum-safe__liboqs-1919": Recorded(
        "liboqs_external_mu.py", "external_mu.py", "external-mu-experiment.json"),
    "cloudflare__circl-470": Recorded(
        "circl_dk_check.py", "key_handling.py",
        "decapsulation-key-check-experiment.json"),
    "orion-rs__orion-431": Recorded(
        "orion_dk_bytes.py", "key_handling.py",
        "decapsulation-key-bytes-experiment.json"),
    "randombit__botan-3893": Recorded(
        "botan_expanded_keys.py", "key_handling.py",
        "expanded-private-keys-experiment.json"),
}


def instances() -> list[str]:
    return sorted(d.name for d in PATCHES.iterdir() if d.is_dir())


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class CatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = (PATCHES / "README.md").read_text(encoding="utf-8")

    def test_every_patch_directory_holds_a_patch(self) -> None:
        for instance in instances():
            with self.subTest(instance=instance):
                patches = list((PATCHES / instance).glob("*.patch"))
                self.assertTrue(patches, f"{instance} has no .patch file")

    def test_every_patch_has_a_catalog_row_and_a_runner(self) -> None:
        for instance in instances():
            with self.subTest(instance=instance):
                self.assertIn(f"`{instance}`", self.catalog)
                self.assertIn(instance, RUNNERS, "add the runner to RUNNERS")
                recorded = RUNNERS[instance]
                self.assertTrue((EXPERIMENTS / recorded.runner).is_file())
                self.assertIn(recorded.runner, self.catalog)

    def test_every_catalog_row_states_an_upstream_reference(self) -> None:
        # Either a link to the maintainers' own change, or that none exists.
        # Silence there is what lets a borrowed design look like original work,
        # or the reverse.
        for line in self.catalog.splitlines():
            if not line.startswith("| `"):
                continue
            instance = line.split("`")[1]
            with self.subTest(instance=instance):
                cells = [c.strip() for c in line.strip("|").split(" | ")]
                reference = cells[2]
                self.assertTrue(
                    reference.startswith("**none**") or "https://" in reference,
                    f"{instance}: upstream reference cell is {reference!r}",
                )


class CoverageTests(unittest.TestCase):
    def test_every_patch_has_pinned_diagnostic_coverage(self) -> None:
        from pqc_bench.acvp.findings import load_coverage
        rows = load_coverage()["rows"]
        for instance in instances():
            with self.subTest(instance=instance):
                selected = [row for row in rows if row["instance_id"] == instance]
                self.assertTrue(selected)
                for row in selected:
                    self.assertEqual(row["diagnostic"]["kind"], "modified-build")
                    self.assertEqual(row["diagnostic"]["evidence"],
                                     f"evidence/{instance}/{RUNNERS[instance].report}")
                    self.assertTrue(row["reason"])
                    self.assertGreaterEqual(row["diagnostic_counts"]["executed"], row["graded"])


class EvidenceTests(unittest.TestCase):
    def report(self, instance: str) -> dict:
        path = EVIDENCE / instance / RUNNERS[instance].report
        self.assertTrue(path.is_file(), f"{instance} has no recorded experiment")
        return json.loads(path.read_text(encoding="utf-8"))

    def test_every_experiment_passed_and_is_marked_experimental(self) -> None:
        for instance in instances():
            with self.subTest(instance=instance):
                report = self.report(instance)
                self.assertTrue(report["experimental"])
                self.assertEqual([], report["failures"])
                self.assertEqual(instance, report["instance_id"])

    def test_shared_runner_records_complete_published_and_control_coverage(self) -> None:
        expected_counts = {
            "registered_scope_keyGen": 75, "registered_scope_sigGen": 270,
            "registered_scope_sigVer": 135, "external_mu_sigGen": 90,
            "external_mu_sigVer": 45, "changed_mu_sigGen": 90,
            "changed_mu_sigVer": 9, "short_mu_sigGen": 90,
            "short_mu_sigVer": 45, "empty_mu_sigGen": 90,
            "empty_mu_sigVer": 45,
        }
        for instance, recorded in RUNNERS.items():
            if recorded.shared != "external_mu.py":
                continue  # A different runner means a different control suite.
            with self.subTest(instance=instance):
                report = self.report(instance)
                self.assertEqual(
                    {name: {"total": total, "passed": total}
                     for name, total in expected_counts.items()}, report["counts"])

    KEY_HANDLING_COUNTS = {
        "cloudflare__circl-470": {
            "registered_scope_keyGen": (75, 75),
            "registered_scope_encapDecap": (300, 300),
            "enabled_encapDecap": (60, 60),
            "damaged_hash_encapDecap": (30, 30),
            "damaged_ek_encapDecap": (30, 30),
        },
        "orion-rs__orion-431": {
            "registered_scope_encapDecap": (360, 360),
            "enabled_keyGen": (75, 75),
            "changed_seed_keyGen": (75, 75),
            "changed_z_keyGen": (75, 75),
        },
        "randombit__botan-3893": {
            "registered_scope_encapDecap": (240, 240),
            "enabled_keyGen": (75, 75),
            "enabled_encapDecap": (120, 120),
            "changed_seed_keyGen": (75, 75),
            "damaged_key_encapDecap": (60, 60),
            "damaged_hash_encapDecap": (30, 30),
        },
    }

    def test_key_handling_runners_record_complete_published_and_control_coverage(self) -> None:
        for instance, recorded in RUNNERS.items():
            if recorded.shared != "key_handling.py":
                continue
            with self.subTest(instance=instance):
                self.assertIn(instance, self.KEY_HANDLING_COUNTS,
                              "add this instance's expected counts")
                expected = self.KEY_HANDLING_COUNTS[instance]
                self.assertEqual(
                    {name: ({"total": total} if passed is None
                            else {"total": total, "passed": passed})
                     for name, (total, passed) in expected.items()},
                    self.report(instance)["counts"])

    def test_recorded_hashes_match_the_files_on_disk(self) -> None:
        for instance in instances():
            with self.subTest(instance=instance):
                report = self.report(instance)
                if "modification_patches" in report:
                    for patch in report["modification_patches"]:
                        self.assertEqual(patch["sha256"], sha256(BENCH / patch["path"]))
                else:
                    patch = BENCH / report["acvp_patch"]
                    recorded = report.get("patch_sha256") or report["hook_sha256"]
                    self.assertEqual(recorded, sha256(patch),
                                     f"{instance}: patch changed after the run")
                recorded = RUNNERS[instance]
                self.assertEqual(
                    report["experiment_script_sha256"],
                    sha256(EXPERIMENTS / recorded.runner),
                    f"{instance}: its runner changed after the run",
                )
                if "runner_sha256" in report:
                    self.assertIsNotNone(
                        recorded.shared,
                        f"{instance} recorded a shared runner but RUNNERS names none",
                    )
                    self.assertEqual(
                        report["runner_sha256"], sha256(EXPERIMENTS / recorded.shared),
                        f"{instance}: the shared runner changed after the run",
                    )

    @staticmethod
    def transforms(module) -> dict:
        """{driver path: transformation} for a runner module.

        Most runners rewrite one driver and expose `inject`. The liboqs and
        Some runners rewrite two and build their transformations where they
        construct their Experiment, which only runs under __main__, so those
        are rebuilt here from the same exported constants. That duplication is
        safe because test_recorded_hashes_match_the_files_on_disk fails the
        moment a runner changes at all.
        """
        if hasattr(module, "experiment"):
            return module.experiment().injections
        if hasattr(module, "inject"):
            return {module.DRIVER: module.inject}
        if hasattr(module, "CARGO"):
            return {
                module.CARGO: module._apply(
                    module.CARGO, ((module.FEATURE_OLD, module.FEATURE_NEW),)),
                module.DRIVER: module._apply(
                    module.DRIVER, module.DRIVER_REPLACEMENTS),
            }
        if hasattr(module, "DRIVER_REPLACEMENTS"):
            return {module.DRIVER: module._apply(
                module.DRIVER, module.DRIVER_REPLACEMENTS)}
        if hasattr(module, "HELPER_REPLACEMENTS"):
            return {
                module.HELPER: module._apply(
                    module.HELPER, module.HELPER_REPLACEMENTS),
                module.ADAPTER: module._apply(
                    module.ADAPTER, module.ADAPTER_REPLACEMENTS),
            }
        return {
            module.HELPER: module._apply(
                module.HELPER,
                ((module.HELPER_DECLS_OLD, module.HELPER_DECLS_NEW),
                 (module.HELPER_BRANCH_OLD, module.HELPER_BRANCH_NEW))),
            module.ADAPTER: module._apply(
                module.ADAPTER,
                ((module.ADAPTER_SUPPORTED_OLD, module.ADAPTER_SUPPORTED_NEW),
                 (module.ADAPTER_FLAG_OLD, module.ADAPTER_FLAG_NEW),
                 (module.ADAPTER_SIGN_OLD, module.ADAPTER_SIGN_NEW),
                 (module.ADAPTER_VERIFY_OLD, module.ADAPTER_VERIFY_NEW))),
        }

    def test_injected_driver_copies_still_reproduce(self) -> None:
        # The experiments rewrite named lines of the registered driver. If the
        # driver moved on, the recorded run no longer describes this tree.
        for instance, recorded in RUNNERS.items():
            report = self.report(instance)
            if not report.get("injected_drivers"):
                # The JDK runner records its helper differently, and
                # circl-470's experiment rewrites no driver at all.
                continue
            spec = importlib.util.spec_from_file_location(
                f"runner_{instance}", EXPERIMENTS / recorded.runner)
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            transforms = self.transforms(module)
            for relative, recorded in report["injected_drivers"].items():
                with self.subTest(instance=instance, driver=relative):
                    source = (BENCH / "acvp/drivers" / relative).read_text(encoding="utf-8")
                    inject = transforms[relative]
                    self.assertEqual(
                        recorded, hashlib.sha256(inject(source).encode()).hexdigest(),
                        f"{instance}: {relative} changed after the run",
                    )


if __name__ == "__main__":
    unittest.main()
