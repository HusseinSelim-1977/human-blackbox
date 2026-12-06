#!/usr/bin/env bash
# Human BlackBox v2 repeatable local build check.
#
# Usage:
#   tools/check_v2_build.sh           # read-only preflight: syntax, properties, toolchain
#   tools/check_v2_build.sh --build   # also run Gradle tasks (requires toolchain)
#
# Preflight never downloads Gradle, never writes to the repository and never
# claims that a build succeeded when the SDK or Gradle is missing.
set -uo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "$script_dir/.." && pwd)"
cd "$repo_root"

run_build=0
case "${1:-}" in
    "")
        ;;
    --build)
        run_build=1
        ;;
    -h|--help)
        printf 'Usage: %s [--build]\n' "$0"
        exit 0
        ;;
    *)
        printf '[BLOCKED] Unknown option: %s (use --build or --help)\n' "$1" >&2
        exit 2
        ;;
esac
if (($# > 1)); then
    printf '[BLOCKED] Too many arguments; use: %s [--build]\n' "$0" >&2
    exit 2
fi

blockers=()
pass() { printf '[PASS] %s\n' "$1"; }
info() { printf '[INFO] %s\n' "$1"; }
missing() { printf '[MISSING] %s\n' "$1"; blockers+=("$1"); }
# Advisory gaps: actionable [MISSING] output, but not blockers for the shims.
optional_missing() { printf '[MISSING] %s\n' "$1"; }
blocked() { printf '[BLOCKED] %s\n' "$1"; }

printf 'Human BlackBox v2 build check (preflight)\n'

# --- Shell syntax -----------------------------------------------------------
if [[ -f gradlew ]] && sh -n gradlew >/dev/null 2>&1; then
    pass "sh -n gradlew"
else
    missing "sh -n gradlew failed or gradlew is absent"
fi

shopt -s nullglob
shell_scripts=(tools/*.sh)
shopt -u nullglob
if ((${#shell_scripts[@]} > 0)) && bash -n "${shell_scripts[@]}" >/dev/null 2>&1; then
    pass "bash -n tools/*.sh (${#shell_scripts[@]} scripts)"
else
    missing "bash -n tools/*.sh failed or no scripts found"
fi

# --- Properties / line sanity ----------------------------------------------
if command -v python3 >/dev/null 2>&1; then
    if python3 - gradle/wrapper/gradle-wrapper.properties gradle.properties local.properties.example <<'PY'
import sys
from pathlib import Path


def read_properties(path):
    values = {}
    for number, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"{path}:{number}: expected key=value")
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"{path}:{number}: empty property key")
        if key in values:
            raise ValueError(f"{path}:{number}: duplicate key {key}")
        values[key] = value.strip()
    return values


wrapper_path, gradle_props_path, example_path = sys.argv[1], sys.argv[2], sys.argv[3]
wrapper = read_properties(wrapper_path)
gradle_props = read_properties(gradle_props_path)
example = read_properties(example_path)

for key in ("distributionBase", "distributionPath", "distributionUrl",
            "zipStoreBase", "zipStorePath"):
    if not wrapper.get(key):
        raise ValueError(f"{wrapper_path}: missing {key}")

url = wrapper["distributionUrl"]
if not (url.startswith(r"https\://services.gradle.org/distributions/gradle-")
        and url.endswith("-bin.zip")):
    raise ValueError(
        f"{wrapper_path}: distributionUrl must use a stable services.gradle.org Gradle bin ZIP"
    )
if "distributionSha256Sum" in wrapper and not wrapper["distributionSha256Sum"]:
    raise ValueError(f"{wrapper_path}: empty distributionSha256Sum")

if not gradle_props:
    raise ValueError(f"{gradle_props_path}: no properties found")
if not example.get("sdk.dir"):
    raise ValueError(f"{example_path}: missing sdk.dir template")
PY
    then
        pass "properties syntax and wrapper URL sanity"
    else
        missing "properties syntax or wrapper URL sanity check failed"
    fi
else
    missing "python3 not found; cannot validate properties files"
fi

# --- Root/module consistency ------------------------------------------------
if command -v python3 >/dev/null 2>&1; then
    if module_check="$(python3 - settings.gradle.kts build.gradle.kts <<'PY'
import re
import sys
from pathlib import Path

settings_path, root_build_path = sys.argv[1], sys.argv[2]
settings = Path(settings_path).read_text(encoding="utf-8")
match = re.search(r"\binclude\s*\((.*?)\)", settings, re.S)
if not match:
    raise SystemExit(f"{settings_path}: no include(...) block found")
modules = re.findall(r'"[:]([A-Za-z0-9_-]+)"', match.group(1))
if not modules:
    raise SystemExit(f"{settings_path}: include(...) lists no modules")
root_build = Path(root_build_path).read_text(encoding="utf-8")
declared = re.search(r'println\("Human BlackBox v2 modules: ([^"]+)"\)', root_build)
if not declared:
    raise SystemExit(f"{root_build_path}: printModules task missing")
listed = declared.group(1).split()
for name in modules:
    if not Path(name, "build.gradle.kts").is_file():
        raise SystemExit(f"missing build.gradle.kts for included module :{name}")
    if name not in listed:
        raise SystemExit(f"{root_build_path}: printModules omits :{name}")
for name in listed:
    if name not in modules:
        raise SystemExit(f"{root_build_path}: printModules lists unknown module :{name}")
print(f"{len(modules)} modules")
PY
   2>&1)"; then
        pass "root Gradle files consistent with included modules ($module_check)"
    else
        missing "root/module consistency check failed: $module_check"
    fi
else
    missing "python3 not found; cannot validate root/module consistency"
fi

# --- Wrapper presence -------------------------------------------------------
for required in gradlew gradlew.bat gradle/wrapper/gradle-wrapper.properties \
                gradle/wrapper/README.md local.properties.example; do
    if [[ -f "$required" ]]; then
        pass "present: $required"
    else
        missing "missing file: $required"
    fi
done

if [[ -s gradle/wrapper/gradle-wrapper.jar ]]; then
    pass "gradle-wrapper.jar present; shims still delegate and never download"
else
    optional_missing "gradle-wrapper.jar absent (by design; not used by the no-download shims). If a stock wrapper is needed, generate it from a local Gradle 8.7 install with 'gradle wrapper --gradle-version 8.7 --distribution-type bin' and restore the shims; see gradle/wrapper/README.md"
fi

# --- Android SDK ------------------------------------------------------------
sdk_ok=0
if bash tools/detect-android-sdk.sh; then
    sdk_ok=1
else
    missing "Android SDK not found (ANDROID_HOME, ANDROID_SDK_ROOT, local.properties sdk.dir, /opt/android-sdk). Install an SDK, export ANDROID_HOME=<sdk>, or copy local.properties.example to local.properties with sdk.dir=<sdk>"
fi

# --- Gradle -----------------------------------------------------------------
gradle_source=""
if [[ -n "${GRADLE_BIN:-}" ]]; then
    if [[ -x "$GRADLE_BIN" ]] || command -v "$GRADLE_BIN" >/dev/null 2>&1; then
        gradle_source="$GRADLE_BIN"
    else
        missing "GRADLE_BIN is set but not executable: $GRADLE_BIN"
    fi
fi
if [[ -z "$gradle_source" && -n "${GRADLE_HOME:-}" ]]; then
    for candidate in "$GRADLE_HOME/bin/gradle" "$GRADLE_HOME/bin/gradle.bat"; do
        if [[ -x "$candidate" ]]; then
            gradle_source="$candidate"
            break
        fi
    done
    if [[ -z "$gradle_source" ]]; then
        missing "GRADLE_HOME is set but $GRADLE_HOME/bin/gradle is not executable; install a local Gradle 8.7 there or set GRADLE_BIN / PATH"
    fi
fi
if [[ -z "$gradle_source" ]] && command -v gradle >/dev/null 2>&1; then
    gradle_source="$(command -v gradle)"
fi

if [[ -n "$gradle_source" ]]; then
    pass "Gradle available: $gradle_source"
    if version_output="$(GRADLE_BIN="$gradle_source" ./gradlew --version 2>&1)"; then
        gradle_version="$(printf '%s\n' "$version_output" | sed -n 's/.*Gradle \([0-9][0-9.]*\).*/\1/p' | head -n 1)"
        if [[ "$gradle_version" == "8.7" ]]; then
            pass "Gradle 8.7 runtime verified (./gradlew --version)"
        elif [[ -n "$gradle_version" ]]; then
            missing "Gradle $gradle_version found at $gradle_source; this project targets Gradle 8.7 — point GRADLE_BIN / GRADLE_HOME / PATH at a local Gradle 8.7"
        else
            missing "could not parse a Gradle version from ./gradlew --version output; expected Gradle 8.7 at $gradle_source"
        fi
    else
        missing "./gradlew --version failed with GRADLE_BIN=$gradle_source (expected Gradle 8.7)"
    fi
else
    missing "Gradle not found (install Gradle 8.7 or set GRADLE_BIN / GRADLE_HOME / PATH)"
fi

# --- Java toolchain ---------------------------------------------------------
java_cmd=""
if [[ -n "${JAVA_HOME:-}" && -x "$JAVA_HOME/bin/java" ]]; then
    java_cmd="$JAVA_HOME/bin/java"
    pass "JAVA_HOME executable: $java_cmd"
elif [[ -n "${JAVA_HOME:-}" ]]; then
    missing "JAVA_HOME is set but $JAVA_HOME/bin/java is not executable; point it at a local JDK 17 or 21"
elif command -v java >/dev/null 2>&1; then
    java_cmd="$(command -v java)"
    info "JAVA_HOME not set; checking java from PATH: $java_cmd"
else
    missing "java not found; install a local JDK 17 or 21 and set JAVA_HOME"
fi

if [[ -n "$java_cmd" ]]; then
    java_version_text="$("$java_cmd" -version 2>&1 | sed -n '1p')"
    java_major=""
    if [[ "$java_version_text" =~ version[[:space:]]+\"1\.([0-9]+) ]]; then
        java_major="${BASH_REMATCH[1]}"
    elif [[ "$java_version_text" =~ version[[:space:]]+\"?([0-9]+) ]]; then
        java_major="${BASH_REMATCH[1]}"
    fi
    if [[ -z "$java_major" ]]; then
        missing "could not parse Java version from: $java_version_text; install a local JDK 17 or 21 and set JAVA_HOME"
    elif (( java_major >= 17 && java_major <= 21 )); then
        pass "Java ${java_major} compatible with Gradle 8.7 / AGP 8.5.2 / Kotlin 2.0.20 ($java_version_text)"
    else
        missing "Java ${java_major} unsupported ($java_version_text); Gradle 8.7 / AGP 8.5.2 / Kotlin 2.0.20 need JDK 17-21. Install a local JDK 17 or 21, set JAVA_HOME and put its bin first on PATH"
    fi
fi

# --- Kotlin compiler (standalone; Gradle plugin supplies its own) -----------
kotlin_cmd=""
if [[ -n "${KOTLIN_HOME:-}" && -x "$KOTLIN_HOME/bin/kotlinc" ]]; then
    kotlin_cmd="$KOTLIN_HOME/bin/kotlinc"
elif [[ -n "${KOTLIN_HOME:-}" ]]; then
    optional_missing "KOTLIN_HOME is set but $KOTLIN_HOME/bin/kotlinc is not executable; point it at a local Kotlin 2.0.20 distribution or add kotlinc to PATH"
elif command -v kotlinc >/dev/null 2>&1; then
    kotlin_cmd="$(command -v kotlinc)"
fi

if [[ -n "$kotlin_cmd" ]]; then
    kotlin_version_text="$("$kotlin_cmd" -version 2>&1 | sed -n '1p')"
    kotlin_version="$(printf '%s\n' "$kotlin_version_text" | sed -n 's/.*Kotlin version \([0-9][0-9.]*\).*/\1/p' | head -n 1)"
    if [[ -n "$kotlin_version" && "$kotlin_version" != "2.0.20" ]]; then
        optional_missing "kotlinc $kotlin_version found; this project pins Kotlin 2.0.20 ($kotlin_version_text) — use a local Kotlin 2.0.20 distribution or rely on the Gradle plugin"
    else
        pass "Kotlin compiler available: $kotlin_cmd ($kotlin_version_text)"
    fi
else
    optional_missing "kotlinc not found; Gradle's Kotlin plugin supplies the compiler for module builds, but direct checks need a local Kotlin 2.0.20 distribution: add kotlinc to PATH or set KOTLIN_HOME"
fi

# --- Python source syntax (compile only; never imports or writes bytecode) --
if command -v python3 >/dev/null 2>&1; then
    mapfile -d '' py_files < <(find . -type f -name '*.py' \
        -not -path './.git/*' \
        -not -path './backup/*' \
        -not -path './.venv/*' \
        -not -path './modules/models/*' \
        -not -path '*/__pycache__/*' -print0)
    if python3 - "${py_files[@]}" <<'PY'
import sys
from pathlib import Path

for name in sys.argv[1:]:
    try:
        compile(Path(name).read_bytes(), name, "exec")
    except Exception as exc:
        print(f"python syntax error in {name}: {exc}", file=sys.stderr)
        sys.exit(1)
PY
    then
        pass "Python syntax check (${#py_files[@]} files)"
    else
        missing "Python syntax check failed"
    fi
fi

# --- Verdict ----------------------------------------------------------------
if ((${#blockers[@]} > 0)); then
    printf '\n'
    blocked "v2 build check did not pass: ${#blockers[@]} blocking prerequisite(s) missing/failed"
    for item in "${blockers[@]}"; do
        printf '  - %s\n' "$item"
    done
    printf 'Next: install a local JDK 17 or 21 (set JAVA_HOME), Gradle 8.7 and an Android SDK;\n'
    printf 'set GRADLE_BIN / GRADLE_HOME / ANDROID_HOME (or copy local.properties.example to\n'
    printf 'local.properties with sdk.dir), then rerun. [MISSING] wrapper JAR / kotlinc are advisory.\n'
    exit 1
fi

if ((run_build)); then
    info "toolchain present; running Gradle tasks through the no-download shim"
    if ./gradlew printModules assemble test lint; then
        pass "Gradle tasks completed"
    else
        blocked "Gradle tasks failed"
        exit 1
    fi
else
    pass "preflight checks passed; no Gradle build tasks executed (use --build to run them)"
fi
