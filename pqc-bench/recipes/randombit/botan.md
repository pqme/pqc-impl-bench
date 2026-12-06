# randombit/botan

A large C++ crypto library built with a custom `configure.py` module system plus
make. Tests live in `src/tests/*.cpp`, compiled into a single `botan-test`
binary; each registers under a group name (`BOTAN_REGISTER_TEST(...)`)
and `./botan-test <group>` runs just that group.

`language = "generic"` because Botan keeps tests under `src/tests/`, separate
from the library sources under `src/lib/`, so the dataset's file-level split is
already correct.

## Build

`build_commands` is empty on purpose. Each phase applies its own patches, so
configure and build have to run inside `test_command` — a build baked into the
image would predate the patch.

`LD_LIBRARY_PATH=.` lets `botan-test` find the freshly built `libbotan-3.so`.

## randombit__botan-3893

Adds ML-KEM-512/768/1024 as a separate FIPS 203 implementation while retaining
the pre-standard Kyber modules. The frozen gate builds only the new ML-KEM
module, then runs its ordinary KAT plus the ACVP key-generation and encapsulation
projections. At R1/R2 configure cannot select the absent module; at R3 the
implementation and all three vector files are present and pass.

**`aes` is not decoration.** The seed-based compact KAT (`ml_kem_kat`) expands
each vector's Seed through CTR_DRBG_AES256 (`src/tests/test_pubkey_pqc.h`), so
without the `aes` module that group registers but runs nothing — it printed a
bare header while the run still exited 0. The ACVP groups are unaffected because
they supply their inputs directly instead of deriving them from a seed. With
`aes` enabled all three groups report 225 vector records / 1950 assertion checks,
up from 150 / 825.

**Why `parser = "botan"`.** `botan-test` names each result ("PQC ACVP
KAT for ML-KEM KeyGen with parameters ML-KEM-512 ran 200 tests … all ok"), so the
per-test `botan` parser resolves this instance to nine group-qualified ids instead
of one synthetic `functional_test`: three parameter sets each for the compact KAT,
ACVP KeyGen and ACVP Encap. Note that botan's "ran N tests" counts assertion
checks, not vector records. The repository default and selected instance both use this parser.
