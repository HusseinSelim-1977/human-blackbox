# Scripts — offline operator tooling

All CLIs in `python/` run locally on **operator-supplied** files. They do not
download datasets/models, contact a network, run an Android device, or produce
a measured v2 result. Replace every `OPERATOR_SUPPLIED/...` path with a local
file that has been checked for license and provenance; write outputs to a
generated directory such as `BUILD/`. Any result without a recorded command,
environment, dataset manifest and model checksum stays **TBD / unmeasured**.

Run from the repository root:

```bash
python3 -m compileall -q scripts/python
python3 scripts/python/validate_repo.py
python3 scripts/python/<tool>.py --help    # authoritative flag list
```

## Repository validation

```bash
# 12+ module dirs, root Gradle files, wrapper/tool files, Markdown links,
# no invented numeric claims
python3 scripts/python/validate_repo.py

# validate another checkout explicitly
python3 scripts/python/validate_repo.py --root /path/to/checkout
```

Exit 0 prints a short PASS line; a broken link, missing module/build file,
missing expected wrapper/tool file (`gradlew`, `gradlew.bat`, wrapper metadata,
`local.properties.example`, `tools/*.sh`), low module count or an unqualified
numeric result claim fails with exit 1. Targets, budgets, assumptions, examples,
literature citations and `TBD` are allowed. The check is offline and does not
build, train or benchmark anything; rerun it after missing files are integrated.

## Local model asset presence

```bash
python3 scripts/python/check_local_models.py --help
python3 scripts/python/check_local_models.py
python3 scripts/python/check_local_models.py --asset-base app/src/main/assets
python3 scripts/python/check_local_models.py --require-all
```

Reports `PRESENT`/`MISSING` for the six optional bundled TFLite paths under
`models/`. The informational commands exit 0 even when files are absent;
`--require-all` is an operator asset gate that exits nonzero on any MISSING
file. **MISSING means heuristic fallback in `:localruntime`, not a failed
benchmark or a reliability claim.** PRESENT verifies existence only: no
download, checksum, tensor contract, interpreter, inference or device
measurement is performed. See
[`../docs/FRONTEND_RUNTIME.md`](../docs/FRONTEND_RUNTIME.md).

## Model manifest metadata (offline validator)

```bash
python3 scripts/python/model_manifest.py --template
python3 scripts/python/model_manifest.py OPERATOR_SUPPLIED/model_manifest.json
python3 scripts/python/model_manifest.py scripts/model_manifest.template.json
```

A checked-in template with placeholder metadata is
[`model_manifest.template.json`](model_manifest.template.json). The validator
requires a non-empty `license`, a non-empty `provenance`, and an `assets` list
(or path-to-checksum object) containing each expected path exactly once;
checksums are optional and, when supplied, must be SHA-256 hex. It reads JSON
only: no asset is opened, no file
is generated, and nothing is downloaded, loaded, run or benchmarked. License
and provenance are operator claims, not verified facts.

## Hardware readiness (operator JSON only)

```bash
python3 scripts/python/hardware_readiness.py --template
python3 scripts/python/hardware_readiness.py OPERATOR_SUPPLIED/readiness.json
python3 scripts/python/hardware_readiness.py OPERATOR_SUPPLIED/readiness.json --format json
```

The summarizer reads only an operator-supplied JSON record (`-` also accepts
stdin). Absent keys are `MISSING`; blank/`unknown` values are `UNKNOWN`;
supplied values are echoed as operator claims. The overall status is always
`UNKNOWN`: no device, SDK, adb, build, benchmark, model inference or
performance estimate is performed or guessed.

## Wrapper/tool preflight (read-only)

```bash
sh gradlew tasks             # no-download shim: needs an installed Gradle
bash tools/detect-android-sdk.sh
bash tools/check_v2_build.sh
```

`gradlew`/`gradlew.bat` delegate to an installed Gradle; they do not download a
distribution or supply a wrapper JAR. `sh gradlew` works when the shim is not
executable, and `gradle` is the direct fallback. The `tools/` scripts only
report preflight status unless `--build` is explicitly supplied by an operator
with a toolchain; no build or benchmark is claimed here.

## Local council demo (synthetic only)

`local_council_demo.py` is a deterministic local heuristic, not an app, device
or model run. It prints one JSON record with council messages, thought entries,
mean/p95 latency placeholders, a z-score, `think_ms` and `respond_ms`. Missing
inputs become seeded synthetic surrogates; every record is labelled
`source: local_heuristic_synthetic_input` and explicitly denies device
measurement, trained inference and reliability claims.

```bash
python3 scripts/python/local_council_demo.py --help
python3 scripts/python/local_council_demo.py --seed 0
python3 scripts/python/local_council_demo.py \
  --audio 0.8 --imu 0.2 --camera true --seed 7
```

The same seed and flags reproduce the same JSON. Field definitions and the
mapping to the Compose panels are in
[`../docs/FRONTEND_RUNTIME.md`](../docs/FRONTEND_RUNTIME.md).

## Dataset manifest and feature extraction

```bash
# Validate the plan catalogue (no downloads, nothing licence-checked)
python3 scripts/python/dataset_catalog.py --check
python3 scripts/python/dataset_catalog.py --modality audio

# Validate an operator manifest against the catalogue/licence registry
python3 scripts/python/dataset_manifest.py OPERATOR_SUPPLIED/manifest.json

python3 scripts/python/features.py audio \
  --input OPERATOR_SUPPLIED/pcm.npy --output BUILD/audio_mel.npy
python3 scripts/python/features.py imu \
  --input OPERATOR_SUPPLIED/imu.npy --output BUILD/imu_windows.npy \
  --steps 32 --sample-rate 100
```

`features.py audio` turns mono PCM (`.npy`/`.csv`) into log-mel frames;
`features.py imu` turns 100 Hz IMU into fixed-length windows. Sample rate, FFT
size, hop length and mel bins are operator inputs, not defaults to trust
blindly. See [`../docs/MODEL_CARDS.md`](../docs/MODEL_CARDS.md) for tensor
contracts.

## Augmentation

```bash
python3 scripts/python/augment.py noise \
  --input BUILD/audio_mel.npy --output BUILD/audio_mel_noisy.npy \
  --seed 0 --snr-db 10
python3 scripts/python/augment.py time-mask \
  --input BUILD/audio_mel.npy --output BUILD/audio_mel_masked.npy \
  --seed 0 --max-steps 8
python3 scripts/python/augment.py imu-jitter \
  --input BUILD/imu_windows.npy --output BUILD/imu_windows_jitter.npy \
  --seed 0 --std 0.01
```

Every augmentation is seeded so it can be reproduced. Apply it only to the
training split; keep validation and test splits untouched.

## Training and TFLite export

```bash
python3 scripts/python/train_all.py audio \
  --manifest OPERATOR_SUPPLIED/manifest.json --output BUILD/audio_saved_model
python3 scripts/python/train_all.py motion \
  --manifest OPERATOR_SUPPLIED/manifest.json --output BUILD/motion_saved_model
python3 scripts/python/train_all.py vision \
  --manifest OPERATOR_SUPPLIED/manifest.json --output BUILD/vision_saved_model
python3 scripts/python/train_all.py fusion \
  --manifest OPERATOR_SUPPLIED/manifest.json --output BUILD/fusion_saved_model
python3 scripts/python/train_all.py personalization \
  --manifest OPERATOR_SUPPLIED/manifest.json --output BUILD/personalization_saved_model

python3 scripts/python/convert_tflite.py audio \
  --saved-model BUILD/audio_saved_model --output BUILD/audio_int8.tflite --mode int8
python3 scripts/python/convert_tflite.py motion \
  --saved-model BUILD/motion_saved_model --output BUILD/motion_int8.tflite --mode int8
python3 scripts/python/convert_tflite.py vision \
  --saved-model BUILD/vision_saved_model --output BUILD/vision_float16.tflite --mode float16
python3 scripts/python/convert_tflite.py fusion \
  --saved-model BUILD/fusion_saved_model --output BUILD/fusion_int8.tflite --mode int8
```

Training requires operator-provided TensorFlow tooling, which is absent here.
`personalization` is a design-only model: conversion is supported for
experiments, but there is no v2 runtime module for it. Record the manifest
hash, SavedModel/TFLite checksums and quantization mode with each artifact.

## Benchmark summary (supplied measurements only)

`benchmark.py` never runs an app, device, model or benchmark suite. It reads
millisecond samples that were measured elsewhere and compares one statistic
with a budget you supply. JSON input may be a list of numbers, an object with
`latency_ms`, or an object with `values`/`samples`/`measurements`/`latencies`/
`results`. CSV input may be one numeric column or a header row containing a
recognized latency column (override with `--column`). `--criterion` selects
`mean`, `p95` (nearest-rank, matching `testing/BenchmarkHelpers.kt`) or `max`;
`PASS` means that statistic is at or below `--threshold-ms`. No threshold is
assumed, and the verdict describes only the supplied samples. Use `--synthetic`
when the samples are placeholders; the output then explicitly denies app and
device measurement. A `--source-label` containing `synthetic` is treated the
same way.

```bash
BUDGET_MS=...   # operator-approved budget; not asserted by this repository

python3 scripts/python/benchmark.py \
  --input OPERATOR_SUPPLIED/latency.csv \
  --column latency_ms \
  --threshold-ms "$BUDGET_MS" \
  --criterion p95 \
  --source-label "device/OS/build/run recorded by operator" \
  --format json

python3 scripts/python/benchmark.py \
  --input OPERATOR_SUPPLIED/latency.json \
  --threshold-ms "$BUDGET_MS" \
  --source-label "supplied inference samples"

# placeholder samples: explicitly not app/device measurements
python3 scripts/python/benchmark.py \
  --input OPERATOR_SUPPLIED/placeholder_latency.csv \
  --threshold-ms "$BUDGET_MS" \
  --synthetic --format json
```

Attach date, hardware/OS, dataset manifest hash and model checksum to the
exported record. Without provenance, label the value `TBD / unmeasured`; never
present it as a v2 app result. See
[`../docs/EVALUATION_PLAN.md`](../docs/EVALUATION_PLAN.md) and
[`../docs/IMPLEMENTATION_PLAN.md`](../docs/IMPLEMENTATION_PLAN.md).
