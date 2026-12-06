#!/bin/sh
# Rebuild the JDK with the evaluated patch, compile the helper, and run the
# ML-DSA ACVP adapter.
# Build output goes to stderr; stdout is reserved for the ACVP response.
set -eu

mode=$1
prompt=$2
here=/acvp/drivers/openjdk/jdk

cd /repo

# The helper compiles against the ML_DSA implementation class the patch adds.
if [ ! -f src/java.base/share/classes/sun/security/provider/ML_DSA.java ]; then
    printf '{"acvpStatus":"NOT_RUN","reason":"sun.security.provider.ML_DSA is absent; implementation patch was not applied"}\n'
    exit 0
fi

# The image holds one configured build. `make jdk` refreshes its exploded
# image incrementally, which is all the helper needs.
make jdk 1>&2
jdk="build/$(ls build)/jdk"
exports="--add-exports=java.base/sun.security.provider=ALL-UNNAMED"

mkdir -p /tmp/acvp-jdk-mldsa
"$jdk/bin/javac" "$exports" -d /tmp/acvp-jdk-mldsa "$here/MlDsaHelper.java" 1>&2

perl "$here/ml_dsa_acvp.pl" "$mode" "$prompt" \
    "$jdk/bin/java" "$exports" -cp /tmp/acvp-jdk-mldsa MlDsaHelper
