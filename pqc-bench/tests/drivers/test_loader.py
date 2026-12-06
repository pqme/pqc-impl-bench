"""The loader must reject a bad driver file at import."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pqc_bench.acvp.drivers import (
    PROMPT_CONTRACT,
    load_drivers,
)
from .helpers import ENFORCED_ISSUE, VALID
class LoaderTests(unittest.TestCase):
    def _load(
        self,
        toml_text: str,
        name: str = "acme/lib.toml",
        issue_text: str | None = None,
    ) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(toml_text, encoding="utf-8")
            issues_dir = Path(tmp) / "issues"
            issues_dir.mkdir()
            if issue_text is not None:
                (issues_dir / "acme__lib-1.md").write_text(
                    issue_text, encoding="utf-8"
                )
            return load_drivers(Path(tmp), issues_dir)

    def test_repo_name_comes_from_the_file_path(self) -> None:
        registry = self._load(VALID)
        self.assertIn(("acme/lib", "ML-KEM-keyGen-FIPS203"), registry)
        self.assertFalse(
            registry[("acme/lib", "ML-KEM-keyGen-FIPS203")].relax_gold_patch_context
        )

    def test_gold_context_exception_must_be_boolean(self) -> None:
        with self.assertRaisesRegex(SystemExit, "must be a boolean"):
            self._load(VALID + '\nrelax_gold_patch_context = "yes"\n')


    def test_unknown_key_is_rejected(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            self._load(VALID + '\nparser = "pytest"\n')
        self.assertIn("unknown key", str(ctx.exception))

    def test_missing_key_is_rejected(self) -> None:
        broken = VALID.replace('run = "/tmp/acvp-driver {prompt}"\n', "")
        with self.assertRaises(SystemExit) as ctx:
            self._load(broken)
        self.assertIn("run", str(ctx.exception))

    def test_run_command_must_reference_the_prompt(self) -> None:
        # A run command that ignores {prompt} would silently grade whatever the
        # driver happens to read, which is worse than failing.
        broken = VALID.replace("{prompt}", "/some/hardcoded/path.json")
        with self.assertRaises(SystemExit) as ctx:
            self._load(broken)
        self.assertIn("{prompt}", str(ctx.exception))

    def test_interface_stability_is_constrained(self) -> None:
        broken = VALID.replace('"strong"', '"probably-fine"')
        with self.assertRaises(SystemExit) as ctx:
            self._load(broken)
        self.assertIn("interface_stability", str(ctx.exception))

    def _prompt_contract(self) -> str:
        return VALID.replace(
            'interface_stability = "strong"',
            'interface_stability = "strong"\n'
            'interface_contract = "prompt"\n'
            'interface_issue = "acme__lib-1"\n'
            'interface_note = "Declared in the enforced issue Interface"',
        )

    def test_model_visible_prompt_contract_is_strong(self) -> None:
        driver = self._load(self._prompt_contract(), issue_text=ENFORCED_ISSUE)[
            ("acme/lib", "ML-KEM-keyGen-FIPS203")
        ]
        self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
        self.assertEqual("acme__lib-1", driver.interface_issue)

    def test_prompt_contract_requires_structured_issue_id(self) -> None:
        broken = self._prompt_contract().replace(
            'interface_issue = "acme__lib-1"\n', ""
        )
        with self.assertRaisesRegex(SystemExit, "must set interface_issue"):
            self._load(broken, issue_text=ENFORCED_ISSUE)

    def test_prompt_contract_requires_enforced_issue(self) -> None:
        unenforced = ENFORCED_ISSUE.replace(
            "model_visible_enforcement: inference-loader",
            "model_visible_enforcement: none",
        )
        with self.assertRaisesRegex(SystemExit, "not enforced"):
            self._load(self._prompt_contract(), issue_text=unenforced)

    def test_prompt_contract_requires_visible_interface_section(self) -> None:
        hidden_interface = ENFORCED_ISSUE.replace(
            "[Problem Statement, Interface]", "[Problem Statement]"
        )
        with self.assertRaisesRegex(SystemExit, "requires Interface"):
            self._load(self._prompt_contract(), issue_text=hidden_interface)

    def test_weak_driver_cannot_claim_a_prompt_contract(self) -> None:
        broken = VALID.replace(
            'interface_stability = "strong"',
            'interface_stability = "weak"\ninterface_contract = "prompt"',
        )
        with self.assertRaises(SystemExit) as ctx:
            self._load(broken)
        self.assertIn("weak driver", str(ctx.exception))

    def test_toml_inside_a_driver_directory_is_not_a_registry_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "acme").mkdir()
            (root / "acme/lib.toml").write_text(VALID, encoding="utf-8")
            crate = root / "acme/lib/driver"
            crate.mkdir(parents=True)
            (crate / "Cargo.toml").write_text('[package]\nname = "driver"\n', encoding="utf-8")
            registry = load_drivers(root, root / "issues")
        self.assertEqual([("acme/lib", "ML-KEM-keyGen-FIPS203")], list(registry))

    def test_file_without_vector_sets_is_rejected(self) -> None:
        with self.assertRaises(SystemExit):
            self._load('interface_stability = "strong"\n')

    def test_wholly_unsupported_vector_set_is_registered(self) -> None:
        toml = """
[vector_sets."ML-KEM-keyGen-FIPS203"]
interface_stability = "strong"
unsupported_reason = "expanded key unavailable"
"""
        driver = self._load(toml)[("acme/lib", "ML-KEM-keyGen-FIPS203")]
        self.assertEqual("expanded key unavailable", driver.unsupported_reason)
        self.assertEqual(
            ("", "", "", ""),
            (driver.source, driver.dest, driver.build, driver.run),
        )

    def test_unsupported_set_rejects_unused_execution_fields(self) -> None:
        with self.assertRaisesRegex(SystemExit, "remove unused execution"):
            self._load(VALID + '\nunsupported_reason = "expanded key unavailable"\n')

    def test_unsupported_reason_and_group_filter_are_mutually_exclusive(self) -> None:
        broken = """
[vector_sets."ML-KEM-keyGen-FIPS203"]
interface_stability = "strong"
unsupported_reason = "expanded key unavailable"
scope_note = "partial scope"

[vector_sets."ML-KEM-keyGen-FIPS203".group_filter]
function = ["keyGen"]
"""
        with self.assertRaisesRegex(SystemExit, "cannot set both"):
            self._load(broken)
