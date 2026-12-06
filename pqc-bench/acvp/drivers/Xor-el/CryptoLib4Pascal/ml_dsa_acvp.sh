#!/bin/sh
# Build the ML-DSA ACVP driver against the patched CryptoLib4Pascal checkout and
# run it. Build output goes to stderr; stdout is reserved for the ACVP response.
set -eu

mode=$1
prompt=$2
here=/acvp/drivers/Xor-el/CryptoLib4Pascal

cd /repo
rm -rf /tmp/acvp-dsa-driver
cp -r "$here/dsa_driver" /tmp/acvp-dsa-driver
mkdir -p /tmp/acvp-dsa-driver/units
log=/tmp/acvp-dsa-driver/build.log

# Free Pascal resolves units from search paths, not a manifest, so every source
# directory of the library and its two pinned dependencies is offered. Unit
# output is redirected out of /repo so compiling the driver cannot leave .ppu
# files in the tree under test.
units=""
for dir in $(find /repo/CryptoLib/src /deps/hashlib/HashLib/src \
                  /deps/simplebase/SimpleBaseLib/src -type d 2>/dev/null); do
    units="$units -Fu$dir -Fi$dir"
done

# Only the compiler's missing-unit diagnostic for an ML-DSA unit means NOT_RUN;
# any other build failure stays a harness error rather than silently skipping
# the run. The pattern covers the whole ClpMlDsa*/ClpIMlDsa* family instead of
# one unit name, because which one is reported first depends on the order of
# this driver's own uses clause rather than on anything about the commit.
if fpc -Mdelphi -O2 -FE/tmp/acvp-dsa-driver -FU/tmp/acvp-dsa-driver/units \
       $units /tmp/acvp-dsa-driver/mldsa_acvp.lpr >"$log" 2>&1; then
    cat "$log" >&2
else
    build_status=$?
    cat "$log" >&2
    missing=$(grep -oE "Can.t find unit Clp[A-Za-z]*MlDsa[A-Za-z]*" "$log" \
              | head -1 | sed 's/.*unit //')
    if [ -n "$missing" ]; then
        printf '{"acvpStatus":"NOT_RUN","reason":"%s is absent; this commit has no ML-DSA units"}\n' "$missing"
        exit 0
    fi
    exit "$build_status"
fi

/tmp/acvp-dsa-driver/mldsa_acvp "$mode" "$prompt"
