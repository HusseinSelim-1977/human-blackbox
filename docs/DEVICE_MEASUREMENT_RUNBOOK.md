# Device Measurement Runbook (C12)

**Status: UNMEASURED.** No on-device latency, memory, battery, or thermal
measurement exists for this project. The harness code (`DeviceProfileTest.kt`,
`scripts/python/device_profile.py`) has never produced an operator-labelled
measurement. C12 remains **UNMEASURED** until a real device run produces
exports and a provenance-complete summary is recorded.

This runbook is a procedure. It contains **no example numbers** and must not be
read as evidence that any measurement was taken.

## What this measures (and what it does not)

- `DeviceProfileTest.kt` (`testing/src/androidTest/kotlin/com/humanblackbox/testing/DeviceProfileTest.kt`)
  records in-process wall-clock latency and `Runtime` memory for a deterministic
  probe classifier inside the instrumented test process. It is **not** an app
  launch benchmark and **not** a trained-model benchmark.
- `scripts/python/device_profile.py` summarises operator-supplied exports only.
  It runs no app, no device, no benchmark, and no profiler; it synthesises no
  sample. Missing inputs are reported as `UNMEASURED` with null statistics.

## Prerequisites

- Toolchain preflight passes (see `docs/TOOLCHAIN_RUNBOOK.md`): JDK 17
  (Temurin), Gradle 8.7, Android SDK 34 + build-tools 34.0.0.
- A physical Android device (or operator-approved target) with USB debugging /
  adb access. Record exact device model, OS/build, and connection mode.
- Repo at a known commit SHA (`git rev-parse HEAD`), working tree state recorded.

## Step 1 — Run DeviceProfileTest on hardware

From the repo root, with a single target device connected:

```sh
# Confirm the target device
adb devices -l

# Run the instrumented device-profile harness (module :testing)
gradle :testing:connectedDebugAndroidTest \
  -Pandroid.testInstrumentationRunnerArguments.class=com.humanblackbox.testing.DeviceProfileTest \
  --no-daemon --stacktrace
```

Notes:
- `coldStartLatency` and `steadyStateP95WithinOperatorBudget` are runnable.
  `steadyStateP95WithinOperatorBudget` is skipped unless an operator supplies a
  budget: `-Pandroid.testInstrumentationRunnerArguments.stage1_p95_budget_ms=<ms>`.
  A skipped budget test is not a pass and not a measurement.
- `thermalBatterySoak` is `@Ignore` ("requires operator device") and is a
  manual/soak procedure; it records in-process latency/memory only. Battery and
  thermal evidence for the soak comes from operator-supplied dumpsys exports
  (Step 2), not from the test itself.
- The test writes JSON records under the target app's external files directory:
  `<external-files>/device-profile/<timestamp>-<name>.json` (e.g.
  `*-cold-start.json`, `*-steady-state.json`). Pull them with:

  ```sh
  adb pull "$(adb shell echo \$EXTERNAL_STORAGE)/Android/data/<package>/files/device-profile" ./device-profile-exports/
  ```

  Replace `<package>` with the instrumented target package recorded for the run.
  If the external path differs on the device, locate it via `adb shell` and
  record the actual path.

## Step 2 — Capture required device exports

Capture these exports during/around the same run window. Store them as files;
do not paste edited excerpts without keeping the raw export.

Required exports (names are operator-chosen; the examples below are the names
used in the summary command):

| Export | How to capture (operator runs on host via adb) | Required content |
| --- | --- | --- |
| Perfetto latency CSV (`latency.csv`) | Export a Perfetto trace/CSV for the measured window; the CSV must contain a latency column (`latency_ms` / `elapsed_ms` / `duration_ms` / `ms` or a column passed via `--latency-column`). | Per-sample latency values in milliseconds. |
| Meminfo (`meminfo.txt`) | `adb shell dumpsys meminfo <package> > meminfo.txt` | `dumpsys meminfo` text containing `Total PSS:` / `TOTAL` rows. |
| Batterystats (`batterystats.txt`) | `adb shell dumpsys batterystats --charged <package> > batterystats.txt` (or an equivalent bounded capture) | `dumpsys batterystats` text with battery history / level entries. |
| Thermal (`thermal.txt`) | `adb shell dumpsys thermalservice > thermal.txt` | `dumpsys thermalservice` text with `mValue=` / `Temperature:` entries (degrees Celsius). |

Rules:
- Every export must be from the named device/run window; do not reuse exports
  across devices or commits.
- If an export is missing, the corresponding summary section is UNMEASURED.
  Do not fill it with zeros, estimates, or values from another device.

## Step 3 — Summarise with device_profile.py

From the repo root (Python 3), point at the operator-supplied exports:

```sh
python3 scripts/python/device_profile.py \
  --latency-csv latency.csv \
  --meminfo meminfo.txt \
  --batterystats batterystats.txt \
  --thermal thermal.txt \
  --json-out device_profile_summary.json \
  --markdown-out device_profile_summary.md
```

Output files (exact names are operator-chosen; these are the canonical names):
- `device_profile_summary.json` (machine-readable; `status` is MEASURED/PARTIAL/UNMEASURED per section)
- `device_profile_summary.md` (human-readable table)

If you pass no `--json-out`/`--markdown-out`, the script prints JSON then
Markdown to stdout and performs no device/app run.

## Mandatory provenance (per measurement cell / summary)

A summary is not admissible as C12 evidence unless every field below is
recorded alongside the JSON/MD outputs (in the commit note, PROGRESS entry, or
an adjacent metadata file):

- Device model (and manufacturer) / SKU.
- OS version and build ID (Android version, SDK level, build fingerprint).
- Commit SHA (`git rev-parse HEAD`) and whether the tree was clean.
- Tool versions: Python version, `device_profile.py` (commit/SHA), adb version,
  Gradle/JDK versions used for the test run, Perfetto/tool export method.
- Date/time (UTC or local with timezone) of capture and of summarisation.
- Exact commands run (test command, adb export commands, summariser command).
- Source file paths/hashes for each export (latency CSV, meminfo, batterystats,
  thermal) and for the pulled DeviceProfileTest JSON.
- Operator name/handle.

A cell with a number but missing provenance is **not verified evidence**; treat
it as UNMEASURED for ledger purposes.

## C12 promotion rule

- C12 stays **UNMEASURED** until a real, provenance-complete export exists for
  the claimed metric (latency/memory/battery/thermal), produced by the steps
  above on named hardware.
- A harness run without exports, or exports without provenance, does not promote
  C12.
- Do not publish numeric p50/p95/memory/battery/thermal values in the thesis or
  README unless they come from such an export and are labelled with the
  mandatory provenance.
- If only some sections are measured, mark the summary `PARTIAL` and keep
  unmeasured sections UNMEASURED; do not average or infer missing sections.

## Current state (recorded honestly)

- No device run has been performed. No latency/memory/battery/thermal exports
  exist. No `device_profile_summary.json`/`.md` produced from real hardware
  exists. C12 is **UNMEASURED**.
