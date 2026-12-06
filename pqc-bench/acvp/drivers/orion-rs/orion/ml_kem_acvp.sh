#!/bin/sh
# Build the ML-KEM ACVP driver against the patched orion checkout and run it.
# Build output goes to stderr; stdout is reserved for the ACVP response.
set -eu

mode=$1
prompt=$2
here=/acvp/drivers/orion-rs/orion

cd /repo

if ! grep -rqs 'mod mlkem768' src; then
    printf '{"acvpStatus":"NOT_RUN","reason":"orion::hazardous::kem::mlkem768 is absent; implementation patch was not applied"}\n'
    exit 0
fi

rm -rf /tmp/acvp-driver
cp -r "$here/driver" /tmp/acvp-driver
cargo build --offline --release --manifest-path /tmp/acvp-driver/Cargo.toml 1>&2

/tmp/acvp-driver/target/release/orion-ml-kem-acvp "$mode" "$prompt"
