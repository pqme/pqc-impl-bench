"""Restricting a driver to part of a vector set."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pqc_bench.acvp.drivers import (
    get_driver,
    load_drivers,
)
from .helpers import VALID
class GroupFilterTests(unittest.TestCase):
    """A driver may cover a subset of an ACVP set, but must say why.

    ACVP implementations register what they support; grading a mode the library
    never claimed makes even the gold patch look non-conformant. Requiring a
    note keeps a narrowed scope a *recorded* gap, not a hidden one.

    The filter is keyed by group attribute rather than hardcoding `function`,
    because ACVP sets scope on different fields: encapDecap by function,
    sigVer by signature interface and pre-hashing.
    """

    def _load(self, toml_text: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "acme" / "lib.toml"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(toml_text, encoding="utf-8")
            return load_drivers(Path(tmp))

    def test_filter_defaults_to_covering_everything(self) -> None:
        driver = self._load(VALID)[("acme/lib", "ML-KEM-keyGen-FIPS203")]
        self.assertEqual(driver.group_filter, {})

    def test_values_are_stored_as_tuples(self) -> None:
        toml = VALID + '\nscope_note = "key checks unverified"\n' \
                       '\n[vector_sets."ML-KEM-keyGen-FIPS203".group_filter]\n' \
                       'function = ["encapsulation", "decapsulation"]\n'
        driver = self._load(toml)[("acme/lib", "ML-KEM-keyGen-FIPS203")]
        self.assertEqual(driver.group_filter, {"function": ("encapsulation", "decapsulation")})

    def test_several_attributes_can_be_constrained(self) -> None:
        # sigVer scopes on two fields at once; a single-attribute filter
        # could not express it.
        toml = VALID + '\nscope_note = "external/pure only"\n' \
                       '\n[vector_sets."ML-KEM-keyGen-FIPS203".group_filter]\n' \
                       'signatureInterface = ["external"]\npreHash = ["pure"]\n'
        driver = self._load(toml)[("acme/lib", "ML-KEM-keyGen-FIPS203")]
        self.assertEqual(sorted(driver.group_filter), ["preHash", "signatureInterface"])

    def test_narrowed_scope_without_a_note_is_rejected(self) -> None:
        toml = VALID + '\n[vector_sets."ML-KEM-keyGen-FIPS203".group_filter]\n' \
                       'function = ["encapsulation"]\n'
        with self.assertRaises(SystemExit) as ctx:
            self._load(toml)
        self.assertIn("scope_note", str(ctx.exception))

    def test_shipped_scoped_driver_documents_its_exclusion(self) -> None:
        driver = get_driver("cloudflare/circl", "ML-KEM-encapDecap-FIPS203")
        self.assertEqual(
            driver.group_filter["function"],
            ("encapsulation", "decapsulation", "encapsulationKeyCheck"),
        )
        self.assertIn("decapsulationKeyCheck", driver.scope_note)

    def test_encapsulation_key_check_is_not_excluded(self) -> None:
        # An earlier version excluded it "for symmetry" with the decapsulation
        # key check, discarding 30 cases that circl passes 30/30. Scope must be
        # narrowed on measured evidence, never on caution.
        driver = get_driver("cloudflare/circl", "ML-KEM-encapDecap-FIPS203")
        self.assertIn("encapsulationKeyCheck", driver.group_filter["function"])
