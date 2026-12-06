# ML-DSA signature generation technical revision 1

NIST's `ML-DSA-sigGen-FIPS204-tr1` sample set at the pinned commit
`975de31eb83d87039ec88934fdc47d8c312b892d` contains 720 cases: 360 with seed
private keys and 360 with expanded private keys. It supplements the original
360-case sigGen set. An enabled ML-DSA instance therefore grades 1,335 cases.
The three families' public sample corpus totals 3,018 cases; enabling all eight
ML-DSA tasks raises the dataset's per-instance total from 9,591 to 15,351.

This branch pins the new files and enables TR1 for all eight ML-DSA tasks. Each
task has a seed adapter, a driver registration, a clarified conformance
requirement, and its own calibration evidence. Correctness tasks, PR patches, PR
grading targets, and base images are unchanged. The original experiment
evidence continues to describe the older scope.

Adapters derive private keys from the supplied seed using the implementation
under evaluation, then sign through its existing declared APIs. They contain
no ML-DSA implementation and never receive expected signatures. A seed-based
case therefore tests the composition of the implementation's key generation
and signing; it does not claim to test a separate native seed-key import API.

Run from this branch:

```sh
python3 pqc-bench/fetch_acvp_vectors.py --all-pqc --commit 975de31eb83d87039ec88934fdc47d8c312b892d
python3 pqc-bench/run_acvp.py --candidate-full-scope --instance-id INSTANCE --image BASE_IMAGE --gold-plus-acvp --output OUTPUT
```

Use `--patch MODEL_PATCH` instead of `--gold-plus-acvp` to grade a candidate.
The harness uses this same candidate-grading entry point and obtains its case
count from the enabled profile. Re-import `instances.jsonl` into the harness
dataset directory before starting fresh model attempts.

Negative calibration (keeps the original expected signatures, flips one bit
in each of the 360 seed inputs):

```sh
python3 pqc-bench/acvp/experiments/tr1_seed_control.py --instance-id INSTANCE --output CONTROL_OUTPUT
```

Success means exactly 360 changed-seed cases fail and all 360 expanded-key
cases still pass. The mutated prompts and their digests are isolated under the
control output; the pinned public corpus is not modified.

## Enabled instances

All eight ML-DSA tasks are enabled on this branch. Each passed 1,335 reference
cases and the 720-case negative control (360 intended failures after changing
seeds, 360 unchanged expanded-key passes). The dataset's per-instance ACVP total
is 15,351.

| Instance | Adapter | Reference result | Evidence |
| --- | --- | ---: | --- |
| `cloudflare__circl-480` | `seed_adapters/circl.py` | 1,335 / 1,335 | [calibration](findings/evidence/cloudflare__circl-480/tr1/) |
| `RustCrypto__signatures-877` | `seed_adapters/rustcrypto.py` | 1,335 / 1,335 | [calibration](findings/evidence/RustCrypto__signatures-877/tr1/) |
| `Xor-el__CryptoLib4Pascal-115` | `seed_adapters/pascal.py` | 1,335 / 1,335 | [calibration](findings/evidence/Xor-el__CryptoLib4Pascal-115/tr1/) |
| `open-quantum-safe__liboqs-1919` | `seed_adapters/liboqs.py` | 1,335 / 1,335 | [calibration](findings/evidence/open-quantum-safe__liboqs-1919/tr1/) |
| `openjdk__jdk-21364` | `seed_adapters/jdk.py` | 1,335 / 1,335 | [calibration](findings/evidence/openjdk__jdk-21364/tr1/) |
| `openssl__openssl-26715-a` | `seed_adapters/openssl.py` | 1,335 / 1,335 | [calibration](findings/evidence/openssl__openssl-26715-a/tr1/) |
| `orion-rs__orion-654` | `seed_adapters/orion.py` | 1,335 / 1,335 | [calibration](findings/evidence/orion-rs__orion-654/tr1/) |
| `vlang__v-26711` | `seed_adapters/vlang.py` | 1,335 / 1,335 | [calibration](findings/evidence/vlang__v-26711/tr1/) |

Shared ACVP tests: 199 passed, 221 subtests. Harness grading/import tests:
25 passed. Each instance also passed 46 focused tests (44 subtests), a fresh
harness import, and a check that the harness obtains a 1,335-case target.
These are reference and adapter validations; no new model inference was run.

In the reports, `full_scope_profile.registered_cases` retains the historical
nine-set baseline used by the frozen evidence. The current score denominator
is `published_total`; the current per-set scope is under `vector_sets`.
The direct registered TR1 entries cover expanded keys; use
`--candidate-full-scope` (as the harness does) to include seed-format cases.

## Harness validation

[Recorded end-to-end validation](tr1-readiness.json). For current setup and
experiment commands, see the [replication guide](../../replication/README.md).
