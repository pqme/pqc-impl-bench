#!/bin/sh
# Rebuild liboqs, compile the shared signature helper, run the ML-DSA ACVP driver.
# Build output goes to stderr: stdout is reserved for the ACVP response.
set -eu

mode=$1
prompt=$2
here=/acvp/drivers/open-quantum-safe/liboqs

cd /repo

# Re-run configure, not just the build: liboqs copies its public headers into
# build/include at configure time, so a patched header is otherwise invisible.
#
# No OQS_MINIMAL_BUILD here, unlike the SLH-DSA driver. The ML-DSA instance's
# recipe configures the default full algorithm set, so the benchmark image's
# build cache already matches a plain re-configure. A family selector would
# also behave differently across the two commits, since the base commit still
# carries the -ipd parameter sets under the same prefix.
cmake -GNinja -B build -DCMAKE_BUILD_TYPE=Release 1>&2
cmake --build build --target oqs oqs-internal 1>&2

# OQS_SIG_sign_with_ctx_str arrives with FIPS 204 ML-DSA itself. Linking it
# unconditionally would sink the whole helper at commits predating it, taking
# key generation down with it even though OQS_SIG_keypair is there — which is
# how the base commit used to report ERROR instead of a keyGen score. Probe the
# built header and drop the two context-string requests when they are absent;
# the driver then reports NOT_RUN for signing and still grades key generation.
caps=""
if ! grep -q "OQS_SIG_sign_with_ctx_str" build/include/oqs/sig.h; then
    caps="-DOQS_HELPER_NO_CTX_STR"
    echo "[driver] context-string signing absent at this commit; keyGen only" 1>&2
fi

gcc -O2 -I build/include $caps "$here/sig_helper.c" \
    build/lib/liboqs.a build/lib/liboqs-internal.a -lcrypto -lm \
    -o /tmp/acvp-sig-helper 1>&2

# ML-DSA.Sign_internal / Verify_internal are not re-exported through OQS_SIG, so
# a second helper links the reference symbols this PR vendors directly. They are
# absent at commits without FIPS 204 ML-DSA, and sig_helper.c is shared with the
# SLH-DSA driver, which is why they live in their own program compiled only here.
# A failed compile is not an error: the driver then answers the public external
# interface alone, and the internal and pre-hash groups stay out of scope.
internal=/tmp/acvp-ml-dsa-internal
if ! gcc -O2 -I build/include "$here/ml_dsa_internal_helper.c" \
        build/lib/liboqs.a build/lib/liboqs-internal.a -lcrypto -lm \
        -o "$internal" 2>&1; then
    echo "[driver] ML-DSA internal entry points absent at this commit" 1>&2
    internal=-
fi 1>&2

python3 "$here/ml_dsa_acvp.py" "$mode" "$prompt" /tmp/acvp-sig-helper "$internal"
