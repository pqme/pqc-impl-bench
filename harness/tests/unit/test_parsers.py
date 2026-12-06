from __future__ import annotations

import random

import pytest

from pqcbench.parsers import PARSERS, TestStatus, get_parser

P, F, E, S = TestStatus.PASSED, TestStatus.FAILED, TestStatus.ERROR, TestStatus.SKIPPED


def run(label: str, log: str) -> dict[str, TestStatus]:
    return get_parser(label)(log).tests


def test_cargo_inline_split_and_ignored() -> None:
    log = "\n".join(
        [
            "     Running tests/nist.rs (target/debug/deps/nist-abc)",
            "test nist ... ok",
            "test kem::mlkem::nist_keygen::test_acvp_mlkem_encapdecap ... FAILED",
            "test noisy ... ",
            "some output from the test",
            "ok",
            "test slow ... ignored, needs hardware",
            "test result: FAILED. 2 passed; 1 failed; 1 ignored",
        ]
    )
    assert run("cargo", log) == {
        "nist": P,
        "kem::mlkem::nist_keygen::test_acvp_mlkem_encapdecap": F,
        "noisy": P,
        "slow": S,
    }


def test_cargo_duplicate_failure_wins() -> None:
    log = "test acvp_key_gen ... ok\ntest acvp_key_gen ... FAILED\n"
    result = get_parser("cargo")(log)
    assert result.tests == {"acvp_key_gen": F}
    assert result.warnings


def test_go_json_subtests_and_build_failure() -> None:
    log = "\n".join(
        [
            '{"Action":"run","Package":"github.com/cloudflare/circl/kem/mlkem","Test":"TestACVP"}',
            '{"Action":"pass","Package":"github.com/cloudflare/circl/kem/mlkem","Test":"TestACVP/keyGen"}',
            '{"Action":"fail","Package":"github.com/cloudflare/circl/kem/mlkem","Test":"TestACVP"}',
            '{"Action":"fail","Package":"github.com/cloudflare/circl/sign/x"}',
            "go: downloading golang.org/toolchain v0.0.1",
            "{not json",
        ]
    )
    assert run("go", log) == {
        "github.com/cloudflare/circl/kem/mlkem::TestACVP/keyGen": P,
        "github.com/cloudflare/circl/kem/mlkem::TestACVP": F,
    }


def test_pytest_formats_including_shell_loops() -> None:
    log = "\n".join(
        [
            "PASSED tests/test_acvp_vectors.py::test_acvp_vec_kem_keygen[ML-KEM-512]",
            "FAILED tests/test_kat.py::test_kem[ML-KEM-512-ipd] - AssertionError: bad",
            "SKIPPED [5] tests/test_kat.py:14: Not enabled",
            "PASSED functest::dilithium2",
            "FAILED junit::peergos.server.tests.fips203.FIPS203Tests",
            "PASSED test_sig::SLH_DSA_PURE_SHA2_128S",
            "XFAIL tests/t.py::known",
            "XPASS tests/t.py::surprise",
            "PASSED tests/t.py::test_x[clean implementation of ml-dsa-44]",
        ]
    )
    assert run("pytest", log) == {
        "tests/test_acvp_vectors.py::test_acvp_vec_kem_keygen[ML-KEM-512]": P,
        "tests/test_kat.py::test_kem[ML-KEM-512-ipd]": F,
        "functest::dilithium2": P,
        "junit::peergos.server.tests.fips203.FIPS203Tests": F,
        "test_sig::SLH_DSA_PURE_SHA2_128S": P,
        "tests/t.py::known": P,
        "tests/t.py::surprise": F,
        "tests/t.py::test_x[clean implementation of ml-dsa-44]": P,
    }


def test_jtreg_lines_and_blocks() -> None:
    log = "\n".join(
        [
            "TEST: sun/security/provider/acvp/Launcher.java",
            "TEST RESULT: Passed. Execution successful",
            "FAILED: sun/security/provider/Other.java",
            "Test results: passed: 1; failed: 1",
            "   jtreg:test/jdk/sun/security/provider/acvp/Launcher.java    1     1     0     0",
        ]
    )
    assert run("jtreg", log) == {
        "sun/security/provider/acvp/Launcher.java": P,
        "sun/security/provider/Other.java": F,
    }


def test_wolfssl_unit_and_self_tests() -> None:
    log = "\n".join(
        [
            " 385: test_wc_slhdsa                                     : passed (  0.00003)",
            " 386: test_wc_slhdsa_sign                                : failed (  0.10000)",
            "DILITHIUM  test passed!",
            "AES        test failed!",
        ]
    )
    assert run("wolfssl", log) == {
        "test_wc_slhdsa": P,
        "test_wc_slhdsa_sign": F,
        "dilithium_self_test": P,
        "aes_self_test": F,
    }


def test_automake() -> None:
    log = "PASS: t-kem\nFAIL: basic\nSKIP: ./t-dsa\nXFAIL: broken\n# PASS:  36\n"
    assert run("automake", log) == {"t-kem": P, "basic": F, "t-dsa": S, "broken": P}


def test_botan_header_and_cases() -> None:
    log = "\n".join(
        [
            "Testing Botan 3.5.0",
            "ml_kem_acvp_kat_encap:",
            "PQC ACVP KAT for ML-KEM Encap with parameters ML-KEM-512 ran 25 tests in 3.21 msec all ok",
            "PQC ACVP KAT for ML-KEM Encap with parameters ML-KEM-768 ran 25 tests in 3.40 msec 2 FAILED",
            "ml_kem_kat:",
            "PQC KAT for ML-KEM with parameters ML-KEM-1024 ran 10 tests all ok",
        ]
    )
    assert run("botan", log) == {
        "ml_kem_acvp_kat_encap::PQC ACVP KAT for ML-KEM Encap with parameters ML-KEM-512": P,
        "ml_kem_acvp_kat_encap::PQC ACVP KAT for ML-KEM Encap with parameters ML-KEM-768": F,
        "ml_kem_kat::PQC KAT for ML-KEM with parameters ML-KEM-1024": P,
    }


def test_fpcunit_plain() -> None:
    log = "\n".join(
        [
            " Time:00.120 N:3 E:0 F:1 I:0",
            "  TTestMlDsa Time:00.120 N:3 E:0 F:1 I:0",
            "    00.040  TestConsistency44",
            "    00.041  TestConsistency65",
            "    00.039  TestKeyGen  Error: access violation",
            "Number of run tests: 3",
            "List of failures:",
            "  Failure:",
            "    Message:           TTestMlDsa.TestConsistency65: Expected 1 but was 2",
        ]
    )
    assert run("fpcunit", log) == {
        "TTestMlDsa.TestConsistency44": P,
        "TTestMlDsa.TestConsistency65": F,
        "TTestMlDsa.TestKeyGen": E,
    }


def test_openssl_tap() -> None:
    log = "\n".join(
        [
            "03-test_internal_ml_kem.t ............ ok",
            "30-test_ml_dsa.t ..................... Dubious, test returned 1 (wstat 256, 0x100)",
            "70-test_tls13.t ...................... skipped: needs TLSv1.3",
            "Files=3, Tests=40",
        ]
    )
    assert run("openssl-tap", log) == {
        "03-test_internal_ml_kem.t": P,
        "30-test_ml_dsa.t": F,
        "70-test_tls13.t": S,
    }


def test_vtest_functions_attributed_to_file() -> None:
    log = "\n".join(
        [
            "      OK    [ 1/2]     0.021 ms     4 asserts | x.crypto.mldsa.test_field_add_sub()",
            "     FAIL   [ 2/2]     0.050 ms     1 assert  | x.crypto.mldsa.test_field_mul()",
            "     OK    [1/1]  4312.109 ms vlib/x/crypto/mldsa/mldsa_test.v",
        ]
    )
    assert run("vtest", log) == {
        "vlib/x/crypto/mldsa/mldsa_test.v::x.crypto.mldsa.test_field_add_sub": P,
        "vlib/x/crypto/mldsa/mldsa_test.v::x.crypto.mldsa.test_field_mul": F,
    }


@pytest.mark.parametrize("label", sorted(PARSERS))
def test_no_parser_crashes_on_random_input(label: str) -> None:
    rng = random.Random(1234)
    for _ in range(50):
        blob = bytes(rng.randrange(256) for _ in range(rng.randrange(2000)))
        get_parser(label)(blob.decode("utf-8", errors="replace"))


@pytest.mark.parametrize("label", sorted(PARSERS))
def test_empty_log_gives_no_tests(label: str) -> None:
    assert get_parser(label)("").tests == {}


def test_unknown_parser() -> None:
    with pytest.raises(KeyError):
        get_parser("nope")
