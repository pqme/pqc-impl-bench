#!/bin/sh
set -eu

mode=$1
prompt=$2

case "$mode" in
    siggen|sigver) ;;
    *)
        printf 'ACVP driver: unsupported mode %s\n' "$mode" >&2
        exit 1
        ;;
esac

partials=""
for package in mldsa44 mldsa65 mldsa87; do
    package_dir="/repo/sign/mldsa/$package"
    if [ ! -d "$package_dir" ] || ! ls "$package_dir"/*.go >/dev/null 2>&1; then
        printf '{"acvpStatus":"NOT_RUN","reason":"ML-DSA package %s is absent; implementation patch was not applied"}\n' "$package"
        exit 0
    fi

    sed "s/mldsaMODE/$package/g" \
        /acvp/drivers/cloudflare/circl/mldsa_acvp_test.go \
        > "$package_dir/acvp_driver_test.go"

    binary="/tmp/acvp-$package"
    partial="/tmp/acvp-$package.json"
    cd /repo
    GOTOOLCHAIN=auto go test -c -o "$binary" "./sign/mldsa/$package" 1>&2
    ACVP_DRIVER_MODE="$mode" ACVP_DRIVER_PROMPT="$prompt" \
        "$binary" -test.run '^TestACVPDriver$' -test.v=false > "$partial"
    partials="$partials $partial"
done

# Each in-package binary can reach one parameter set's test-facing internals.
# Merge their responses only after all three complete successfully.
go run /acvp/drivers/cloudflare/circl/mldsa_merge.go "$prompt" $partials
