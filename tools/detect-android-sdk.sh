#!/usr/bin/env bash
# Human BlackBox v2 — read-only Android SDK detection.
# Checks ANDROID_HOME, ANDROID_SDK_ROOT, sdk.dir in local.properties and
# /opt/android-sdk. This script never writes to the repository.
set -uo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
found=0

check_sdk_path() {
    local label="$1"
    local value="${2-}"

    if [[ -n "$value" && -d "$value" ]]; then
        printf '[PASS] %s=%s (directory exists)\n' "$label" "$value"
        return 0
    fi

    if [[ -n "$value" ]]; then
        printf '[MISSING] %s=%s (not a directory)\n' "$label" "$value"
    else
        printf '[MISSING] %s is not set\n' "$label"
    fi
    return 1
}

if check_sdk_path "ANDROID_HOME" "${ANDROID_HOME:-}"; then
    found=1
fi
if check_sdk_path "ANDROID_SDK_ROOT" "${ANDROID_SDK_ROOT:-}"; then
    found=1
fi
if check_sdk_path "/opt/android-sdk" "/opt/android-sdk"; then
    found=1
fi

# local.properties is machine-local and may be supplied by the operator; read
# sdk.dir without creating or modifying the file.
local_props="$repo_root/local.properties"
if [[ -f "$local_props" ]]; then
    sdk_dir="$(sed -n 's/^[[:space:]]*sdk\.dir[[:space:]]*=[[:space:]]*//p' "$local_props" | tail -n 1)"
    sdk_dir="${sdk_dir%\"}"; sdk_dir="${sdk_dir#\"}"
    sdk_dir="${sdk_dir%\'}"; sdk_dir="${sdk_dir#\'}"
    if [[ -n "$sdk_dir" && -d "$sdk_dir" ]]; then
        printf '[PASS] local.properties sdk.dir=%s (directory exists)\n' "$sdk_dir"
        found=1
    elif [[ -n "$sdk_dir" ]]; then
        printf '[MISSING] local.properties sdk.dir=%s (not a directory)\n' "$sdk_dir"
    else
        printf '[MISSING] local.properties has no sdk.dir (copy local.properties.example and set sdk.dir)\n'
    fi
else
    printf '[MISSING] local.properties not found (copy local.properties.example and set sdk.dir, or export ANDROID_HOME)\n'
fi

if ((found > 0)); then
    printf 'SDK_STATUS=PASS\n'
    printf 'Next: an SDK path is available; ensure local.properties sdk.dir (or ANDROID_HOME) points at it before building.\n'
    exit 0
fi

printf 'SDK_STATUS=MISSING\n'
printf 'Next: install the Android SDK, set ANDROID_HOME / ANDROID_SDK_ROOT to its directory,\n'
printf 'or set sdk.dir in local.properties (copy local.properties.example). No repository files were modified.\n'
exit 1
