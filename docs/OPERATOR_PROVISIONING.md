# Operator provisioning — real v2 build and device benchmark runbook

**Status: blocked in this checkout; instructions only.** No Android SDK, SDK
platform 34 installation, installed Gradle 8.7 distribution, wrapper JAR, TFLite
asset, target device, instrumented benchmark runner or measurement exists here.
`java -version` here reports OpenJDK 27.0.1.1; the pinned toolchain (Android
Gradle Plugin 8.5.2, Gradle 8.7, Kotlin 2.0.20) supports JDK 17 and 21 only, so
the build and `tools/check_v2_build.sh` are blocked until an operator supplies
a local JDK 17 (preferred) or 21. Nothing below has been executed in this
checkout; nothing is downloaded; all v2 metrics remain **TBD / unmeasured**.
Firebase setup, any Firebase database (Firestore or Realtime Database),
dataset provisioning and any Firebase-hosted dataset are explicitly out of
scope and are not described here.

> **Assistive tool only — not authoritative emergency detection.** **No automatic
> emergency calls are implemented or authorized.** Any future calling/PSAP
> integration requires explicit configuration, user confirmation and legal
> review before use.

## 1. Blocked here vs supplied by an operator

| Input | State in this checkout | Operator action that unblocks it |
|---|---|---|
| Android SDK with platform 34, build-tools and `platform-tools` (`adb`) | absent | Install locally, set `ANDROID_HOME` / `ANDROID_SDK_ROOT`, write machine-local `local.properties` |
| JDK 17 (or 21) build JVM | absent; Java 27.0.1.1 on `PATH` is outside the supported range and blocks preflight/build | Install a local JDK 17 or 21, set `JAVA_HOME` and put its `bin` first on `PATH` |
| Installed Gradle 8.7 (or operator-supplied wrapper JAR) | absent; only no-download shims and wrapper metadata | Install Gradle locally, set `GRADLE_BIN` (or `GRADLE_HOME` on Windows), optionally generate JAR from that installation |
| Six bundled TFLite assets with license and provenance | absent; `:localruntime` uses deterministic heuristics | Copy licensed artifacts into `app/src/main/assets/models/`, record checksums/contracts |
| Target physical device and consented sensor access | absent | Supply a device with USB debugging authorized and operator-approved camera/mic/IMU permissions |
| Instrumented benchmark source and measured samples | `:testing` has harness helpers but no `androidTest` source or result | Author/run an on-device benchmark in the operator environment; retain raw logs |
| Firebase configuration or dataset | out of scope | Not covered by this runbook; no steps or placeholders are added here |

Offline checks available now are `python3 scripts/python/validate_repo.py`,
`python3 scripts/python/check_local_models.py`,
`bash tools/detect-android-sdk.sh` and `bash tools/check_v2_build.sh` (without
`--build`). They inspect files and environment only; they never compile, run an
app, invoke a model or measure a device.

## 2. Android SDK, environment variables and `local.properties`

The operator installs the toolchain outside this repository. Required SDK
pieces: `platforms/android-34` (the modules set `compileSdk = 34` and `:app`
sets `targetSdk = 34`), build-tools compatible with Android Gradle Plugin
8.5.2 and `platform-tools` for `adb`. The app's `minSdk` is 29.

### JDK 17 / JDK 21 versus the Java 27 blocker

The build pins AGP 8.5.2, Gradle 8.7 and Kotlin 2.0.20, and every module uses
Java 17 source/target compatibility with Kotlin `jvmTarget = "17"`. Gradle 8.7
and AGP 8.5.2 support JDK 17 and 21; `tools/check_v2_build.sh` accepts Java
major 17–21 and reports anything else as `[MISSING]`. This checkout's
`java -version` is OpenJDK 27.0.1.1, so no Gradle task can run here: install a
local JDK 17 (preferred, matching the source/target level) or 21 as the build
JVM, point `JAVA_HOME` at it and put its `bin` first on `PATH`. Do not set
`JAVA_HOME` to a JRE or to the unsupported JDK 27. Verify before any build:

```bash
java -version                 # must print 17.x or 21.x, not 27.x
"$JAVA_HOME/bin/java" -version
```

POSIX shell:

```bash
export ANDROID_HOME=/absolute/path/to/Android/Sdk
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export JAVA_HOME=/absolute/path/to/jdk-17
```

PowerShell:

```powershell
$env:ANDROID_HOME = "C:\path\to\Android\Sdk"
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
$env:JAVA_HOME = "C:\path\to\jdk-17"
```

`tools/detect-android-sdk.sh` accepts either `ANDROID_HOME` or
`ANDROID_SDK_ROOT` when the value is an existing directory; it also checks
machine-local `local.properties` (`sdk.dir`) and `/opt/android-sdk`. Set the
variables or local file to the same installed SDK and use absolute paths. The
checked-in `gradle.properties` intentionally contains no SDK path or signing
secrets; keep keystore paths, aliases and passwords in machine-local Gradle
configuration and never commit them.

From the repository root, create the machine-local SDK pointer (the template
stays unchanged):

```bash
cp local.properties.example local.properties
# edit local.properties so it contains, for example:
# sdk.dir=/absolute/path/to/Android/Sdk
```

Windows form: `sdk.dir=C\:\\Users\\<user>\\AppData\\Local\\Android\\Sdk`.
`local.properties` is machine-local and must not be committed.

## 3. Gradle 8.7 and wrapper JAR without a download

`gradle/wrapper/gradle-wrapper.properties` records Gradle 8.7
(`gradle-8.7-bin.zip`). The checked-in `gradlew` / `gradlew.bat` are
**no-download shims**: they delegate to an installed Gradle and ignore any
wrapper JAR. Details are in
[`../gradle/wrapper/README.md`](../gradle/wrapper/README.md).

No-download path (preferred):

```bash
export GRADLE_BIN=/absolute/path/to/gradle-8.7/bin/gradle
# Windows shim also accepts:
# export GRADLE_HOME=/absolute/path/to/gradle-8.7
sh gradlew --version
sh gradlew tasks
```

`GRADLE_BIN` must be an executable file or resolvable on `PATH`. On Windows,
`gradlew.bat` tries `GRADLE_BIN`, then `%GRADLE_HOME%\bin\gradle.bat`, then
`gradle.bat` / `gradle.cmd` on `PATH`. `sh gradlew ...` works when the shim's
executable bit is absent; plain `gradle ...` is the direct fallback.

Wrapper JAR generation using a locally installed Gradle 8.7 (generation itself
does not fetch anything when that installation is already present):

```bash
gradle --version                              # confirm 8.7 locally
gradle wrapper --gradle-version 8.7 --distribution-type bin
```

This writes `gradle/wrapper/gradle-wrapper.jar` and stock `gradlew`,
`gradlew.bat` and wrapper properties from the local installation. Review the
generated files before committing them. The stock scripts honour the
`distributionUrl` pointing at `services.gradle.org` and can fetch a distribution
on first use; to preserve the no-download behaviour, keep the shipped shims and
continue invoking installed Gradle via `GRADLE_BIN`. The shipped shims do not
need the JAR. Do not fabricate a stub JAR.

## 4. Six TFLite assets, license and provenance

The loader in `:localruntime` uses these exact bundled asset paths:

```text
models/audio.tflite
models/motion.tflite
models/vision_detector.tflite
models/vision_pose.tflite
models/vision_temporal.tflite
models/fusion.tflite
```

For the Android runtime, place them at
`app/src/main/assets/models/<filename>` (the loader resolves `models/...`
against `context.assets`). The offline checker defaults to the repository root;
point it at the asset tree:

```bash
python3 scripts/python/check_local_models.py --asset-base app/src/main/assets
python3 scripts/python/check_local_models.py --asset-base app/src/main/assets --require-all
```

`PRESENT` means only that a file exists: no checksum, tensor contract,
interpreter or inference is verified. `MISSING` selects the deterministic
heuristic fallback; it is not a failed benchmark and not an accuracy or
reliability claim. `--require-all` is an operator asset gate, not a benchmark
gate. See [`FRONTEND_RUNTIME.md`](./FRONTEND_RUNTIME.md) for fallback states.

For each artifact the operator must attach, in an operator-maintained record
(no tool in this repository consumes it): source and license text/URL plus
redistribution restrictions, conversion command and tool versions, SHA-256
checksum, expected input/output shape and dtype, and the class map. Reconcile
those contracts with [`MODEL_CARDS.md`](./MODEL_CARDS.md), including the
documented fusion shape mismatch, before any inference or evaluation. Keep
credentials and Firebase configuration out of this record; no dataset or model
is downloaded or trained here.

## 5. Real build, once the toolchain exists

1. Confirm `java -version` reports JDK 17 or 21, not Java 27; confirm
   `bash tools/detect-android-sdk.sh` reports a SDK path and
   `bash tools/check_v2_build.sh` passes its read-only preflight (no tasks run).
   The preflight reports the Java version as a blocking prerequisite and also
   checks the wrapper shims, properties, SDK and Python syntax.
2. From the repository root with `JAVA_HOME`, `ANDROID_HOME`,
   `ANDROID_SDK_ROOT`, `GRADLE_BIN` and `local.properties` in place (plugin
   versions to verify in `settings.gradle.kts`: AGP 8.5.2, Kotlin 2.0.20,
   Gradle 8.7):

   ```bash
   sh gradlew --version
   sh gradlew printModules assemble test lint
   ```

   `bash tools/check_v2_build.sh --build` performs the same preflight and then
   runs `./gradlew printModules assemble test lint`; use it only with a working
   toolchain. If dependencies are not already cached, resolution happens in the
   operator's environment according to `settings.gradle.kts`; the offline
   scripts here fetch nothing.
3. Record command, date, git commit, JDK/Gradle versions, SDK path/version and
   per-task outcome. A successful run in that environment establishes only that
   those tasks passed there; it is not inference, a device result or a safety
   claim. No build has succeeded in this checkout.

## 6. Real device benchmark, once build, assets and hardware exist

Prerequisites: step 5 passes on a supported JDK; all six assets are present and
their contracts verified (or the run is explicitly labelled a heuristic-only
fallback run); a physical device with API level at least 29 and USB debugging
authorization is connected; the operator has recorded consent and permissions
for camera, microphone and IMU in the test environment; device model, OS,
build ID and thermal/power conditions are recorded. No Firebase configuration
or Firebase database setup is needed for the local-only path. No raw audio,
video or IMU data is uploaded by this protocol; evidence upload remains a
separate, consent-gated capability with no verified configuration here.

`:testing` currently contains `BenchmarkHarness` and `BenchmarkHelpers` but no
`androidTest` source, no benchmark runner and no result. An operator must add an
instrumented test/runner (or supply an equivalent on-device runner) before a
device measurement is possible; verify available tasks with
`sh gradlew :testing:tasks --all` after the toolchain is supplied.

1. Record the environment:

   ```bash
   adb devices -l
   adb shell getprop ro.product.model
   adb shell getprop ro.build.version.release
   adb shell getprop ro.build.version.sdk
   ```

2. Install and launch on the single authorized device:

   ```bash
   sh gradlew :app:installDebug
   ```

3. Run the operator-supplied instrumented benchmark, for example
   `sh gradlew :testing:connectedDebugAndroidTest` once such a source exists, or
   the operator's `adb shell am instrument ...` invocation. Feed real tensors to
   the harness (not the synthetic council demo), keep warmups and samples
   separate for each head and for fusion, and export raw per-run samples to a
   generated directory.
4. Exercise the local safety flow separately: consent grants and revocation,
   visible recording indicator, 15-second countdown cancellation, offline
   local alert and manual SOS. Do not configure or authorize any outgoing
   emergency call.
5. Summarise only those exported samples against an operator-approved budget:

   ```bash
   python3 scripts/python/benchmark.py \
     --input <operator-measured CSV or JSON> \
     --threshold-ms <operator-approved budget> \
     --criterion p95 \
     --source-label "device/OS/build/run recorded by operator" \
     --format json
   ```

   Its PASS/FAIL describes only the supplied samples; it is not an app or
   device verdict on its own. Use [`EVALUATION_PLAN.md`](./EVALUATION_PLAN.md)
   for the full metric protocol.
6. Attach command, date, git commit, device/OS/build, sample and warmup counts,
   model checksums, provenance record and raw logs to every reported value.
   Without that evidence, label the value **TBD / unmeasured**.

All accuracy, latency, detection-rate, false-alarm, reliability and safety
metrics remain **TBD / unmeasured** until an operator supplies measured logs
from this procedure. This documentation pass changes no source, builds nothing
and claims no result. See [`../README.md`](../README.md) for the repository
status and [`../scripts/README.md`](../scripts/README.md) for offline tool
caveats.
