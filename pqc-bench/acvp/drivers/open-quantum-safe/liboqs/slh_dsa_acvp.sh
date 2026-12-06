#!/bin/sh
# Rebuild liboqs, compile the helper, run the SLH-DSA ACVP driver.
# Build output goes to stderr: stdout is reserved for the ACVP response.
set -eu

mode=$1
prompt=$2
here=/acvp/drivers/open-quantum-safe/liboqs

cd /repo

# Re-run configure, not just the build: liboqs copies its public headers into
# build/include at configure time, so a patched header is otherwise invisible.
#
# Select the whole SLH-DSA family explicitly. The benchmark image's cache holds
# the recipe's pure-only OQS_MINIMAL_BUILD list, which would silently leave the
# 144 pre-hash identifiers disabled. The family selector enables every SLH-DSA
# parameter set at the gold commit (~4 s) and enables nothing at the base
# commit, where the driver then reports NOT_RUN.
cmake -GNinja -B build -DOQS_MINIMAL_BUILD=SIG_slh_dsa 1>&2
cmake --build build --target oqs oqs-internal 1>&2
gcc -O2 -I build/include "$here/sig_helper.c" \
    build/lib/liboqs.a build/lib/liboqs-internal.a -lcrypto -lm \
    -o /tmp/acvp-helper 1>&2

python3 "$here/slh_dsa_acvp.py" "$mode" "$prompt" /tmp/acvp-helper
