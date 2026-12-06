"""Focused tests for the liboqs SLH-DSA ACVP orchestration logic."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from unittest import mock

DRIVER_PATH = (
    Path(__file__).resolve().parents[1]
    / "acvp/drivers/open-quantum-safe/liboqs/slh_dsa_acvp.py"
)
SPEC = importlib.util.spec_from_file_location("liboqs_slh_dsa_acvp", DRIVER_PATH)
assert SPEC is not None and SPEC.loader is not None
DRIVER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DRIVER)


class IdentifierTests(unittest.TestCase):
    def test_pure_identifier(self) -> None:
        self.assertEqual("SLH_DSA_PURE_SHA2_128S", DRIVER.identifier("SLH-DSA-SHA2-128s"))
        self.assertEqual("SLH_DSA_PURE_SHAKE_256F", DRIVER.identifier("SLH-DSA-SHAKE-256f"))

    def test_prehash_identifier_maps_every_acvp_digest_name(self) -> None:
        cases = {
            "SHA2-224": "SLH_DSA_SHA2_224_PREHASH_SHA2_192F",
            "SHA2-512/224": "SLH_DSA_SHA2_512_224_PREHASH_SHA2_192F",
            "SHA2-512/256": "SLH_DSA_SHA2_512_256_PREHASH_SHA2_192F",
            "SHA3-384": "SLH_DSA_SHA3_384_PREHASH_SHA2_192F",
            "SHAKE-128": "SLH_DSA_SHAKE_128_PREHASH_SHA2_192F",
        }
        for hash_alg, expected in cases.items():
            with self.subTest(hash_alg=hash_alg):
                self.assertEqual(expected, DRIVER.identifier("SLH-DSA-SHA2-192f", hash_alg))


class SigningRandomnessTests(unittest.TestCase):
    N = 16  # SLH-DSA-SHA2-128s

    def _sk(self) -> str:
        # SK.seed || SK.prf || PK.seed || PK.root, each n bytes of a distinct value.
        return (bytes([1]) * self.N + bytes([2]) * self.N + bytes([3]) * self.N + bytes([4]) * self.N).hex()

    def test_deterministic_uses_pk_seed(self) -> None:
        # FIPS 205 deterministic signing sets opt_rand to PK.seed.
        rnd = bytes.fromhex(DRIVER.signing_randomness({"deterministic": True}, {"tcId": 1, "sk": self._sk()}))
        self.assertEqual(bytes([3]) * self.N, rnd[: self.N])

    def test_hedged_uses_supplied_randomness(self) -> None:
        supplied = bytes(range(self.N))
        rnd = bytes.fromhex(DRIVER.signing_randomness(
            {"deterministic": False}, {"tcId": 1, "sk": self._sk(), "additionalRandomness": supplied.hex()}
        ))
        self.assertEqual(supplied, rnd[: self.N])

    def test_randomness_is_padded_to_what_liboqs_draws(self) -> None:
        rnd = DRIVER.signing_randomness({"deterministic": True}, {"tcId": 1, "sk": self._sk()})
        self.assertEqual(DRIVER.SIGNING_RANDOMNESS_BYTES, len(bytes.fromhex(rnd)))


class ScopeTests(unittest.TestCase):
    def test_internal_groups_are_not_answered(self) -> None:
        self.assertTrue(DRIVER.supported("siggen", {"signatureInterface": "external"}))
        self.assertFalse(DRIVER.supported("sigver", {"signatureInterface": "internal"}))
        self.assertTrue(DRIVER.supported("keygen", {}))


class HelperLifecycleTests(unittest.TestCase):
    def test_nonzero_helper_exit_is_an_error(self) -> None:
        helper = object.__new__(DRIVER.Helper)
        helper.proc = mock.Mock()
        helper.proc.wait.return_value = 7

        with self.assertRaisesRegex(RuntimeError, "helper exited 7"):
            helper.close()

    def test_zero_helper_exit_is_accepted(self) -> None:
        helper = object.__new__(DRIVER.Helper)
        helper.proc = mock.Mock()
        helper.proc.wait.return_value = 0

        helper.close()


if __name__ == "__main__":
    unittest.main()
