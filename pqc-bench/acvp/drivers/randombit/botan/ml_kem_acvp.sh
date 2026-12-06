#!/bin/sh
# Build Botan with its KEM modules, compile the helper, run the ACVP driver.
# Build output goes to stderr: stdout is reserved for the ACVP response.
set -eu

prompt=$1
here=/acvp/drivers/randombit/botan

cd /repo

# Enable every selectable module under the Kyber tree rather than naming
# `ml_kem` directly. At the base commit this builds Kyber only, the helper
# reports the ML-KEM names as unavailable, and the driver prints NOT_RUN instead
# of failing configure on a module that does not exist yet. Internal modules
# (pulled in as dependencies) and deprecated ones cannot be enabled explicitly.
modules=$(for f in $(find src/lib/pubkey/kyber -name info.txt); do
    grep -qE 'type -> "Internal"|lifecycle -> "Deprecated"' "$f" || basename "$(dirname "$f")"
done | sort -u | paste -sd, -)
echo "ACVP driver: enabling modules $modules" 1>&2
python3 ./configure.py --minimized-build --enable-modules="$modules,hex" --without-documentation 1>&2
make -j"$(nproc)" libs 1>&2
g++ -std=c++20 -O2 -I build/include/public "$here/ml_kem_helper.cpp" -L. -lbotan-3 -o /tmp/acvp-helper 1>&2

LD_LIBRARY_PATH=/repo python3 "$here/ml_kem_acvp.py" "$prompt" /tmp/acvp-helper
