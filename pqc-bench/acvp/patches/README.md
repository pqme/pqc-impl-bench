# Reference ACVP modifications

These nine incremental implementation patches extend the original PR interfaces
or fix behavior needed by the conformance task. Six other tasks need no additional
implementation patch. **Never apply these patches to model submissions.**

Reference order is base → test patch → gold → ACVP modification. The full-scope
runner's `--gold-plus-acvp` mode inserts the test patch only where the reviewed
split requires it. Historical experimental results remain separate from candidate scores.

| Instance | Patch | Upstream reference | Reproduction |
| --- | --- | --- | --- |
| `openjdk__jdk-21364` | [external-mu.patch](openjdk__jdk-21364/external-mu.patch) | **none** — and OpenJDK's own ACVP test skips these groups: `if (t.get("externalMu").asBoolean()) continue; // Not supported` in `test/jdk/sun/security/provider/acvp/ML_DSA_Test.java` | [runner](../experiments/openjdk_external_mu.py) |
| `cloudflare__circl-480` | [external-mu.patch](cloudflare__circl-480/external-mu.patch) | [#693](https://github.com/cloudflare/circl/pull/693) / `352600b0a4b2`, merged 2026-08-24 | [runner](../experiments/circl_external_mu.py) |
| `RustCrypto__signatures-877` | [external-mu.patch](RustCrypto__signatures-877/external-mu.patch) | [#1023](https://github.com/RustCrypto/signatures/pull/1023) / `393d4e0c4f88`, merged 2025-09-01 | [runner](../experiments/rustcrypto_external_mu.py) |
| `open-quantum-safe__liboqs-1919` | [external-mu.patch](open-quantum-safe__liboqs-1919/external-mu.patch) | [#2366](https://github.com/open-quantum-safe/liboqs/pull/2366), merged 2026-07-14 — **naming and argument shape only**: its code depends on the mldsa-native rewrite that replaced the implementation under test | [runner](../experiments/liboqs_external_mu.py) |
| `orion-rs__orion-654` | [internal-api.patch](orion-rs__orion-654/internal-api.patch) | **none** — diagnostic byte API authored against the frozen code | [runner](../experiments/orion_dsa_full.py) |
| `cloudflare__circl-470` | [decapsulation-key-check.patch](cloudflare__circl-470/decapsulation-key-check.patch) | [#507](https://github.com/cloudflare/circl/pull/507) / [`62385a8899a8`](https://github.com/cloudflare/circl/commit/62385a8899a8), merged 2024-08-19 — **applied unchanged**; it lands three days after the pull request this instance is | [runner](../experiments/circl_dk_check.py) |
| `orion-rs__orion-431` | [decapsulation-key-bytes.patch](orion-rs__orion-431/decapsulation-key-bytes.patch) | [`Secret<T>::unprotected_as_ref`](https://github.com/orion-rs/orion/blob/master/src/generics/keytype.rs) on `master`, which `DecapsulationKey` is now an alias for — the accessor, not its generic form: the `Secret<T>` machinery does not exist at this commit | [runner](../experiments/orion_dk_bytes.py) |
| `randombit__botan-3893` | [expanded-private-keys.patch](randombit__botan-3893/expanded-private-keys.patch) | [#4817](https://github.com/randombit/botan/pull/4817) / [`3197f51dcd80`](https://github.com/randombit/botan/commit/3197f51dcd80), merged 2025-04-09 — **two context lines adapted** for cosmetic drift, nothing trimmed | [runner](../experiments/botan_expanded_keys.py) |
| `Xor-el__CryptoLib4Pascal-115` | [external-mu.patch](Xor-el__CryptoLib4Pascal-115/external-mu.patch) | **none** — no upstream equivalent exists | [runner](../experiments/pascal_external_mu.py) |

The [coverage records](../findings/coverage.json) describe original exclusions and
point to diagnostic evidence. They predate ML-DSA TR1. Current evaluation uses the
[full-scope grader](../README.md). Supplied-mu patches expose caller-provided
message representatives; key-handling patches enable expanded-key access or
validation; Orion ML-DSA exposes existing internal operations.

Runners, patches, and transformed driver sources are hash-checked against their
recorded evidence. Changes require fresh calibration and reviewed records, not
hash-only updates. Driver-only input preparation belongs in `drivers/` or the
frozen experiment adapters, not in these implementation patches.
