#!/bin/sh
# Rebuild libcrypto with the evaluated patch, compile the helper, and run the
# ML-KEM / ML-DSA ACVP adapter.
# Build output goes to stderr; stdout is reserved for the ACVP response.
set -eu

mode=$1
prompt=$2
here=/acvp/drivers/openssl/openssl

cd /repo

# Same configuration as the benchmark recipe. Only libcrypto is needed.
./Configure no-shared no-docs 1>&2
make -j"$(nproc)" build_libs 1>&2
gcc -O2 -I include "$here/pqc_helper.c" libcrypto.a -ldl -pthread \
    -o /tmp/acvp-pqc-helper 1>&2

perl "$here/pqc_acvp.pl" "$mode" "$prompt" /tmp/acvp-pqc-helper
