"""Focused tests for the liboqs ML-DSA ACVP orchestration logic.

The pre-hash framing is checked against hash digests and OID arcs written out
here rather than read from the adapter, so a wrong arc or XOF length fails
instead of agreeing with itself.
"""

from __future__ import annotations

import hashlib
import importlib.util
import unittest
from pathlib import Path

DRIVER_PATH = (
    Path(__file__).resolve().parents[1]
    / "acvp/drivers/open-quantum-safe/liboqs/ml_dsa_acvp.py"
)
SPEC = importlib.util.spec_from_file_location("liboqs_ml_dsa_acvp", DRIVER_PATH)
assert SPEC is not None and SPEC.loader is not None
DRIVER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DRIVER)

# FIPS 204 Table 2: 2.16.840.1.101.3.4.2.<arc> for each pre-hash choice, and the
# output length the standard fixes for the two XOFs.
ARCS = {
    "SHA2-256": 1, "SHA2-384": 2, "SHA2-512": 3, "SHA2-224": 4,
    "SHA2-512/224": 5, "SHA2-512/256": 6,
    "SHA3-224": 7, "SHA3-256": 8, "SHA3-384": 9, "SHA3-512": 10,
    "SHAKE-128": 11, "SHAKE-256": 12,
}
DIGESTS = {
    "SHA2-224": lambda m: hashlib.sha224(m).digest(),
    "SHA2-256": lambda m: hashlib.sha256(m).digest(),
    "SHA2-384": lambda m: hashlib.sha384(m).digest(),
    "SHA2-512": lambda m: hashlib.sha512(m).digest(),
    "SHA2-512/224": lambda m: hashlib.new("sha512_224", m).digest(),
    "SHA2-512/256": lambda m: hashlib.new("sha512_256", m).digest(),
    "SHA3-224": lambda m: hashlib.sha3_224(m).digest(),
    "SHA3-256": lambda m: hashlib.sha3_256(m).digest(),
    "SHA3-384": lambda m: hashlib.sha3_384(m).digest(),
    "SHA3-512": lambda m: hashlib.sha3_512(m).digest(),
    "SHAKE-128": lambda m: hashlib.shake_128(m).digest(32),
    "SHAKE-256": lambda m: hashlib.shake_256(m).digest(64),
}


class ScopeTests(unittest.TestCase):
    EXTERNAL_PURE = {"signatureInterface": "external", "preHash": "pure"}
    EXTERNAL_PREHASH = {"signatureInterface": "external", "preHash": "preHash"}
    INTERNAL = {"signatureInterface": "internal", "externalMu": False}
    EXTERNAL_MU = {"signatureInterface": "internal", "externalMu": True}

    def test_keygen_needs_no_internal_helper(self) -> None:
        for available in (False, True):
            with self.subTest(internal_helper=available):
                self.assertTrue(DRIVER.supported("keygen", {}, available))

    def test_external_pure_is_answered_without_the_internal_helper(self) -> None:
        self.assertTrue(DRIVER.supported("siggen", self.EXTERNAL_PURE, False))

    def test_internal_and_prehash_need_the_internal_helper(self) -> None:
        for group in (self.INTERNAL, self.EXTERNAL_PREHASH):
            with self.subTest(group=group):
                self.assertFalse(DRIVER.supported("siggen", group, False))
                self.assertTrue(DRIVER.supported("siggen", group, True))

    def test_external_mu_is_never_answered(self) -> None:
        # No entry point accepts a ready-made message representative, so this
        # stays out of scope even with the internal helper linked.
        for available in (False, True):
            with self.subTest(internal_helper=available):
                self.assertFalse(DRIVER.supported("siggen", self.EXTERNAL_MU, available))


class InternalInputTests(unittest.TestCase):
    def test_internal_groups_pass_the_message_with_no_prefix(self) -> None:
        group = {"signatureInterface": "internal"}
        test = {"tcId": 1, "message": "aabb"}
        self.assertEqual(("-", "aabb"), DRIVER.internal_input(group, test))

    def test_an_empty_internal_message_is_sent_as_the_empty_token(self) -> None:
        group = {"signatureInterface": "internal"}
        self.assertEqual(("-", "-"), DRIVER.internal_input(group, {"tcId": 1, "message": ""}))


class PreHashTests(unittest.TestCase):
    GROUP = {"signatureInterface": "external", "preHash": "preHash"}

    def assert_framing(self, hash_alg: str, message: bytes, context: bytes) -> None:
        test = {"tcId": 1, "hashAlg": hash_alg, "message": message.hex(),
                "context": context.hex()}
        pre, digest = DRIVER.internal_input(self.GROUP, test)
        expected_pre = (bytes([1, len(context)]) + context
                        + bytes.fromhex("06096086480165030402")
                        + bytes([ARCS[hash_alg]]))
        self.assertEqual(expected_pre.hex(), pre)
        self.assertEqual(DIGESTS[hash_alg](message).hex(), digest)

    def test_every_hash_choice_frames_mu_the_way_fips_204_does(self) -> None:
        for hash_alg in ARCS:
            for message in (b"", b"abc", bytes(range(256))):
                for context in (b"", bytes(range(255))):
                    with self.subTest(hashAlg=hash_alg, message=len(message),
                                      context=len(context)):
                        self.assert_framing(hash_alg, message, context)

    def test_shake_output_lengths_are_the_standard_s(self) -> None:
        _, digest = DRIVER.internal_input(
            self.GROUP, {"tcId": 1, "hashAlg": "SHAKE-128", "message": "", "context": ""})
        self.assertEqual(32, len(bytes.fromhex(digest)))
        _, digest = DRIVER.internal_input(
            self.GROUP, {"tcId": 1, "hashAlg": "SHAKE-256", "message": "", "context": ""})
        self.assertEqual(64, len(bytes.fromhex(digest)))

    def test_an_unknown_hash_is_an_error_not_a_silent_skip(self) -> None:
        with self.assertRaises(ValueError):
            DRIVER.internal_input(
                self.GROUP, {"tcId": 7, "hashAlg": "MD5", "message": "", "context": ""})

    def test_an_oversized_context_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            DRIVER.internal_input(self.GROUP, {
                "tcId": 7, "hashAlg": "SHA2-256", "message": "",
                "context": "00" * 256})


if __name__ == "__main__":
    unittest.main()
