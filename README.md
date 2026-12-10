# Human BlackBox — Edge AI Emergency Detection

An on-device emergency detection system: three sensor modalities (audio, motion,
vision) are scored independently, fused into one decision, and the last 60
seconds of evidence is kept encrypted on the device. When an emergency is
detected the user gets a **15-second cancellable countdown** before any alert
leaves the device.

This repository is a working replication of the architecture, built by eight
senior specialists working in parallel under a shared contract.

> **Assistive tool only — not authoritative emergency detection.** **No automatic
> emergency calls are implemented or authorized.** Any future calling/PSAP
> integration requires explicit configuration, user confirmation and legal
> review before use.

## v2 migration status

The Human BlackBox v2 multi-module project is present with build files and
source skeletons/wiring files for **all 12 modules** (`:core`, `:sensors`,
`:ml-audio`, `:ml-motion`, `:ml-vision`, `:ml-fusion`, `:data`, `:cloud`,
`:testing`, `:scripts`, `:localruntime`, `:app`) plus Python
feature/training/conversion helpers.

### Current state — blocked here

**v2 remains unbuilt and unbenchmarked.** No-download `gradlew`/`gradlew.bat`
shims, wrapper metadata, `local.properties.example` and `tools/*.sh` preflight
checks are present; they supply neither an installed Gradle 8.7 distribution, a
wrapper JAR, nor an Android SDK (including platform 34) or a successful build.
The build pins Android Gradle Plugin 8.5.2, Gradle 8.7 and Kotlin 2.0.20 and
requires JDK 17 (JDK 21 is accepted for Gradle 8.7; the Java 27 on `PATH` in
this checkout is outside the supported 17–21 range and blocks the build).
The local runtime recognises six optional `models/*.tflite` asset paths; no
asset file is present in this checkout, so its heads fall back to deterministic
local rules. Firebase configuration and dataset provisioning are out of scope;
**Firebase database setup (Firestore or Realtime Database) is explicitly out of
scope and no database instructions are provided**. Target hardware selection
and device benchmarks are out of scope for this checkout and cannot be claimed
here (the operator steps below cover how to supply them). There is no Android
SDK/toolchain, Firebase/FCM/Firestore/Auth configuration, trained or quantized
model bundle, target hardware or measured result in this checkout. The Compose SOS screen is a UI stub rather than
production wiring; the `:localruntime` council/thought/timing path remains a
deterministic heuristic with no trained inference. No cloud-only
Docker/Kubernetes components or credentials are present. The runnable
implementation today remains the Python pipeline below with heuristic fallbacks
(baseline suite currently 201 tests, observed 2026-12-07).
Nothing is downloaded and no result is invented by default. All v2 metrics
remain **TBD / unmeasured**; no number in this repository is a v2 measurement
without a recorded command, environment, manifest and model checksum.

### Operator provisioning — required before any v2 build or benchmark

An operator must supply, in their own environment: an Android SDK with platform
34, build-tools and `platform-tools` (`adb`); JDK 17 (or JDK 21, but not Java 27)
with `JAVA_HOME` pointed at it; `ANDROID_HOME` and `ANDROID_SDK_ROOT` pointing
to that SDK; a machine-local `local.properties` with `sdk.dir`; an installed
Gradle 8.7 via `GRADLE_BIN` (or `GRADLE_HOME` on Windows), optionally used to
generate a `gradle-wrapper.jar` locally; six licensed TFLite assets under
`app/src/main/assets/models/` with provenance and checksums; and a target
physical device with an on-device benchmark runner. Exact variables, paths,
commands, provenance fields and the measurement protocol are in
[`docs/OPERATOR_PROVISIONING.md`](./docs/OPERATOR_PROVISIONING.md). These are
instructions for an operator-supplied environment, not steps performed here;
they add no Firebase, database or dataset instructions.

Documentation for the unresolved v2 work:

| Document | Contents |
|---|---|
| [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) | v2 module diagram, on-device flow, 60 s evidence buffer, local alert/FCM, consent-gated upload |
| [`docs/FRONTEND_RUNTIME.md`](./docs/FRONTEND_RUNTIME.md) | Local adapter → `LocalModelRuntime` → Compose panel flow, optional asset loading and heuristic fallback, z-score/timing definitions, wrapper/tool boundary and caveats |
| [`docs/MODEL_CARDS.md`](./docs/MODEL_CARDS.md) | Audio, Motion, Vision, Fusion, Personalization cards; all metrics TBD/unmeasured |
| [`docs/OPERATOR_PROVISIONING.md`](./docs/OPERATOR_PROVISIONING.md) | Operator-only SDK/Gradle/JAR/model/hardware provisioning; exact build and real-device benchmark steps; all metrics TBD |
| [`docs/DEPLOYMENT_GUIDE.md`](./docs/DEPLOYMENT_GUIDE.md) | Out-of-scope Firebase boundary (no database setup), cloud-only placeholders, privacy defaults, required inputs |
| [`docs/PHASED_PLAN.md`](./docs/PHASED_PLAN.md) | Phases 1–7, gates and blockers |
| [`docs/EVALUATION_PLAN.md`](./docs/EVALUATION_PLAN.md) | Metrics, splits and conditions; no results claimed |
| [`docs/IMPLEMENTATION_PLAN.md`](./docs/IMPLEMENTATION_PLAN.md) | Exact file tree, dependency order, interfaces, state machine, commands and rollout |
| [`scripts/README.md`](./scripts/README.md) | Offline CLI examples and supplied-data-only benchmark rules |

## Pipeline

```text
 mic ──► AudioDetector (YAMNet)  ─┐
 IMU ──► MotionDetector (LSTM)   ─┼──► FusionStrategy ──► EMERGENCY?
 cam ──► VisionDetector (YOLOv8n)─┘         │                  │
                                            │                  ▼
                                  RollingBuffer (60 s,     AlertSender
                                  encrypted)  ◄─────────  consent + 15 s
                                            │             countdown
                                            ▼                  │
                                     EvidenceStore ◄───────────┘
```

Full diagram and failure modes:
[`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md).

## Safety guarantees

These are enforced in the runnable Python baseline and covered by its tests,
not just documented; the v2 skeletons are not yet built or verified:

1. **Visible recording indicator** —
   `UserConsentManager.recording_indicator_visible`
   is true whenever any sensor is capturing.
2. **Explicit, revocable consent** — capture refuses to start without a
   per-sensor grant; `revoke_consent()` stops it.
3. **Cancellable countdown** — `AlertSender.send()` runs a 15-tick countdown and
   returns `False` the moment `cancel_user_countdown()` is called.
4. **Raw media stays on-device** — the alert payload carries hashes and
   metadata only; buffers and evidence are encrypted at rest.

## Modules

| Module | Responsibility |
|--------|----------------|
| `modules/audio_detector.py` | YAMNet audio scoring, heuristic fallback |
| `modules/motion_detector.py` | LSTM motion scoring, freefall/impact |
| `modules/vision_detector.py` | YOLOv8-nano scoring, heuristic fallback |
| `modules/fusion.py` | Confidence-gated weighted fusion |
| `modules/rolling_buffer.py` | 60 s encrypted ring buffer |
| `modules/alert_sender.py` | Consent-gated alert with cancellable countdown |
| `modules/user_consent.py` | Per-sensor consent + recording indicator |
| `modules/evidence_store.py` | Encrypted per-session evidence files |
| `modules/pipeline.py` | End-to-end wiring, safety audit |
| `modules/modality_types.py` | Canonical shared contract types and constants |
| `modules/types.py` | Backwards-compatible re-export shim for `modality_types` |

## Quick start

```bash
pip install numpy pyyaml pytest

# configuration
python -c "from config import load_config; print(load_config()['fusion'])"

# full test suite (201 tests as of 2026-12-07)
python -m pytest tests/ -q

# deterministic local council demo (synthetic input, no device/model)
python3 scripts/python/local_council_demo.py --seed 0
python3 scripts/python/local_council_demo.py --audio 0.8 --imu 0.2 --camera true --seed 7

# offline asset-presence report (informational; no download or inference)
python3 scripts/python/check_local_models.py

# read-only toolchain preflight (may exit nonzero when the SDK/Gradle/JDK is absent)
java -version                          # Java 27 here: unsupported; supply JDK 17/21
bash tools/detect-android-sdk.sh
bash tools/check_v2_build.sh
```

No TensorFlow, PyTorch or ultralytics install is required: each detector loads
its model when present and otherwise uses a deterministic signal-processing
fallback, recorded as `mode: heuristic` in `raw_features` and documented in
[`docs/ASSUMPTIONS.md`](./docs/ASSUMPTIONS.md). The baseline test count is a
reported baseline fact, not a v2 result.

### Field validation (offline)

```bash
python3 -m compileall -q scripts/python
python3 scripts/python/validate_repo.py
python3 scripts/python/check_local_models.py --help
python3 scripts/python/check_local_models.py
```

`validate_repo.py` checks at least 12 module directories with Gradle build
files, the required root Gradle files, expected wrapper/tooling files
(`gradlew`, `gradlew.bat`, `gradle/wrapper/gradle-wrapper.properties`,
`local.properties.example`, `tools/*.sh`), relative links in the Markdown docs,
and numeric result claims written as prose. It exits 0 with a short PASS summary
on a clean checkout and 1 with a list of failures otherwise; a missing expected
file is reported so the check can be rerun after integration. `TBD`, targets,
budgets, assumptions, examples and cited literature are allowed; no network,
Gradle, SDK or device is used. **It validates repository hygiene only — it does
not compile, train, benchmark or measure anything.**

The `scripts/python/` CLIs likewise operate on operator-supplied files only:
they never download data/models and never run the app. In particular,
`benchmark.py` summarises samples measured elsewhere and can only report a
PASS/FAIL against a budget you supply; its verdict is not an app or device
result. Record command, date, hardware/OS, dataset manifest hash and model
checksum with any value, otherwise keep it `TBD / unmeasured`. Full CLI
examples and caveats are in [`scripts/README.md`](./scripts/README.md) and
[`docs/IMPLEMENTATION_PLAN.md`](./docs/IMPLEMENTATION_PLAN.md).

### Optional local model assets (existence only)

[`check_local_models.py`](./scripts/python/check_local_models.py) reports
`PRESENT`/`MISSING` for `models/audio.tflite`, `models/motion.tflite`,
`models/vision_detector.tflite`, `models/vision_pose.tflite`,
`models/vision_temporal.tflite` and `models/fusion.tflite`. By default it reads
the repository root; use `--asset-base app/src/main/assets` for the Android
asset tree (`app/src/main/assets/models/*.tflite`). It is informational and
exits nonzero only with `--require-all`, which is an operator asset gate, not a
benchmark gate. **Missing assets mean heuristic fallback, not a failed benchmark
or reliability claim**; PRESENT means only that the file exists, with no
checksum, tensor-contract or inference check. No model is downloaded or run by
this CLI. Operator-side license/provenance and checksum requirements are listed
in [`docs/OPERATOR_PROVISIONING.md`](./docs/OPERATOR_PROVISIONING.md).

### Wrapper/tooling fallback (no download)

[`gradlew`](./gradlew) and [`gradlew.bat`](./gradlew.bat) are no-download shims:
they delegate to an installed Gradle (`gradle` on `PATH`, `GRADLE_BIN`, or
`GRADLE_HOME` on Windows) and do not supply a wrapper JAR or distribution. When
the executable bit is absent, use `sh gradlew <task>`; `gradle <task>` is the
direct fallback. [`gradle/wrapper/README.md`](./gradle/wrapper/README.md)
documents operator-supplied JAR generation; nothing is fetched here: an operator
with a local Gradle 8.7 installation runs
`gradle wrapper --gradle-version 8.7 --distribution-type bin` to generate the
JAR from that installation. [`tools/detect-android-sdk.sh`](./tools/detect-android-sdk.sh)
checks `ANDROID_HOME`, `ANDROID_SDK_ROOT` and `/opt/android-sdk`, and
[`tools/check_v2_build.sh`](./tools/check_v2_build.sh) runs read-only preflight
checks (`--build` only runs Gradle tasks after a toolchain is supplied).
[`local.properties.example`](./local.properties.example) is a template for a
machine-local `sdk.dir`. These tools do not compile, build or benchmark anything
in this checkout; the complete operator sequence is in
[`docs/OPERATOR_PROVISIONING.md`](./docs/OPERATOR_PROVISIONING.md).

## Local runtime demo (synthetic only)

[`docs/FRONTEND_RUNTIME.md`](./docs/FRONTEND_RUNTIME.md) maps the camera, audio
and IMU adapters through `LocalModelRuntime` to the council, benchmark and
timing Compose panels. The runtime falls back to local heuristics when optional
model assets are absent (as they are here); a bound interpreter would still be
load-only, with no tensor input supplied and no accuracy or reliability result
claimed. The offline
[`local_council_demo.py`](./scripts/python/local_council_demo.py) prints
deterministic synthetic JSON (`source: local_heuristic_synthetic_input`) with
council messages, thought entries, mean/p95 latency placeholders, z-score,
`think_ms` and `respond_ms`. These values are not device measurements or model
results; see the doc for field definitions and caveats.

## Configuration

All thresholds, fusion weights, the 60 s buffer window, the 15 s countdown and
the safety flags live in [`config/default.yaml`](./config/default.yaml). No
magic numbers in the modules. `FusionStrategy` supports an optional ambient
Z-score boost: when runtime `ambient_mean`/`ambient_std` statistics are supplied
alongside `ambient_baselines.per_modality` feature lists, scores that deviate
from the rolling baseline are boosted and reported under
`raw_features["ambient_boosts"]`.

## Development process

Work proceeds in phases (P1–P10 in
[`docs/IMPLEMENTATION_MASTER_PLAN.md`](./docs/IMPLEMENTATION_MASTER_PLAN.md));
each task is logged, tested, verified with the commands shown and recorded in
[`docs/PROGRESS.md`](./docs/PROGRESS.md). Every phase gate runs the full Python
suite, `scripts/python/validate_repo.py`, and a dev-team + council review.

The `swarm/` directory contained historical role-play artifacts from an earlier
process. It is untracked and kept locally only; it is not evidence and is not
part of the build or test path.
