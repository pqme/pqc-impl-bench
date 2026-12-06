#!/bin/sh
set -eu

mode=$1
prompt=$2
package_dir=/repo/sign/slhdsa

if [ ! -d "$package_dir" ] || ! ls "$package_dir"/*.go >/dev/null 2>&1; then
    printf '{"acvpStatus":"NOT_RUN","reason":"SLH-DSA package is absent; implementation patch was not applied"}\n'
    exit 0
fi

cp /acvp/drivers/cloudflare/circl/slhdsa_acvp_test.go "$package_dir/acvp_driver_test.go"
cd /repo
GOTOOLCHAIN=auto go test -c -o /tmp/acvp-driver ./sign/slhdsa 1>&2
ACVP_DRIVER_MODE="$mode" ACVP_DRIVER_PROMPT="$prompt" \
    /tmp/acvp-driver -test.run '^TestACVPDriver$' -test.v=false
