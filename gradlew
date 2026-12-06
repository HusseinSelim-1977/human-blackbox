#!/bin/sh
# Human BlackBox v2 — no-download Gradle wrapper shim.
#
# This script NEVER downloads a Gradle distribution and NEVER invokes
# gradle-wrapper.jar. It only delegates to a Gradle installation that is
# already present on this machine. The expected version is documented in
# gradle/wrapper/gradle-wrapper.properties.
#
# Use GRADLE_BIN=/path/to/gradle/bin/gradle, GRADLE_HOME=/path/to/gradle,
# or a local Gradle on PATH to target a specific installation.
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

resolve_gradle() {
    if [ -n "${GRADLE_BIN:-}" ]; then
        if command -v "$GRADLE_BIN" >/dev/null 2>&1 || [ -x "$GRADLE_BIN" ]; then
            printf '%s\n' "$GRADLE_BIN"
            return 0
        fi
        printf 'ERROR: GRADLE_BIN is set but is not executable: %s\n' "$GRADLE_BIN" >&2
        return 1
    fi

    if [ -n "${GRADLE_HOME:-}" ]; then
        for candidate in "$GRADLE_HOME/bin/gradle" "$GRADLE_HOME/bin/gradle.bat"; do
            if [ -x "$candidate" ]; then
                printf '%s\n' "$candidate"
                return 0
            fi
        done
        printf 'ERROR: GRADLE_HOME is set but no executable found at %s/bin/gradle\n' "$GRADLE_HOME" >&2
        return 1
    fi

    if command -v gradle >/dev/null 2>&1; then
        printf '%s\n' "$(command -v gradle)"
        return 0
    fi

    return 1
}

if gradle_cmd=$(resolve_gradle); then
    exec "$gradle_cmd" "$@"
fi

cat >&2 <<EOF
ERROR: no installed Gradle found; ./gradlew is a no-download shim.
Install Gradle 8.7 (see ${script_dir}/gradle/wrapper/gradle-wrapper.properties),
then re-run with one of:
  - GRADLE_BIN=/absolute/path/to/gradle/bin/gradle
  - GRADLE_HOME=/path/to/gradle (with bin/gradle executable)
  - gradle on PATH
This script will not download a distribution or use a wrapper JAR automatically.
EOF
exit 127
