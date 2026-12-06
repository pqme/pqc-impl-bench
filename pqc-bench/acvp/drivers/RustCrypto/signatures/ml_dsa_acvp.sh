#!/bin/sh
# Build the ML-DSA ACVP driver against the patched ml-dsa crate and run it.
# Build output goes to stderr; stdout is reserved for the ACVP response.
set -eu

mode=$1
prompt=$2
here=/acvp/drivers/RustCrypto/signatures
vendor=/acvp/deps/cargo

cd /repo

# The base commit's ml-dsa crate is an empty stub that never names MlDsa65. Match the
# identifier, not a `pub struct` declaration, so parameter sets defined through a macro
# (for example `params!(MlDsa65, ...)`) count as implemented; the driver build then
# decides whether the interface is actually usable.
if ! grep -rqsw 'MlDsa65' ml-dsa/src; then
    printf '{"acvpStatus":"NOT_RUN","reason":"ml-dsa defines no MlDsa65 parameter set; implementation patch was not applied"}\n'
    exit 0
fi

if [ ! -d "$vendor" ]; then
    echo "ACVP driver: vendored crates not found at $vendor; run python3 fetch_acvp_deps.py" >&2
    exit 1
fi

# The image's cargo cache lacks crates the patched ml-dsa depends on, so build
# from the checksummed, read-only vendor directory instead of crates.io.
rm -rf /tmp/acvp-driver
cp -r "$here/driver" /tmp/acvp-driver
cargo build --offline --release --manifest-path /tmp/acvp-driver/Cargo.toml \
    --config 'source.crates-io.replace-with="acvp-vendor"' \
    --config "source.acvp-vendor.directory=\"$vendor\"" 1>&2

/tmp/acvp-driver/target/release/ml-dsa-acvp "$mode" "$prompt"
