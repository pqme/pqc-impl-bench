#!/bin/sh
# Build the ML-DSA ACVP driver against the patched orion checkout and run it.
# Build output goes to stderr; stdout is reserved for the ACVP response.
set -eu

mode=$1
prompt=$2
here=/acvp/drivers/orion-rs/orion

cd /repo
rm -rf /tmp/acvp-dsa-driver
cp -r "$here/dsa_driver" /tmp/acvp-dsa-driver
manifest=/tmp/acvp-dsa-driver/Cargo.toml
probe_log=/tmp/acvp-dsa-driver/interface-probe.log

# Compile a public import, allowing whitespace, re-exports and other layouts.
# Only the compiler's missing-DSA diagnostic means NOT_RUN; unrelated build
# failures must remain harness errors rather than silently skipping the run.
if cargo check --offline --release --manifest-path "$manifest" --bin interface_probe >"$probe_log" 2>&1; then
    cat "$probe_log" >&2
else
    probe_status=$?
    cat "$probe_log" >&2
    if grep -Fq 'error[E0432]: unresolved import `orion::hazardous::dsa`' "$probe_log"; then
        printf '{"acvpStatus":"NOT_RUN","reason":"orion::hazardous::dsa is absent from the public API"}\n'
        exit 0
    fi
    exit "$probe_status"
fi

cargo build --offline --release --manifest-path "$manifest" --bin orion-ml-dsa-acvp 1>&2
/tmp/acvp-dsa-driver/target/release/orion-ml-dsa-acvp "$mode" "$prompt"
