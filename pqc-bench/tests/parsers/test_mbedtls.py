"""Mbedtls log-parser tests."""

from __future__ import annotations

import unittest

from pqc_bench.parse import get_parser, parse_mbedtls

from .helpers import phase_log

class MbedtlsParserTests(unittest.TestCase):
    def test_pass_fail_skip_truncated_names_and_summary(self) -> None:
        log = (
            "PSA import/export raw: 1 bytes .................................... PASS\n"
            "PSA generate key: raw data, 8 bits ............................... FAILED\n"
            "PSA some skipped case ............................................ ----\n"
            "PSA generate key: raw data, (MBEDTLS_CTR_DRBG_MAX_REQUEST + 1) * 8  FAILED\n"
            "A deliberately repeated truncated description with no dot leaders  PASS\n"
            "A deliberately repeated truncated description with no dot leaders  PASS\n"
            "FAILED (1939 / 1982 tests (334 skipped))\n"
        )
        # The skipped case advances the ordinal but is omitted. Ordinals also keep
        # colliding truncated descriptions distinct. The summary line is ignored.
        self.assertEqual(
            {
                "0001:PSA import/export raw: 1 bytes": "PASSED",
                "0002:PSA generate key: raw data, 8 bits": "FAILED",
                "0004:PSA generate key: raw data, (MBEDTLS_CTR_DRBG_MAX_REQUEST + 1) * 8": "FAILED",
                "0005:A deliberately repeated truncated description with no dot leaders": "PASSED",
                "0006:A deliberately repeated truncated description with no dot leaders": "PASSED",
            },
            parse_mbedtls(log),
        )

    def test_registered(self) -> None:
        self.assertIs(get_parser("mbedtls"), parse_mbedtls)


if __name__ == "__main__":
    unittest.main()
