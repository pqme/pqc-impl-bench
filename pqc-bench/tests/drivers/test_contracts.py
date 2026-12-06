"""Each shipped driver must bind to a prompt contract, not a weak one."""

from __future__ import annotations

import unittest

from pqc_bench.acvp.drivers import (
    PROMPT_CONTRACT,
    STRONG,
    get_driver,
)
class DriverContractTests(unittest.TestCase):
    """Each shipped driver must bind to a prompt contract, not a weak one."""

    def test_circl_driver_is_interface_bound(self) -> None:
        driver = get_driver("cloudflare/circl", "ML-KEM-keyGen-FIPS203")
        self.assertEqual(driver.interface_stability, STRONG)
        self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
        self.assertEqual("cloudflare__circl-470", driver.interface_issue)
        # A "strong" driver must justify itself: the note records what the
        # enforced Interface declares on its behalf.
        self.assertTrue(driver.interface_note.strip())

    def test_slhdsa_prompt_contract_names_enforced_issue(self) -> None:
        driver = get_driver("cloudflare/circl", "SLH-DSA-keyGen-FIPS205")
        self.assertEqual("cloudflare__circl-512", driver.interface_issue)

    def test_mldsa_prompt_contract_names_enforced_issue(self) -> None:
        for algorithm in ("ML-DSA-sigGen-FIPS204", "ML-DSA-sigVer-FIPS204"):
            with self.subTest(algorithm=algorithm):
                driver = get_driver("cloudflare/circl", algorithm)
                self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
                self.assertEqual("cloudflare__circl-480", driver.interface_issue)

    def test_botan_ml_kem_drivers_use_prompt_contract(self) -> None:
        # The Botan classes predate the patch, but the mode names, the d || z
        # private-key layout, the encapsulation RNG draw and check_key behaviour
        # are declared only in the enforced issue Interface.
        for algorithm in (
            "ML-KEM-encapDecap-FIPS203",
            "ML-KEM-encapDecap-FIPS203-tr1",
            "ML-KEM-keyGen-FIPS203",
        ):
            with self.subTest(algorithm=algorithm):
                driver = get_driver("randombit/botan", algorithm)
                self.assertEqual(STRONG, driver.interface_stability)
                self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
                self.assertEqual("randombit__botan-3893", driver.interface_issue)


    def test_liboqs_slh_dsa_drivers_use_prompt_contract(self) -> None:
        # The callable OQS_SIG APIs exist at base, but the required SLH-DSA
        # identifiers and randomness behavior are supplied by the enforced
        # model-visible Interface.
        for algorithm in ("SLH-DSA-keyGen-FIPS205", "SLH-DSA-sigGen-FIPS205", "SLH-DSA-sigVer-FIPS205"):
            with self.subTest(algorithm=algorithm):
                driver = get_driver("open-quantum-safe/liboqs", algorithm)
                self.assertEqual(STRONG, driver.interface_stability)
                self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
                self.assertEqual("open-quantum-safe__liboqs-2175", driver.interface_issue)
