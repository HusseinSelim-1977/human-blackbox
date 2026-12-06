# Local Frontend/Runtime Path — status and data flow

**Status: local heuristics, with optional load-only model assets.** The
`:localruntime` loader checks bundled `models/*.tflite` paths; absent assets (or
an interpreter that cannot bind) select `HEURISTIC_FALLBACK`, and deterministic
local rules run. No TFLite asset is present in this checkout, so the heuristic
path is the operative one. No APK build, Android device, dataset, Firebase
configuration, target hardware or device benchmark run is claimed here; Java 27
on `PATH` also blocks the pinned AGP 8.5.2 / Gradle 8.7 build until an operator
supplies JDK 17 or 21. Loading
an interpreter supplies no tensor input, so nothing here establishes accuracy,
reliability, latency or safety in the field. All v2 metrics remain **TBD /
unmeasured** (see [`EVALUATION_PLAN.md`](./EVALUATION_PLAN.md)).

## Architecture

The shared contract is `core/LiveRuntimeContracts.kt`
(`LocalModelRuntime`, `RuntimeSnapshot`, `ModelThought`, `CouncilMessage`,
`RuntimeBenchmark`, `AdapterStatus`). The Compose frontend observes the
`StateFlow<RuntimeSnapshot>`; it never calls a model directly.

```text
 VisionCapture ─┐
 AudioCapture  ─┼─► LocalModelRuntime ──► StateFlow<RuntimeSnapshot> ──► Compose panels
 ImuFeatures   ─┘    (optional load-only         │
                        models; fallback rules)   │
      │                ▲                        ├─ thoughts / council → council chat panel
      └── link state ──┘                        ├─ benchmarks        → benchmark panel
                                                ├─ thinkMs/respondMs → timing panel
                                                └─ adapters/decision → status panel
```

The adapter layer is represented by `VisionCapture`, `AudioCapture` and
`ImuFeatures` in `:sensors`; scalar observations enter the runtime through
`onCameraFrame(available)`, `onAudioLevel(level)` and `onImuMotion(level)`.
`LocalModelRuntime.start()/stop()` controls the in-process lifecycle;
`manualSos()` is a user assertion, not a classifier result. A panel binds by
collecting `LocalModelRuntime.snapshot`; the runtime does not capture media
itself. `RuntimeSnapshot.modelStatuses` reports per-modality asset-binding
state only; a loaded interpreter is not an inference result.

## Data flow and panel mapping

| Stage | Runtime field | Panel meaning |
|---|---|---|
| Adapter link state | `RuntimeSnapshot.adapters` (`camera`, `microphone`, `imu`, `fusion`) | Shows `ONLINE`, `OFFLINE` or `UNKNOWN` per link; it is a status flag, not sensor quality. |
| Local rule evaluation | `thoughts: List<ModelThought>` | One entry per heuristic step (`model`, `text`, `confidence`, `latencyMs`); text is generated locally. |
| Council formatting | `council: List<CouncilMessage>` | Locally formatted agent/avatar messages shown in the council panel; no external agent or service is contacted. |
| Local timing summary | `benchmarks: List<RuntimeBenchmark>` (`meanMs`, `p95Ms`, `zScore`, `status`) | Feeds the benchmark panel; statistics describe local rule timings only. |
| Decision/response text | `decisionText`, `responseText` | Human-readable rule output; not an emergency classification. |
| Bind-only model status | `RuntimeSnapshot.modelStatuses` (`LOCAL_MODEL_LOADED`, `HEURISTIC_FALLBACK`, `LOAD_FAILED`) | Shows which optional assets bound; `LOCAL_MODEL_LOADED` does not mean inference ran. |
| Wall-clock phase times | `thinkMs`, `respondMs` | Feeds the timing panel; see definitions below. |

A snapshot is one point-in-time view. It is replaced on each runtime update;
nothing is persisted as evidence by this path, and the manual SOS controller
remains separate from the heuristic runtime.

## Local asset loading and heuristic fallback

The loader's default asset paths are independent per head; vision requires all
three of its files before an interpreter is attempted:

| Head | Expected path | Missing-asset behavior |
|---|---|---|
| Audio | `models/audio.tflite` | `HEURISTIC_FALLBACK` |
| Motion | `models/motion.tflite` | `HEURISTIC_FALLBACK` |
| Vision | `models/vision_detector.tflite`, `models/vision_pose.tflite`, `models/vision_temporal.tflite` | `HEURISTIC_FALLBACK` if any one is absent |
| Fusion | `models/fusion.tflite` | `HEURISTIC_FALLBACK` |

Inspect presence offline (no download, checksum, interpreter or inference check):

```bash
python3 scripts/python/check_local_models.py
python3 scripts/python/check_local_models.py --asset-base app/src/main/assets
python3 scripts/python/check_local_models.py --require-all
```

The first two commands are informational; `--require-all` is an operator asset
gate that exits nonzero when a file is absent. **A MISSING asset means heuristic
fallback, not a failed benchmark or a failed reliability claim.** A PRESENT file
only means the file exists; tensor contracts, checksums and inference remain
unverified here. Operator-side license/provenance and checksum requirements for
each of the six paths are in
[`OPERATOR_PROVISIONING.md`](./OPERATOR_PROVISIONING.md).

## Field definitions

- **`meanMs`** — arithmetic mean of the latency samples collected for that
  local heuristic entry in the current process.
- **`p95Ms`** — a 95th-percentile latency over the same samples. The local
  runtime uses a rolling-window index; the offline helper
  [`scripts/python/benchmark.py`](../scripts/python/benchmark.py) uses
  nearest-rank. Both are descriptive summaries of supplied samples only, and
  their indices are not guaranteed to coincide. No percentile here is a device
  measurement.
- **`zScore`** — `(latestRuleLatencyMs - windowMeanMs) / windowPopulationStdMs`
  over the runtime's rolling window of local rule timings, or zero when the
  deviation is zero. It describes timing variation, **not** an event score,
  probability, calibration result or confidence interval. No distributional
  or reliability claim follows from it.
- **`ModelThought.confidence`** — a local heuristic weight, not posterior
  probability or model calibration.
- **`ModelThought.latencyMs`** — wall-clock duration of the local rule step,
  measured in-process where implemented.
- **`thinkMs`** — elapsed wall-clock time for the local reasoning phase in the
  snapshot. **`respondMs`** — elapsed wall-clock time for assembling the local
  response phase. Both are phase labels for this process only; they do not
  include sensor capture, model download, network or device scheduling.
- **`RuntimeBenchmark.status`** — human-readable state of that local benchmark
  row; no PASS/FAIL is asserted without an operator-supplied budget.
- **`RuntimeModelStatus.state`** — asset-binding state (`LOCAL_MODEL_LOADED`,
  `HEURISTIC_FALLBACK`, `LOAD_FAILED`); it says nothing about accuracy or
  whether a tensor was ever passed to an interpreter.

## Deterministic offline demo

[`scripts/python/local_council_demo.py`](../scripts/python/local_council_demo.py)
emits JSON with the same conceptual fields (`council_messages`,
`thought_entries`, `mean_latency_ms`, `p95_latency_ms`, `z_score`, `think_ms`,
`respond_ms`) using synthetic inputs and a seeded generator:

```bash
python3 scripts/python/local_council_demo.py --help
python3 scripts/python/local_council_demo.py --seed 0
python3 scripts/python/local_council_demo.py --audio 0.8 --imu 0.2 --camera true --seed 7
```

Every record carries `source: local_heuristic_synthetic_input` plus
`model_inference_performed`, `device_measurement_performed` and
`trained_model_result` set to `false`. Missing inputs are replaced with seeded
synthetic surrogates, and the millisecond values are seeded placeholders, not
stopwatch timings. Re-running with the same seed and flags gives the same JSON.

## Caveats

1. No verified inference: no TFLite asset is present here; if one is supplied,
   this path only binds an interpreter and reports status. The dashboard
   supplies scalar levels, not tensor inputs, so no classifier is invoked.
2. No reliability, accuracy, detection-rate, false-alarm or latency claim is
   made. Values shown in the UI or demo are illustrative until real models,
   provenance and measured results are supplied.
3. The demo CLI runs neither the app nor the Android runtime; the Compose
   panels are UI wiring, not verified production detection.
4. This local-only path does not call, text or contact any external service.
   See [`README.md`](../README.md) for the unbuilt/unbenchmarked v2 status.
5. Firebase configuration, dataset provisioning, target hardware/device
   selection and on-device benchmarks are explicitly out of scope and cannot be
   claimed here.
6. Gradle wrapper shims and local tool scripts are present but are not a build:
   `gradlew`/`gradlew.bat` delegate to an installed Gradle 8.7 (no wrapper JAR
   and no download). Use `sh gradlew <task>` or `gradle <task>` when a toolchain
   is supplied; `bash tools/detect-android-sdk.sh` and `bash tools/check_v2_build.sh`
   are read-only preflight checks. `local.properties.example` is only a
   template. `tools/check_v2_build.sh` accepts only JDK 17–21 and reports the
   current Java 27 as a blocking prerequisite. No APK build, SDK provisioning
   or device measurement is performed by this path.
