"""Which vector-set groups each shipped driver claims, and which it excludes."""

from __future__ import annotations

import unittest

from pqc_bench.acvp.drivers import (
    DRIVERS_DIR,
    MISSING_GROUP_ATTRIBUTE,
    PROMPT_CONTRACT,
    get_driver,
)
class DriverScopeTests(unittest.TestCase):
    """Which vector-set groups each shipped driver claims, and which it excludes."""

    def test_vlang_mldsa_drivers_cover_every_group(self) -> None:
        # The V module exposes compute_mu, compute_mu_prehash and sign_mu /
        # verify_mu, so no ML-DSA group needs to be filtered out.
        for algorithm in (
            "ML-DSA-keyGen-FIPS204",
            "ML-DSA-sigGen-FIPS204",
            "ML-DSA-sigVer-FIPS204",
        ):
            with self.subTest(algorithm=algorithm):
                driver = get_driver("vlang/v", algorithm)
                self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
                self.assertEqual("vlang__v-26711", driver.interface_issue)
                self.assertEqual({}, driver.group_filter)

    def test_botan_keygen_is_explicitly_registered_as_unsupported(self) -> None:
        driver = get_driver("randombit/botan", "ML-KEM-keyGen-FIPS203")
        self.assertIn("Expanded dk", driver.unsupported_reason)
        self.assertEqual({}, driver.group_filter)
        self.assertEqual("", driver.source)

    def test_botan_scope_excludes_expanded_decapsulation_keys(self) -> None:
        # Botan imports only the 64-byte seed private key, so expanded-dk
        # decapsulation and decapsulationKeyCheck must be scoped out rather
        # than answered: an import failure would otherwise score as "rejected".
        base = get_driver("randombit/botan", "ML-KEM-encapDecap-FIPS203")
        self.assertEqual(("encapsulation", "encapsulationKeyCheck"), base.group_filter["function"])
        tr1 = get_driver("randombit/botan", "ML-KEM-encapDecap-FIPS203-tr1")
        self.assertIn("decapsulation", tr1.group_filter["function"])
        self.assertNotIn("decapsulationKeyCheck", tr1.group_filter["function"])
        self.assertEqual(("seed", MISSING_GROUP_ATTRIBUTE), tr1.group_filter["keyFormat"])

    def test_openssl_drivers_cover_every_group(self) -> None:
        # OpenSSL registers no HashML-DSA algorithm, but the helper prepares the
        # pre-hash input and signs it through the raw encoding, so every group
        # of both families is now graded.
        for algorithm in (
            "ML-KEM-keyGen-FIPS203",
            "ML-KEM-encapDecap-FIPS203",
            "ML-KEM-encapDecap-FIPS203-tr1",
            "ML-DSA-keyGen-FIPS204",
            "ML-DSA-sigGen-FIPS204",
            "ML-DSA-sigVer-FIPS204",
        ):
            with self.subTest(algorithm=algorithm):
                driver = get_driver("openssl/openssl", algorithm)
                self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
                # OpenSSL #26715 is split: -a is ML-DSA, -b is ML-KEM.
                suffix = "-b" if algorithm.startswith("ML-KEM") else "-a"
                self.assertEqual("openssl__openssl-26715" + suffix, driver.interface_issue)
                self.assertEqual({}, driver.group_filter)

    def test_jdk_ml_kem_drivers_cover_every_group(self) -> None:
        for algorithm in (
            "ML-KEM-keyGen-FIPS203",
            "ML-KEM-encapDecap-FIPS203",
            "ML-KEM-encapDecap-FIPS203-tr1",
        ):
            with self.subTest(algorithm=algorithm):
                driver = get_driver("openjdk/jdk", algorithm)
                self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
                self.assertEqual("openjdk__jdk-21478", driver.interface_issue)
                self.assertEqual({}, driver.group_filter)


    def test_jdk_ml_dsa_drivers_exclude_only_external_mu(self) -> None:
        signature_scope = {
            "externalMu": (False, MISSING_GROUP_ATTRIBUTE),
        }
        for algorithm in ("ML-DSA-keyGen-FIPS204", "ML-DSA-sigGen-FIPS204", "ML-DSA-sigVer-FIPS204"):
            with self.subTest(algorithm=algorithm):
                driver = get_driver("openjdk/jdk", algorithm)
                self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
                self.assertEqual("openjdk__jdk-21364", driver.interface_issue)
                expected = {} if "keyGen" in algorithm else signature_scope
                self.assertEqual(expected, driver.group_filter)

    def test_rustcrypto_drivers_exclude_only_external_mu(self) -> None:
        signature_scope = {
            "externalMu": (False, MISSING_GROUP_ATTRIBUTE),
        }
        for algorithm in ("ML-DSA-keyGen-FIPS204", "ML-DSA-sigGen-FIPS204", "ML-DSA-sigVer-FIPS204"):
            with self.subTest(algorithm=algorithm):
                driver = get_driver("RustCrypto/signatures", algorithm)
                self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
                self.assertEqual("RustCrypto__signatures-877", driver.interface_issue)
                self.assertTrue(driver.relax_gold_patch_context)
                expected = {} if "keyGen" in algorithm else signature_scope
                self.assertEqual(expected, driver.group_filter)


    def test_orion_keygen_is_unsupported_and_encap_decap_covers_every_group(self) -> None:
        keygen = get_driver("orion-rs/orion", "ML-KEM-keyGen-FIPS203")
        self.assertIn("dk", keygen.unsupported_reason)
        for algorithm in ("ML-KEM-encapDecap-FIPS203", "ML-KEM-encapDecap-FIPS203-tr1"):
            with self.subTest(algorithm=algorithm):
                driver = get_driver("orion-rs/orion", algorithm)
                self.assertEqual("orion-rs__orion-431", driver.interface_issue)
                self.assertEqual({}, driver.group_filter)

    def test_liboqs_scope_excludes_only_internal_interface(self) -> None:
        self.assertEqual({}, get_driver("open-quantum-safe/liboqs", "SLH-DSA-keyGen-FIPS205").group_filter)
        for algorithm in ("SLH-DSA-sigGen-FIPS205", "SLH-DSA-sigVer-FIPS205"):
            with self.subTest(algorithm=algorithm):
                driver = get_driver("open-quantum-safe/liboqs", algorithm)
                self.assertEqual({"signatureInterface": ("external",)}, driver.group_filter)

    def test_liboqs_ml_dsa_scope_excludes_only_external_mu(self) -> None:
        # The internal entry points this PR exports reach the message-input and
        # pre-hash groups; a ready-made mu has no entry point at all.
        self.assertEqual({}, get_driver("open-quantum-safe/liboqs", "ML-DSA-keyGen-FIPS204").group_filter)
        for algorithm in ("ML-DSA-sigGen-FIPS204", "ML-DSA-sigVer-FIPS204"):
            with self.subTest(algorithm=algorithm):
                driver = get_driver("open-quantum-safe/liboqs", algorithm)
                self.assertEqual(PROMPT_CONTRACT, driver.interface_contract)
                self.assertEqual("open-quantum-safe__liboqs-1919", driver.interface_issue)
                self.assertEqual(
                    {"externalMu": (False, MISSING_GROUP_ATTRIBUTE)},
                    driver.group_filter,
                )
