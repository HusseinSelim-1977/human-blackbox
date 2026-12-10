#!/usr/bin/env bash
# Human BlackBox fail-closed operator preflight.
#
# Refuses to claim a Kotlin/Gradle run is possible until the pinned toolchain is
# actually present: JDK 17-21, Gradle 8.7.x, Android SDK platform 34 and a real
# gradle-wrapper.jar. Read-only: no network, no installs, no file writes.
#
# Usage:
#   tools/verify_toolchain.sh [repo-root]
#
# Exit codes (one per failure class):
#   0  toolchain present; prints the pinned unit-test commands
#   2  usage error
#  10  java not found or version unparseable
#  11  java version outside 17-21
#  12  gradle not found (GRADLE_BIN, GRADLE_HOME/bin, PATH)
#  13  gradle found but not 8.7.x / not runnable
#  14  Android SDK unset or platforms/android-34 missing
#  15  gradle/wrapper/gradle-wrapper.jar absent
set -euo pipefail

fail() {
    local code="$1"
    shift
    printf '[FAIL] %s\n' "$*" >&2
    exit "$code"
}
pass() { printf '[PASS] %s\n' "$1"; }

if (($# > 1)); then
    fail 2 "Too many arguments; use: $0 [repo-root]"
fi
case "${1:-}" in
    -h|--help)
        printf 'Usage: %s [repo-root]\n' "$0"
        exit 0
        ;;
esac

script_path="${BASH_SOURCE[0]}"
script_dir="."
if [[ "$script_path" == */* ]]; then
    script_dir="${script_path%/*}"
fi
if [[ -n "${1:-}" ]]; then
    repo_root="$(cd -- "$1" && pwd)"
else
    repo_root="$(cd -- "$script_dir/.." && pwd)"
fi

printf 'Human BlackBox toolchain preflight (fail-closed)\n'

# --- 1. Java 17-21 ----------------------------------------------------------
java_cmd=""
if [[ -n "${JAVA_HOME:-}" && -x "$JAVA_HOME/bin/java" ]]; then
    java_cmd="$JAVA_HOME/bin/java"
elif command -v java >/dev/null 2>&1; then
    java_cmd="$(command -v java)"
fi
[[ -n "$java_cmd" ]] || fail 10 \
    "java not found. Install a local JDK 17 or 21, set JAVA_HOME and put its bin first on PATH."

java_text="$("$java_cmd" -version 2>&1 || true)"
java_major=""
if [[ "$java_text" =~ version\ \"1\.([0-9]+) ]]; then
    java_major="${BASH_REMATCH[1]}"
elif [[ "$java_text" =~ version\ \"?([0-9]+) ]]; then
    java_major="${BASH_REMATCH[1]}"
fi
[[ -n "$java_major" ]] || fail 10 \
    "could not parse the Java version from '$java_cmd -version': $java_text"
if ((java_major < 17 || java_major > 21)); then
    fail 11 \
        "Java $java_major is unsupported ($java_text). Gradle 8.7 / AGP 8.5.2 require JDK 17 or 21; install one, set JAVA_HOME to it and put its bin first on PATH."
fi
pass "Java $java_major ($java_cmd)"

# --- 2. Gradle 8.7.x --------------------------------------------------------
gradle_cmd=""
if [[ -n "${GRADLE_BIN:-}" ]]; then
    if [[ -x "$GRADLE_BIN" ]] || command -v "$GRADLE_BIN" >/dev/null 2>&1; then
        gradle_cmd="$GRADLE_BIN"
    else
        fail 12 "GRADLE_BIN is set but not executable: $GRADLE_BIN"
    fi
elif [[ -n "${GRADLE_HOME:-}" && -x "$GRADLE_HOME/bin/gradle" ]]; then
    gradle_cmd="$GRADLE_HOME/bin/gradle"
elif command -v gradle >/dev/null 2>&1; then
    gradle_cmd="$(command -v gradle)"
fi
[[ -n "$gradle_cmd" ]] || fail 12 \
    "Gradle not found. Install Gradle 8.7 and set GRADLE_BIN, GRADLE_HOME or PATH."

gradle_text="$("$gradle_cmd" --version 2>&1 || true)"
gradle_version=""
if [[ "$gradle_text" =~ Gradle\ ([0-9]+\.[0-9]+(\.[0-9]+)?) ]]; then
    gradle_version="${BASH_REMATCH[1]}"
fi
[[ -n "$gradle_version" ]] || fail 13 \
    "'$gradle_cmd --version' did not report a Gradle version; expected Gradle 8.7.x."
if [[ "$gradle_version" != "8.7" && "$gradle_version" != 8.7.* ]]; then
    fail 13 "Gradle $gradle_version found at $gradle_cmd; this project pins Gradle 8.7.x."
fi
pass "Gradle $gradle_version ($gradle_cmd)"

# --- 3. Android SDK platform 34 --------------------------------------------
sdk_dir="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
[[ -n "$sdk_dir" ]] || fail 14 \
    "ANDROID_HOME / ANDROID_SDK_ROOT is not set. Export ANDROID_HOME=<sdk> with platforms/android-34 installed."
[[ -d "$sdk_dir/platforms/android-34" ]] || fail 14 \
    "Android SDK at $sdk_dir has no platforms/android-34. Install SDK platform 34."
pass "Android SDK platform 34 ($sdk_dir/platforms/android-34)"

# --- 4. gradle-wrapper.jar (never fabricated) ------------------------------
if [[ ! -s "$repo_root/gradle/wrapper/gradle-wrapper.jar" ]]; then
    fail 15 \
        "gradle-wrapper.jar is absent at $repo_root/gradle/wrapper/gradle-wrapper.jar. Generate it from a local Gradle 8.7 install with: gradle wrapper --gradle-version 8.7  (then restore the repository shims; see gradle/wrapper/README.md). Do not fabricate the JAR."
fi
pass "gradle-wrapper.jar present"

# --- 5. Claim the run is possible ------------------------------------------
printf '\n[PASS] toolchain complete; pinned unit-test commands:\n'
printf '  %s\n' "$repo_root/gradlew :core:testDebugUnitTest"
printf '  %s\n' "$repo_root/gradlew :ml-fusion:testDebugUnitTest"
printf '  %s\n' "$repo_root/gradlew :app:testDebugUnitTest"
printf '  %s\n' "$repo_root/gradlew :data:testDebugUnitTest"
printf '  %s\n' "$repo_root/gradlew :testing:testDebugUnitTest"
exit 0
