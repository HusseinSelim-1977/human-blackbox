# Toolchain Runbook (Kotlin / Android)

**Status: UNVERIFIED.** No Kotlin source in this checkout has been compiled or
run by this project. The CI Kotlin job is advisory (`continue-on-error: true`)
and there is no recorded green run with uploaded artifacts. Do not claim C9,
C10 or C11 as verified until an operator completes this runbook on a supported
machine and records the evidence.

## Scope and ledger mapping

| Outcome | Ledger row | Promotion rule |
| --- | --- | --- |
| `:core` / `:ml-fusion` / `:app` / `:data` / `:testing` unit tests pass on a real run | C9, C10 gain VERIFIED only when the specific tests named in the ledger pass (`AlertFallbackTest.kt`, `KeyCustodyTest.kt`) and the JUnit XML is archived | Do not promote on a local-only claim; attach the JUnit XML artifact path and command log. |
| Android build + unit + instrumented tests pass | C11 gains VERIFIED | Requires a real green run with uploaded JUnit XML (and instrumentation XML where run). |
| Any compile/test failure, missing toolchain, or missing artifact | C9/C10/C11 remain UNVERIFIED | Record the failure; do not downgrade the ledger to "partially verified". |

C6 (TFLite dtypes / INT8 quantization) is not covered by this runbook; it stays
UNMEASURED until TensorFlow and real assets are supplied.

## Pinned toolchain (exact)

| Component | Required value | Notes |
| --- | --- | --- |
| JDK | Temurin **17** (supported range 17–21; JDK 17 is the pinned CI value) | JDK 27 is unsupported by the pinned Gradle/AGP/Kotlin. |
| Gradle | **8.7** (`gradle-8.7-bin.zip`, distribution in `gradle/wrapper/gradle-wrapper.properties`) | Do not substitute another version without a deliberate upgrade task. |
| Android SDK platform | `android-34` | |
| Android build-tools | `34.0.0` | |
| AGP / Kotlin | As pinned in the root Gradle build files (`com.android.tools.build:gradle` / Kotlin plugin); do not float versions during verification. | |

## Wrapper policy (no hand-committed JAR)

- `gradlew` / `gradlew.bat` are **no-download shims** in this repo. They do not
  fetch a distribution and do not use `gradle-wrapper.jar`.
- `gradle/wrapper/gradle-wrapper.jar` is intentionally **not committed**.
- To regenerate wrapper metadata/JAR from a local Gradle installation (no
  network fetch by project scripts), run from the repo root:

  ```sh
  gradle wrapper --gradle-version 8.7 --distribution-type bin
  ```

- After regeneration, review and restore this repo's `gradlew`/`gradlew.bat`
  shims if generation overwrote them. Do **not** commit a fabricated JAR and do
  **not** commit a JAR obtained by hand outside a trusted local Gradle 8.7
  install. Preflight reports an absent JAR as missing metadata, not as a fake
  pass.

## Preflight (read-only)

Run from the repo root before any build:

```sh
bash tools/check_v2_build.sh
```

Pass criteria for preflight:
- Scripts/wrapper properties/modules/Python layout checks PASS.
- `JAVA_HOME` or `java` resolves to JDK 17–21 (Temurin 17 preferred).
- `gradle` resolves to Gradle 8.7 (or the operator's installed Gradle is
  explicitly recorded).
- Android SDK is resolved (`ANDROID_HOME` / `ANDROID_SDK_ROOT` / `local.properties`
  `sdk.dir`) and platform 34 + build-tools 34.0.0 are installed.

Fail/blocked criteria:
- Any `[BLOCKED]` line, including JDK outside 17–21, missing Gradle, or missing
  Android SDK. A blocked preflight means C9/C10/C11 remain UNVERIFIED.

## Test commands (exact modules named by this runbook)

Run from the repo root after preflight passes. Record the full command,
exit code, date, host OS, JDK version, Gradle version, and commit SHA.

```sh
# Preflight (read-only)
bash tools/check_v2_build.sh

# JVM unit tests for the modules that carry C9/C10-relevant logic and the
# app/data unit suites. Requires JDK 17 and Android SDK 34.
gradle :core:testDebugUnitTest :ml-fusion:testDebugUnitTest :app:testDebugUnitTest :data:testDebugUnitTest :testing:testDebugUnitTest --no-daemon --stacktrace
```

Notes:
- C9 evidence is the `AlertFallbackTest` result (alert failover/idempotency/
  dedup). C10 evidence is the `KeyCustodyTest` result (StrongBox/KeyInfo
  classification, fail-closed policy). Running the module test tasks above is
  the vehicle; the JUnit XML must show those test classes executed.
- If an operator runs a narrower task, name it explicitly and do not claim the
  module-level command above was run.
- Instrumented/device tests are **not** covered by this command (see device
  runbook).

## Expected artifact paths (JUnit XML)

After a Gradle test run, collect the JUnit XML reports (paths relative to repo
root):

- `core/build/test-results/testDebugUnitTest/` (`*.xml`)
- `ml-fusion/build/test-results/testDebugUnitTest/` (`*.xml`)
- `app/build/test-results/testDebugUnitTest/` (`*.xml`)
- `data/build/test-results/testDebugUnitTest/` (`*.xml`)

HTML reports (useful for humans, not the ledger artifact of record):
- `core/build/reports/tests/testDebugUnitTest/index.html`
- `ml-fusion/build/reports/tests/testDebugUnitTest/index.html`
- `app/build/reports/tests/testDebugUnitTest/index.html`
- `data/build/reports/tests/testDebugUnitTest/index.html`

An "uploaded artifact" means the XML files above are attached to the CI run or
stored in a referenced, immutable location alongside the command log. A console
paste without the XML is not sufficient to promote C11.

## Pass / fail criteria

**PASS (eligible for ledger promotion):**
- Preflight has no `[BLOCKED]` lines.
- The Gradle command exits 0.
- JUnit XML exists for every module listed above and shows no failures/errors
  for the executed suites.
- For C9/C10 specifically, the XML contains `AlertFallbackTest` and
  `KeyCustodyTest` with zero failures/errors.
- The run metadata is recorded: date, operator, host, OS, JDK, Gradle, Android
  SDK/build-tools, commit SHA, command, exit code, artifact locations.

**FAIL (ledger stays UNVERIFIED):**
- Non-zero exit, missing XML, missing module, skipped/absent C9/C10 test class,
  toolchain outside the pinned range, or any unrecorded provenance field.
- "It compiled on my machine" with no artifacts.

## CI promotion rule (advisory -> blocking)

The GitHub Actions Kotlin job (`.github/workflows/ci.yml`, job `kotlin`) is
**advisory** (`continue-on-error: true`) until all of the following are true:

1. A real (non-advisory) run on the pinned toolchain completes green.
2. JUnit XML artifacts for `:core :ml-fusion :app :data :testing` are uploaded by the
   workflow (not merely printed).
3. The uploaded artifacts confirm `AlertFallbackTest` and `KeyCustodyTest`
   executed and passed (C9/C10 evidence).
4. The commit SHA and workflow run URL are recorded in the ledger/PROGRESS.

Only after those four conditions are met may a maintainer remove
`continue-on-error: true` and make the Kotlin job blocking. Until then, a red
Kotlin job must not be hidden; it is an honest signal that C9/C10/C11 remain
unverified.

## Current state (recorded honestly)

- Kotlin/Android: **not compiled, not run, UNVERIFIED** (C9, C10, C11).
- CI Kotlin job: **advisory**, no green run with uploaded artifacts.
- This runbook is an operator procedure, not evidence of execution.
