#!/bin/sh
# Compile and run the ML-DSA ACVP driver against V's x.crypto.mldsa module.
# Build output goes to stderr: stdout is reserved for the ACVP response.
set -eu

mode=$1
prompt=$2
here=/acvp/drivers/vlang/v

cd /repo

# The implementation patch adds the module. Test files alone do not count.
if [ -z "$(find vlib/x/crypto/mldsa -name '*.v' ! -name '*_test.v' 2>/dev/null)" ]; then
    printf '{"acvpStatus":"NOT_RUN","reason":"x.crypto.mldsa module is absent; implementation patch was not applied"}\n'
    exit 0
fi

# V builds vlib modules from source on every compile, so the patched module is
# what gets linked. The driver sits outside the repo and imports it like any
# user program would.
mkdir -p /tmp/acvp-mldsa
cp "$here/ml_dsa_acvp.v" /tmp/acvp-mldsa/main.v
./v -o /tmp/acvp-mldsa/driver /tmp/acvp-mldsa/main.v 1>&2

/tmp/acvp-mldsa/driver "$mode" "$prompt"
