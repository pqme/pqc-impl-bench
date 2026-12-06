"""The shell wrappers that install, build and orchestrate a colocated driver."""

from __future__ import annotations

import unittest

from pqc_bench.acvp.drivers import DRIVERS_DIR
class DriverWrapperTests(unittest.TestCase):
    """The shell wrappers that install, build and orchestrate a colocated driver."""

    def test_slhdsa_wrapper_installs_an_existing_colocated_driver(self) -> None:
        wrapper = DRIVERS_DIR / "cloudflare/circl/slhdsa_acvp.sh"
        source = DRIVERS_DIR / "cloudflare/circl/slhdsa_acvp_test.go"
        self.assertTrue(source.is_file())
        self.assertIn(source.name, wrapper.read_text(encoding="utf-8"))

    def test_mldsa_wrapper_installs_and_merges_colocated_drivers(self) -> None:
        wrapper = DRIVERS_DIR / "cloudflare/circl/mldsa_acvp.sh"
        sources = (
            DRIVERS_DIR / "cloudflare/circl/mldsa_acvp_test.go",
            DRIVERS_DIR / "cloudflare/circl/mldsa_merge.go",
        )
        text = wrapper.read_text(encoding="utf-8")
        for source in sources:
            self.assertTrue(source.is_file())
            self.assertIn(source.name, text)

    def test_vlang_mldsa_wrapper_compiles_an_existing_colocated_driver(self) -> None:
        wrapper = DRIVERS_DIR / "vlang/v/ml_dsa_acvp.sh"
        source = DRIVERS_DIR / "vlang/v/ml_dsa_acvp.v"
        self.assertTrue(source.is_file())
        self.assertIn(source.name, wrapper.read_text(encoding="utf-8"))

    def test_botan_wrapper_uses_colocated_helper_and_orchestrator(self) -> None:
        wrapper = (DRIVERS_DIR / "randombit/botan/ml_kem_acvp.sh").read_text(encoding="utf-8")
        for name in ("ml_kem_helper.cpp", "ml_kem_acvp.py"):
            with self.subTest(file=name):
                self.assertTrue((DRIVERS_DIR / "randombit/botan" / name).is_file())
                self.assertIn(name, wrapper)


    def test_rust_wrappers_build_colocated_driver_crates(self) -> None:
        for wrapper_path in (
            "orion-rs/orion/ml_kem_acvp.sh",
            "RustCrypto/signatures/ml_dsa_acvp.sh",
        ):
            wrapper = DRIVERS_DIR / wrapper_path
            with self.subTest(wrapper=wrapper_path):
                self.assertTrue((wrapper.parent / "driver/Cargo.toml").is_file())
                self.assertTrue((wrapper.parent / "driver/src/main.rs").is_file())
                text = wrapper.read_text(encoding="utf-8")
                self.assertIn('"$here/driver"', text)
                self.assertIn("--offline", text)

    def test_rustcrypto_builds_only_from_the_pinned_vendor_directory(self) -> None:
        directory = DRIVERS_DIR / "RustCrypto/signatures"
        self.assertTrue((directory / "driver/Cargo.lock").is_file())
        wrapper = (directory / "ml_dsa_acvp.sh").read_text(encoding="utf-8")
        self.assertIn("source.crates-io.replace-with", wrapper)
        self.assertIn("/acvp/deps/cargo", wrapper)

    def test_new_wrappers_use_colocated_helpers_and_orchestrators(self) -> None:
        cases = {
            "openssl/openssl/pqc_acvp.sh": ("pqc_helper.c", "pqc_acvp.pl"),
            "openjdk/jdk/ml_kem_acvp.sh": ("MlKemHelper.java", "ml_kem_acvp.pl"),
            "openjdk/jdk/ml_dsa_acvp.sh": ("MlDsaHelper.java", "ml_dsa_acvp.pl"),
            "open-quantum-safe/liboqs/ml_dsa_acvp.sh": (
                "sig_helper.c", "ml_dsa_internal_helper.c", "ml_dsa_acvp.py",
            ),
        }
        for wrapper_path, names in cases.items():
            wrapper = DRIVERS_DIR / wrapper_path
            text = wrapper.read_text(encoding="utf-8")
            for name in names:
                with self.subTest(wrapper=wrapper_path, file=name):
                    self.assertTrue((wrapper.parent / name).is_file())
                    self.assertIn(name, text)

    def test_liboqs_internal_helper_is_built_separately_from_the_shared_one(self) -> None:
        # sig_helper.c is shared with the SLH-DSA driver and must keep linking
        # where ML-DSA is absent, so the internal entry points live in their own
        # program whose compile failure is not fatal.
        wrapper = (DRIVERS_DIR / "open-quantum-safe/liboqs/ml_dsa_acvp.sh").read_text(encoding="utf-8")
        helper = (DRIVERS_DIR / "open-quantum-safe/liboqs/ml_dsa_internal_helper.c").read_text(encoding="utf-8")
        shared = (DRIVERS_DIR / "open-quantum-safe/liboqs/sig_helper.c").read_text(encoding="utf-8")
        self.assertIn('internal=-', wrapper)
        for request in ("SIGNINT", "VERIFYINT"):
            with self.subTest(request=request):
                self.assertIn(request, helper)
                self.assertNotIn(request, shared)
        for parameter_set in ("44", "65", "87"):
            with self.subTest(parameter_set=parameter_set):
                for symbol in ("signature_internal", "verify_internal"):
                    self.assertIn(
                        f"pqcrystals_ml_dsa_{parameter_set}_ref_{symbol}", helper
                    )

    def test_liboqs_wrapper_uses_colocated_helper_and_orchestrator(self) -> None:
        wrapper = (DRIVERS_DIR / "open-quantum-safe/liboqs/slh_dsa_acvp.sh").read_text(encoding="utf-8")
        # The image cache holds a pure-only OQS_MINIMAL_BUILD list; without the
        # family selector every pre-hash identifier stays disabled.
        self.assertIn("-DOQS_MINIMAL_BUILD=SIG_slh_dsa", wrapper)
        for name in ("sig_helper.c", "slh_dsa_acvp.py"):
            with self.subTest(file=name):
                self.assertTrue((DRIVERS_DIR / "open-quantum-safe/liboqs" / name).is_file())
                self.assertIn(name, wrapper)
