#!/bin/sh
# Rebuild the JDK with the evaluated patch, compile the helper, and run the
# ML-KEM ACVP adapter.
# Build output goes to stderr; stdout is reserved for the ACVP response.
set -eu

mode=$1
prompt=$2
here=/acvp/drivers/openjdk/jdk

cd /repo

# The image holds one configured build. `make jdk` refreshes its exploded
# image incrementally, which is all the helper needs.
make jdk 1>&2
jdk="build/$(ls build)/jdk"

mkdir -p /tmp/acvp-jdk
"$jdk/bin/javac" -d /tmp/acvp-jdk "$here/MlKemHelper.java" 1>&2

perl "$here/ml_kem_acvp.pl" "$mode" "$prompt" "$jdk/bin/java" -cp /tmp/acvp-jdk MlKemHelper
