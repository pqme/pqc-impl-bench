"""Cross-cutting checks over the whole shipped driver registry."""

from __future__ import annotations

import unittest

from pqc_bench.acvp.drivers import (
    DRIVERS_DIR,
    PROMPT_CONTRACT,
    STRONG,
    for_repo,
    load_drivers,
)
class ShippedDriverRegistryTests(unittest.TestCase):
    """Cross-cutting checks over the whole shipped driver registry."""

    def test_registry_loads(self) -> None:
        for (repo, algorithm), driver in load_drivers().items():
            with self.subTest(repo=repo, algorithm=algorithm):
                if driver.unsupported_reason:
                    self.assertEqual("", driver.source)
                    continue
                self.assertTrue(
                    driver.source_path().exists(),
                    f"{repo}: driver source {driver.source} is missing",
                )

    def test_every_shipped_driver_uses_a_prompt_contract(self) -> None:
        # Benchmark policy: every current instance adds a new algorithm, so every
        # driver depends on names or behaviour a model learns only from the task.
        # `base` is reserved for drivers that need nothing new from the patch.
        import json

        manifest = DRIVERS_DIR.parents[1] / "instances.direct_pqc.implementations.nist_standard.jsonl"
        repo_of = {}
        if manifest.exists():
            for line in manifest.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    repo_of[row["instance_id"]] = row["repo"]
        for (repo, algorithm), driver in load_drivers().items():
            with self.subTest(repo=repo, algorithm=algorithm):
                self.assertEqual(STRONG, driver.interface_stability)
                self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
                self.assertTrue(driver.interface_issue)
                if repo_of:
                    self.assertEqual(repo, repo_of.get(driver.interface_issue),
                                     "interface_issue must name an instance of this repo")

    def test_for_repo_lists_available_drivers(self) -> None:
        self.assertTrue(for_repo("cloudflare/circl"))
        self.assertEqual(for_repo("no/such-repo"), ())
